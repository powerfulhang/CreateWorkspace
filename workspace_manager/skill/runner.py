#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File Name: skill/runner.py
# Author:    user01
# Time:      2026-05-28
# Version:   V2.3
# Description: Virtuoso SKILL replay with fresh-log filtering and explicit replay diagnostics
"""
workspace_manager.skill.runner
================================
Python orchestration of the IC231 two-phase Virtuoso SKILL replay.

Completely replaces the Phase 1 / Phase 2 bsub logic in
``add_additional_project.sh``.

Two-phase pattern (mandatory for IC231 + SOS 7.20):
  Phase 1: replay create_lib.il  -> creates OA libraries, NO techbind
  Phase 2: replay techbind_lib.il -> binds tech files AFTER soscmd exitsos

Execution channels:
  bsub_interactive — bsub -Ip -q <queue> from CDS_workspace (production pattern)
  bsub_batch       — batch LSF submission with -K (blocking wait)
  local            — direct virtuoso call, no LSF

Round 29: simplified bsub (no -cwd/-o/-e), CDS.log capture only on failure
  with keyword-based line filtering.
"""


import os
import subprocess
import time
from pathlib import Path
from typing import List, Optional, Union

from jinja2 import Environment, FileSystemLoader

from core.config import Config
from core.logger import WMLogger

TEMPLATES_DIR = Path(__file__).parent / "templates"


class ReplayError(RuntimeError):
    """Raised when a bsub/local replay job fails or .oalib verification fails."""


def _tail(path: Path, n: int = 60) -> str:
    """Read last *n* lines of a file; return '' if file is absent."""
    try:
        if not path.exists():
            return ""
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-n:])
    except Exception:
        return ""


class SkillRunner:
    """
    Manages generation and execution of SKILL replay scripts for IC231.
    """

    def __init__(self, cfg: Config, logger: WMLogger) -> None:
        self._cfg = cfg
        self._logger = logger

        self._jinja_env = Environment(
            loader=FileSystemLoader(str(TEMPLATES_DIR)),
            keep_trailing_newline=True,
        )

    # ------------------------------------------------------------------
    # Template rendering
    # ------------------------------------------------------------------

    def generate_create_lib(self, lib_names: List[str],
                            output_path: Union[str, Path]) -> Path:
        template = self._jinja_env.get_template("create_lib.il.j2")
        out = Path(output_path)
        rendered = template.render(
            lib_names=lib_names,
            lib_root=str(out.parent),
        )
        out.write_text(rendered, encoding="utf-8")
        self._logger.info(f"Generated create_lib.il: {out}", step=0,
                          lib_count=len(lib_names))
        return out

    def generate_techbind_lib(self, lib_names: List[str],
                              tech_name: str,
                              output_path: Union[str, Path]) -> Path:
        template = self._jinja_env.get_template("techbind_lib.il.j2")
        out = Path(output_path)
        rendered = template.render(
            lib_names=lib_names,
            tech_name=tech_name,
            lib_root=str(out.parent),
        )
        out.write_text(rendered, encoding="utf-8")
        self._logger.info(f"Generated techbind_lib.il: {out}", step=0,
                          tech_name=tech_name)
        return out

    # ------------------------------------------------------------------
    # Phase runners
    # ------------------------------------------------------------------

    def run_phase1(self, script_path: Union[str, Path],
                   expected_lib_dirs: List[str],
                   cwd: Optional[str] = None,
                   step: int = 0) -> None:
        if self._cfg.dry_run:
            self._logger.info(
                f"[DRY-RUN] Phase 1 replay: {script_path}", step=step
            )
            return

        self._replay(Path(script_path), cwd=cwd, step=step)
        time.sleep(self._cfg.post_phase1_sleep_s)

        # ── Multi-path .oalib detection (Round 28) ──
        candidate_roots: List[str] = []
        if cwd:
            candidate_roots.append(cwd)
        candidate_roots.append(str(Path.home()))
        candidate_roots.append("/tmp")

        missing: List[str] = []
        for lib_dir in expected_lib_dirs:
            libname = Path(lib_dir).name
            found_at = None
            for root in candidate_roots:
                oalib = Path(root) / libname / ".oalib"
                if oalib.exists():
                    found_at = str(oalib.parent)
                    break
            if found_at is None:
                missing.append(lib_dir)
            elif found_at != lib_dir:
                self._logger.warn(
                    f".oalib for {libname} found at unexpected location: "
                    f"{found_at} (expected {lib_dir}); likely LSF JOBCWD misconfig",
                    step=step,
                )
                missing.append(lib_dir)

        if missing:
            msg = f"Phase 1 .oalib missing for: {missing}"
            self._logger.error(msg, step=step)
            raise ReplayError(msg)

        self._logger.info(
            f"Phase 1 verified: all {len(expected_lib_dirs)} .oalib present",
            step=step,
        )

    def run_phase2(self, script_path: Union[str, Path],
                   cwd: Optional[str] = None,
                   step: int = 0) -> None:
        if self._cfg.dry_run:
            self._logger.info(
                f"[DRY-RUN] Phase 2 replay: {script_path}", step=step
            )
            return

        self._replay(Path(script_path), cwd=cwd, step=step)
        self._logger.info("Phase 2 techbind complete", step=step)

    # ------------------------------------------------------------------
    # Core replay (Round 29: simplified bsub, log capture on failure)
    # ------------------------------------------------------------------

    def _replay(self, script_path: Path, cwd: Optional[str],
                step: int) -> None:
        assert cwd, "_replay requires a non-empty cwd"
        cwd_path = Path(cwd)
        if not cwd_path.is_dir():
            raise ReplayError(f"replay cwd is not a directory: {cwd}")

        mode = self._cfg.replay_mode
        queue = self._cfg.lsf_queue

        if mode == "bsub_interactive":
            argv = [
                "bsub", self._cfg.bsub_interactive_flag,
                "-q", queue,
                "virtuoso", "-nograph", "-replay", str(script_path),
            ]
        elif mode == "bsub_batch":
            argv = ["bsub"] + self._cfg.bsub_batch_flags + [
                "-q", queue,
                "virtuoso", "-nograph", "-replay", str(script_path),
            ]
        elif mode == "local":
            argv = ["virtuoso", "-nograph", "-replay", str(script_path)]
        else:
            raise ReplayError(
                f"Unknown replay_mode={mode}; expected bsub_interactive|bsub_batch|local"
            )

        self._logger.info(
            f"replay_mode={mode} queue={queue} argv={' '.join(argv)}",
            step=step,
        )

        started_at = time.time()

        try:
            result = subprocess.run(
                argv,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                universal_newlines=True,
                cwd=cwd,
                timeout=self._cfg.replay_timeout_s,
            )
        except subprocess.TimeoutExpired:
            msg = f"replay timeout exceeded ({self._cfg.replay_timeout_s}s) mode={mode}"
            self._logger.error(msg, step=step)
            raise ReplayError(msg)

        self._logger.cmd(
            argv, result.returncode, result.stdout, result.stderr, step=step
        )

        if result.returncode != 0:
            # Log capture only on failure (Round 29)
            self._capture_replay_logs(cwd_path, step, started_at)
            stderr_snippet = (result.stderr or "")[:800]
            raise ReplayError(
                f"replay failed (rc={result.returncode}) mode={mode}: {stderr_snippet}"
            )

    # ------------------------------------------------------------------
    # CDS.log diagnostics (called only on rc != 0)
    # ------------------------------------------------------------------

    def _capture_replay_logs(self, cwd_path: Path, step: int,
                             started_at: float) -> None:
        """Extract key diagnostic lines from fresh CDS.log files only."""
        found_fresh = False
        for log_path in (cwd_path / "CDS.log", Path.home() / "CDS.log"):
            if not log_path.exists():
                continue
            try:
                if log_path.stat().st_mtime < started_at - 1:
                    self._logger.info(
                        f"Skipping stale CDS.log from diagnostics: {log_path}",
                        step=step,
                    )
                    continue
            except OSError:
                continue
            try:
                lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
            except Exception:
                continue
            found_fresh = True

            # Priority: lines containing diagnostic keywords
            keywords = ("CREATE_LIB", "FAIL", "SKIP", "Error", "error",
                        "*WARNING*", "exit(", "ddCreateLib", "ddGetObj")
            key_lines = [l for l in lines if any(k in l for k in keywords)]

            if key_lines:
                excerpt = "\n".join(key_lines[:50])
                label = f"key lines ({len(key_lines)} found)"
            else:
                # Fallback: first 5 + last 15 lines
                head = lines[:5]
                tail = lines[-15:] if len(lines) > 20 else []
                excerpt = "\n".join(head + (["[...]"] if tail else []) + tail)
                label = "head+tail (no keywords found)"

            self._logger.info(
                f"CDS.log {label} ({log_path}) [rc!=0]:\n{excerpt}", step=step,
            )

        if not found_fresh:
            self._logger.info(
                "No fresh CDS.log found for this replay failure; ignoring stale home logs.",
                step=step,
            )


# ============================================================================
# Smoke test  (python -m skill.runner)
# ============================================================================

if __name__ == "__main__":
    import tempfile
    from core.config import Config
    from core.logger import WMLogger

    cfg = Config()
    cfg.dry_run = True
    with tempfile.TemporaryDirectory() as d:
        with WMLogger(d, "SMOKETEST", "skill_runner", dry_run=True) as log:
            runner = SkillRunner(cfg, log)

            libs = [
                "S1234AE1_Analog Digital Iop Sim Switch",
                "S1234AE1_Analog Digital Top Sim Switch",
            ]

            p1 = runner.generate_create_lib(libs, Path(d) / "create_lib.il")
            assert p1.exists()
            text = p1.read_text(encoding="utf-8")
            assert "techBindTechFile" not in text, "Phase 1 MUST NOT contain techbind"
            assert "libroot = " in text, "Phase 1 MUST contain libroot"
            assert "strcat( libroot " in text, "Phase 1 MUST use strcat for path"
            assert "exit( 1 )" in text, "Phase 1 MUST exit(1) on errors"
            assert 'printf("CREATE_LIB COMPLETE\\n")' in text
            assert "exit()" in text, "Phase 1 MUST exit() on success"

            p2 = runner.generate_techbind_lib(
                libs, "csoi8sw", Path(d) / "techbind_lib.il"
            )
            assert p2.exists()
            text2 = p2.read_text(encoding="utf-8")
            assert "techBindTechFile" in text2
            assert "csoi8sw" in text2
            assert 'printf("TECHBIND COMPLETE\\n")' in text2
            assert "exit()" in text2, "Phase 2 MUST exit() on success"

            # dry_run: run_phase1 should not raise even without bsub
            runner.run_phase1(p1, ["/fake/lib1", "/fake/lib2"], cwd=d, step=5)
            runner.run_phase2(p2, cwd=d, step=5)

    print("All checks passed. [OK]")
