import tkinter as tk
from tkinter import ttk
from typing import List
from ui.contracts import ISosServerSelector


class SosServerWidget(ISosServerSelector):
    """SOS server field group.

    Not a ttk.Frame — use install_into_grid() to embed the three SOS rows
    directly into a parent container's grid.  This ensures the label column
    aligns perfectly with whatever other fields share the same grid.

    Typical usage
    -------------
    self.sos_widget = SosServerWidget()
    next_row = self.sos_widget.install_into_grid(
        parent=some_frame, start_row=0, label_padx=10, entry_padx=10)
    # SOS occupied rows 0-2; next_row == 3
    """

    def __init__(self):
        self.server_path_var = tk.StringVar()
        self.server_name_var = tk.StringVar()
        self.project_name_var = tk.StringVar()
        self.path_entry = None
        self.name_combo = None
        self.project_entry = None

    # ------------------------------------------------------------------
    # Grid installation
    # ------------------------------------------------------------------

    def install_into_grid(self, parent, start_row: int,
                          label_padx=10, entry_padx=10,
                          label_pady=2, entry_pady=2) -> int:
        """Add the three SOS rows to *parent*'s grid.

        Rows used: start_row, start_row+1, start_row+2.
        Returns the next available row index (start_row + 3).

        Parameters
        ----------
        parent       : tkinter container whose grid will receive the rows
        start_row    : first grid row to use
        label_padx   : horizontal padding for label cells (match parent form)
        entry_padx   : horizontal padding for entry/combo cells
        label_pady   : vertical padding for label cells
        entry_pady   : vertical padding for entry/combo cells
        """
        # Row 0 — Server Path (read-only, auto-filled when server is chosen)
        ttk.Label(parent, text="SOS Server Path:").grid(
            row=start_row, column=0, sticky=tk.W,
            padx=label_padx, pady=label_pady)
        self.path_entry = ttk.Entry(
            parent, textvariable=self.server_path_var, state="readonly")
        self.path_entry.grid(
            row=start_row, column=1, sticky=tk.EW,
            padx=entry_padx, pady=entry_pady)

        # Row 1 — Server Name dropdown
        ttk.Label(parent, text="SOS Server Name:").grid(
            row=start_row + 1, column=0, sticky=tk.W,
            padx=label_padx, pady=label_pady)
        self.name_combo = ttk.Combobox(
            parent, textvariable=self.server_name_var, state="readonly")
        self.name_combo.grid(
            row=start_row + 1, column=1, sticky=tk.EW,
            padx=entry_padx, pady=entry_pady)
        self.name_combo.bind("<<ComboboxSelected>>", self._on_server_selected)

        # Row 2 — Project Name free-text
        ttk.Label(parent, text="SOS Project Name:").grid(
            row=start_row + 2, column=0, sticky=tk.W,
            padx=label_padx, pady=label_pady)
        self.project_entry = ttk.Entry(
            parent, textvariable=self.project_name_var)
        self.project_entry.grid(
            row=start_row + 2, column=1, sticky=tk.EW,
            padx=entry_padx, pady=entry_pady)

        return start_row + 3

    # ------------------------------------------------------------------
    # Internal callbacks
    # ------------------------------------------------------------------

    def _on_server_selected(self, event=None):
        server_name = self.server_name_var.get()
        if server_name:
            # Auto-fill path from name prefix (e.g. "GF_8SW" → "GF")
            prefix = server_name.split("_")[0] if "_" in server_name else server_name
            self.server_path_var.set(prefix)

    # ------------------------------------------------------------------
    # ISosServerSelector interface
    # ------------------------------------------------------------------

    def get_server_path(self) -> str:
        return self.server_path_var.get().strip()

    def get_server_name(self) -> str:
        return self.server_name_var.get().strip()

    def get_project_name(self) -> str:
        return self.project_name_var.get().strip()

    def set_available_servers(self, servers: List[str]) -> None:
        if self.name_combo is not None:
            self.name_combo["values"] = servers

    def lock_project_name(self) -> None:
        """Make the project name entry read-only.

        Call this when the project name should be auto-synced from Wafer ID
        instead of entered manually (used by AddProjectFormDialog).
        """
        if self.project_entry is not None:
            self.project_entry.config(state="readonly")


# ---------------------------------------------------------------------------
# Standalone smoke-test
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    root = tk.Tk()
    root.title("Test SosServerWidget")
    widget = SosServerWidget()
    widget.install_into_grid(root, start_row=0, label_padx=10, entry_padx=10)
    root.columnconfigure(1, weight=1, minsize=280)
    widget.set_available_servers(["GF_8SW", "GF_7RF", "AWSC_HBT228"])
    root.mainloop()
