#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File Name: core/sos_client.py
# Author:    user01
# Time:      2026-05-29
# Version:   V2.2
# Description: Wraps soscmd/sosadmin invocations with heartbeat logging (V2.2: add delete_project, exit_clients)
"""
workspace_manager.core.sos_client
==================================
Wraps every ``soscmd`` and ``sosadmin`` invocation in the system.

All other modules call this — never ``subprocess.run(["soscmd", ...])`` directly.
In ``dry_run=True`` mode: log the command, return a fake success result.
"""


import os
import subprocess
import time
from typing import Any, Dict, List, Optional

from core.config import Config
from core.logger import WMLogger


class SOSError(RuntimeError):
    """Raised when soscmd/sosadmin exits with non-zero status."""

    def __init__(self, cmd: List[str], returncode: int,
                 stdout: str, stderr: str) -> None:
        self.cmd = cmd
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        super().__init__(
            f"Command failed (rc={returncode}): {' '.join(cmd)}\n"
            f"stdout: {stdout}\n"
            f"stderr: {stderr}"
        )


class SOSClient:
    """
    Abstraction over all soscmd / sosadmin CLI calls.

    In dry_run mode, commands are logged but not executed.
    """

    def __init__(self, logger: WMLogger, dry_run: bool = False) -> None:
        self._logger = logger
        self._dry_run = dry_run
        self._cfg = Config.instance()

    def _admin_csh_command(self, command: str) -> str:
        env_file = self._cfg.sos_admin_env
        if env_file:
            return f"source {env_file} ; {command}"
        return command

    # ------------------------------------------------------------------
    # sosadmin commands
    # ------------------------------------------------------------------

    def list_servers(self) -> List[str]:
        result = self._run([self._cfg.sosadmin_bin, "list"], step=0)
        if self._dry_run:
            return list(self._cfg.known_sos_servers)
        return [s.strip() for s in result.stdout.strip().splitlines()
                if s.strip()]

    def list_projects(self, server: str) -> List[str]:
        result = self._run([self._cfg.sosadmin_bin, "projects", server], step=0)
        if self._dry_run:
            return []
        return [s.strip() for s in result.stdout.strip().splitlines()
                if s.strip()]

    def create_project(self, server: str, project: str,
                       owner: Optional[str] = None) -> None:
        sos_admin = self._cfg.sos_admin_user
        if owner is None:
            owner = self._cfg.project_admin_user
        csh_cmd = self._admin_csh_command(
            f"{self._cfg.sosadmin_bin} createproject {server} {project} "
            f"place_holder_arg_ignored '' {owner}"
        )
        self._run(
            ["sudo", "-u", sos_admin, "/bin/csh", "-c", csh_cmd],
            step=0,
        )

    def delete_project(self, server: str, project: str) -> None:
        """Delete a SOS project. Runs as sos_admin_user.

        The deleteproject command on sh05 may print success but return
        non-zero, so the caller must verify with list_projects() instead
        of trusting the exit code.
        """
        sos_admin = self._cfg.sos_admin_user
        csh_cmd = self._admin_csh_command(
            f"{self._cfg.sosadmin_bin} deleteproject {server} {project}"
        )
        try:
            self._run(["sudo", "-u", sos_admin, "/bin/csh", "-c", csh_cmd], step=0)
        except SOSError:
            pass  # Caller verifies via list_projects

    def exit_clients(self, server: str, project: Optional[str] = None) -> None:
        """Exit SOS clients connected to a server/project. Best effort."""
        sos_admin = self._cfg.sos_admin_user
        cmd = f"{self._cfg.sosadmin_bin} exitclients {server}"
        if project:
            cmd += f" {project}"
        csh_cmd = self._admin_csh_command(cmd)
        try:
            self._run(["sudo", "-u", sos_admin, "/bin/csh", "-c", csh_cmd], step=0)
        except SOSError:
            pass  # Best effort

    def readcfg(self, server: str, project: str) -> None:
        sos_admin = self._cfg.sos_admin_user
        readcfg_cmd = f"{self._cfg.sosadmin_bin} readcfg {server}"
        if project:
            readcfg_cmd = f"{readcfg_cmd} {project}"
        csh_cmd = self._admin_csh_command(readcfg_cmd)
        self._run(
            ["sudo", "-u", sos_admin, "/bin/csh", "-c", csh_cmd],
            step=0,
        )

    def copy_sosd_cfg(self, src: str, dst: str) -> None:
        """Copy sosd.cfg template into SOS project setup dir as sos_admin_user."""
        sos_admin = self._cfg.sos_admin_user
        dst_dir = os.path.dirname(dst)
        csh_cmd = (
            f"mkdir -p {dst_dir} ; "
            f"/bin/cp {src} {dst}"
        )
        self._run(
            ["sudo", "-u", sos_admin, "/bin/csh", "-c", csh_cmd],
            step=0,
        )

    def deploy_sosd_cfg(self, src: str, dst: str) -> None:
        """Render sosd.cfg template with config values and deploy to SOS project.

        Rendering (Python, runs as calling user):
          - Replaces all occurrences of 'cad.admin' with sos_project_admin_user.
            sos_project_admin_user is the value placed in the sosd.cfg ADMIN field.
            It MUST be a user registered in the SOS installation-level sosd.cfg.
          - Distinct from project_admin_user (Linux file owner).
          - Production no-op: sos_project_admin_user defaults to 'cad.admin'.

        Deployment (runs as sos_admin_user via sudo):
          - mkdir -p <dst_dir>
          - /bin/cp /tmp/<rendered> <dst>

        Why Python instead of sed:
          - sed rc=0 != match (burned us in Bug 14 and Bug 15).
          - Avoids cliosos + Calibre python3 wrapper issue (Bug 5).
          - str.replace covers all cad.admin occurrences in one pass.
        """
        sos_project_admin = self._cfg.sos_project_admin_user
        sos_admin = self._cfg.sos_admin_user

        if self._dry_run:
            self._logger.cmd(
                ["deploy_sosd_cfg", src, "->", dst,
                 f"(sos_project_admin={sos_project_admin})"],
                0, "", "", step=0,
            )
            return

        # 1. Read template as current user (template dir is readable by user01)
        with open(src, encoding="utf-8") as f:
            content = f.read()

        # 2. Render: replace cad.admin → sos_project_admin_user everywhere
        if sos_project_admin != "cad.admin":
            content = content.replace("cad.admin", sos_project_admin)

        # 3. Write rendered content to /tmp (always writable by current user)
        import tempfile
        fd, tmp_path = tempfile.mkstemp(suffix=".cfg", prefix="sosd_deploy_")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as tf:
                tf.write(content)

            # Make temp file world-readable so sudo -u <sos_admin> can read it
            os.chmod(tmp_path, 0o644)

            # 4. Copy to dst as sos_admin_user (owns /sos_data/ tree)
            dst_dir = os.path.dirname(dst)
            csh_cmd = f"mkdir -p {dst_dir} ; /bin/cp {tmp_path} {dst}"
            result = subprocess.run(
                ["sudo", "-u", sos_admin, "/bin/csh", "-c", csh_cmd],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                universal_newlines=True,
                timeout=60,
            )
            self._logger.cmd(
                ["sudo", "-u", sos_admin, "deploy_sosd_cfg"],
                result.returncode, result.stdout, result.stderr, step=0,
            )
            if result.returncode != 0:
                raise SOSError(
                    ["deploy_sosd_cfg"], result.returncode,
                    result.stdout, result.stderr,
                )
        finally:
            # 5. Clean up temp file (always, even on error)
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    def patch_sosd_cfg_admin(self, dst: str) -> None:
        """Replace ADMIN cad.admin → sos_admin_user in sosd.cfg.

        Uses sed -E with [[:space:]]+ to match any number of spaces between
        ADMIN and cad.admin (template uses 3 spaces; sed must be space-agnostic).
        Performs a post-patch grep verification to catch silent no-match.

        In production (sos_admin_user == 'cad.admin') this is a no-op.
        """
        sos_admin = self._cfg.sos_admin_user
        if sos_admin == "cad.admin":
            # Production: template already has cad.admin, nothing to patch
            return

        # Step 1: Replace — use -E (ERE) so [[:space:]]+ works portably
        sed_cmd = (
            f"sed -E -i "
            f"'s/ADMIN[[:space:]]+cad\\.admin;/ADMIN {sos_admin};/g' "
            f"{dst}"
        )
        self._run(
            ["sudo", "-u", sos_admin, "/bin/csh", "-c", sed_cmd],
            step=0,
        )

        # Step 2: Verify — grep should NOT find cad.admin in ADMIN line
        verify_cmd = f"grep -c 'ADMIN.*cad\\.admin' {dst} || true"
        result = self._run(
            ["sudo", "-u", sos_admin, "/bin/csh", "-c", verify_cmd],
            step=0,
        )
        remaining = result.stdout.strip()
        if remaining and remaining != "0":
            raise SOSError(
                ["patch_sosd_cfg_admin", "verify"],
                1,
                f"cad.admin still present in {dst} after patch ({remaining} line(s))",
                "",
            )

    # ------------------------------------------------------------------
    # soscmd commands
    # ------------------------------------------------------------------

    def new_workarea(self, server: str, project: str,
                     flags: Optional[List[str]] = None,
                     cwd: Optional[str] = None) -> None:
        if flags is None:
            flags = list(self._cfg.sos_workarea_flags)
        argv = ["soscmd", "newworkarea", server, project] + flags
        self._run(argv, step=0, cwd=cwd)

    def create(self, files: List[str],
               owner: str, group: str,
               read_access: str, write_access: str,
               cwd: Optional[str] = None) -> None:
        argv = [
            "soscmd", "create",
            f"-aOwner={owner}",
            f"-aGroup={group}",
            f"-aReadAccess={read_access}",
            f"-aWriteAccess={write_access}",
        ] + files
        self._run(argv, step=0, cwd=cwd)

    def modattr(self, path: str,
                owner: str, group: str,
                read_access: str, write_access: str,
                cwd: Optional[str] = None) -> None:
        argv = [
            "soscmd", "modattr",
            f"-aOwner={owner}",
            f"-aGroup={group}",
            f"-aReadAccess={read_access}",
            f"-aWriteAccess={write_access}",
            path,
        ]
        self._run(argv, step=0, cwd=cwd)

    def populate(self, path: str = "./",
                 cwd: Optional[str] = None) -> None:
        self._run(["soscmd", "populate", path], step=0, cwd=cwd)

    def exitsos(self, force: bool = True,
                cwd: Optional[str] = None) -> None:
        argv = ["soscmd", "exitsos"]
        if force:
            argv.append("-F")
        self._run(argv, step=0, cwd=cwd)
        time.sleep(self._cfg.post_exitsos_sleep_s)

    # TODO (MINOR-01): Verify exact soscmd addreference syntax for versioned libs
    # on SOS 7.20. Current flag is "-versioned" — confirm against live server.
    # If incorrect, change the argv.append line below.
    def add_reference(self, ref_project: str,
                      libs: List[Dict[str, Any]],
                      summary_files: Optional[List[Dict[str, Any]]] = None,
                      cwd: Optional[str] = None) -> None:
        for lib in libs:
            argv = [
                "soscmd", "addreference", ref_project,
                lib["ref"], lib["local"],
            ]
            if lib.get("versioned", False):
                argv.append("-versioned")
            self._run(argv, step=0, cwd=cwd)

        if summary_files:
            for sf in summary_files:
                argv = [
                    "soscmd", "addreference", ref_project,
                    sf["ref"], sf["local"],
                ]
                self._run(argv, step=0, cwd=cwd)

    def checkout(self, files: List[str],
                 cwd: Optional[str] = None) -> None:
        argv = ["soscmd", "co"] + files
        self._run(argv, step=0, cwd=cwd)

    def checkin(self, files: List[str],
                keep_local: bool = False,
                log_message: Optional[str] = None,
                cwd: Optional[str] = None) -> None:
        argv = ["soscmd", "ci"]
        if keep_local:
            argv.append("-D")
        if log_message:
            argv.append(f"-aLog={log_message}")
        argv += files
        self._run(argv, step=0, cwd=cwd)

    # ------------------------------------------------------------------
    # Internal helper
    # ------------------------------------------------------------------

    def _run(self, argv: List[str], step: int = 0,
             cwd: Optional[str] = None) -> subprocess.CompletedProcess:
        if self._dry_run:
            self._logger.cmd(argv, 0, "", "", step=step)
            return subprocess.CompletedProcess(argv, 0, "", "")

        timeout = 300
        heartbeat_interval = 5
        # Clear DISPLAY to suppress X11 auth errors from sudo/csh subprocesses
        env = dict(os.environ)
        env.pop("DISPLAY", None)
        proc = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            cwd=cwd,
            env=env,
        )

        start = time.monotonic()
        last_heartbeat = start
        verb = argv[1] if len(argv) > 1 else argv[0]

        # Poll with heartbeat logging
        while proc.poll() is None:
            elapsed = time.monotonic() - start
            if elapsed >= timeout:
                proc.kill()
                proc.wait()
                self._logger.cmd(argv, -1, "", "timeout", step=step)
                raise SOSError(argv, -1, "", "timeout")

            now = time.monotonic()
            if now - last_heartbeat >= heartbeat_interval:
                self._logger.info(
                    f"still running: {verb} elapsed={elapsed:.0f}s",
                    step=step,
                )
                last_heartbeat = now

            time.sleep(0.5)

        stdout, stderr = proc.communicate()
        result = subprocess.CompletedProcess(
            argv, proc.returncode, stdout, stderr
        )

        self._logger.cmd(
            argv, result.returncode, result.stdout, result.stderr, step=step
        )

        if result.returncode != 0:
            raise SOSError(
                argv, result.returncode, result.stdout, result.stderr
            )

        return result


# ============================================================================
# Smoke test  (python -m core.sos_client)
# ============================================================================

if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        from core.logger import WMLogger
        with WMLogger(d, "DRYTEST", "sos_client_test", dry_run=True) as log:
            client = SOSClient(logger=log, dry_run=True)
            servers = client.list_servers()
            assert isinstance(servers, list)
            client.new_workarea("GF_8SW", "SE230A6A1")

    print("Dry-run test passed. [OK]")
