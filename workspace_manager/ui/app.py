#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File Name: ui/app.py
# Author:    user01
# Time:      2026-05-27
# Version:   V1.3
# Description: Main application entry point (V1.2: delete workflows, V1.3: settings dialog)
"""
workspace_manager.ui.app
==========================
Main application entry point.

Launch
------
    cd workspace_manager/
    python -m ui.app

Architecture
------------
    WorkspaceManagerApp (tk.Tk)
      ├─ open_init_wafer()   → InitWaferFormDialog.show() → _run_workflow("init_wafer", data)
      └─ open_add_project()  → AddProjectFormDialog.show() → _run_workflow("add_project", data)

Workflow execution is always off the main thread:

    background thread                      main thread (Tk event loop)
    ─────────────────────                  ──────────────────────────
    ProgressBridge.step/info/warn/error    after(100, _process_queue)
      → gui_queue.put(WorkflowProgress)  → gui_queue.get()
                                         → monitor.update(progress)

The bridge writes structured logs to cfg.log_dir AND feeds the GUI monitor
in real time — zero polling latency, zero thread-safety concerns.
"""


import os
import queue
import tempfile
import threading
import tkinter as tk
from tkinter import ttk, messagebox
from typing import List, Tuple

from core.config import Config
from ui.contracts import WorkflowProgress
from ui.init_wafer_form import InitWaferFormDialog
from ui.add_project_form import AddProjectFormDialog
from ui.delete_form import DeleteFormDialog
from ui.settings_dialog import SettingsDialog
from ui.person_selector import PersonSelector
from ui.workflow_monitor import WorkflowMonitorDialog


class WorkspaceManagerApp(tk.Tk):
    """Main launcher window."""

    def __init__(self) -> None:
        super().__init__()
        self.title("IC Workspace Manager")
        self.resizable(False, False)

        self.cfg = Config()
        self.gui_queue: queue.Queue = queue.Queue()

        # ── Banner ──────────────────────────────────────────────────────
        banner = ttk.Label(
            self,
            text="SmarterMicro — IC Workspace Manager",
            font=("Arial", 13, "bold"),
        )
        banner.pack(pady=(20, 4))
        ttk.Label(self, text="workspace_manager v2.0", foreground="gray").pack()

        # ── Buttons ─────────────────────────────────────────────────────
        btn_frame = ttk.Frame(self)
        btn_frame.pack(padx=50, pady=20, fill=tk.X)

        ttk.Button(
            btn_frame,
            text="[New]  Create WaferID Workspace",
            width=34,
            command=self._open_init_wafer,
        ).pack(fill=tk.X, pady=4)

        ttk.Button(
            btn_frame,
            text="[+]  Add Project to Existing Workspace",
            width=34,
            command=self._open_add_project,
        ).pack(fill=tk.X, pady=4)

        ttk.Button(
            btn_frame,
            text="[-]  Delete Project from Workspace",
            width=34,
            command=self._open_delete_project,
        ).pack(fill=tk.X, pady=4)

        ttk.Button(
            btn_frame,
            text="[X]  Delete Entire Workspace",
            width=34,
            command=self._open_delete_workspace,
        ).pack(fill=tk.X, pady=4)

        ttk.Button(
            btn_frame,
            text="Settings",
            width=34,
            command=self._open_settings,
        ).pack(fill=tk.X, pady=4)

        self._dry_run_var = tk.BooleanVar(value=self.cfg.dry_run)
        tk.Checkbutton(                              # 改：tk 而非 ttk，避免 GTK 主题色块问题
            btn_frame,
            text="Dry-run mode (log commands, do not execute)",
            variable=self._dry_run_var,
            command=self._toggle_dry_run,
        ).pack(anchor=tk.W)

        # ── Queue consumer ───────────────────────────────────────────────
        self.after(100, self._process_queue)

    # ------------------------------------------------------------------
    # Dry-run toggle
    # ------------------------------------------------------------------

    def _toggle_dry_run(self) -> None:
        self.cfg.dry_run = self._dry_run_var.get()

    # ------------------------------------------------------------------
    # Open dialogs
    # ------------------------------------------------------------------

    def _open_init_wafer(self) -> None:
        """Show the Create WaferID Workspace form and, on OK, run the workflow."""
        try:
            servers = self._get_servers()
        except Exception as exc:
            messagebox.showerror("SOS Error", f"Cannot list SOS servers:\n{exc}")
            return

        form = InitWaferFormDialog(self)
        form.set_sos_servers(servers)
        form.set_foundry_options(self.cfg.available_foundries())

        result = form.show()
        if result:
            self._run_workflow("init_wafer", result)

    def _open_add_project(self) -> None:
        """Show the Add Project form and, on OK, run the workflow."""
        form = AddProjectFormDialog(self)
        form.set_function_presets(self.cfg.function_presets_with_none)

        # Embed the person selector widget into the form
        person_sel = PersonSelector(form)
        form.set_person_selector(person_sel)

        result = form.show()
        if result:
            self._run_workflow("add_project", result)

    def _open_settings(self) -> None:
        """Open the settings dialog."""
        from pathlib import Path
        settings_path = str(
            Path(self.cfg._config_dir) / "settings.yaml"
        )
        dialog = SettingsDialog(self, settings_path)
        dialog.show()

    def _open_delete_project(self) -> None:
        """Show the Delete Project form and, on OK, run the workflow."""
        form = DeleteFormDialog(self, mode="project")
        result = form.show()
        if result:
            self._run_workflow("delete_project", result)

    def _open_delete_workspace(self) -> None:
        """Show the Delete Workspace form and, on OK, run the workflow."""
        form = DeleteFormDialog(self, mode="workspace")
        result = form.show()
        if result:
            self._run_workflow("delete_workspace", result)

    # ------------------------------------------------------------------
    # Workflow execution (background thread)
    # ------------------------------------------------------------------

    def _run_workflow(self, workflow_type: str, data) -> None:
        """
        Open the progress monitor and execute the workflow in a daemon thread.

        The workflow feeds progress via ProgressBridge → _Relay → gui_queue.
        The main thread reads gui_queue in _process_queue() and calls
        monitor.update() — thread-safe, no tkinter calls from background.

        Queue item format:  (callable, WorkflowProgress)
        _process_queue calls item[0](item[1]) for every item.

        ProgressBridge.put() emits plain WorkflowProgress objects.  _Relay
        wraps each one as (monitor.update, progress) before placing it on the
        shared gui_queue, so _process_queue always sees the correct tuple form.
        """
        monitor = WorkflowMonitorDialog(self)
        monitor.reset()

        # Capture current dry_run state and monitor for the thread closure
        dry_run = self.cfg.dry_run

        class _Relay:
            """
            Adapts a queue.Queue to the ProgressBridge put() interface.

            ProgressBridge calls  self._q.put(WorkflowProgress(...))
            _Relay re-packages as (monitor.update, progress) before enqueuing,
            so _process_queue can call func(progress) uniformly.
            """
            def __init__(self, dest: "queue.Queue", func) -> None:
                self._dest = dest
                self._func = func

            def put(self, progress) -> None:  # noqa: D401
                self._dest.put((self._func, progress))

        def background() -> None:
            from ui.progress_bridge import ProgressBridge
            from core.sos_client import SOSClient

            wafer_id = getattr(data, "wafer_id", "unknown")

            # Use cfg.log_dir if it exists; fall back to temp dir for testing
            log_dir = (self.cfg.log_dir
                       if os.path.isdir(os.path.dirname(self.cfg.log_dir))
                       else tempfile.gettempdir())

            try:
                os.makedirs(log_dir, exist_ok=True)
            except OSError:
                log_dir = tempfile.gettempdir()

            # Bridge ProgressBridge → _Relay → gui_queue so all queue items
            # arrive as (monitor.update, WorkflowProgress) tuples.
            relay = _Relay(self.gui_queue, monitor.update)

            success = False
            error_msg = ""

            try:
                with ProgressBridge(log_dir, wafer_id, workflow_type,
                                    dry_run, relay) as bridge:
                    sos = SOSClient(bridge, dry_run=dry_run)

                    if workflow_type == "init_wafer":
                        success, error_msg = self._exec_init_wafer(
                            data, bridge, sos)

                    elif workflow_type == "add_project":
                        success, error_msg = self._exec_add_project(
                            data, bridge, sos)

                    elif workflow_type == "delete_project":
                        success, error_msg = self._exec_delete_project(
                            data, bridge, sos)

                    elif workflow_type == "delete_workspace":
                        success, error_msg = self._exec_delete_workspace(
                            data, bridge, sos)

                    else:
                        error_msg = f"Unknown workflow type: {workflow_type}"

            except Exception as exc:
                error_msg = str(exc)
                success = False

            # Final record — done=True enables the Close button in the monitor
            try:
                if success:
                    self.gui_queue.put((monitor.update, WorkflowProgress(
                        step=99, title="DONE",
                        msg="[OK]  Workflow completed successfully.",
                        level="INFO", done=True,
                    )))
                else:
                    self.gui_queue.put((monitor.update, WorkflowProgress(
                        step=99, title="FAILED",
                        msg=f"[FAIL]  Workflow FAILED: {error_msg}",
                        level="ERROR", done=True,
                    )))
            except Exception as queue_exc:
                # Fallback: write to temp file so done signal is never silently lost
                try:
                    fallback = os.path.join(
                        tempfile.gettempdir(), "wm_done_signal_lost.log"
                    )
                    with open(fallback, "a", encoding="utf-8") as f:
                        f.write(
                            f"queue.put failed: {queue_exc} "
                            f"(success={success}, error={error_msg})\n"
                        )
                except Exception:
                    pass

        threading.Thread(target=background, daemon=True).start()

    # ------------------------------------------------------------------
    # Workflow delegates (called from background thread)
    # ------------------------------------------------------------------

    @staticmethod
    def _exec_init_wafer(data, bridge, sos) -> Tuple[bool, str]:
        """Execute InitWaferWorkflow and return (success, error_msg)."""
        from workflows.init_wafer import InitWaferWorkflow
        cfg = Config.instance()
        wf = InitWaferWorkflow(cfg, sos, bridge)
        result = wf.run(
            wafer_id          = data.wafer_id,
            foundry           = data.foundry,
            process           = data.process,
            sos_server_path   = data.sos_server_path,
            sos_server_name   = data.sos_server_name,
            sos_project_name  = data.sos_project_name,
            tapeout_type      = data.tapeout_type,
            analog_ip_version = data.analog_ip_version,
            project_directory = data.project_directory,
        )
        return result.success, (result.error or "")

    @staticmethod
    def _exec_add_project(data, bridge, sos) -> Tuple[bool, str]:
        """Execute AddProjectWorkflow and return (success, error_msg)."""
        from workflows.add_project import AddProjectWorkflow
        from core.naming import ProjectSpec
        from skill.runner import SkillRunner

        cfg = Config.instance()
        runner = SkillRunner(cfg, bridge)
        wf = AddProjectWorkflow(cfg, sos, runner, bridge)

        spec = ProjectSpec(
            project   = data.project,
            die       = data.die,
            version   = data.version,
            number    = data.number,
            functions = data.functions,
        )
        result = wf.run(
            spec              = spec,
            wafer_id          = data.wafer_id,
            sos_server        = data.sos_server_name,
            sos_project       = data.sos_project_name,
            tapeout_type      = data.tapeout_type,
            sos_acl           = data.sos_acl,
            pdk_entry         = cfg.require_pdk(data.foundry, data.process),
            all_persons       = data.sh_persons + data.gz_persons,
            project_directory = data.project_directory,
        )
        return result.success, (result.error or "")

    @staticmethod
    def _exec_delete_project(data, bridge, sos) -> Tuple[bool, str]:
        """Execute DeleteProjectWorkflow for each selected project."""
        from workflows.delete_project import DeleteProjectWorkflow
        cfg = Config.instance()
        wf = DeleteProjectWorkflow(cfg, sos, bridge)

        all_ok = True
        last_error = ""
        for rec in data.project_records:
            result = wf.run(
                wafer_id          = data.wafer_id,
                project_number    = str(rec.get("number", "")),
                project_name      = str(rec.get("project", "")),
                die               = str(rec.get("die", "")),
                version           = str(rec.get("version", "")),
                project_directory = data.project_directory,
            )
            if not result.success:
                all_ok = False
                last_error = result.error or "unknown error"
        return all_ok, last_error

    @staticmethod
    def _exec_delete_workspace(data, bridge, sos) -> Tuple[bool, str]:
        """Execute DeleteWorkspaceWorkflow."""
        from workflows.delete_workspace import DeleteWorkspaceWorkflow
        cfg = Config.instance()
        wf = DeleteWorkspaceWorkflow(cfg, sos, bridge)
        result = wf.run(
            wafer_id          = data.wafer_id,
            project_directory = data.project_directory,
        )
        return result.success, (result.error or "")

    # ------------------------------------------------------------------
    # Queue consumer (main thread)
    # ------------------------------------------------------------------

    def _process_queue(self) -> None:
        """Drain the gui_queue and dispatch WorkflowProgress to monitors."""
        while not self.gui_queue.empty():
            try:
                func, progress = self.gui_queue.get_nowait()
                func(progress)
            except queue.Empty:
                break
            except Exception as exc:
                # Log the error instead of silently swallowing it
                try:
                    import sys
                    print(
                        f"[WARN] _process_queue error: {exc}",
                        file=sys.stderr,
                    )
                except Exception:
                    pass
        self.after(100, self._process_queue)

    # ------------------------------------------------------------------
    # Helper
    # ------------------------------------------------------------------

    def _get_servers(self) -> List[str]:
        """
        Return list of available SOS servers.

        In dry-run mode returns the static list from Config to avoid
        needing a live SOS server connection.
        """
        if self.cfg.dry_run:
            return list(self.cfg.known_sos_servers)
        from core.sos_client import SOSClient
        import tempfile
        # Use a throw-away logger just for the list call
        from core.logger import WMLogger
        with WMLogger(tempfile.gettempdir(), "_", "list_servers",
                      dry_run=False) as tmp_log:
            return SOSClient(tmp_log, dry_run=False).list_servers()


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="IC Workspace Manager")
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Log all commands without executing them (safe preview mode)",
    )
    args, _ = parser.parse_known_args()

    app = WorkspaceManagerApp()
    if args.dry_run:
        app.cfg.dry_run = True
        app._dry_run_var.set(True)
    app.mainloop()


if __name__ == "__main__":
    main()
