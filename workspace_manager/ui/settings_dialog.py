#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File Name: ui/settings_dialog.py
# Author:    user01
# Time:      2026-06-02
# Version:   V1.3
# Description: Admin settings dialog (V1.3: compact layout, visible hints, personnel brief)
"""
workspace_manager.ui.settings_dialog
======================================
Tabbed settings dialog for workspace_manager deployment configuration.
"""

import os
import tkinter as tk
from tkinter import ttk, messagebox
from typing import Any, Dict, List, Optional

from core.config import Config

try:
    import yaml
except ImportError:
    yaml = None  # type: ignore

# Hint color used for all reference/default text
_HINT_FG = "#cc4400"
_HINT_FONT = ("Arial", 8)

# Reference defaults
_DEFAULTS = {
    "sos_admin_user":          {"default": "cad.admin",   "hint": "Production: cad.admin; sh05: user01"},
    "sos_admin_env":           {"default": "",            "hint": "csh env file (empty = none)"},
    "sosadmin_bin":            {"default": "sosadmin",    "hint": "Full path to sosadmin binary"},
    "sos_project_admin_user":  {"default": "cad.admin",   "hint": "sosd.cfg ADMIN field user"},
    "project_admin_user":      {"default": "cad.admin",   "hint": "Linux dir owner"},
    "project_root":            {"default": "/project/Design_Data",        "hint": "WaferID root"},
    "sos_data_root":           {"default": "/sos_data",                   "hint": "SOS repo root"},
    "log_dir":                 {"default": "/home/cad.admin/LOG/workspace_manager", "hint": "Log dir"},
    "cad_admin_home":          {"default": "/home/cad.admin",             "hint": "CAD admin home"},
    "smartermicro_root":       {"default": "/project/smarterMicro_IP",    "hint": "IP lib root"},
    "default_server_path":     {"default": "GF",          "hint": "Default SOS server path prefix"},
}

_ENTRY_WIDTH = 40


class SettingsDialog(tk.Toplevel):
    """Tabbed settings editor dialog."""

    def __init__(self, parent, settings_path):
        # type: (tk.Tk, str) -> None
        super().__init__(parent)
        self.title("Workspace Manager Settings")
        self.resizable(False, False)
        self.transient(parent)

        self._settings_path = settings_path
        self._entries = {}  # type: Dict[str, tk.StringVar]
        self._list_entries = {}  # type: Dict[str, tk.Text]

        self._raw = {}  # type: Dict[str, Any]
        if os.path.exists(settings_path) and yaml:
            with open(settings_path, encoding="utf-8") as f:
                self._raw = yaml.safe_load(f) or {}

        self._cfg = Config.instance()

        notebook = ttk.Notebook(self)
        notebook.pack(fill=tk.BOTH, expand=True, padx=6, pady=(6, 4))

        notebook.add(self._build_admin_tab(notebook), text=" Admin ")
        notebook.add(self._build_paths_tab(notebook), text=" Paths ")
        notebook.add(self._build_sos_tab(notebook),   text=" SOS ")
        notebook.add(self._build_workspace_tab(notebook), text=" Workspace ")

        btn_frame = ttk.Frame(self)
        btn_frame.pack(pady=(0, 8))
        ttk.Button(btn_frame, text="Save", command=self._on_save).pack(
            side=tk.LEFT, padx=6)
        ttk.Button(btn_frame, text="Cancel", command=self.destroy).pack(
            side=tk.LEFT, padx=6)

        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.grab_set()

    # ------------------------------------------------------------------
    # Tab builders
    # ------------------------------------------------------------------

    def _build_admin_tab(self, parent):
        # type: (ttk.Notebook) -> ttk.Frame
        frame = ttk.Frame(parent)
        self._add_fields(frame, [
            ("sos_admin_user",         self._cfg.sos_admin_user),
            ("sos_admin_env",          self._cfg.sos_admin_env),
            ("sosadmin_bin",           self._cfg.sosadmin_bin),
            ("sos_project_admin_user", self._cfg.sos_project_admin_user),
            ("project_admin_user",     self._cfg.project_admin_user),
        ])
        return frame

    def _build_paths_tab(self, parent):
        # type: (ttk.Notebook) -> ttk.Frame
        frame = ttk.Frame(parent)
        self._add_fields(frame, [
            ("project_root",      self._cfg.project_root),
            ("sos_data_root",     self._cfg.sos_data_root),
            ("log_dir",           self._cfg.log_dir),
            ("cad_admin_home",    self._cfg.cad_admin_home),
            ("smartermicro_root", self._cfg.smartermicro_root),
        ])
        return frame

    def _build_sos_tab(self, parent):
        # type: (ttk.Notebook) -> ttk.Frame
        frame = ttk.Frame(parent)
        row = 0

        # default_server_path
        ttk.Label(frame, text="default_server_path:").grid(
            row=row, column=0, sticky=tk.W, padx=6, pady=(6, 0))
        sos_sw = self._cfg._rt.get("sos", {})
        var = tk.StringVar(value=sos_sw.get("default_server_path", ""))
        ttk.Entry(frame, textvariable=var, width=_ENTRY_WIDTH).grid(
            row=row, column=1, sticky=tk.EW, padx=6, pady=(6, 0))
        self._entries["default_server_path"] = var
        row += 1
        ttk.Label(frame, text="Default: GF  |  Default SOS server path prefix",
                  foreground=_HINT_FG, font=_HINT_FONT).grid(
            row=row, column=0, columnspan=2, sticky=tk.W, padx=6, pady=(0, 4))
        row += 1

        # known_servers
        ttk.Label(frame, text="known_servers (one per line):").grid(
            row=row, column=0, columnspan=2, sticky=tk.W, padx=6, pady=(4, 0))
        row += 1
        servers = list(self._cfg.known_sos_servers)
        text_w = tk.Text(frame, width=_ENTRY_WIDTH, height=6, font=("Consolas", 9))
        text_w.grid(row=row, column=0, columnspan=2, sticky=tk.EW, padx=6, pady=2)
        text_w.insert("1.0", "\n".join(str(s) for s in servers))
        self._list_entries["known_servers"] = text_w

        frame.columnconfigure(1, weight=1)
        return frame

    def _build_workspace_tab(self, parent):
        # type: (ttk.Notebook) -> ttk.Frame
        frame = ttk.Frame(parent)
        row = 0

        # Labels
        ttk.Label(frame, text="tapeout_types:").grid(
            row=row, column=0, sticky=tk.W, padx=(6, 3), pady=(4, 0))
        ttk.Label(frame, text="fixed_members:").grid(
            row=row, column=1, sticky=tk.W, padx=(3, 6), pady=(4, 0))
        row += 1

        # Side-by-side text boxes (taller)
        tapeout_types = list(self._cfg.tapeout_types)
        tt_text = tk.Text(frame, width=14, height=6, font=("Consolas", 9))
        tt_text.grid(row=row, column=0, sticky=tk.NSEW, padx=(6, 3), pady=2)
        tt_text.insert("1.0", "\n".join(str(t) for t in tapeout_types))
        self._list_entries["tapeout_types"] = tt_text

        members = self._cfg.fixed_workspace_members()
        fm_text = tk.Text(frame, width=20, height=6, font=("Consolas", 9))
        fm_text.grid(row=row, column=1, sticky=tk.NSEW, padx=(3, 6), pady=2)
        lines = []
        for m in members:
            if isinstance(m, dict):
                u = m.get("username", "")
                g = m.get("group", "")
                lines.append("%s (%s)" % (u, g) if g else u)
            else:
                lines.append(str(m))
        fm_text.insert("1.0", "\n".join(lines))
        self._list_entries["fixed_workspace_members"] = fm_text
        row += 1

        # Personnel summary label
        n_all = len(self._cfg.all_persons())
        sh_n = len(self._cfg.persons_by_location("SH"))
        gz_n = len(self._cfg.persons_by_location("GZ"))
        depts = set(p.department for p in self._cfg.all_persons() if p.department)
        brief = "Personnel: %d users (%d SH + %d GZ), %d departments" % (
            n_all, sh_n, gz_n, len(depts))
        ttk.Label(frame, text=brief, font=("Arial", 9)).grid(
            row=row, column=0, columnspan=2, sticky=tk.W, padx=6, pady=(10, 2))
        row += 1

        # personnel.yaml path — read-only Text widget (copyable, 2 lines tall)
        per_path = os.path.join(str(self._cfg._config_dir), "personnel.yaml")
        path_text = tk.Text(frame, height=2, font=("Consolas", 9),
                            wrap=tk.WORD, relief=tk.SUNKEN, borderwidth=1)
        path_text.grid(row=row, column=0, columnspan=2, sticky=tk.EW,
                       padx=6, pady=(0, 6))
        path_text.insert("1.0", per_path)
        path_text.config(state=tk.DISABLED, background="#f0f0f0")

        frame.columnconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)
        return frame

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _add_fields(self, frame, fields):
        # type: (ttk.Frame, List[tuple]) -> None
        for row, (key, current_value) in enumerate(fields):
            ref = _DEFAULTS.get(key, {})
            hint = ref.get("hint", "")
            default = ref.get("default", "")

            ttk.Label(frame, text="%s:" % key).grid(
                row=row * 2, column=0, sticky=tk.W, padx=6, pady=(5, 0))
            var = tk.StringVar(value=str(current_value))
            ttk.Entry(frame, textvariable=var, width=_ENTRY_WIDTH).grid(
                row=row * 2, column=1, sticky=tk.EW, padx=6, pady=(5, 0))
            self._entries[key] = var

            hint_text = "Default: %s" % default if default else ""
            if hint:
                hint_text += "  |  %s" % hint if hint_text else hint
            if hint_text:
                ttk.Label(frame, text=hint_text, foreground=_HINT_FG,
                          font=_HINT_FONT).grid(
                    row=row * 2 + 1, column=1, sticky=tk.W, padx=6, pady=(0, 1))

        frame.columnconfigure(1, weight=1)

    # ------------------------------------------------------------------
    # Save
    # ------------------------------------------------------------------

    def _on_save(self):
        # type: () -> None
        if not yaml:
            messagebox.showerror("Error", "PyYAML not available", parent=self)
            return

        raw = {}  # type: Dict[str, Any]
        if os.path.exists(self._settings_path):
            with open(self._settings_path, encoding="utf-8") as f:
                raw = yaml.safe_load(f) or {}

        raw.setdefault("software", {})
        raw["software"].setdefault("admin", {})
        raw["software"].setdefault("paths", {})
        raw["software"].setdefault("sos", {})
        raw.setdefault("project", {})
        raw["project"].setdefault("workspace", {})
        raw["project"]["workspace"].setdefault("sos", {})
        raw["project"]["workspace"].setdefault("workspace_defaults", {})

        for key in ("sos_admin_user", "sos_admin_env", "sosadmin_bin",
                     "sos_project_admin_user", "project_admin_user"):
            if key in self._entries:
                raw["software"]["admin"][key] = self._entries[key].get().strip()

        for key in ("project_root", "sos_data_root", "log_dir",
                     "cad_admin_home", "smartermicro_root"):
            if key in self._entries:
                raw["software"]["paths"][key] = self._entries[key].get().strip()

        if "default_server_path" in self._entries:
            raw["software"]["sos"]["default_server_path"] = (
                self._entries["default_server_path"].get().strip())

        if "known_servers" in self._list_entries:
            text = self._list_entries["known_servers"].get("1.0", tk.END).strip()
            raw["project"]["workspace"]["sos"]["known_servers"] = [
                s.strip() for s in text.splitlines() if s.strip()]

        if "tapeout_types" in self._list_entries:
            text = self._list_entries["tapeout_types"].get("1.0", tk.END).strip()
            raw["project"]["workspace"]["tapeout_types"] = [
                s.strip() for s in text.splitlines() if s.strip()]

        if "fixed_workspace_members" in self._list_entries:
            text = self._list_entries["fixed_workspace_members"].get("1.0", tk.END).strip()
            members = []
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                if "(" in line and line.endswith(")"):
                    username = line[:line.index("(")].strip()
                    group = line[line.index("(") + 1:-1].strip()
                else:
                    username = line
                    group = ""
                members.append({"username": username, "group": group})
            raw["project"]["workspace"]["workspace_defaults"]["fixed_workspace_members"] = members

        try:
            with open(self._settings_path, "w", encoding="utf-8") as f:
                yaml.safe_dump(raw, f, default_flow_style=False,
                               allow_unicode=True, sort_keys=False)
            messagebox.showinfo(
                "Saved",
                "Settings saved.\nRestart the application for changes to take effect.",
                parent=self)
            self.destroy()
        except Exception as exc:
            messagebox.showerror("Save Error",
                                 "Failed to save:\n%s" % exc, parent=self)

    def show(self):
        # type: () -> None
        self.wait_window()
