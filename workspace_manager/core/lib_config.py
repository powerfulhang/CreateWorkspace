#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File Name: core/lib_config.py
# Author:    user01
# Time:      2026-05-29
# Version:   V1.3
# Description: Structured operations on cds.lib, .sos.lib, and library_config.lib files
"""
workspace_manager.core.lib_config
===================================
Structured operations on ``cds.lib`` and ``.sos.lib`` files.

Replaces sed-based ``INCLUDE`` line insertion in bash scripts.
"""

import os
import subprocess
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Union


class CdsLib:
    """
    In-memory representation of a cds.lib file.

    Format::

        INCLUDE ./pdk.lib
        INCLUDE ./S1234_a_E1_sos.lib
        DEFINE MyLib /path/to/MyLib
        # comment lines
    """

    def __init__(self, lines: List[str]) -> None:
        self._lines = list(lines)

    @classmethod
    def from_file(cls, path: Union[str, Path]) -> "CdsLib":
        with open(path, encoding="utf-8") as f:
            return cls(f.readlines())

    def write(self, path: Union[str, Path]) -> None:
        with open(path, "w", encoding="utf-8") as f:
            f.writelines(self._lines)

    def has_include(self, include_line: str) -> bool:
        stripped = include_line.strip()
        return any(line.strip() == stripped for line in self._lines)

    def add_include(self, include_line: str,
                    anchor: str = "INCLUDE ./pdk.lib",
                    before: bool = True) -> bool:
        if self.has_include(include_line):
            return False

        anchor_stripped = anchor.strip()
        anchor_idx = None
        for i, line in enumerate(self._lines):
            if line.strip() == anchor_stripped:
                anchor_idx = i
                break

        new_line = include_line.strip() + "\n"
        if anchor_idx is not None:
            insert_idx = anchor_idx if before else anchor_idx + 1
            self._lines.insert(insert_idx, new_line)
        else:
            self._lines.append(new_line)
        return True

    def remove_include(self, include_line: str) -> bool:
        stripped = include_line.strip()
        for i, line in enumerate(self._lines):
            if line.strip() == stripped:
                del self._lines[i]
                return True
        return False

    def remove_define(self, lib_name: str) -> bool:
        define_prefix = f"DEFINE {lib_name} "
        for i, line in enumerate(self._lines):
            if line.strip().startswith(define_prefix):
                del self._lines[i]
                return True
        return False

    def remove_defines(self, lib_names: List[str]) -> int:
        removed = 0
        for lib_name in lib_names:
            while self.remove_define(lib_name):
                removed += 1
        return removed

    def all_includes(self) -> List[str]:
        return [line.strip() for line in self._lines
                if line.strip().startswith("INCLUDE")]


class SosLib:
    """
    In-memory representation of a .sos.lib file.

    Format::

        DEFINE S1234AE1_Analog Digital Iop Sim Switch S1234AE1_Analog Digital Iop Sim Switch
    """

    def __init__(self, lines: List[str]) -> None:
        self._lines = list(lines)

    @classmethod
    def from_file(cls, path: Union[str, Path]) -> "SosLib":
        with open(path, encoding="utf-8") as f:
            return cls(f.readlines())

    @classmethod
    def new(cls) -> "SosLib":
        return cls([])

    def write(self, path: Union[str, Path]) -> None:
        with open(path, "w", encoding="utf-8") as f:
            f.writelines(self._lines)

    def add_define(self, lib_name: str) -> bool:
        define_line = f"DEFINE {lib_name} {lib_name}\n"
        if define_line in self._lines:
            return False
        self._lines.append(define_line)
        return True

    def remove_define(self, lib_name: str) -> bool:
        define_prefix = f"DEFINE {lib_name} "
        for i, line in enumerate(self._lines):
            if line.startswith(define_prefix) or line.strip() == f"DEFINE {lib_name} {lib_name}":
                del self._lines[i]
                return True
        return False

    def all_libs(self) -> List[str]:
        libs: List[str] = []
        for line in self._lines:
            if line.startswith("DEFINE "):
                parts = line.strip().split()
                if len(parts) >= 2:
                    libs.append(parts[1])
        return libs


class LibraryConfigLib:
    """Structured helper for project COMBINE blocks in library_config.lib."""

    def __init__(self, lines: List[str]) -> None:
        self._lines = list(lines)

    @classmethod
    def from_file(cls, path: Union[str, Path]) -> "LibraryConfigLib":
        with open(path, encoding="utf-8") as f:
            return cls(f.readlines())

    def write(self, path: Union[str, Path]) -> None:
        with open(path, "w", encoding="utf-8") as f:
            f.writelines(self._lines)

    def upsert_combine(self, project_name: str, lib_names: List[str]) -> bool:
        define_line = f"DEFINE {project_name} {project_name}"
        assign_line = f"ASSIGN {project_name} COMBINE {' '.join(lib_names)}"

        changed = False
        define_idx = None
        assign_idx = None
        for i, line in enumerate(self._lines):
            stripped = line.strip()
            if stripped == define_line:
                define_idx = i
            elif stripped.startswith(f"ASSIGN {project_name} COMBINE"):
                assign_idx = i

        if define_idx is None:
            if self._lines and self._lines[-1].strip():
                self._lines.append("\n")
            self._lines.append(define_line + "\n")
            changed = True
        if assign_idx is None:
            self._lines.append(assign_line + "\n")
            changed = True
        elif self._lines[assign_idx].strip() != assign_line:
            self._lines[assign_idx] = assign_line + "\n"
            changed = True

        return changed


def propagate_include(work_libs_root: Union[str, Path],
                      user_list: List[str],
                      include_line: str,
                      anchor: str = "INCLUDE ./pdk.lib",
                      dry_run: bool = False,
                      run_user: Optional[str] = None) -> Dict[str, str]:
    """
    Apply add_include to every designer's CDS_workspace/cds.lib.

    Only iterates the provided user_list (caller should include run_user).

    Returns dict {username: "added"|"already_present"|"not_found"}.
    """
    result: Dict[str, str] = {}

    for user in user_list:
        cds_path = Path(work_libs_root) / user / "workspace" / "CDS_workspace" / "cds.lib"
        if not cds_path.exists():
            result[user] = "not_found"
            continue

        lib = CdsLib.from_file(cds_path)
        if lib.has_include(include_line):
            result[user] = "already_present"
        else:
            if not dry_run:
                lib.add_include(include_line, anchor=anchor)
                if run_user and user != run_user:
                    fd, tmp_path = tempfile.mkstemp(
                        suffix=".cds.lib",
                        prefix=f"wm_{user}_",
                    )
                    os.close(fd)
                    try:
                        lib.write(tmp_path)
                        os.chmod(tmp_path, 0o644)
                        proc = subprocess.run(
                            ["sudo", "-u", user, "install", "-m", "644",
                             tmp_path, str(cds_path)],
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,
                            universal_newlines=True,
                        )
                        if proc.returncode != 0:
                            raise PermissionError(
                                f"sudo install failed for {cds_path}: "
                                f"{proc.stderr.strip()}"
                            )
                    finally:
                        try:
                            os.unlink(tmp_path)
                        except OSError:
                            pass
                else:
                    lib.write(cds_path)
            result[user] = "added"

    return result


# ============================================================================
# Smoke test  (python -m core.lib_config)
# ============================================================================

if __name__ == "__main__":
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "cds.lib"
        p.write_text("# cds.lib\nINCLUDE ./pdk.lib\nINCLUDE ./waferID_sos.lib\n")

        lib = CdsLib.from_file(p)
        assert lib.has_include("INCLUDE ./pdk.lib")
        assert not lib.has_include("INCLUDE ./S1234_a_E1_sos.lib")

        lib.add_include("INCLUDE ./S1234_a_E1_sos.lib",
                        anchor="INCLUDE ./pdk.lib", before=True)
        assert lib.has_include("INCLUDE ./S1234_a_E1_sos.lib")
        lib.write(p)

        lib2 = CdsLib.from_file(p)
        lines = lib2.all_includes()
        idx_new = lines.index("INCLUDE ./S1234_a_E1_sos.lib")
        idx_pdk = lines.index("INCLUDE ./pdk.lib")
        assert idx_new < idx_pdk, "new include must appear before pdk.lib"

        # Idempotent
        assert lib2.add_include("INCLUDE ./S1234_a_E1_sos.lib") is False

    print("All checks passed. [OK]")
