#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File Name: workflows/delete_workspace.py
# Author:    user01
# Time:      2026-06-01
# Version:   V1.0
# Description: Orchestrates deleting an entire WaferID workspace
"""
workspace_manager.workflows.delete_workspace
==============================================
Orchestrates the full "delete an entire WaferID workspace" flow.

Steps:
  1. Load project_context.yaml to get all projects and SOS info
  2. Delete each project via DeleteProjectWorkflow
  3. sosadmin deleteproject to remove the WaferID SOS project
  4. Remove the entire workspace directory tree
  5. Remove the WaferID alias from the alias file
  6. Remove any product-line symlinks (handled per-project in step 2)
"""


import os
import re
import subprocess
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from core.config import Config
from core.logger import WMLogger
from core.sos_client import SOSClient
from core.tapeout_state import ensure_workspace_state
from workflows.delete_project import DeleteProjectWorkflow


@dataclass
class DeleteWorkspaceResult:
    success: bool
    error: Optional[str] = None


class DeleteWorkspaceWorkflow:
    """Delete an entire WaferID workspace including SOS project."""

    def __init__(self, cfg, sos, bridge):
        # type: (Config, SOSClient, WMLogger) -> None
        self._cfg = cfg
        self._sos = sos
        self._log = bridge

    def run(self,
            wafer_id,               # type: str
            project_directory=None,  # type: Optional[str]
            ):
        # type: (...) -> DeleteWorkspaceResult
        """Delete the workspace and SOS project for wafer_id."""
        proj_dir = project_directory or self._cfg.project_root

        try:
            return self._execute(wafer_id, proj_dir)
        except Exception as exc:
            self._log.error(f"Delete workspace workflow failed: {exc}")
            return DeleteWorkspaceResult(success=False, error=str(exc))

    # ------------------------------------------------------------------

    def _execute(self, wafer_id, proj_dir):
        # type: (str, str) -> DeleteWorkspaceResult

        # ── Step 1: Load workspace state ─────────────────────────────────
        self._log.step(1, "LOAD WORKSPACE STATE")

        context = ensure_workspace_state(
            self._cfg.load_project_context(wafer_id, proj_dir)
        )
        sos_info = context.get("sos", {})
        sos_server = sos_info.get("server_name", "")
        sos_project = sos_info.get("project_name", wafer_id)
        projects = context.get("projects", [])

        self._log.info(
            f"WaferID: {wafer_id}, SOS: {sos_server}/{sos_project}, "
            f"projects: {len(projects)}",
            step=1,
        )

        # ── Step 2: Delete each project ──────────────────────────────────
        self._log.step(2, "DELETE PROJECTS")

        if projects:
            dpw = DeleteProjectWorkflow(self._cfg, self._sos, self._log)
            for rec in list(projects):
                number = str(rec.get("number", "")).strip()
                project = str(rec.get("project", "")).strip()
                die = str(rec.get("die", "")).strip()
                version = str(rec.get("version", "")).strip()

                self._log.info(
                    f"Deleting project: {project}/{die}/{version} (#{number})",
                    step=2,
                )
                result = dpw.run(
                    wafer_id=wafer_id,
                    project_number=number,
                    project_name=project,
                    die=die,
                    version=version,
                    project_directory=proj_dir,
                )
                if not result.success:
                    self._log.warn(
                        f"Project deletion had errors: {result.error}",
                        step=2,
                    )
                    # Continue with remaining projects
        else:
            self._log.info("No project records — nothing to delete", step=2)

        # ── Step 3: Delete SOS project ───────────────────────────────────
        self._log.step(3, "DELETE SOS PROJECT")

        if sos_server and sos_project:
            self._log.info(
                f"sosadmin deleteproject {sos_server} {sos_project}", step=3,
            )
            if not self._cfg.dry_run:
                self._sos.delete_project(sos_server, sos_project)

                # Verify deletion
                remaining = self._sos.list_projects(sos_server)
                if sos_project in remaining:
                    msg = (
                        f"SOS project {sos_project} still exists after "
                        f"deleteproject on {sos_server}"
                    )
                    self._log.error(msg, step=3)
                    return DeleteWorkspaceResult(success=False, error=msg)
                self._log.info(
                    f"Verified: {sos_project} no longer in project list",
                    step=3,
                )
            else:
                self._log.info(
                    f"[DRY-RUN] Would delete SOS project {sos_project}",
                    step=3,
                )
        else:
            self._log.info(
                "No SOS server/project info — skipping SOS deletion", step=3,
            )

        # ── Step 4: Remove workspace directory ───────────────────────────
        self._log.step(4, "REMOVE WORKSPACE DIRECTORY")

        wafer_dir = os.path.join(proj_dir, wafer_id)
        if os.path.isdir(wafer_dir):
            self._log.info(f"Removing {wafer_dir}", step=4)
            if not self._cfg.dry_run:
                argv = ["sudo", "rm", "-rf", wafer_dir]
                result = subprocess.run(
                    argv,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    universal_newlines=True,
                    timeout=300,
                )
                self._log.cmd(
                    argv, result.returncode, result.stdout, result.stderr,
                    step=4,
                )
                if result.returncode != 0:
                    msg = f"Failed to remove {wafer_dir}: {result.stderr}"
                    self._log.error(msg, step=4)
                    return DeleteWorkspaceResult(success=False, error=msg)
                self._log.info(f"Removed: {wafer_dir}", step=4)
            else:
                self._log.info(
                    f"[DRY-RUN] Would remove {wafer_dir}", step=4,
                )
        else:
            self._log.info(
                f"Workspace directory not found: {wafer_dir}", step=4,
            )

        # ── Step 5: Remove alias ─────────────────────────────────────────
        self._log.step(5, "REMOVE ALIAS")

        self._remove_alias(wafer_id, step=5)

        # ── Step 6: Final cleanup ────────────────────────────────────────
        self._log.step(6, "FINAL CLEANUP")
        self._log.info(
            "Product-line symlinks were removed per-project in Step 2.",
            step=6,
        )

        self._log.step(99, "DONE")
        self._log.info("delete_workspace workflow complete", step=99)
        return DeleteWorkspaceResult(success=True)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _remove_alias(self, wafer_id, step):
        # type: (str, int) -> None
        """Remove the WaferID alias entry from the alias file."""
        alias_file = self._cfg.alias_file
        if not os.path.exists(alias_file):
            self._log.info(
                f"Alias file not found: {alias_file}", step=step,
            )
            return

        if self._cfg.dry_run:
            self._log.info(
                f"[DRY-RUN] Would remove {wafer_id} from {alias_file}",
                step=step,
            )
            return

        try:
            with open(alias_file, encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
        except OSError as exc:
            self._log.warn(f"Cannot read alias file: {exc}", step=step)
            return

        # Remove lines that define the alias for this wafer_id.
        # Common patterns:
        #   alias SH2026001 'cd /project/Design_Data/SH2026001'
        #   alias SH2026001="cd /project/Design_Data/SH2026001"
        pattern = re.compile(
            r"^\s*alias\s+" + re.escape(wafer_id) + r"[\s=]",
            re.IGNORECASE,
        )
        new_lines = [line for line in lines if not pattern.match(line)]

        if len(new_lines) < len(lines):
            try:
                with open(alias_file, "w", encoding="utf-8") as f:
                    f.writelines(new_lines)
                self._log.info(
                    f"Removed alias for {wafer_id} from {alias_file}",
                    step=step,
                )
            except OSError as exc:
                self._log.warn(
                    f"Cannot write alias file: {exc}", step=step,
                )
        else:
            self._log.info(
                f"No alias entry found for {wafer_id}", step=step,
            )
