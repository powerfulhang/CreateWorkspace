import os
import tkinter as tk
from tkinter import ttk
from typing import List, Optional
from ui.contracts import IInitWaferForm, InitWaferFormData
from ui.sos_server_widget import SosServerWidget
from core.config import Config

_IP_VERSIONS = {
    # Keys must match pdk_map.yaml process names (SOI_/BCD_/CMOS_ prefixes removed)
    "7rf": [
        "GF/RF1P4M_20230727",
        "GF/RF1P4M_20230825",
        "GF/RF1P4M_20231031",
        "GF/RF1P4M_20231215",
        "GF/RF1P4M_20240204",
    ],
    "55LDMOS": [
        "XMC55XR1p1_1P4M_20230801",
        "XMC55XR1p1_1P4M_20231031",
        "XMC55XR1p1_1P4M_20240204",
        "XMC55XR1p1_1P4M_20240311",
    ],
    "55XR1.0": [
        "XMC55XR1p1_1P4M_20230801",
        "XMC55XR1p1_1P4M_20231031",
        "XMC55XR1p1_1P4M_20240204",
        "XMC55XR1p1_1P4M_20240311",
    ],
    "55XR1.1": [
        "XMC55XR1p1_1P4M_20230801",
        "XMC55XR1p1_1P4M_20231031",
        "XMC55XR1p1_1P4M_20240204",
        "XMC55XR1p1_1P4M_20240311",
    ],
    "55XR1.2": [
        "XMC55XR1p2_1P4M_20240204",
    ],
}


class InitWaferFormDialog(tk.Toplevel, IInitWaferForm):
    def __init__(self, parent):
        super().__init__(parent)
        self.title("Create new WaferID workspace")
        self.cfg = Config.instance()
        self.result = None

        # SOS fields at rows 0-2, same grid as the rest -> perfect alignment
        self.sos_widget = SosServerWidget()
        row = self.sos_widget.install_into_grid(
            self, start_row=0, label_padx=10, entry_padx=10)

        self.foundry_var = tk.StringVar()
        self.process_var = tk.StringVar()
        _user_cwd = os.environ.get('WM_USER_CWD', os.getcwd())
        self.wafer_var = tk.StringVar(value=os.path.basename(_user_cwd))
        self.tapeout_var = tk.StringVar(value="SOI")
        self.ip_version_var = tk.StringVar()
        self.proj_dir_var = tk.StringVar(value="/project/Design_Data")

        self.wafer_var.trace_add("write", self._validate_form)
        self.sos_widget.project_name_var.trace_add("write", self._validate_form)
        # Lock SOS Project Name — auto-synced from Wafer ID
        self.sos_widget.lock_project_name()
        self.wafer_var.trace_add("write", self._sync_sos_project)
        self._sync_sos_project()   # initial sync on open

        ttk.Label(self, text="Foundry Name:").grid(
            row=row, column=0, sticky=tk.W, padx=10, pady=2)
        self.foundry_combo = ttk.Combobox(
            self, textvariable=self.foundry_var, state="readonly")
        self.foundry_combo.grid(row=row, column=1, sticky=tk.EW, padx=10, pady=2)
        self.foundry_combo.bind("<<ComboboxSelected>>", self._on_foundry_changed)

        row += 1
        ttk.Label(self, text="Process Name:").grid(
            row=row, column=0, sticky=tk.W, padx=10, pady=2)
        self.process_combo = ttk.Combobox(
            self, textvariable=self.process_var, state="readonly")
        self.process_combo.grid(row=row, column=1, sticky=tk.EW, padx=10, pady=2)
        self.process_combo.bind("<<ComboboxSelected>>", self._update_ip_version_state)

        row += 1
        ttk.Label(self, text="Wafer ID:").grid(
            row=row, column=0, sticky=tk.W, padx=10, pady=2)
        ttk.Entry(self, textvariable=self.wafer_var).grid(
            row=row, column=1, sticky=tk.EW, padx=10, pady=2)

        row += 1
        ttk.Label(self, text="Tapeout Type:").grid(
            row=row, column=0, sticky=tk.W, padx=10, pady=2)
        ttk.Combobox(
            self, textvariable=self.tapeout_var,
            values=["SOI", "HBT", "IPD"], state="readonly"
        ).grid(row=row, column=1, sticky=tk.EW, padx=10, pady=2)

        row += 1
        ttk.Label(self, text="Analog IP Version:").grid(
            row=row, column=0, sticky=tk.W, padx=10, pady=2)
        self.ip_combo = ttk.Combobox(
            self, textvariable=self.ip_version_var, state="disabled")
        self.ip_combo.grid(row=row, column=1, sticky=tk.EW, padx=10, pady=2)

        row += 1
        ttk.Label(self, text="Project Directory:").grid(
            row=row, column=0, sticky=tk.W, padx=10, pady=2)
        ttk.Combobox(
            self, textvariable=self.proj_dir_var,
            values=["/project/Design_Data", "/project/smarterMicro_IP"],
            state="readonly"
        ).grid(row=row, column=1, sticky=tk.EW, padx=10, pady=2)

        row += 1
        btn_frame = ttk.Frame(self)
        btn_frame.grid(row=row, column=0, columnspan=2, pady=10)
        self.btn_ok = ttk.Button(
            btn_frame, text="OK", command=self._on_ok, state=tk.DISABLED)
        self.btn_ok.pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="Cancel", command=self.destroy).pack(
            side=tk.LEFT, padx=5)

        self.columnconfigure(1, weight=1, minsize=280)
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.transient(parent)
        self._validate_form()   # set initial OK button state after all widgets are ready
        self.grab_set()

    def set_sos_servers(self, servers: List[str]) -> None:
        self.sos_widget.set_available_servers(servers)

    def set_foundry_options(self, foundries: List[str]) -> None:
        self.foundry_combo["values"] = foundries
        if foundries:
            self.foundry_combo.current(0)
            self.foundry_var.set(foundries[0])   # 显式同步 StringVar，与 process 修复对称
            self._on_foundry_changed()

    def set_process_options(self, processes: List[str]) -> None:
        self.process_combo["values"] = processes
        if processes:
            self.process_combo.current(0)
            self.process_var.set(processes[0])   # 显式同步 StringVar
        else:
            self.process_var.set("")
        self._update_ip_version_state()

    def _on_foundry_changed(self, event=None):
        foundry = self.foundry_combo.get()   # 直接读 widget，避免 StringVar 时序问题
        if foundry:
            processes = self.cfg.available_processes(foundry)
            self.set_process_options(processes)

    def _update_ip_version_state(self, event=None):
        foundry = self.foundry_combo.get()   # 直接读 widget
        process = self.process_combo.get()   # 直接读 widget
        pdk = self.cfg.get_pdk(foundry, process)
        if pdk and pdk.has_ip_reference:
            ref_key = pdk.ip_reference_key or process
            ip_ref = self.cfg.get_ip_reference(ref_key)
            versions = _IP_VERSIONS.get(process, [])
            if not versions and ip_ref and ip_ref.sosd_ip_placeholder:
                versions = [ip_ref.sosd_ip_placeholder]
            self.ip_combo["values"] = versions
            self.ip_version_var.set("")
            self.ip_combo.config(state="readonly")
        else:
            self.ip_version_var.set("")
            self.ip_combo["values"] = []
            self.ip_combo.config(state="disabled")

    def _sync_sos_project(self, *args) -> None:
        """Keep SOS Project Name in sync with Wafer ID (read-only derived field)."""
        self.sos_widget.project_name_var.set(self.wafer_var.get().strip())

    def _validate_form(self, *args):
        if not hasattr(self, 'btn_ok'):
            return   # __init__ 尚未完成，btn_ok 还不存在
        if self.wafer_var.get().strip() and self.sos_widget.get_project_name():
            self.btn_ok.config(state=tk.NORMAL)
        else:
            self.btn_ok.config(state=tk.DISABLED)

    def _on_ok(self):
        ip_state = str(self.ip_combo["state"])
        self.result = InitWaferFormData(
            wafer_id=self.wafer_var.get().strip(),
            foundry=self.foundry_var.get(),
            process=self.process_var.get(),
            sos_server_path=self.sos_widget.get_server_path(),
            sos_server_name=self.sos_widget.get_server_name(),
            sos_project_name=self.sos_widget.get_project_name(),
            tapeout_type=self.tapeout_var.get(),
            analog_ip_version=self.ip_version_var.get() if ip_state != "disabled" else "",
            project_directory=self.proj_dir_var.get()
        )
        self.destroy()

    def show(self):
        self.wait_window()
        return self.result
