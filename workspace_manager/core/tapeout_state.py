#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File Name: core/tapeout_state.py
# Author:    hang.shi
# Time:      2026-05-29
# Version:   V1.2
# Description: Workspace state helpers for project numbering and _Tapeout_Env_File rendering
#              V1.1: drop `from __future__ import annotations` for Python 3.6 (sh05 system python)
#              V1.2: add remove_project_record for delete workflows
"""
workspace_manager.core.tapeout_state
====================================
Shared helpers for:

- machine-readable workspace state kept in ``project_context.yaml``
- human-readable ``00_Tapeout_File/02_Tapeout_History/_Tapeout_Env_File``
- auto-allocation of the next project number in Add Project UI
"""


import os
import re
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


_RE_TAPEOUT_DIR = re.compile(r"^(\d+)_.*_Tapeout_Lib$")
_RE_TAPEOUT_NAME = re.compile(r"^(\d+)_(.+)_Tapeout_Lib$")


def ensure_workspace_state(context: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Return a normalized mutable workspace-state dictionary."""
    data = deepcopy(context or {})
    data["version"] = max(int(data.get("version", 1) or 1), 2)
    data.setdefault("created_at", "")
    data.setdefault("updated_at", "")
    data.setdefault("wafer_id", "")
    data.setdefault("foundry", "")
    data.setdefault("process", "")
    data.setdefault("tapeout_type", "")
    data.setdefault("analog_ip_version", "")
    data.setdefault("project_directory", "")
    data.setdefault("projects", [])
    data.setdefault("workspace_users", {})
    data.setdefault("sos", {})

    ws_users = data["workspace_users"]
    ws_users.setdefault("fixed", [])
    ws_users.setdefault("selected", [])
    ws_users.setdefault("effective", [])

    if not isinstance(data["projects"], list):
        data["projects"] = []

    return data


def unique_usernames(values: Iterable[str]) -> List[str]:
    """Deduplicate usernames while preserving first-seen order."""
    result: List[str] = []
    seen = set()
    for value in values:
        name = str(value or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        result.append(name)
    return result


def _scan_existing_numbers(cds_ws_dir: Optional[str]) -> List[str]:
    if not cds_ws_dir or not os.path.isdir(cds_ws_dir):
        return []
    numbers: List[str] = []
    for entry in os.scandir(cds_ws_dir):
        if not entry.is_dir():
            continue
        match = _RE_TAPEOUT_DIR.match(entry.name)
        if match:
            numbers.append(match.group(1))
    return numbers


def next_project_number(context: Optional[Dict[str, Any]],
                        cds_ws_dir: Optional[str] = None) -> str:
    """Return the next sequential project number, zero-padded."""
    data = ensure_workspace_state(context)
    seen_numbers: List[str] = []

    for record in data.get("projects", []):
        num = str(record.get("number", "")).strip()
        if num.isdigit():
            seen_numbers.append(num)

    seen_numbers.extend(_scan_existing_numbers(cds_ws_dir))
    if not seen_numbers:
        return "01"

    width = max(2, max(len(item) for item in seen_numbers))
    next_num = max(int(item) for item in seen_numbers) + 1
    return str(next_num).zfill(width)


def parse_pdk_defines(cds_ws_dir: str) -> List[Dict[str, str]]:
    """Return active DEFINE entries from pdk.lib for display."""
    pdk_lib = Path(cds_ws_dir) / "pdk.lib"
    if not pdk_lib.exists():
        return []

    entries: List[Dict[str, str]] = []
    with open(pdk_lib, encoding="utf-8", errors="replace") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or line.startswith(";"):
                continue
            if not line.startswith("DEFINE "):
                continue
            parts = line.split(None, 2)
            if len(parts) < 3:
                continue
            entries.append({"name": parts[1], "path": parts[2]})
    return entries


def infer_projects_from_workspace(cds_ws_dir: str) -> List[Dict[str, Any]]:
    """Best-effort reconstruction of project records from an existing workspace."""
    root = Path(cds_ws_dir)
    if not root.is_dir():
        return []

    sos_records: Dict[str, Dict[str, Any]] = {}
    for path in root.glob("*_sos.lib"):
        stem = path.name[:-8]   # strip _sos.lib
        parts = stem.split("_")
        if not parts:
            continue
        project = parts[0]
        die = parts[1].upper() if len(parts) >= 2 else ""
        version = parts[2] if len(parts) >= 3 else ""
        prefix = f"{project}{die}{version}"
        libs: List[str] = []
        with open(path, encoding="utf-8", errors="replace") as f:
            for raw in f:
                line = raw.strip()
                if not line.startswith("DEFINE "):
                    continue
                fields = line.split()
                if len(fields) >= 2:
                    libs.append(fields[1])
        sos_records[prefix] = {
            "project": project,
            "die": die,
            "version": version,
            "libraries": libs,
            "functions": [
                item.split("_", 1)[1]
                for item in libs if "_" in item
            ],
            "function_preset": " ".join(
                item.split("_", 1)[1] for item in libs if "_" in item
            ) or "None",
            "sos_lib_file": path.name,
        }

    records: List[Dict[str, Any]] = []
    for entry in sorted(root.iterdir(), key=lambda p: p.name):
        if not entry.is_dir():
            continue
        match = _RE_TAPEOUT_NAME.match(entry.name)
        if not match:
            continue
        number, prefix = match.groups()
        base = sos_records.get(prefix, {})
        records.append({
            "number": number,
            "project": base.get("project", prefix),
            "die": base.get("die", ""),
            "version": base.get("version", ""),
            "tapeout_lib_name": entry.name,
            "has_function_libs": bool(base.get("libraries", [])),
            "libraries": list(base.get("libraries", [])),
            "functions": list(base.get("functions", [])),
            "function_preset": base.get("function_preset", "None"),
            "sos_lib_file": base.get("sos_lib_file", ""),
            "designers": {"fixed": [], "selected": [], "effective": []},
            "created_at": "",
            "tapeout_type": "",
            "sos_acl": "",
        })

    return records


def project_record(number: str,
                   project: str,
                   die: str,
                   version: str,
                   tapeout_type: str,
                   sos_acl: str,
                   function_preset: str,
                   functions: List[str],
                   library_names: List[str],
                   sos_lib_file: str,
                   tapeout_lib_name: str,
                   fixed_users: List[str],
                   selected_users: List[str],
                   effective_users: List[str],
                   created_at: Optional[str] = None) -> Dict[str, Any]:
    """Build one normalized project record for workspace state."""
    has_function_libs = bool(library_names)
    return {
        "number": str(number).strip(),
        "project": str(project).strip(),
        "die": str(die).strip(),
        "version": str(version).strip(),
        "tapeout_type": str(tapeout_type).strip(),
        "sos_acl": str(sos_acl).strip(),
        "function_preset": str(function_preset or "None").strip() or "None",
        "has_function_libs": has_function_libs,
        "functions": list(functions),
        "libraries": list(library_names),
        "sos_lib_file": sos_lib_file if has_function_libs else "",
        "tapeout_lib_name": str(tapeout_lib_name).strip(),
        "designers": {
            "fixed": list(fixed_users),
            "selected": list(selected_users),
            "effective": list(effective_users),
        },
        "created_at": created_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def remove_project_record(context: Dict[str, Any],
                          number: str, project: str,
                          die: str, version: str) -> Dict[str, Any]:
    """Remove a project record by number/project/die/version."""
    data = ensure_workspace_state(context)
    key = (number.strip(), project.strip(), die.strip(), version.strip())
    data["projects"] = [
        p for p in data["projects"]
        if (str(p.get("number", "")).strip(),
            str(p.get("project", "")).strip(),
            str(p.get("die", "")).strip(),
            str(p.get("version", "")).strip()) != key
    ]
    data["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return data


def upsert_project_record(context: Dict[str, Any],
                          record: Dict[str, Any]) -> Dict[str, Any]:
    """Insert or replace a project record by number/project/die/version."""
    data = ensure_workspace_state(context)
    projects = data["projects"]
    key = (
        str(record.get("number", "")).strip(),
        str(record.get("project", "")).strip(),
        str(record.get("die", "")).strip(),
        str(record.get("version", "")).strip(),
    )

    replaced = False
    for idx, existing in enumerate(projects):
        existing_key = (
            str(existing.get("number", "")).strip(),
            str(existing.get("project", "")).strip(),
            str(existing.get("die", "")).strip(),
            str(existing.get("version", "")).strip(),
        )
        if existing_key == key:
            projects[idx] = record
            replaced = True
            break

    if not replaced:
        projects.append(record)

    projects.sort(key=lambda item: int(str(item.get("number", "0")) or "0"))
    data["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return data


def update_workspace_users(context: Dict[str, Any],
                           fixed_users: List[str],
                           selected_users: List[str]) -> Dict[str, Any]:
    """Update fixed/selected/effective workspace user lists."""
    data = ensure_workspace_state(context)
    ws_users = data["workspace_users"]
    ws_users["fixed"] = unique_usernames(fixed_users)
    ws_users["selected"] = unique_usernames(selected_users)
    ws_users["effective"] = unique_usernames(ws_users["fixed"] + ws_users["selected"])
    data["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return data


def render_tapeout_env_file(context: Dict[str, Any],
                            cds_ws_dir: str) -> str:
    """Render the human-readable workspace snapshot file."""
    data = ensure_workspace_state(context)
    pdk_entries = parse_pdk_defines(cds_ws_dir)
    projects = data.get("projects", [])
    ws_users = data.get("workspace_users", {})
    next_num = next_project_number(data, cds_ws_dir)

    lines: List[str] = [
        "######################## Workspace Snapshot ########################",
        f"Updated At:             {data.get('updated_at') or data.get('created_at') or ''}",
        f"WaferID:                {data.get('wafer_id', '')}",
        f"Foundry Name:           {data.get('foundry', '')}",
        f"Process Name:           {data.get('process', '')}",
        f"Tapeout Type:           {data.get('tapeout_type', '')}",
        f"SOS Server:             {data.get('sos', {}).get('server_name', '')}",
        f"SOS Project:            {data.get('sos', {}).get('project_name', '')}",
        f"Project Directory:      {data.get('project_directory', '')}",
    ]

    analog_ip = str(data.get("analog_ip_version", "") or "").strip()
    if analog_ip:
        lines.append(f"Analog IP Version:      {analog_ip}")

    lines.extend([
        "",
        "######################## Active PDK Libraries ######################",
    ])
    if pdk_entries:
        for entry in pdk_entries:
            lines.append(f"- {entry['name']}: {entry['path']}")
    else:
        lines.append("- (no active DEFINE entries found in pdk.lib)")

    lines.extend([
        "",
        "######################## Default Workspace Users ###################",
    ])
    fixed_users = ws_users.get("fixed", [])
    if fixed_users:
        for user in fixed_users:
            lines.append(f"- {user}")
    else:
        lines.append("- (none)")

    lines.extend([
        "",
        "######################## Project Index #############################",
        f"Next Number:            {next_num}",
    ])
    if projects:
        lines.append("No.  Project  Die  Ver  Mode      ACL    Functions")
        lines.append("---- -------- ---- ---- --------- ------ ------------------------------")
        for item in projects:
            functions = ", ".join(item.get("functions", [])) or "None"
            mode = "libs" if item.get("has_function_libs") else "none"
            lines.append(
                f"{str(item.get('number', '')):>4} "
                f"{str(item.get('project', '')):<8} "
                f"{str(item.get('die', '')):<4} "
                f"{str(item.get('version', '')):<4} "
                f"{mode:<9} "
                f"{str(item.get('sos_acl', '')):<6} "
                f"{functions}"
            )
    else:
        lines.append("(no project records yet)")

    lines.extend([
        "",
        "######################## Project Details ###########################",
    ])
    if projects:
        for item in projects:
            designers = item.get("designers", {})
            libs = item.get("libraries", [])
            lines.extend([
                f"[{item.get('number', '')}] {item.get('project', '')} / "
                f"{item.get('die', '')} / {item.get('version', '')}",
                f"Created At:             {item.get('created_at', '')}",
                f"Library Mode:           {'Create function libs' if item.get('has_function_libs') else 'None'}",
                f"Function Preset:        {item.get('function_preset', 'None')}",
                f"Tapeout Library:        {item.get('tapeout_lib_name', '')}",
                f"SOS Lib File:           {item.get('sos_lib_file', '') or '(not created)'}",
                f"Function Libraries:     {', '.join(libs) if libs else '(not created)'}",
                f"Fixed Users:            {', '.join(designers.get('fixed', [])) or '(none)'}",
                f"Selected Users:         {', '.join(designers.get('selected', [])) or '(none)'}",
                f"Effective Users:        {', '.join(designers.get('effective', [])) or '(none)'}",
                "",
            ])
    else:
        lines.append("(no project records yet)")

    return "\n".join(lines).rstrip() + "\n"
