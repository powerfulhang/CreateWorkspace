#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File Name: ui/delete_form.py
# Author:    user01
# Time:      2026-06-01
# Version:   V1.1
# Description: Tkinter dialog for selecting workspaces or projects to delete
#              V1.1: CWD conflict warning when deleting from inside target path
"""
workspace_manager.ui.delete_form
==================================
Two-mode dialog for the delete workflows:

  - **workspace** mode: select a WaferID, confirm full deletion.
  - **project** mode: select a WaferID, then pick project(s) to delete.

Returns a ``DeleteFormResult`` dataclass consumed by ``app.py``.
"""


import os
import tkinter as tk
from tkinter import ttk, messagebox
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from core.config import Config
from core.tapeout_state import ensure_workspace_state


@dataclass
class DeleteFormResult:
    """Data returned by DeleteFormDialog."""
    mode: str                          # "workspace" or "project"
    wafer_id: str
    project_records: List[Dict[str, Any]]  # selected project records (project mode)
    foundry: str = ""
    process: str = ""
    sos_server_name: str = ""
    sos_server_path: str = ""
    sos_project_name: str = ""
    project_directory: str = ""


class DeleteFormDialog(tk.Toplevel):
    """Dialog for selecting what to delete."""

    def __init__(self, parent, mode="project"):
        # type: (tk.Tk, str) -> None
        super().__init__(parent)
        self._mode = mode
        self.cfg = Config.instance()
        self.result = None  # type: Optional[DeleteFormResult]
        self._context = {}  # type: Dict[str, Any]

        if mode == "workspace":
            self.title("Delete Entire Workspace")
        else:
            self.title("Delete Project from Workspace")

        self.resizable(False, False)
        self.transient(parent)

        main_frame = ttk.Frame(self)
        main_frame.pack(fill=tk.BOTH, expand=True, padx=12, pady=8)

        # ── WaferID selector ────────────────────────────────────────────
        row = 0
        ttk.Label(main_frame, text="WaferID:").grid(
            row=row, column=0, sticky=tk.W, padx=4, pady=4,
        )
        self._wafer_var = tk.StringVar()
        wafer_ids = self.cfg.list_wafer_ids()
        detected = self.cfg.detect_wafer_id()
        self._wafer_combo = ttk.Combobox(
            main_frame,
            textvariable=self._wafer_var,
            values=wafer_ids,
            state="readonly",
            width=30,
        )
        self._wafer_combo.grid(row=row, column=1, sticky=tk.EW, padx=4, pady=4)
        if detected and detected in wafer_ids:
            self._wafer_var.set(detected)
        elif wafer_ids:
            self._wafer_var.set(wafer_ids[0])
        self._wafer_combo.bind("<<ComboboxSelected>>", self._on_wafer_changed)

        # ── Info display ────────────────────────────────────────────────
        row += 1
        self._info_var = tk.StringVar(value="")
        info_label = ttk.Label(
            main_frame,
            textvariable=self._info_var,
            wraplength=450,
            foreground="gray",
        )
        info_label.grid(
            row=row, column=0, columnspan=2, sticky=tk.W, padx=4, pady=(2, 6),
        )

        # ── Project list (project mode only) ─────────────────────────────
        self._project_frame = None
        self._project_vars = []  # type: List[tk.BooleanVar]
        self._project_records = []  # type: List[Dict[str, Any]]

        if mode == "project":
            row += 1
            ttk.Label(main_frame, text="Select project(s):").grid(
                row=row, column=0, columnspan=2, sticky=tk.W, padx=4, pady=(4, 2),
            )
            row += 1
            self._project_frame = ttk.Frame(main_frame)
            self._project_frame.grid(
                row=row, column=0, columnspan=2, sticky=tk.NSEW, padx=4, pady=2,
            )

        # ── Warning ─────────────────────────────────────────────────────
        row += 1
        if mode == "workspace":
            warn_text = (
                "WARNING: This will permanently delete the entire workspace, "
                "the SOS project, all project data, and all user work areas. "
                "This action cannot be undone."
            )
        else:
            warn_text = (
                "WARNING: This will remove the selected project(s) and their "
                "associated libraries, symlinks, and SOS group entries."
            )
        warn_label = ttk.Label(
            main_frame,
            text=warn_text,
            wraplength=450,
            foreground="red",
        )
        warn_label.grid(
            row=row, column=0, columnspan=2, sticky=tk.W, padx=4, pady=(8, 4),
        )

        # ── Buttons ─────────────────────────────────────────────────────
        row += 1
        btn_frame = ttk.Frame(main_frame)
        btn_frame.grid(row=row, column=0, columnspan=2, pady=10)

        self._btn_ok = ttk.Button(
            btn_frame, text="Delete", command=self._on_ok, state=tk.DISABLED,
        )
        self._btn_ok.pack(side=tk.LEFT, padx=5)
        ttk.Button(
            btn_frame, text="Cancel", command=self.destroy,
        ).pack(side=tk.LEFT, padx=5)

        main_frame.columnconfigure(1, weight=1, minsize=280)
        self.protocol("WM_DELETE_WINDOW", self.destroy)

        # Trigger initial load
        self._on_wafer_changed()
        self.grab_set()

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------

    def _on_wafer_changed(self, event=None):
        # type: (Any) -> None
        wafer_id = self._wafer_var.get().strip()
        if not wafer_id:
            self._info_var.set("")
            self._btn_ok.config(state=tk.DISABLED)
            return

        self._context = ensure_workspace_state(
            self.cfg.load_project_context(wafer_id)
        )
        sos = self._context.get("sos", {})
        foundry = self._context.get("foundry", "")
        process = self._context.get("process", "")
        projects = self._context.get("projects", [])

        info = (
            f"Foundry: {foundry}  |  Process: {process}  |  "
            f"SOS: {sos.get('server_name', '')} / {sos.get('project_name', '')}  |  "
            f"Projects: {len(projects)}"
        )
        self._info_var.set(info)

        if self._mode == "project":
            self._populate_project_list(projects)
        else:
            # Workspace mode: enable delete if wafer_id is selected
            self._btn_ok.config(state=tk.NORMAL if wafer_id else tk.DISABLED)

    def _populate_project_list(self, projects):
        # type: (List[Dict[str, Any]]) -> None
        """Rebuild the project checkboxes."""
        if self._project_frame is None:
            return

        # Clear existing widgets
        for widget in self._project_frame.winfo_children():
            widget.destroy()
        self._project_vars = []
        self._project_records = list(projects)

        if not projects:
            ttk.Label(
                self._project_frame, text="(no projects found)",
                foreground="gray",
            ).pack(anchor=tk.W)
            self._btn_ok.config(state=tk.DISABLED)
            return

        for rec in projects:
            var = tk.BooleanVar(value=False)
            var.trace_add("write", self._on_project_selection_changed)
            self._project_vars.append(var)

            number = str(rec.get("number", ""))
            project = str(rec.get("project", ""))
            die = str(rec.get("die", ""))
            version = str(rec.get("version", ""))
            funcs = ", ".join(rec.get("functions", [])) or "None"

            label = f"#{number}  {project} / {die} / {version}  [{funcs}]"
            tk.Checkbutton(
                self._project_frame,
                text=label,
                variable=var,
                anchor=tk.W,
            ).pack(fill=tk.X, anchor=tk.W, pady=1)

        self._on_project_selection_changed()

    def _on_project_selection_changed(self, *args):
        # type: (*Any) -> None
        """Enable Delete button when at least one project is selected."""
        any_selected = any(v.get() for v in self._project_vars)
        self._btn_ok.config(
            state=tk.NORMAL if any_selected else tk.DISABLED,
        )

    @staticmethod
    def _cwd_conflict_warning(wafer_id, selected_records=None):
        # type: (str, Optional[List[Dict[str, Any]]]) -> str
        """Check if CWD is inside the delete target and return a warning string."""
        try:
            cwd = os.path.realpath(os.getcwd())
        except OSError:
            return ""
        wafer_dir = os.path.join("/project/Design_Data", wafer_id)
        if not cwd.startswith(wafer_dir + "/") and cwd != wafer_dir:
            return ""
        # CWD is inside the wafer workspace
        if selected_records is None:
            # Deleting entire workspace — always warn
            return (
                "\n\nNOTE: Your current terminal is inside this workspace "
                "(%s). After deletion, please run 'cd ~' or open a new "
                "terminal." % cwd
            )
        # Deleting specific project(s) — check if CWD is inside a target dir
        for rec in selected_records:
            tapeout = rec.get("tapeout_lib_name", "")
            libs = rec.get("libraries", [])
            targets = [tapeout] + list(libs)
            for name in targets:
                if name and ("/" + name + "/" in cwd or cwd.endswith("/" + name)):
                    return (
                        "\n\nNOTE: Your current terminal is inside a "
                        "directory that will be deleted (%s). After "
                        "deletion, please run 'cd ~' or open a new "
                        "terminal." % cwd
                    )
        return ""

    def _on_ok(self):
        # type: () -> None
        wafer_id = self._wafer_var.get().strip()
        if not wafer_id:
            return

        sos = self._context.get("sos", {})

        if self._mode == "workspace":
            cwd_warn = self._cwd_conflict_warning(wafer_id)
            confirm = messagebox.askyesno(
                "Confirm Workspace Deletion",
                "Are you sure you want to permanently delete the entire "
                "workspace for %s?\n\n"
                "This will remove:\n"
                "  - All project data and libraries\n"
                "  - SOS project: %s\n"
                "  - All user work areas\n"
                "  - Workspace directory\n\n"
                "This action CANNOT be undone.%s" % (
                    wafer_id,
                    sos.get("project_name", wafer_id),
                    cwd_warn,
                ),
                parent=self,
            )
            if not confirm:
                return

            self.result = DeleteFormResult(
                mode="workspace",
                wafer_id=wafer_id,
                project_records=list(self._context.get("projects", [])),
                foundry=self._context.get("foundry", ""),
                process=self._context.get("process", ""),
                sos_server_name=sos.get("server_name", ""),
                sos_server_path=sos.get("server_path", ""),
                sos_project_name=sos.get("project_name", ""),
                project_directory=self._context.get(
                    "project_directory", self.cfg.project_root,
                ),
            )
        else:
            selected = []  # type: List[Dict[str, Any]]
            for i, var in enumerate(self._project_vars):
                if var.get():
                    selected.append(self._project_records[i])
            if not selected:
                return

            names = ", ".join(
                "%s/%s/%s" % (r.get("project", ""), r.get("die", ""), r.get("version", ""))
                for r in selected
            )
            cwd_warn = self._cwd_conflict_warning(wafer_id, selected)
            confirm = messagebox.askyesno(
                "Confirm Project Deletion",
                "Delete %d project(s) from %s?\n\n"
                "  %s\n\n"
                "This will remove libraries, symlinks, and SOS group entries.%s" % (
                    len(selected), wafer_id, names, cwd_warn,
                ),
                parent=self,
            )
            if not confirm:
                return

            self.result = DeleteFormResult(
                mode="project",
                wafer_id=wafer_id,
                project_records=selected,
                foundry=self._context.get("foundry", ""),
                process=self._context.get("process", ""),
                sos_server_name=sos.get("server_name", ""),
                sos_server_path=sos.get("server_path", ""),
                sos_project_name=sos.get("project_name", ""),
                project_directory=self._context.get(
                    "project_directory", self.cfg.project_root,
                ),
            )

        self.destroy()

    def show(self):
        # type: () -> Optional[DeleteFormResult]
        self.wait_window()
        return self.result
