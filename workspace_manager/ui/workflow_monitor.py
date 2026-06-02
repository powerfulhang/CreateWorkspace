import tkinter as tk
from tkinter import ttk, filedialog
from ui.contracts import IWorkflowMonitor, WorkflowProgress

class WorkflowMonitorDialog(tk.Toplevel, IWorkflowMonitor):
    def __init__(self, parent):
        super().__init__(parent)
        self.title("Workflow Progress")
        self.geometry("600x400")
        
        self.text_area = tk.Text(self, state=tk.DISABLED, bg="#1e1e1e", fg="#d4d4d4", font=("TkFixedFont", 10))
        self.text_area.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        # Tags for colors
        self.text_area.tag_config("STEP", foreground="#569cd6", font=("TkFixedFont", 10, "bold"))
        self.text_area.tag_config("INFO", foreground="#d4d4d4")
        self.text_area.tag_config("WARN", foreground="#ce9178")
        self.text_area.tag_config("ERROR", foreground="#f44747", font=("TkFixedFont", 10, "bold"))
        self.text_area.tag_config("DONE", foreground="#6a9955", font=("TkFixedFont", 10, "bold"))

        btn_frame = ttk.Frame(self)
        btn_frame.pack(fill=tk.X, pady=5)
        
        self.btn_save = ttk.Button(btn_frame, text="Save Log...", command=self._save_log)
        self.btn_save.pack(side=tk.LEFT, padx=5)
        
        self.btn_close = ttk.Button(btn_frame, text="Close", command=self.destroy, state=tk.DISABLED)
        self.btn_close.pack(side=tk.RIGHT, padx=5)

    def update(self, progress: WorkflowProgress) -> None:
        self.text_area.config(state=tk.NORMAL)
        
        if progress.level == "STEP":
            self.text_area.insert(tk.END, f"\n{'-'*40}\n[{progress.step}] {progress.title}\n{'-'*40}\n", "STEP")
        
        msg_line = f"  {progress.msg}\n"
        self.text_area.insert(tk.END, msg_line, progress.level)
        
        if progress.done:
            status = "[OK] Complete" if progress.level != "ERROR" else "[FAIL] Failed"
            self.text_area.insert(tk.END, f"\n{status}\n", "DONE")
            self.btn_close.config(state=tk.NORMAL)
            
        self.text_area.see(tk.END)
        self.text_area.config(state=tk.DISABLED)
        self.update_idletasks()

    def reset(self) -> None:
        self.text_area.config(state=tk.NORMAL)
        self.text_area.delete(1.0, tk.END)
        self.text_area.config(state=tk.DISABLED)
        self.btn_close.config(state=tk.DISABLED)

    def _save_log(self):
        file_path = filedialog.asksaveasfilename(defaultextension=".txt", filetypes=[("Text files", "*.txt")])
        if file_path:
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(self.text_area.get(1.0, tk.END))


if __name__ == "__main__":
    import time, threading
    root = tk.Tk()
    root.withdraw()
    monitor = WorkflowMonitorDialog(root)
    monitor.reset()

    def demo():
        from ui.contracts import WorkflowProgress
        items = [
            WorkflowProgress(1, "SOS", "── 1. SOS ──", "STEP"),
            WorkflowProgress(1, "", "Creating SOS project...", "INFO"),
            WorkflowProgress(1, "", "Server GF_8SW not found", "WARN"),
            WorkflowProgress(2, "WORKSPACE", "── 2. WORKSPACE ──", "STEP"),
            WorkflowProgress(2, "", "mkdir /project/Design_Data/SE230A6A1", "INFO"),
            WorkflowProgress(99, "DONE", "[OK]  Workflow completed successfully.", "INFO", True),
        ]
        for p in items:
            monitor.update(p)
            time.sleep(0.5)

    threading.Thread(target=demo, daemon=True).start()
    root.mainloop()