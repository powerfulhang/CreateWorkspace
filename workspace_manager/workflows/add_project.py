#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File Name: workflows/add_project.py
# Author:    user01
# Time:      2026-05-29
# Version:   V1.7
# Description: Orchestrates adding a new project to an existing WaferID workspace with state sync and user bootstrap
#              V1.4: Step 8 skips run_user sync (env file already written in Step 7); _sync_env_file guards against same-file copy.
#              V1.5: _sync_env_file accepts target_user and shells out via `sudo -u target_user install -D -m 644` when target != run_user,
#                    fixing EACCES in both _bootstrap_user_workspace (post-chown) and the Step 8 existing-workspace retry branch.
#              V1.6: Normalize Add Project SOS server input so bootstrap accepts either a full server name
#                    (GF_2026_Q1_Q2) or a server path prefix (GF) when creating missing user workspaces.
#              V1.7: Restore the missing sosd.cfg access-update step before workspace bootstrap by adding effective users,
#                    maintaining GROUP design_<Project>, and rereading project config so new users can run newworkarea.
"""
workspace_manager.workflows.add_project
=========================================
Orchestrates the full "add a new project to an existing WaferID workspace" flow.

Python equivalent of ``config/script_config/add_additional_project.sh``.
"""

import shutil
import os
import stat
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from core.config import Config, PDKEntry
from core.lib_config import CdsLib, LibraryConfigLib, SosLib, propagate_include
from core.logger import WMLogger
from core.naming import NameBundle, ProjectSpec, build_names, validate_spec
from core.sos_client import SOSClient, SOSError
from core.sosd_config import SosdConfig
from core.tapeout_state import (
    ensure_workspace_state,
    project_record,
    render_tapeout_env_file,
    unique_usernames,
    update_workspace_users,
    upsert_project_record,
)
from skill.runner import ReplayError, SkillRunner


@dataclass
class AddProjectResult:
    success: bool
    wafer_id: str
    sos_lib_file: str
    lib_names: List[str]
    error: Optional[str] = None


class AddProjectWorkflow:
    def __init__(self, cfg: Config, sos_client: SOSClient,
                 skill_runner: SkillRunner, logger: WMLogger) -> None:
        self._cfg = cfg
        self._sos = sos_client
        self._runner = skill_runner
        self._log = logger

    def run(self,
            spec: ProjectSpec,
            wafer_id: str,
            sos_server: str,
            sos_project: str,
            tapeout_type: str,
            sos_acl: str,
            pdk_entry: PDKEntry,
            all_persons: List[str],
            project_directory: Optional[str] = None,
            ) -> AddProjectResult:

        proj_dir = project_directory or self._cfg.project_root

        try:
            return self._execute(
                spec, wafer_id, sos_server, sos_project,
                tapeout_type, sos_acl, pdk_entry, all_persons, proj_dir,
            )
        except Exception as exc:
            self._log.error(f"Workflow failed: {exc}")
            return AddProjectResult(
                success=False,
                wafer_id=wafer_id,
                sos_lib_file="",
                lib_names=[],
                error=str(exc),
            )

    def _execute(self, spec, wafer_id, sos_server, sos_project,
                 tapeout_type, sos_acl, pdk_entry, all_persons,
                 proj_dir) -> AddProjectResult:

        errors = validate_spec(spec)
        if errors:
            raise ValueError(f"Invalid spec: {errors}")

        names = build_names(spec)
        sos_server = self._normalize_sos_server(sos_server)
        cds_ws_dir = self._cfg.cds_workspace_dir(wafer_id)
        tapeout_dir = os.path.join(cds_ws_dir, names.tapeout_lib_name)
        create_function_libs = bool(names.function_lib_names)
        fixed_users = self._cfg.fixed_workspace_usernames()
        selected_users = unique_usernames(all_persons)
        effective_users = unique_usernames(
            fixed_users + selected_users + [self._cfg.run_user]
        )
        function_preset = spec.functions[0] if spec.functions else "None"

        # ── Step 0: Pre-flight checks ────────────────────────────────────
        self._log.step(0, "PRE-FLIGHT")

        if os.path.isdir(tapeout_dir):
            self._log.warn(
                f"Tapeout folder already exists: {tapeout_dir} — aborting (idempotent guard)"
            )
            return AddProjectResult(
                success=True, wafer_id=wafer_id,
                sos_lib_file=names.sos_lib_filename,
                lib_names=names.function_lib_names,
            )

        if create_function_libs:
            symlink_path = os.path.join(
                names.symlink_dir, names.sos_lib_filename
            )
            if os.path.islink(symlink_path):
                self._log.warn(
                    f"Symlink already exists: {symlink_path} — aborting (idempotent guard)"
                )
                return AddProjectResult(
                    success=True, wafer_id=wafer_id,
                    sos_lib_file=names.sos_lib_filename,
                    lib_names=names.function_lib_names,
                )

        self._log.info("Pre-flight passed", step=0)

        # ── Step 1: Create tapeout lib folder (SOI only) ─────────────────
        self._log.step(1, "TAPEOUT LIB FOLDER")

        if tapeout_type == "SOI":
            self._log.info(f"mkdir {tapeout_dir}", step=1)
            if not self._cfg.dry_run:
                os.makedirs(tapeout_dir, exist_ok=True)
                os.chmod(tapeout_dir, stat.S_IRUSR | stat.S_IXUSR |
                         stat.S_IRGRP | stat.S_IXGRP |
                         stat.S_IROTH | stat.S_IXOTH)
        else:
            self._log.info("Skipping tapeout lib (non-SOI)", step=1)

        # ── Step 2: Create .sos.lib file ─────────────────────────────────
        self._log.step(2, "SOS LIB FILE")

        sos_lib_path = os.path.join(cds_ws_dir, names.sos_lib_filename)
        if create_function_libs:
            sos_lib = SosLib.new()
            for line in names.sos_lib_define_lines:
                lib_name = line.split()[1]
                sos_lib.add_define(lib_name)

            self._log.info(f"Writing {sos_lib_path}", step=2)
            if not self._cfg.dry_run:
                sos_lib.write(sos_lib_path)
                os.chmod(sos_lib_path, 0o755)
        else:
            self._log.info(
                "Function List=None — skipping .sos.lib creation",
                step=2,
            )

        # ── Step 3: Generate SKILL scripts (SOI only) ────────────────────
        self._log.step(3, "SKILL SCRIPTS")

        create_lib_path = None
        techbind_path = None

        if tapeout_type == "SOI" and create_function_libs:
            import tempfile
            script_dir = cds_ws_dir if not self._cfg.dry_run else tempfile.gettempdir()
            create_lib_path = os.path.join(script_dir, "create_lib.il")
            self._runner.generate_create_lib(
                names.function_lib_names, create_lib_path
            )
            if pdk_entry.needs_techbind:
                techbind_path = os.path.join(script_dir, "techbind_lib.il")
                self._runner.generate_techbind_lib(
                    names.function_lib_names, pdk_entry.tech_name, techbind_path
                )
        else:
            self._log.info("Skipping SKILL scripts (non-SOI)", step=3)

        # ── Step 4: Update cds.lib (run_user only) ──────────────────────
        self._log.step(4, "UPDATE CDS.LIB")

        include_line = names.cds_lib_include_lines[0] if create_function_libs else ""
        cds_path = os.path.join(cds_ws_dir, "cds.lib")

        if create_function_libs and os.path.exists(cds_path):
            lib = CdsLib.from_file(cds_path)
            added = lib.add_include(include_line)
            if not self._cfg.dry_run:
                lib.write(cds_path)
            status = "added" if added else "already_present"
            self._log.info(f"cds.lib {status}: {cds_path}", step=4)
        elif create_function_libs:
            self._log.warn(f"cds.lib not found: {cds_path}", step=4)
        else:
            self._log.info(
                "Function List=None — skipping cds.lib INCLUDE update",
                step=4,
            )

        # ── Step 4a: Phase 1 replay (SOI only) ──────────────────────────
        if tapeout_type == "SOI" and create_function_libs and create_lib_path:
            self._log.info("--- Phase 1: replay create_lib.il ---", step=4)
            expected_dirs = [
                os.path.join(cds_ws_dir, name)
                for name in names.function_lib_names
            ]
            self._runner.run_phase1(
                create_lib_path, expected_dirs, cwd=cds_ws_dir, step=4
            )

        # ── Step 5: Register libraries in SOS and library_config.lib ────
        self._log.step(5, "SOS REGISTRATION")

        library_config_name = "library_config.lib"
        library_config_path = os.path.join(cds_ws_dir, library_config_name)
        library_config_changed = False
        if create_function_libs and os.path.exists(library_config_path):
            project_combo_name = names.tapeout_lib_name
            lib_cfg = LibraryConfigLib.from_file(library_config_path)
            library_config_changed = lib_cfg.upsert_combine(
                project_combo_name, names.function_lib_names
            )
            if library_config_changed:
                self._log.info(
                    f"Updating {library_config_name} for {project_combo_name}",
                    step=5,
                )
                if not self._cfg.dry_run:
                    self._sos.checkout([library_config_name], cwd=cds_ws_dir)
                    lib_cfg.write(library_config_path)
            else:
                self._log.info(
                    f"{library_config_name} already contains {project_combo_name}",
                    step=5,
                )
        elif create_function_libs:
            self._log.warn(
                f"{library_config_name} not found: {library_config_path}",
                step=5,
            )
        else:
            self._log.info(
                "Function List=None — skipping library_config.lib update",
                step=5,
            )

        if tapeout_type == "SOI" and create_function_libs:
            for lib_name in names.function_lib_names:
                self._log.info(f"Registering SOS objects for {lib_name}", step=5)
                self._sos.create(
                    self._managed_lib_objects(cds_ws_dir, lib_name),
                    owner=self._cfg.project_admin_user,
                    group="cad",
                    read_access="world",
                    write_access=sos_acl,
                    cwd=cds_ws_dir,
                )
                self._sos.modattr(
                    lib_name,
                    owner=self._cfg.project_admin_user,
                    group="cad",
                    read_access="world",
                    write_access=sos_acl,
                    cwd=cds_ws_dir,
                )

            if os.path.exists(cds_path):
                lib = CdsLib.from_file(cds_path)
                removed = lib.remove_defines(names.function_lib_names)
                if removed:
                    self._log.info(
                        f"Removed {removed} replay DEFINE lines from cds.lib",
                        step=5,
                    )
                    if not self._cfg.dry_run:
                        lib.write(cds_path)

            if library_config_changed and not self._cfg.dry_run:
                self._sos.checkin(
                    [library_config_name],
                    keep_local=True,
                    log_message="initial version",
                    cwd=cds_ws_dir,
                )

        # ── Step 5a: soscmd exitsos ─────────────────────────────────────
        self._log.info("--- soscmd exitsos ---", step=5)
        self._sos.exitsos(force=True, cwd=cds_ws_dir)

        # ── Step 5b: Phase 2 replay (SOI + needs_techbind only) ─────────
        if (tapeout_type == "SOI" and techbind_path
                and pdk_entry.needs_techbind):
            self._log.info("--- Phase 2: replay techbind_lib.il ---", step=5)
            self._runner.run_phase2(techbind_path, cwd=cds_ws_dir, step=5)

        # ── Step 5c: create sos.lib in SOS ──────────────────────────────
        if create_function_libs:
            self._log.info("--- soscmd create sos.lib ---", step=5)
            self._sos.create(
                [names.sos_lib_filename],
                owner=self._cfg.project_admin_user, group="cad",
                read_access="world", write_access=sos_acl,
                cwd=cds_ws_dir,
            )
        else:
            self._log.info(
                "Function List=None — skipping SOS registration for .sos.lib",
                step=5,
            )

        # ── Step 6: SOS access + propagate cds.lib ──────────────────────
        self._log.step(6, "FINALIZE CDS.LIB")
        self._update_sos_project_access(
            wafer_id=wafer_id,
            proj_dir=proj_dir,
            sos_server=sos_server,
            sos_project=sos_project,
            group_name=names.sosd_group_name,
            effective_users=effective_users,
            sos_acl=sos_acl,
            create_function_libs=create_function_libs,
        )
        self._sos.modattr(
            "./",
            owner=self._cfg.project_admin_user, group="cad",
            read_access="world", write_access=sos_acl,
            cwd=cds_ws_dir,
        )

        # Ensure run_user is in the propagation list (deduplicated)
        run_user = self._cfg.run_user
        work_libs_root = os.path.join(proj_dir, wafer_id, "work_libs")
        if create_function_libs:
            prop_result = propagate_include(
                work_libs_root, effective_users, include_line,
                dry_run=self._cfg.dry_run,
                run_user=run_user,
            )
            for user, status in prop_result.items():
                self._log.info(f"  {user}: {status}", step=6)
        else:
            self._log.info(
                "Function List=None — no cds.lib propagation required",
                step=6,
            )

        # ── Step 7: Update workspace state + _Tapeout_Env_File ──────────
        self._log.step(7, "WORKSPACE STATE")
        context = ensure_workspace_state(
            self._cfg.load_project_context(wafer_id, proj_dir)
        )
        context = update_workspace_users(
            context,
            fixed_users=fixed_users,
            selected_users=selected_users,
        )
        record = project_record(
            number=spec.number,
            project=spec.project,
            die=spec.die,
            version=spec.version,
            tapeout_type=tapeout_type,
            sos_acl=sos_acl,
            function_preset=function_preset,
            functions=names.function_lib_names and [
                item.split("_", 1)[1] for item in names.function_lib_names
            ] or [],
            library_names=names.function_lib_names,
            sos_lib_file=names.sos_lib_filename,
            tapeout_lib_name=names.tapeout_lib_name,
            fixed_users=fixed_users,
            selected_users=selected_users,
            effective_users=effective_users,
            created_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )
        context = upsert_project_record(context, record)
        env_file = self._write_workspace_state(
            wafer_id, proj_dir, cds_ws_dir, context,
        )
        self._log.info(f"Workspace state updated: {env_file}", step=7)

        # ── Step 8: Ensure fixed/selected user workspaces exist ─────────
        self._log.step(8, "USER WORKSPACES")
        for user in effective_users:
            user_cds = self._cfg.cds_workspace_dir(wafer_id, user=user)
            if user == run_user:
                # env_file was just written into run_user's CDS workspace in
                # Step 7 — re-syncing would resolve src == dst and raise
                # shutil.SameFileError. Skip explicitly.
                self._log.info(
                    f"{user}: run_user — env file already current, no sync needed",
                    step=8,
                )
                continue
            if os.path.isdir(user_cds):
                # user_cds is owned by `user`, not run_user — must sync via
                # sudo -u so the file is written with the correct owner and
                # the run_user process is not blocked by EACCES.
                self._sync_env_file(env_file, user_cds, target_user=user)
                self._log.info(f"{user}: workspace already present", step=8)
                continue
            self._bootstrap_user_workspace(
                wafer_id=wafer_id,
                target_user=user,
                sos_server=sos_server,
                sos_project=sos_project,
                proj_dir=proj_dir,
                seed_user=self._cfg.run_user,
                env_file=env_file,
                step=8,
            )

        # ── Done ─────────────────────────────────────────────────────────
        self._log.info("add_project workflow complete", step=8)
        self._log.step(99, "DONE")
        return AddProjectResult(
            success=True,
            wafer_id=wafer_id,
            sos_lib_file=names.sos_lib_filename,
            lib_names=names.function_lib_names,
        )

    def _normalize_sos_server(self, sos_server: str) -> str:
        server = sos_server.strip()
        if not server:
            raise ValueError("SOS server name is required")

        known_servers = self._cfg.known_sos_servers
        if server in known_servers:
            return server

        matches = [
            item for item in known_servers
            if item == server or item.startswith(f"{server}_")
        ]
        if len(matches) == 1:
            normalized = matches[0]
            self._log.info(
                f"Normalized SOS server '{server}' -> '{normalized}'",
                step=0,
            )
            return normalized
        if len(matches) > 1:
            raise ValueError(
                f"Ambiguous SOS server '{server}': matches {', '.join(matches)}"
            )
        return server

    def _update_sos_project_access(self, wafer_id: str, proj_dir: str,
                                   sos_server: str, sos_project: str,
                                   group_name: str,
                                   effective_users: List[str],
                                   sos_acl: str,
                                   create_function_libs: bool) -> None:
        sosd_path = os.path.join(
            proj_dir, wafer_id, "config", "sos_config", "sosd.cfg"
        )
        if not os.path.exists(sosd_path):
            raise OSError(f"sosd.cfg not found: {sosd_path}")

        if self._cfg.dry_run:
            self._log.info(
                f"[DRY-RUN] update sosd.cfg users={effective_users} group={group_name}",
                step=6,
            )
            return

        cfg = SosdConfig.from_file(sosd_path)
        changed = False

        for user in effective_users:
            changed = cfg.add_user(user) or changed

        if create_function_libs:
            acl = None
            if sos_acl == "group":
                acl = {"read": "world", "write": "group"}
            if not cfg.has_group(group_name):
                cfg.add_group(group_name, effective_users, acl=acl)
                changed = True
            else:
                for user in effective_users:
                    changed = cfg.add_member_to_group(group_name, user) or changed

        if not changed:
            self._log.info(
                f"sosd.cfg already grants access to {', '.join(effective_users)}",
                step=6,
            )
            return

        cfg.write(sosd_path)
        self._log.info(
            f"Updated sosd.cfg users/group for {group_name}",
            step=6,
        )
        self._sos.readcfg(sos_server, sos_project)

    @staticmethod
    def _managed_lib_objects(cds_ws_dir: str, lib_name: str) -> List[str]:
        lib_dir = Path(cds_ws_dir) / lib_name
        managed = [lib_name]
        for child in sorted(lib_dir.iterdir(), key=lambda p: p.name):
            managed.append(f"{lib_name}/{child.name}")
        return managed

    def _write_workspace_state(self, wafer_id: str, proj_dir: str,
                               cds_ws_dir: str, context: dict) -> str:
        self._cfg.save_project_context(wafer_id, context, proj_dir)
        env_dir = os.path.join(
            cds_ws_dir, "00_Tapeout_File", "02_Tapeout_History"
        )
        env_file = os.path.join(env_dir, "_Tapeout_Env_File")
        if not self._cfg.dry_run:
            os.makedirs(env_dir, exist_ok=True)
            with open(env_file, "w", encoding="utf-8") as f:
                f.write(render_tapeout_env_file(context, cds_ws_dir))
        return env_file

    def _sync_env_file(self, source_env_file: str, target_cds_dir: str,
                       target_user: Optional[str] = None) -> None:
        target_dir = os.path.join(
            target_cds_dir, "00_Tapeout_File", "02_Tapeout_History"
        )
        target_file = os.path.join(target_dir, "_Tapeout_Env_File")
        if self._cfg.dry_run:
            self._log.info(
                f"[DRY-RUN] sync env file (as {target_user or 'run_user'}) -> {target_file}",
                step=8,
            )
            return
        if not os.path.exists(source_env_file) or not os.path.isdir(target_cds_dir):
            return
        # Defensive guard: if symlinks/bind mounts make src and dst resolve to
        # the same inode, shutil.copy2 would raise SameFileError. Skip instead.
        if os.path.exists(target_file) and os.path.samefile(source_env_file, target_file):
            return

        run_user = self._cfg.run_user
        if target_user and target_user != run_user:
            # target_cds is owned by target_user (cf. chown -R in
            # _bootstrap_user_workspace). Writing via shutil.copy2 as run_user
            # would raise PermissionError. Use `install -D` under sudo -u so:
            #   - intermediate dirs are created with target_user ownership
            #   - file lands owned by target_user with mode 644
            argv = [
                "sudo", "-u", target_user,
                "install", "-D", "-m", "644",
                source_env_file, target_file,
            ]
            result = subprocess.run(
                argv,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                universal_newlines=True,
            )
            self._log.cmd(argv, result.returncode, result.stdout, result.stderr, step=8)
            if result.returncode != 0:
                raise PermissionError(
                    f"sudo -u {target_user} install failed for {target_file}: "
                    f"{result.stderr.strip()}"
                )
            return

        os.makedirs(target_dir, exist_ok=True)
        shutil.copy2(source_env_file, target_file)

    def _bootstrap_user_workspace(self, wafer_id: str, target_user: str,
                                  sos_server: str, sos_project: str,
                                  proj_dir: str, seed_user: str,
                                  env_file: str, step: int) -> None:
        wafer_dir = os.path.join(proj_dir, wafer_id)
        seed_user_ws = os.path.join(wafer_dir, "work_libs", seed_user)
        target_user_ws = os.path.join(wafer_dir, "work_libs", target_user)
        target_cds = self._cfg.cds_workspace_dir(wafer_id, user=target_user)
        module_temp = os.path.join(
            wafer_dir, "config", "eda_config", "module_temp.cshrc"
        )

        self._log.info(f"{target_user}: bootstrapping workspace from {seed_user}", step=step)
        if self._cfg.dry_run:
            self._log.info(f"[DRY-RUN] clone {seed_user_ws} -> {target_user_ws}", step=step)
            return

        shutil.copytree(
            seed_user_ws,
            target_user_ws,
            ignore=shutil.ignore_patterns(".SOS", "*.log", "*.jsonl", "CDS.log"),
        )
        subprocess.run(
            ["sudo", "chown", "-R", f"{target_user}:{target_user}", target_user_ws],
            check=True,
        )
        # After chown the workspace is owned by target_user; sync env file
        # via sudo -u target_user so the write does not hit EACCES.
        self._sync_env_file(env_file, target_cds, target_user=target_user)

        flags = " ".join(self._cfg.sos_workarea_flags)
        csh_cmd = (
            f"source {module_temp}; "
            f"cd {target_cds}; "
            f"soscmd newworkarea {sos_server} {sos_project} {flags}; "
            f"sleep 3; "
            f"soscmd populate ./; "
            f"sleep 2; "
            f"soscmd exitsos -F"
        )
        argv = ["sudo", "-u", target_user, "/bin/csh", "-fc", csh_cmd]
        result = subprocess.run(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            cwd=target_cds,
        )
        self._log.cmd(argv, result.returncode, result.stdout, result.stderr, step=step)
        if result.returncode != 0:
            raise SOSError(argv, result.returncode, result.stdout, result.stderr)
