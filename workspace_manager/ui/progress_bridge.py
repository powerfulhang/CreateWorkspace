"""
workspace_manager.ui.progress_bridge
======================================
Bridges the workflow logging layer (WMLogger) to the UI monitoring layer
(IWorkflowMonitor / WorkflowProgress).

Design
------
Workflows know nothing about the GUI — they log via WMLogger.
The GUI knows nothing about workflows — it consumes WorkflowProgress objects.

ProgressBridge subclasses WMLogger so it can be passed anywhere a WMLogger
is expected.  It overrides every public log method to ALSO enqueue a
WorkflowProgress into a thread-safe queue.Queue.

The main thread reads from the queue at regular intervals (via Tk.after)
and calls IWorkflowMonitor.update(), keeping the GUI responsive.

Thread safety
-------------
queue.Queue is thread-safe.  The background workflow thread only calls
queue.put(); the main Tk thread only calls queue.get() inside an
`after`-scheduled callback.  No locks needed.

Usage (inside app.py's background thread)::

    import queue, threading
    gui_queue = queue.Queue()

    def background():
        with ProgressBridge(cfg.log_dir, wafer_id, "add_project",
                            dry_run=False, gui_queue=gui_queue) as bridge:
            sos    = SOSClient(bridge)
            runner = SkillRunner(cfg, bridge)
            wf     = AddProjectWorkflow(cfg, sos, runner, bridge)
            result = wf.run(...)
        # signal completion after with-block closes the log files
        gui_queue.put(WorkflowProgress(..., done=True))

    threading.Thread(target=background, daemon=True).start()
"""


import queue
from typing import Any, List

from core.logger import WMLogger
from ui.contracts import WorkflowProgress


class ProgressBridge(WMLogger):
    """
    WMLogger subclass that forwards every log event to a GUI queue.

    Parameters
    ----------
    log_dir:
        Directory where JSONL + plain-text log files are written (same as
        WMLogger).
    wafer_id:
        WaferID string embedded in log filenames.
    action:
        Short action label, e.g. ``"add_project"`` or ``"init_wafer"``.
    dry_run:
        Passed straight through to WMLogger.
    gui_queue:
        A ``queue.Queue`` owned by the main Tk thread.  The bridge puts
        ``WorkflowProgress`` objects here; the main thread reads them in an
        ``after``-scheduled callback and calls ``IWorkflowMonitor.update()``.
    """

    def __init__(self, log_dir: str, wafer_id: str, action: str,
                 dry_run: bool, gui_queue: "queue.Queue[WorkflowProgress]",
                 ) -> None:
        super().__init__(log_dir, wafer_id, action, dry_run)
        self._q = gui_queue

    # ------------------------------------------------------------------
    # Overrides — write to file (via super) AND enqueue for the GUI
    # ------------------------------------------------------------------

    def step(self, number: int, title: str) -> None:
        super().step(number, title)
        self._q.put(WorkflowProgress(
            step=number,
            title=title,
            msg=f"── {number}. {title} ──",
            level="STEP",
        ))

    def info(self, msg: str, step: int = 0, **detail: Any) -> None:
        super().info(msg, step, **detail)
        self._q.put(WorkflowProgress(step=step, title="", msg=msg, level="INFO"))

    def warn(self, msg: str, step: int = 0, **detail: Any) -> None:
        super().warn(msg, step, **detail)
        self._q.put(WorkflowProgress(step=step, title="", msg=msg, level="WARN"))

    def error(self, msg: str, step: int = 0, **detail: Any) -> None:
        super().error(msg, step, **detail)
        self._q.put(WorkflowProgress(step=step, title="", msg=msg, level="ERROR"))

    def cmd(self, argv: List[str], returncode: int, stdout: str,
            stderr: str, step: int = 0) -> None:
        super().cmd(argv, returncode, stdout, stderr, step)
        display = ("[DRY-RUN] " if self._dry_run else "") + " ".join(argv)
        level = "INFO" if returncode == 0 else "ERROR"
        self._q.put(WorkflowProgress(
            step=step,
            title="",
            msg=f"$ {display}  →  rc={returncode}",
            level=level,
        ))
