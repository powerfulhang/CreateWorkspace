#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File Name: ui/add_project_form.py
# Author:    hang.shi
# Time:      2026-05-29
# Version:   V1.2
# Description: Tk dialog for adding a project to an existing WaferID workspace with auto-number and None mode

import tkinter as tk
from tkinter import ttk
from typing import List, Optional
from ui.contracts import IAddProjectForm, AddProjectFormData, IPersonSelector
from core.config import Config
from core.naming import ProjectSpec, build_names, validate_spec
from core.tapeout_state import next_project_number


class AddProjectFormDialog(tk.Toplevel, IAddProjectForm):
    def __init__(self, parent):
        super().__init__(parent)
        self.title("Add Project to WaferID")
        self.geometry("780x1")
        self.minsize(780, 1)
        self.resizable(False, False)
        self.cfg = Config.instance()
        self.result = None
        self.person_selector = None

        main_frame = ttk.Frame(self)
        main_frame.pack(fill=tk.BOTH, expand=True, padx=8, pady=(8, 2))

        _detected_wafer = self.cfg.detect_wafer_id()
        self.context = self.cfg.load_project_context(_detected_wafer)
        sos_context = self.context.get("sos", {})

        # ---- tracking variables ----
        self.num_var = tk.StringVar()
        self.proj_var = tk.StringVar()
        self.die_var = tk.StringVar()
        self.ver_var = tk.StringVar()
        self.wafer_var = tk.StringVar(
            value=self.context.get("wafer_id", _detected_wafer)
        )
        self.foundry_var = tk.StringVar(value=self.context.get("foundry", ""))
        self.process_var = tk.StringVar(value=self.context.get("process", ""))
        self.tapeout_var = tk.StringVar(
            value=self.context.get("tapeout_type", "SOI") or "SOI"
        )
        self.func_var = tk.StringVar()
        self.create_lib_var = tk.StringVar(value="create_lib.il")
        self.cfg_lib_var = tk.StringVar(value="library_config.lib")
        self.acl_var = tk.StringVar(value="owner")
        self.proj_dir_var = tk.StringVar(
            value=self.context.get("project_directory", self.cfg.project_root)
        )
        self.sos_server_path_var = tk.StringVar(
            value=sos_context.get("server_path", "")
        )
        self.sos_server_name_var = tk.StringVar(
            value=sos_context.get("server_name", "")
        )
        self.sos_project_name_var = tk.StringVar(
            value=sos_context.get("project_name", self.wafer_var.get())
        )
        self.context_summary_var = tk.StringVar(
            value=self._context_summary_text()
        )
        self.fixed_users_var = tk.StringVar(
            value=", ".join(self.cfg.fixed_workspace_display_items()) or "(none)"
        )

        # ---- essential project fields ----
        form_frame = ttk.Frame(main_frame)
        form_frame.pack(fill=tk.X, pady=(0, 4))

        text_fields = [
            ("Project Name (SXXXX):", self.proj_var),
            ("Die Name:", self.die_var),
            ("Version Name:", self.ver_var),
        ]
        ttk.Label(form_frame, text="Number (Auto):").grid(
            row=0, column=0, sticky=tk.W, pady=2
        )
        self.num_entry = ttk.Entry(
            form_frame, textvariable=self.num_var, state="readonly"
        )
        self.num_entry.grid(row=0, column=1, sticky=tk.EW, pady=2)

        for i, (label, var) in enumerate(text_fields, start=1):
            ttk.Label(form_frame, text=label).grid(
                row=i, column=0, sticky=tk.W, pady=2
            )
            ent = ttk.Entry(form_frame, textvariable=var)
            ent.grid(row=i, column=1, sticky=tk.EW, pady=2)
            var.trace_add("write", self._update_preview)

        row = len(text_fields) + 1
        ttk.Label(form_frame, text="Function List:").grid(
            row=row, column=0, sticky=tk.W, pady=2
        )
        self.func_combo = ttk.Combobox(
            form_frame, textvariable=self.func_var, state="readonly"
        )
        self.func_combo.grid(row=row, column=1, sticky=tk.EW, pady=2)
        self.func_combo.bind("<<ComboboxSelected>>", self._update_preview)

        row += 1
        ttk.Label(form_frame, text="SOS ACL:").grid(
            row=row, column=0, sticky=tk.W, pady=2
        )
        ttk.Combobox(
            form_frame, textvariable=self.acl_var,
            values=["owner", "group"], state="readonly"
        ).grid(row=row, column=1, sticky=tk.EW, pady=2)

        row += 1
        ttk.Label(form_frame, text="Auto Users:").grid(
            row=row, column=0, sticky=tk.NW, pady=2
        )
        ttk.Label(
            form_frame,
            textvariable=self.fixed_users_var,
            justify=tk.LEFT,
            anchor=tk.W,
        ).grid(row=row, column=1, sticky=tk.W, pady=2)

        form_frame.columnconfigure(1, weight=1)

        # ---- person selector placeholder ----
        self.person_container = ttk.Frame(main_frame)
        self.person_container.pack(fill=tk.X, pady=(2, 1))

        # ---- live name preview ----
        preview_frame = ttk.LabelFrame(main_frame, text="Live Name Preview")
        preview_frame.pack(fill=tk.X, pady=(0, 4))
        self.preview_text = tk.Text(
            preview_frame, height=3, state=tk.DISABLED, bg="#f0f0f0"
        )
        self.preview_text.pack(fill=tk.BOTH, padx=5, pady=4)

        # ---- wafer info ----
        wafer_info_frame = ttk.LabelFrame(main_frame, text="Wafer Info")
        wafer_info_frame.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(
            wafer_info_frame,
            textvariable=self.context_summary_var,
            anchor=tk.W,
        ).pack(fill=tk.X, padx=6, pady=4)

        # ---- buttons ----
        btn_frame = ttk.Frame(main_frame)
        btn_frame.pack(pady=(0, 0))
        self.btn_ok = ttk.Button(btn_frame, text="OK", command=self._on_ok)
        self.btn_ok.pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="Cancel", command=self.destroy).pack(
            side=tk.LEFT, padx=5
        )

        self._update_preview()
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.transient(parent)
        self.grab_set()
        self._fit_to_content()

    # ------------------------------------------------------------------ public

    def set_sos_servers(self, servers: List[str]) -> None:
        """Kept for the interface; Add Project now uses WaferID context."""
        return None

    def set_function_presets(self, presets: List[str]) -> None:
        """Populate Function List Combobox with all available presets."""
        values = ["None"] + [item for item in presets if item != "None"]
        self.func_combo["values"] = values
        if not self.func_var.get():
            if self.tapeout_var.get() in ("HBT", "IPD"):
                self.func_var.set("None")
            elif len(values) > 1:
                self.func_var.set(values[1])
            else:
                self.func_var.set("None")
        self._refresh_auto_number()
        self._update_preview()
        self._fit_to_content()

    def set_person_selector(self, selector: IPersonSelector) -> None:
        self.person_selector = selector
        selector.pack(in_=self.person_container, fill=tk.X, expand=False)
        self._fit_to_content()

    # ------------------------------------------------------------------ callbacks

    def _fit_to_content(self) -> None:
        """Size the dialog from actual Tk requested height on this platform."""
        self.update_idletasks()
        width = max(780, self.winfo_reqwidth())
        height = self.winfo_reqheight()
        self.geometry(f"{width}x{height}")
        self.minsize(width, height)

    def _context_summary_text(self) -> str:
        if self._missing_context_fields():
            return "No valid wafer information found, please check the path"
        return (
            "WaferID: {wafer}    Foundry/Process: {foundry}/{process}    "
            "Tapeout: {tapeout}    SOS: {server}/{project}"
        ).format(
            wafer=self.wafer_var.get(),
            foundry=self.foundry_var.get(),
            process=self.process_var.get(),
            tapeout=self.tapeout_var.get(),
            server=self.sos_server_name_var.get(),
            project=self.sos_project_name_var.get(),
        )

    def _missing_context_fields(self) -> List[str]:
        checks = [
            ("WaferID", self.wafer_var.get()),
            ("Foundry", self.foundry_var.get()),
            ("Process", self.process_var.get()),
            ("Tapeout Type", self.tapeout_var.get()),
            ("SOS Server", self.sos_server_name_var.get()),
            ("SOS Project", self.sos_project_name_var.get()),
        ]
        return [label for label, value in checks if not str(value).strip()]

    def _context_ready(self) -> bool:
        return not self._missing_context_fields()

    def _get_selected_functions(self) -> List[str]:
        val = self.func_var.get()
        if not val or val == "None":
            return []
        return [val]

    def _refresh_auto_number(self) -> None:
        wafer_id = self.wafer_var.get().strip()
        cds_ws = self.cfg.cds_workspace_dir(wafer_id) if wafer_id else ""
        self.num_var.set(next_project_number(self.context, cds_ws))

    def _update_preview(self, *args):
        self._refresh_auto_number()
        spec = ProjectSpec(
            project=self.proj_var.get(),
            die=self.die_var.get(),
            version=self.ver_var.get(),
            number=self.num_var.get(),
            functions=self._get_selected_functions(),
        )
        errors = validate_spec(spec)
        missing = self._missing_context_fields()
        self.preview_text.config(state=tk.NORMAL)
        self.preview_text.delete(1.0, tk.END)
        if missing:
            self.preview_text.insert(
                tk.END,
                "Enter project information to preview library names.",
            )
            self.btn_ok.config(state=tk.DISABLED)
        elif not errors:
            nb = build_names(spec)
            library_summary = (
                ", ".join(nb.function_lib_names)
                if nb.function_lib_names else "(not created)"
            )
            self.preview_text.configure(height=3)
            self.preview_text.insert(
                tk.END,
                "Library:  " + library_summary + "\n"
                "SOS lib:  " + (nb.sos_lib_filename if nb.function_lib_names else "(not created)") + "\n"
                "Tapeout:  " + nb.tapeout_lib_name,
            )
            self.btn_ok.config(state=tk.NORMAL)
        else:
            self.preview_text.insert(
                tk.END, "Validation Errors:\n" + "\n".join(errors)
            )
            self.btn_ok.config(state=tk.DISABLED)
        self.preview_text.config(state=tk.DISABLED)

    def _on_ok(self):
        sh_persons = (
            self.person_selector.get_sh_persons() if self.person_selector else []
        )
        gz_persons = (
            self.person_selector.get_gz_persons() if self.person_selector else []
        )
        self.result = AddProjectFormData(
            wafer_id=self.wafer_var.get(),
            number=self.num_var.get().strip(),
            project=self.proj_var.get().strip(),
            die=self.die_var.get().strip(),
            version=self.ver_var.get().strip(),
            functions=self._get_selected_functions(),
            foundry=self.foundry_var.get(),
            process=self.process_var.get(),
            sos_server_path=self.sos_server_path_var.get(),
            sos_server_name=self.sos_server_name_var.get(),
            sos_project_name=self.sos_project_name_var.get(),
            tapeout_type=self.tapeout_var.get(),
            sos_acl=self.acl_var.get(),
            project_directory=self.proj_dir_var.get(),
            sh_persons=sh_persons,
            gz_persons=gz_persons,
            create_lib_script=self.create_lib_var.get(),
            library_config_lib=self.cfg_lib_var.get(),
        )
        self.destroy()

    def show(self, defaults: Optional[AddProjectFormData] = None):
        self.wait_window()
        return self.result
