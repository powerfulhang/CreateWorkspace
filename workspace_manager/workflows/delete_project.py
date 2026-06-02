#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File Name: workflows/delete_project.py
# Author:    user01
# Time:      2026-06-01
# Version:   V1.1
# Description: Orchestrates deleting a single project from a WaferID workspace
#              V1.1: soscmd co/ci for SOS-managed cds.lib and library_config.lib
"""
workspace_manager.workflows.delete_project
============================================
Orchestrates the full "delete a project from an existing WaferID workspace" flow.

Steps:
  1. Pre-flight: load project_context.yaml, find the target project record
  2. Exit SOS clients (best effort)
  3. SOS cleanup (skipped — function libraries are objects, not SOS projects)
  4. sosd.cfg cleanup: remove GROUP design_<Project>, readcfg
  5. cds.lib cleanup: remove INCLUDE line from each user workspace
  6. library_config.lib cleanup: remove DEFINE/ASSIGN for tapeout lib
  7. File cleanup: remove sos.lib file, tapeout lib dir, OA library dirs
  8. Symlink cleanup: remove product-line symlinks
  9. State update: remove record from project_context.yaml, re-render env file
 10. User workspace sync: remove project artifacts from user workspaces
"""


import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.config import Config
from core.lib_config import CdsLib, LibraryConfigLib
from core.logger import WMLogger
from core.naming import (
    cds_lib_include_line,
    sosd_group_name,
    sos_lib_filename,
)
from core.sos_client import SOSClient
from core.sosd_config import SosdConfig
from core.tapeout_state import (
    ensure_workspace_state,
    remove_project_record,
    render_tapeout_env_file,
)


@dataclass
class DeleteProjectResult:
    success: bool
    error: Optional[str] = None


class DeleteProjectWorkflow:
    """Delete a single project from a WaferID workspace."""

    def __init__(self, cfg, sos, bridge):
        # type: (Config, SOSClient, WMLogger) -> None
        self._cfg = cfg
        self._sos = sos
        self._log = bridge

    def run(self,
            wafer_id,          # type: str
            project_number,    # type: str
            project_name,      # type: str
            die,               # type: str
            version,           # type: str
            project_directory=None,  # type: Optional[str]
            ):
        # type: (...) -> DeleteProjectResult
        """Delete one project from the workspace identified by wafer_id."""
        proj_dir = project_directory or self._cfg.project_root

        try:
            return self._execute(
                wafer_id, project_number, project_name, die, version, proj_dir,
            )
        except Exception as exc:
            self._log.error(f"Delete project workflow failed: {exc}")
            return DeleteProjectResult(success=False, error=str(exc))

    # ------------------------------------------------------------------

    def _execute(self, wafer_id, project_number, project_name, die, version,
                 proj_dir):
        # type: (str, str, str, str, str, str) -> DeleteProjectResult

        # ── Step 1: Pre-flight ───────────────────────────────────────────
        self._log.step(1, "PRE-FLIGHT")

        context = ensure_workspace_state(
            self._cfg.load_project_context(wafer_id, proj_dir)
        )
        record = self._find_record(
            context, project_number, project_name, die, version,
        )
        if record is None:
            msg = (
                f"Project record not found: number={project_number} "
                f"project={project_name} die={die} version={version}"
            )
            self._log.error(msg, step=1)
            return DeleteProjectResult(success=False, error=msg)

        sos_info = context.get("sos", {})
        sos_server = sos_info.get("server_name", "")
        sos_project = sos_info.get("project_name", wafer_id)

        libraries = record.get("libraries", [])
        sos_lib_file = record.get("sos_lib_file", "")
        tapeout_lib_name = record.get("tapeout_lib_name", "")
        group_name = sosd_group_name(project_name)
        include_line = ""
        if sos_lib_file:
            include_line = cds_lib_include_line(sos_lib_file)

        cds_ws_dir = self._cfg.cds_workspace_dir(wafer_id)
        work_libs_root = os.path.join(proj_dir, wafer_id, "work_libs")

        self._log.info(
            f"Target: {project_name}/{die}/{version} (#{project_number}) "
            f"in {wafer_id}",
            step=1,
        )

        # ── Step 2: Exit SOS clients (best effort) ───────────────────────
        self._log.step(2, "EXIT SOS CLIENTS")
        if sos_server and sos_project:
            self._sos.exit_clients(sos_server, sos_project)
            self._log.info("exitclients sent (best effort)", step=2)
        else:
            self._log.info("No SOS server info — skipping exitclients", step=2)

        # ── Step 3: SOS cleanup (skipped) ────────────────────────────────
        self._log.step(3, "SOS CLEANUP")
        self._log.info(
            "Skipped — function libraries are objects within the WaferID "
            "SOS project, not separate SOS projects.",
            step=3,
        )

        # ── Step 4: sosd.cfg cleanup ─────────────────────────────────────
        self._log.step(4, "SOSD.CFG CLEANUP")
        sosd_path = os.path.join(
            proj_dir, wafer_id, "config", "sos_config", "sosd.cfg"
        )
        if os.path.exists(sosd_path):
            if not self._cfg.dry_run:
                sosd_cfg = SosdConfig.from_file(sosd_path)
                removed = sosd_cfg.remove_group(group_name)
                if removed:
                    sosd_cfg.write(sosd_path)
                    self._log.info(
                        f"Removed GROUP {group_name} from sosd.cfg", step=4,
                    )
                    if sos_server and sos_project:
                        self._sos.readcfg(sos_server, sos_project)
                        self._log.info("readcfg reloaded", step=4)
                else:
                    self._log.info(
                        f"GROUP {group_name} not found in sosd.cfg", step=4,
                    )
            else:
                self._log.info(
                    f"[DRY-RUN] Would remove GROUP {group_name}", step=4,
                )
        else:
            self._log.info(f"sosd.cfg not found: {sosd_path}", step=4)

        # ── Step 5: cds.lib cleanup ──────────────────────────────────────
        self._log.step(5, "CDS.LIB CLEANUP")
        if include_line:
            self._remove_include_from_users(
                work_libs_root, include_line, step=5,
            )
        else:
            self._log.info(
                "No sos.lib file — skipping cds.lib cleanup", step=5,
            )

        # ── Step 6: library_config.lib cleanup ───────────────────────────
        self._log.step(6, "LIBRARY_CONFIG.LIB CLEANUP")
        if tapeout_lib_name:
            lib_cfg_path = os.path.join(cds_ws_dir, "library_config.lib")
            if os.path.exists(lib_cfg_path):
                if not self._cfg.dry_run:
                    # SOS-managed file — checkout before editing
                    try:
                        self._sos.checkout(["library_config.lib"], cwd=cds_ws_dir)
                        self._log.info("soscmd co library_config.lib", step=6)
                    except Exception as co_exc:
                        self._log.warn(
                            f"checkout failed (may not be SOS-managed): {co_exc}",
                            step=6,
                        )
                    self._remove_library_config_entries(
                        lib_cfg_path, tapeout_lib_name, step=6,
                    )
                    # Checkin after edit
                    try:
                        self._sos.checkin(
                            ["library_config.lib"], keep_local=True,
                            log_message=f"Remove project {tapeout_lib_name}",
                            cwd=cds_ws_dir,
                        )
                        self._log.info("soscmd ci library_config.lib", step=6)
                    except Exception as ci_exc:
                        self._log.warn(
                            f"checkin failed: {ci_exc}", step=6,
                        )
                else:
                    self._log.info(
                        f"[DRY-RUN] Would remove {tapeout_lib_name} from "
                        f"library_config.lib",
                        step=6,
                    )
            else:
                self._log.info(
                    f"library_config.lib not found: {lib_cfg_path}", step=6,
                )
        else:
            self._log.info("No tapeout lib — skipping", step=6)

        # ── Step 7: File cleanup ─────────────────────────────────────────
        self._log.step(7, "FILE CLEANUP")
        self._remove_project_files(
            cds_ws_dir, sos_lib_file, tapeout_lib_name, libraries, step=7,
        )

        # ── Step 8: Symlink cleanup ──────────────────────────────────────
        self._log.step(8, "SYMLINK CLEANUP")
        self._remove_symlinks(
            wafer_id, project_name, die, version, sos_lib_file, step=8,
        )

        # ── Step 9: State update ─────────────────────────────────────────
        self._log.step(9, "STATE UPDATE")
        context = remove_project_record(
            context, project_number, project_name, die, version,
        )
        if not self._cfg.dry_run:
            self._cfg.save_project_context(wafer_id, context, proj_dir)
            env_dir = os.path.join(
                cds_ws_dir, "00_Tapeout_File", "02_Tapeout_History",
            )
            env_file = os.path.join(env_dir, "_Tapeout_Env_File")
            os.makedirs(env_dir, exist_ok=True)
            with open(env_file, "w", encoding="utf-8") as f:
                f.write(render_tapeout_env_file(context, cds_ws_dir))
            self._log.info(f"State updated: {env_file}", step=9)
        else:
            self._log.info("[DRY-RUN] Would update project_context.yaml", step=9)

        # ── Step 10: User workspace sync ─────────────────────────────────
        self._log.step(10, "USER WORKSPACE SYNC")
        self._sync_user_workspaces(
            wafer_id, proj_dir, tapeout_lib_name, libraries, step=10,
        )

        self._log.step(99, "DONE")
        self._log.info("delete_project workflow complete", step=99)
        return DeleteProjectResult(success=True)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _find_record(context, number, project, die, version):
        # type: (Dict[str, Any], str, str, str, str) -> Optional[Dict[str, Any]]
        key = (number.strip(), project.strip(), die.strip(), version.strip())
        for rec in context.get("projects", []):
            rec_key = (
                str(rec.get("number", "")).strip(),
                str(rec.get("project", "")).strip(),
                str(rec.get("die", "")).strip(),
                str(rec.get("version", "")).strip(),
            )
            if rec_key == key:
                return rec
        return None

    def _remove_include_from_users(self, work_libs_root, include_line, step):
        # type: (str, str, int) -> None
        """Remove INCLUDE line from cds.lib of every user workspace."""
        if not os.path.isdir(work_libs_root):
            self._log.info(
                f"work_libs not found: {work_libs_root}", step=step,
            )
            return
        for user_dir in sorted(Path(work_libs_root).iterdir()):
            if not user_dir.is_dir():
                continue
            cds_path = (
                user_dir / "workspace" / "CDS_workspace" / "cds.lib"
            )
            if not cds_path.exists():
                continue
            username = user_dir.name
            if not self._cfg.dry_run:
                user_cds_ws = str(
                    user_dir / "workspace" / "CDS_workspace"
                )
                # SOS checkout before editing
                try:
                    self._sos.checkout(["cds.lib"], cwd=user_cds_ws)
                except Exception:
                    pass  # May not be SOS-managed for this user
                lib = CdsLib.from_file(str(cds_path))
                removed = lib.remove_include(include_line)
                if removed:
                    run_user = self._cfg.run_user
                    if username != run_user:
                        self._write_as_user(
                            lib, str(cds_path), username, step,
                        )
                    else:
                        lib.write(str(cds_path))
                    # SOS checkin after edit
                    try:
                        self._sos.checkin(
                            ["cds.lib"], keep_local=True,
                            log_message=f"Remove INCLUDE for deleted project",
                            cwd=user_cds_ws,
                        )
                    except Exception:
                        pass
                    self._log.info(
                        f"{username}: removed INCLUDE from cds.lib", step=step,
                    )
                else:
                    # exitsos if we checked out but didn't need to change
                    try:
                        self._sos.exitsos(force=True, cwd=user_cds_ws)
                    except Exception:
                        pass
                    self._log.info(
                        f"{username}: INCLUDE not found in cds.lib", step=step,
                    )
            else:
                self._log.info(
                    f"[DRY-RUN] {username}: would remove INCLUDE", step=step,
                )

    def _write_as_user(self, lib, target_path, username, step):
        # type: (CdsLib, str, str, int) -> None
        """Write a CdsLib to a path owned by another user via sudo."""
        import tempfile
        fd, tmp_path = tempfile.mkstemp(suffix=".cds.lib", prefix=f"wm_{username}_")
        try:
            os.close(fd)
            lib.write(tmp_path)
            os.chmod(tmp_path, 0o644)
            argv = [
                "sudo", "-u", username, "install", "-m", "644",
                tmp_path, target_path,
            ]
            result = subprocess.run(
                argv,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                universal_newlines=True,
            )
            self._log.cmd(
                argv, result.returncode, result.stdout, result.stderr,
                step=step,
            )
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    def _remove_library_config_entries(self, lib_cfg_path, tapeout_lib_name, step):
        # type: (str, str, int) -> None
        """Remove DEFINE and ASSIGN lines for the tapeout lib."""
        with open(lib_cfg_path, encoding="utf-8") as f:
            lines = f.readlines()

        new_lines = []  # type: List[str]
        removed = 0
        for line in lines:
            stripped = line.strip()
            if stripped == f"DEFINE {tapeout_lib_name} {tapeout_lib_name}":
                removed += 1
                continue
            if stripped.startswith(f"ASSIGN {tapeout_lib_name} COMBINE"):
                removed += 1
                continue
            new_lines.append(line)

        if removed:
            with open(lib_cfg_path, "w", encoding="utf-8") as f:
                f.writelines(new_lines)
            self._log.info(
                f"Removed {removed} line(s) for {tapeout_lib_name} from "
                f"library_config.lib",
                step=step,
            )
        else:
            self._log.info(
                f"No entries for {tapeout_lib_name} in library_config.lib",
                step=step,
            )

    def _remove_project_files(self, cds_ws_dir, sos_lib_file,
                              tapeout_lib_name, libraries, step):
        # type: (str, str, str, List[str], int) -> None
        """Remove sos.lib, tapeout dir, and OA library directories."""
        # sos.lib file
        if sos_lib_file:
            sos_lib_path = os.path.join(cds_ws_dir, sos_lib_file)
            if os.path.exists(sos_lib_path):
                if not self._cfg.dry_run:
                    os.remove(sos_lib_path)
                self._log.info(f"Removed {sos_lib_path}", step=step)
            else:
                self._log.info(
                    f"sos.lib not found: {sos_lib_path}", step=step,
                )

        # Tapeout lib directory
        if tapeout_lib_name:
            tapeout_dir = os.path.join(cds_ws_dir, tapeout_lib_name)
            if os.path.isdir(tapeout_dir):
                if not self._cfg.dry_run:
                    shutil.rmtree(tapeout_dir)
                self._log.info(f"Removed {tapeout_dir}", step=step)
            else:
                self._log.info(
                    f"Tapeout dir not found: {tapeout_dir}", step=step,
                )

        # OA library directories
        for lib_name in libraries:
            lib_dir = os.path.join(cds_ws_dir, lib_name)
            if os.path.isdir(lib_dir):
                if not self._cfg.dry_run:
                    shutil.rmtree(lib_dir)
                self._log.info(f"Removed OA lib: {lib_dir}", step=step)

    def _remove_symlinks(self, wafer_id, project_name, die, version,
                         sos_lib_file, step):
        # type: (str, str, str, str, str, int) -> None
        """Remove product-line symlinks."""
        die_lower = die.lower()
        sym_dir = f"/project/{project_name}/{die_lower}/rev{version}"

        # WaferID symlink: /project/<Project>/<die>/rev<Version>/<WaferID>
        wafer_sym = os.path.join(sym_dir, wafer_id)
        if os.path.islink(wafer_sym):
            if not self._cfg.dry_run:
                os.unlink(wafer_sym)
            self._log.info(f"Removed symlink: {wafer_sym}", step=step)

        # sos.lib symlink
        if sos_lib_file:
            sos_sym = os.path.join(sym_dir, sos_lib_file)
            if os.path.islink(sos_sym):
                if not self._cfg.dry_run:
                    os.unlink(sos_sym)
                self._log.info(f"Removed symlink: {sos_sym}", step=step)

        # Clean up empty parent directories
        if not self._cfg.dry_run:
            for path in [sym_dir,
                         os.path.dirname(sym_dir),
                         os.path.dirname(os.path.dirname(sym_dir))]:
                try:
                    if os.path.isdir(path) and not os.listdir(path):
                        os.rmdir(path)
                        self._log.info(
                            f"Removed empty dir: {path}", step=step,
                        )
                except OSError:
                    break

    def _sync_user_workspaces(self, wafer_id, proj_dir,
                              tapeout_lib_name, libraries, step):
        # type: (str, str, str, List[str], int) -> None
        """Remove project-specific artifacts from each user workspace."""
        work_libs_root = os.path.join(proj_dir, wafer_id, "work_libs")
        if not os.path.isdir(work_libs_root):
            self._log.info(
                f"work_libs not found: {work_libs_root}", step=step,
            )
            return

        run_user = self._cfg.run_user
        for user_dir in sorted(Path(work_libs_root).iterdir()):
            if not user_dir.is_dir():
                continue
            username = user_dir.name
            if username == run_user:
                continue
            user_cds = str(
                user_dir / "workspace" / "CDS_workspace"
            )
            if not os.path.isdir(user_cds):
                continue

            removed_count = 0
            dirs_to_remove = []  # type: List[str]
            if tapeout_lib_name:
                tp = os.path.join(user_cds, tapeout_lib_name)
                if os.path.isdir(tp):
                    dirs_to_remove.append(tp)
            for lib_name in libraries:
                ld = os.path.join(user_cds, lib_name)
                if os.path.isdir(ld):
                    dirs_to_remove.append(ld)

            if dirs_to_remove and not self._cfg.dry_run:
                # Use sudo to remove other users' files
                argv = ["sudo", "rm", "-rf"] + dirs_to_remove
                result = subprocess.run(
                    argv,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    universal_newlines=True,
                    timeout=60,
                )
                if result.returncode == 0:
                    removed_count = len(dirs_to_remove)
                else:
                    self._log.warn(
                        f"{username}: sudo rm failed: {result.stderr}",
                        step=step,
                    )
            elif dirs_to_remove:
                removed_count = len(dirs_to_remove)

            if removed_count:
                self._log.info(
                    f"{username}: removed {removed_count} artifact(s)",
                    step=step,
                )
            else:
                self._log.info(
                    f"{username}: no artifacts to remove", step=step,
                )
