#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File Name: workflows/init_wafer.py
# Author:    user01
# Time:      2026-05-29
# Version:   V1.7
# Description: Orchestrates full WaferID workspace initialisation (single-user + env-aware + state snapshot)
#   V1.5 (Round 32): process template file copy now honors wm_env overrides for
#          pdk.lib/library_config/.cdsinit-style files; sh05-specific post-copy
#          sanitization comments missing optional .cdsinit loads.
#   V1.4 (Round 31): soscmd create wrapped in SOSError handler — "No valid objects
#          selected" treated as idempotent (files already in SOS from prior partial
#          run). soscmd modattr still executes to ensure correct ACL.
"""
workspace_manager.workflows.init_wafer
========================================
Orchestrates full WaferID workspace initialisation.

Python equivalent of ``config/script_config/create_workspace.sh``.
"""


import os
import re
import shutil
import stat
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from core.config import Config, IPReference, PDKEntry
from core.logger import WMLogger
from core.sos_client import SOSClient, SOSError
from core.sosd_config import SosdConfig
from core.tapeout_state import (
    ensure_workspace_state,
    render_tapeout_env_file,
    update_workspace_users,
)


@dataclass
class InitWaferResult:
    success: bool
    wafer_id: str
    error: Optional[str] = None


class InitWaferWorkflow:
    def __init__(self, cfg: Config, sos_client: SOSClient,
                 logger: WMLogger) -> None:
        self._cfg = cfg
        self._sos = sos_client
        self._log = logger

    def run(self,
            wafer_id: str,
            foundry: str,
            process: str,
            sos_server_path: str,
            sos_server_name: str,
            sos_project_name: str,
            tapeout_type: str,
            analog_ip_version: str = "",
            project_directory: Optional[str] = None,
            ) -> InitWaferResult:

        proj_dir = project_directory or self._cfg.project_root

        try:
            pdk_entry = self._cfg.require_pdk(foundry, process)
        except ValueError as exc:
            return InitWaferResult(
                success=False, wafer_id=wafer_id, error=str(exc)
            )

        try:
            return self._execute(
                wafer_id, foundry, process, sos_server_path,
                sos_server_name, sos_project_name, tapeout_type,
                analog_ip_version, proj_dir, pdk_entry,
            )
        except Exception as exc:
            self._log.error(f"Workflow failed: {exc}")
            return InitWaferResult(
                success=False, wafer_id=wafer_id, error=str(exc)
            )

    def _execute(self, wafer_id, foundry, process, sos_server_path,
                 sos_server_name, sos_project_name, tapeout_type,
                 analog_ip_version, proj_dir, pdk_entry) -> InitWaferResult:

        run_user = self._cfg.run_user
        wafer_dir = os.path.join(proj_dir, wafer_id)
        completion_marker = os.path.join(
            wafer_dir, "work_libs", run_user, "workspace",
            "CDS_workspace", "00_Tapeout_File", "02_Tapeout_History",
            "_Tapeout_Env_File",
        )

        # ── Step 1: SOS setup ────────────────────────────────────────────
        self._log.step(1, "SOS SETUP")

        # 1a. Create the SOS project, or recover from a prior failed run.
        projects = self._sos.list_projects(sos_server_name)
        sos_project_exists = sos_project_name in projects
        if sos_project_exists:
            if os.path.exists(completion_marker):
                msg = (
                    f"SOS project '{sos_project_name}' already exists and "
                    f"workspace appears complete: {completion_marker}"
                )
                self._log.error(msg, step=1)
                return InitWaferResult(
                    success=False, wafer_id=wafer_id, error=msg
                )
            self._log.info(
                f"SOS project already exists; reusing incomplete workspace: "
                f"{sos_project_name}",
                step=1,
            )
        else:
            self._sos.create_project(sos_server_name, sos_project_name)
            self._log.info(f"Created SOS project: {sos_project_name}", step=1)

        # 1c. Render and deploy sosd.cfg
        # Replaces copy_sosd_cfg + patch_sosd_cfg_admin (both inside deploy_sosd_cfg).
        # Python str.replace: cad.admin → project_admin_user (ADMIN/USER/GROUP lines).
        # Production no-op: project_admin_user == 'cad.admin' → no change.
        sosd_src = self._cfg.sosd_template_path(pdk_entry.sosd_template)
        if not self._cfg.dry_run and not os.path.exists(sosd_src):
            raise OSError(f"sosd.cfg template not found: {sosd_src}")
        sosd_dst = self._cfg.sosd_cfg_server_path(
            sos_server_path, sos_server_name, sos_project_name
        )
        self._log.info(
            f"Deploying sosd.cfg: {sosd_src} -> {sosd_dst} "
            f"(sos_project_admin={self._cfg.sos_project_admin_user})",
            step=1,
        )
        self._sos.deploy_sosd_cfg(sosd_src, sosd_dst)

        # 1d. Read config
        self._sos.readcfg(sos_server_name, sos_project_name)

        # 1e. IP reference (if applicable)
        if pdk_entry.has_ip_reference:
            ref_key = pdk_entry.ip_reference_key or process
            ip_ref = self._cfg.get_ip_reference(ref_key)
            if ip_ref:
                self._log.info(
                    f"Adding IP reference: {ip_ref.project}", step=1
                )
                self._sos.add_reference(
                    ip_ref.project, ip_ref.libs, ip_ref.summary_files
                )
                if ip_ref.sosd_ip_placeholder and analog_ip_version:
                    if not self._cfg.dry_run:
                        cfg = SosdConfig.from_file(sosd_dst)
                        for i, line in enumerate(cfg._lines):
                            if ip_ref.sosd_ip_placeholder in line:
                                cfg._lines[i] = line.replace(
                                    ip_ref.sosd_ip_placeholder,
                                    analog_ip_version,
                                )
                        cfg.write(sosd_dst)

        # ── Step 2 前置：sudo 创建并 chown wafer_dir ────────────────────
        # /project/Design_Data/ 属 root:755，user01 无写权限，必须以 sudo 创建顶层目录。
        # 一旦 chown 为 project_admin_user，后续子目录 os.makedirs 可由 user01 直接执行。
        self._log.info(f"Creating wafer root dir (sudo): {wafer_dir}", step=2)
        if not self._cfg.dry_run:
            subprocess.run(
                ["sudo", "mkdir", "-p", wafer_dir],
                check=True,
            )
            subprocess.run(
                ["sudo", "chown",
                 f"{self._cfg.project_admin_user}:{self._cfg.project_admin_user}",
                 wafer_dir],
                check=True,
            )

        # ── Step 2: Project directory setup ──────────────────────────────
        self._log.step(2, "PROJECT DIRECTORY")

        # 2a. Create config directories
        # proj_config replaces user_config (holds user_list + sos_info);
        # script_config is no longer copied — scripts are part of the wm tool itself.
        config_dirs = [
            os.path.join(wafer_dir, "config", "eda_config"),
            os.path.join(wafer_dir, "config", "sos_config"),
            os.path.join(wafer_dir, "config", "proj_config"),
        ]
        for d in config_dirs:
            self._log.info(f"mkdir {d}", step=2)
            if not self._cfg.dry_run:
                os.makedirs(d, exist_ok=True)

        # 2b. Copy module_temp.cshrc
        eda_module_src = self._cfg.eda_module_path(pdk_entry.eda_module)
        eda_module_dst = os.path.join(
            wafer_dir, "config", "eda_config", "module_temp.cshrc"
        )
        self._log.info(f"Copying EDA module: {eda_module_src}", step=2)
        self._log.info(f"  -> resolved by wm_env={self._cfg.wm_env}", step=2)
        if not self._cfg.dry_run:
            if not os.path.exists(eda_module_src):
                raise OSError(f"EDA module template not found: {eda_module_src}")
            shutil.copy2(eda_module_src, eda_module_dst)

        # Append csh_init lines to module_temp.cshrc (if applicable)
        csh_init_src = os.path.join(
            self._cfg.pdk_template_dir(foundry, process), "csh_init"
        )
        alias_special = self._cfg.alias_special_processes()
        if (pdk_entry.csh_init
                and process not in alias_special
                and os.path.exists(csh_init_src)):
            self._log.info("Appending csh_init to module_temp.cshrc", step=2)
            if not self._cfg.dry_run:
                with open(csh_init_src, encoding="utf-8", errors="replace") as f_in:
                    non_comment_lines = [
                        ln for ln in f_in.readlines()
                        if ln.strip() and not ln.strip().startswith("#")
                    ]
                with open(eda_module_dst, "a", encoding="utf-8") as f_out:
                    f_out.writelines(non_comment_lines)

        # 2c. Create sosd.cfg symlink
        sosd_link = os.path.join(wafer_dir, "config", "sos_config", "sosd.cfg")
        self._log.info(f"Creating sosd.cfg symlink: {sosd_link}", step=2)
        if not self._cfg.dry_run:
            if os.path.exists(sosd_link) or os.path.islink(sosd_link):
                os.remove(sosd_link)
            os.symlink(sosd_dst, sosd_link)

        # 2d. proj_config: sos_info and user_list are superseded by
        #     project_context.yaml — no longer created (V1.7).

        context = {
            "version": 2,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "wafer_id": wafer_id,
            "foundry": foundry,
            "process": process,
            "tapeout_type": tapeout_type,
            "analog_ip_version": analog_ip_version or "",
            "project_directory": proj_dir,
            "run_user": run_user,
            "sos": {
                "server_path": sos_server_path,
                "server_name": sos_server_name,
                "project_name": sos_project_name,
            },
            "projects": [],
        }
        context = ensure_workspace_state(context)
        context = update_workspace_users(
            context,
            fixed_users=self._cfg.fixed_workspace_usernames(),
            selected_users=[],
        )
        context_path = self._cfg.project_context_path(wafer_id, proj_dir)
        self._log.info(f"Writing project context: {context_path}", step=2)
        if not self._cfg.dry_run:
            self._cfg.save_project_context(wafer_id, context, proj_dir)

        # ── Step 3: Workspace directory structure ────────────────────────
        self._log.step(3, "WORKSPACE STRUCTURE")

        user_ws = os.path.join(wafer_dir, "work_libs", run_user)
        user_cds = os.path.join(user_ws, "workspace", "CDS_workspace")

        # 3a. Create directory structure
        for sub in ["doc", "gds"]:
            d = os.path.join(user_ws, sub)
            if not self._cfg.dry_run:
                os.makedirs(d, exist_ok=True)

        for sub in ["01_Basic_Lib", "02_PDK_Lib", "04_WaferID_Lib"]:
            d = os.path.join(user_cds, sub)
            if not self._cfg.dry_run:
                os.makedirs(d, exist_ok=True)

        # 3b. Copy cds.lib
        cds_lib_src = self._cfg.global_cds_lib_path
        dst = os.path.join(user_cds, "cds.lib")
        if not self._cfg.dry_run and os.path.exists(cds_lib_src):
            shutil.copy2(cds_lib_src, dst)

        # 3c. Copy PDK config files
        pdk_src = self._cfg.pdk_template_dir(foundry, process)
        self._log.info(f"Copying PDK files: {pdk_src}", step=3)
        if not self._cfg.dry_run and not os.path.isdir(pdk_src):
            raise OSError(f"PDK template directory not found: {pdk_src}")
        if not self._cfg.dry_run and os.path.isdir(pdk_src):
            for item in os.listdir(pdk_src):
                if (self._cfg.wm_env != "prod"
                        and item.endswith(f".{self._cfg.wm_env}")):
                    continue
                s = os.path.join(pdk_src, item)
                d = os.path.join(user_cds, item)
                if os.path.isdir(s):
                    shutil.copytree(s, d, dirs_exist_ok=True)
                else:
                    resolved_src = self._cfg.process_template_file_path(
                        foundry, process, item
                    )
                    shutil.copy2(resolved_src, d)

        self._apply_env_specific_workspace_tuning(user_cds)

        # Copy extra_dirs
        for extra in pdk_entry.extra_dirs:
            d = os.path.join(wafer_dir, extra)
            self._log.info(f"mkdir extra: {d}", step=3)
            if not self._cfg.dry_run:
                os.makedirs(d, exist_ok=True)

        # 3d. Set ownership and permissions
        self._set_permissions(wafer_dir, user_cds)

        # 3f. SOS workspace creation
        self._log.step(3, "SOS WORKSPACE")
        sos_marker = os.path.join(user_cds, ".SOS")
        if not self._cfg.dry_run and os.path.isdir(sos_marker):
            self._log.info(
                f"SOS workarea already exists; skipping newworkarea: {sos_marker}",
                step=3,
            )
        else:
            self._sos.new_workarea(sos_server_name, sos_project_name, cwd=user_cds)
            time.sleep(self._cfg.post_newworkarea_sleep_s)

        required_sos_files = ["pdk.lib", "library_config.lib", "waferID_sos.lib"]
        optional_sos_files = [
            "display.drf", ".cdsinit", ".cdsenv",
            "display_alt.drf", "csh_init", ".simrc",
            "assura_tech.lib", "cdsLibMgr.il",
        ]
        optional_sos_files.extend(pdk_entry.extra_soscmd_files)
        missing_required = [
            f for f in required_sos_files
            if not self._cfg.dry_run and not os.path.exists(os.path.join(user_cds, f))
        ]
        if missing_required:
            raise OSError(
                f"Required SOS template files missing in {user_cds}: "
                f"{', '.join(missing_required)}"
            )
        sos_files = list(required_sos_files)
        for f in optional_sos_files:
            if self._cfg.dry_run or os.path.exists(os.path.join(user_cds, f)):
                if f not in sos_files:
                    sos_files.append(f)
            else:
                self._log.info(f"Skipping absent optional SOS file: {f}", step=3)

        try:
            self._sos.create(
                sos_files,
                owner=self._cfg.project_admin_user, group="cad",
                read_access="world", write_access="owner",
                cwd=user_cds,
            )
        except SOSError as _soscreate_err:
            _msg = _soscreate_err.stdout + _soscreate_err.stderr
            if "No valid objects selected" in _msg:
                self._log.warn(
                    f"soscmd create: 'No valid objects selected' — files may already be "
                    f"under SOS control (idempotent skip). "
                    f"soscmd modattr will still run to ensure correct ACL.\n"
                    f"stdout={_soscreate_err.stdout!r}  "
                    f"stderr={_soscreate_err.stderr!r}",
                    step=3,
                )
            else:
                raise
        self._sos.modattr(
            "./",
            owner=self._cfg.project_admin_user, group="cad",
            read_access="world", write_access="owner",
            cwd=user_cds,
        )

        # ── Step 3g: Bootstrap fixed-user workspaces ───────────────────
        fixed_users = self._cfg.fixed_workspace_usernames()
        other_fixed = [u for u in fixed_users if u != run_user]
        if other_fixed:
            self._log.info(
                f"Bootstrapping workspaces for fixed users: {other_fixed}",
                step=3,
            )
            module_temp = os.path.join(
                wafer_dir, "config", "eda_config", "module_temp.cshrc"
            )
            for target_user in other_fixed:
                target_ws = os.path.join(wafer_dir, "work_libs", target_user)
                target_cds = os.path.join(
                    target_ws, "workspace", "CDS_workspace"
                )
                if os.path.isdir(target_ws):
                    self._log.info(
                        f"{target_user}: workspace already exists, skipped",
                        step=3,
                    )
                    continue
                if self._cfg.dry_run:
                    self._log.info(
                        f"[DRY-RUN] Would bootstrap {target_user}", step=3,
                    )
                    continue
                # Clone from run_user
                seed_ws = os.path.join(wafer_dir, "work_libs", run_user)
                shutil.copytree(
                    seed_ws, target_ws,
                    ignore=shutil.ignore_patterns(
                        ".SOS", "*.log", "*.jsonl", "CDS.log",
                    ),
                )
                subprocess.run(
                    ["sudo", "chown", "-R",
                     f"{target_user}:{target_user}", target_ws],
                    check=True,
                )
                self._log.info(
                    f"{target_user}: cloned workspace from {run_user}", step=3,
                )
                # SOS newworkarea + populate as target_user
                flags = " ".join(self._cfg.sos_workarea_flags)
                csh_cmd = (
                    f"source {module_temp}; "
                    f"cd {target_cds}; "
                    f"soscmd newworkarea {sos_server_name} {sos_project_name} {flags}; "
                    f"sleep 3; "
                    f"soscmd populate ./; "
                    f"sleep 2; "
                    f"soscmd exitsos -F"
                )
                argv = [
                    "sudo", "-u", target_user, "/bin/csh", "-fc", csh_cmd,
                ]
                _env = dict(os.environ)
                _env.pop("DISPLAY", None)
                result = subprocess.run(
                    argv,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    universal_newlines=True,
                    cwd=target_cds,
                    env=_env,
                )
                self._log.cmd(
                    argv, result.returncode,
                    result.stdout, result.stderr, step=3,
                )
                if result.returncode != 0:
                    self._log.warn(
                        f"{target_user}: SOS workspace bootstrap failed "
                        f"(rc={result.returncode}), continuing",
                        step=3,
                    )
                else:
                    self._log.info(
                        f"{target_user}: SOS workspace OK", step=3,
                    )

        # ── Step 4: Tapeout environment file ────────────────────────────
        self._log.step(4, "TAPEOUT ENV FILE")

        env_dir = os.path.join(
            wafer_dir, "work_libs", run_user, "workspace",
            "CDS_workspace", "00_Tapeout_File", "02_Tapeout_History"
        )
        env_file = os.path.join(env_dir, "_Tapeout_Env_File")

        self._log.info(f"Writing {env_file}", step=4)
        if not self._cfg.dry_run:
            os.makedirs(env_dir, exist_ok=True)
            with open(env_file, "w", encoding="utf-8") as f:
                f.write(render_tapeout_env_file(context, user_cds))

        # ── Step 5: Wafer alias register ───────────────────────────────────
        self._log.step(5, "WAFER ALIAS REGISTER")

        alias_file = self._cfg.alias_file
        if not alias_file:
            self._log.warn("No alias_file configured; skipping alias registration", step=5)
            self._log.info("init_wafer workflow complete (alias skipped)", step=5)
            self._log.step(99, "DONE")
            return InitWaferResult(success=True, wafer_id=wafer_id)

        alias_dir = os.path.dirname(alias_file)
        if not self._cfg.dry_run and alias_dir and not os.path.isdir(alias_dir):
            self._log.warn(f"Alias file directory does not exist: {alias_dir}", step=5)
            self._log.info("init_wafer workflow complete (alias skipped)", step=5)
            self._log.step(99, "DONE")
            return InitWaferResult(success=True, wafer_id=wafer_id)

        # Check if alias_gen.csh uses the dynamic foreach loop.
        # If so, the directory's existence IS the alias — no static line needed.
        _has_dynamic_loop = False
        try:
            with open(alias_file, "r", encoding="utf-8", errors="replace") as f:
                _alias_content = f.read()
            if "foreach wdir" in _alias_content and "/project/Design_Data" in _alias_content:
                _has_dynamic_loop = True
        except OSError:
            pass

        if _has_dynamic_loop:
            self._log.info(
                f"alias_gen.csh has dynamic foreach loop — workspace directory "
                f"existence is sufficient for alias. No static line appended.",
                step=5,
            )
        else:
            # Legacy / production path: append a static alias line
            csh_init_fragment = ""
            if pdk_entry.csh_init and process in self._cfg.alias_special_processes():
                csh_init_fragment = (
                    f" && source {proj_dir}/{wafer_id}/work_libs/"
                    f"$user/workspace/CDS_workspace/csh_init"
                )

            alias_line = (
                f"alias {wafer_id}    'source {proj_dir}/{wafer_id}/config/eda_config/"
                f"module_temp.cshrc; cd {proj_dir}/{wafer_id}/work_libs/"
                f"$user/workspace/CDS_workspace{csh_init_fragment}"
                f" && module load eda/eda_alias'\n"
            )

            if self._cfg.dry_run:
                self._log.info(
                    f"Would append alias to {alias_file}: {alias_line.strip()}", step=5
                )
                self._log.info("init_wafer workflow complete", step=5)
                self._log.step(99, "DONE")
                return InitWaferResult(success=True, wafer_id=wafer_id)

            # Idempotency: skip if alias line already present
            try:
                with open(alias_file, "r", encoding="utf-8", errors="replace") as f:
                    existing = f.read()
                if re.search(rf"^alias\s+{re.escape(wafer_id)}(\s|$)", existing, re.MULTILINE):
                    self._log.info(f"alias already present for {wafer_id}, skipped", step=5)
                    self._log.info("init_wafer workflow complete", step=5)
                    self._log.step(99, "DONE")
                    return InitWaferResult(success=True, wafer_id=wafer_id)
            except OSError as exc:
                self._log.warn(f"Cannot read alias file for idempotency check: {exc}", step=5)

            # Append alias line
            try:
                with open(alias_file, "a", encoding="utf-8") as f:
                    f.write(alias_line)
                self._log.info(f"Appended alias to {alias_file}: {alias_line.strip()}", step=5)
            except OSError as exc:
                self._log.warn(f"Failed to write alias to {alias_file}: {exc}", step=5)

        self._log.info("init_wafer workflow complete", step=5)
        self._log.step(99, "DONE")
        return InitWaferResult(success=True, wafer_id=wafer_id)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _set_permissions(self, wafer_dir, user_cds):
        """Set standard chmod/chown on workspace directories."""
        run_user = self._cfg.run_user
        cmds = [
            ["sudo", "chown", "-R", f"{run_user}:{run_user}",
             os.path.join(wafer_dir, "work_libs", run_user)],
            ["sudo", "chmod", "-R", "755",
             os.path.join(wafer_dir, "work_libs", run_user)],
        ]
        for ro_dir in ["01_Basic_Lib", "02_PDK_Lib", "04_WaferID_Lib"]:
            p = os.path.join(user_cds, ro_dir)
            if os.path.isdir(p):
                cmds.append(["sudo", "chmod", "555", p])

        for argv in cmds:
            self._log.info(f"chmod/chown: {' '.join(argv)}", step=3)
            if not self._cfg.dry_run:
                subprocess.run(argv, check=True)

    def _apply_env_specific_workspace_tuning(self, user_cds: str) -> None:
        if self._cfg.dry_run or self._cfg.wm_env != "sh05":
            return

        cdsinit_path = os.path.join(user_cds, ".cdsinit")
        if not os.path.exists(cdsinit_path):
            return

        with open(cdsinit_path, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()

        missing_loads = {
            'load(strcat(getShellEnvVar("HPEESOF_DIR") "/idf/config/.cdsinit"))',
            'load("/sos/inHouse_Tools/cad.admin/tools/virtuoso/bindkeys/bindkeys.il")',
            'load("/sos/inHouse_Tools/cad.admin/tools/virtuoso/smartermicro_tools_menu/smartermicro_tools.il")',
            'load("/EDA/tools/virtuoso_scripts/cad_tools/skill/cad_tools_init_618.il")',
        }

        changed = False
        updated = []  # type: List[str]
        for line in lines:
            stripped = line.strip()
            if stripped in missing_loads and not stripped.startswith(";"):
                updated.append(";" + line)
                changed = True
            else:
                updated.append(line)

        if changed:
            self._log.info(
                "Commenting sh05-missing optional .cdsinit loads",
                step=3,
            )
            with open(cdsinit_path, "w", encoding="utf-8") as f:
                f.writelines(updated)

    def _set_permissions(self, wafer_dir: str, user_cds: str) -> None:
        run_user = self._cfg.run_user
        user_ws = os.path.join(wafer_dir, "work_libs", run_user)
        cmds = [
            ["sudo", "chown", "-R",
             f"{self._cfg.project_admin_user}:{self._cfg.project_admin_user}",
             user_ws],
            ["sudo", "chmod", "-R", "755", user_ws],
        ]
        if os.path.isdir(user_cds):
            for entry in os.scandir(user_cds):
                if entry.name.startswith("0") and entry.is_dir():
                    cmds.append(["sudo", "chmod", "555", entry.path])

        for cmd in cmds:
            self._log.info(f"chmod/chown: {' '.join(cmd)}", step=3)
            if not self._cfg.dry_run:
                subprocess.run(cmd, check=True)
