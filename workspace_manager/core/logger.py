"""
workspace_manager.core.logger
==============================
Structured, machine-readable logging for workspace management workflows.

Writes two files simultaneously:
  - {log_dir}/{wafer_id}_{action}_{YYYYMMDD_HHMMSS}.jsonl  (one JSON per line)
  - {log_dir}/{wafer_id}_{action}_{YYYYMMDD_HHMMSS}.log    (human-readable text)

Replaces all ``>> $_logFileName`` bash appends with structured records.
"""


import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional


class WMLogger:
    """
    Structured logger that writes both JSONL and plain-text log files.

    Usage::

        with WMLogger(log_dir, "SE230A6A1", "add_project") as log:
            log.step(1, "SOS")
            log.info("project created", step=1, server="GF_8SW")
    """

    def __init__(self, log_dir: str, wafer_id: str, action: str,
                 dry_run: bool = False) -> None:
        self._wafer_id = wafer_id
        self._action = action
        self._dry_run = dry_run

        os.makedirs(log_dir, exist_ok=True)

        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        base = f"{wafer_id}_{action}_{ts}"
        self._jsonl_path = Path(log_dir) / f"{base}.jsonl"
        self._log_path = Path(log_dir) / f"{base}.log"

        self._jsonl_f = open(self._jsonl_path, "w", encoding="utf-8")
        self._log_f = open(self._log_path, "w", encoding="utf-8")

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def step(self, number: int, title: str) -> None:
        separator = "#" * 23 + f" {number}. {title} " + "#" * 23
        self._write_log(separator)
        self._write_json("STEP", f"{number}. {title}", step=number)

    def info(self, msg: str, step: int = 0, **detail: Any) -> None:
        self._write_log(f"[INFO]  {msg}")
        self._write_json("INFO", msg, step=step, detail=detail or None)

    def warn(self, msg: str, step: int = 0, **detail: Any) -> None:
        self._write_log(f"[WARN]  {msg}")
        self._write_json("WARN", msg, step=step, detail=detail or None)

    def error(self, msg: str, step: int = 0, **detail: Any) -> None:
        self._write_log(f"[ERROR] {msg}")
        self._write_json("ERROR", msg, step=step, detail=detail or None)

    def cmd(self, argv: List[str], returncode: int, stdout: str,
            stderr: str, step: int = 0) -> None:
        display_argv = list(argv)
        if self._dry_run:
            display_argv = ["[DRY-RUN]"] + display_argv

        level = "INFO" if returncode == 0 else "ERROR"
        self._write_log(
            f"[{level}]  cmd: {' '.join(display_argv)} -> rc={returncode}"
        )
        detail: Dict[str, Any] = {
            "argv": display_argv,
            "returncode": returncode,
        }
        if stdout:
            detail["stdout"] = stdout
        if stderr:
            detail["stderr"] = stderr
        self._write_json(level, f"cmd: {' '.join(display_argv)}",
                         step=step, detail=detail)

    def close(self) -> None:
        if self._jsonl_f:
            self._jsonl_f.close()
            self._jsonl_f = None  # type: ignore[assignment]
        if self._log_f:
            self._log_f.close()
            self._log_f = None  # type: ignore[assignment]

    # ------------------------------------------------------------------
    # Context manager
    # ------------------------------------------------------------------

    def __enter__(self) -> "WMLogger":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _write_log(self, line: str) -> None:
        if self._log_f:
            self._log_f.write(line + "\n")
            self._log_f.flush()

    def _write_json(self, level: str, msg: str, step: int = 0,
                    detail: Optional[Dict[str, Any]] = None) -> None:
        record: Dict[str, Any] = {
            "ts": datetime.now().isoformat(),
            "level": level,
            "step": step,
            "wafer_id": self._wafer_id,
            "action": self._action,
            "dry_run": self._dry_run,
            "msg": msg,
        }
        if detail:
            record["detail"] = detail
        if self._jsonl_f:
            self._jsonl_f.write(json.dumps(record, ensure_ascii=False) + "\n")
            self._jsonl_f.flush()


# ============================================================================
# Smoke test  (python -m core.logger)
# ============================================================================

if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        with WMLogger(d, "SE230A6A1", "test", dry_run=True) as log:
            log.step(1, "SOS")
            log.info("project created", step=1, server="GF_8SW")
            log.warn("server already exists", step=1)
            log.error("missing .oalib", step=1, lib="S1234AE1_Analog")
            log.cmd(["soscmd", "create", "pdk.lib"], 0, "", "")
        files = os.listdir(d)
        assert any(f.endswith(".jsonl") for f in files)
        assert any(f.endswith(".log") for f in files)

    print("All checks passed. [OK]")
