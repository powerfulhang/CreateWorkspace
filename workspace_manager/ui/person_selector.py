import tkinter as tk
from tkinter import ttk
from typing import List
from ui.contracts import IPersonSelector
from core.config import Config

class PersonSelector(ttk.Frame, IPersonSelector):
    def __init__(self, parent, *args, **kwargs):
        super().__init__(parent, *args, **kwargs)
        self.cfg = Config.instance()

        # SH Panel
        # padx=(0,3): flush left edge; 3px gap between the two panels
        sh_frame = ttk.LabelFrame(self, text="SH (Shanghai)")
        sh_frame.grid(row=0, column=0, padx=(0, 3), pady=5, sticky=tk.NSEW)
        self.sh_listbox = tk.Listbox(sh_frame, selectmode=tk.MULTIPLE, height=9, exportselection=False)
        self.sh_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=5, pady=5)
        sh_scroll = ttk.Scrollbar(sh_frame, orient=tk.VERTICAL, command=self.sh_listbox.yview)
        sh_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.sh_listbox.config(yscrollcommand=sh_scroll.set)

        # GZ Panel
        # padx=(3,0): 3px gap from SH; flush right edge
        gz_frame = ttk.LabelFrame(self, text="GZ (Guangzhou)")
        gz_frame.grid(row=0, column=1, padx=(3, 0), pady=5, sticky=tk.NSEW)
        self.gz_listbox = tk.Listbox(gz_frame, selectmode=tk.MULTIPLE, height=9, exportselection=False)
        self.gz_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=5, pady=5)
        gz_scroll = ttk.Scrollbar(gz_frame, orient=tk.VERTICAL, command=self.gz_listbox.yview)
        gz_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.gz_listbox.config(yscrollcommand=gz_scroll.set)

        self.columnconfigure(0, weight=1)
        self.columnconfigure(1, weight=1)

        self._sh_persons_data = []
        self._gz_persons_data = []
        self._populate_lists()

    def _populate_lists(self):
        for p in self.cfg.selectable_persons_by_location("SH"):
            display = f"{p.display_name} ({p.username})"
            self.sh_listbox.insert(tk.END, display)
            self._sh_persons_data.append(p.username)

        for p in self.cfg.selectable_persons_by_location("GZ"):
            display = f"{p.display_name} ({p.username})"
            self.gz_listbox.insert(tk.END, display)
            self._gz_persons_data.append(p.username)

    def get_sh_persons(self) -> List[str]:
        indices = self.sh_listbox.curselection()
        return [self._sh_persons_data[i] for i in indices]

    def get_gz_persons(self) -> List[str]:
        indices = self.gz_listbox.curselection()
        return [self._gz_persons_data[i] for i in indices]

    def set_persons(self, sh: List[str], gz: List[str]) -> None:
        self.sh_listbox.selection_clear(0, tk.END)
        for username in sh:
            if username in self._sh_persons_data:
                idx = self._sh_persons_data.index(username)
                self.sh_listbox.selection_set(idx)

        self.gz_listbox.selection_clear(0, tk.END)
        for username in gz:
            if username in self._gz_persons_data:
                idx = self._gz_persons_data.index(username)
                self.gz_listbox.selection_set(idx)


if __name__ == "__main__":
    root = tk.Tk()
    root.title("Test PersonSelector")
    w = PersonSelector(root)
    w.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
    root.mainloop()
