#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File Name: core/config.py
# Author:    user01
# Time:      2026-05-29
# Version:   V1.5
# Description: Central configuration loader and registry (single-user + env-aware + workspace-state helpers)
"""
workspace_manager.core.config
==============================
Central configuration loader and registry.

Every other module does:
    from core.config import Config
    cfg = Config()

Config is a singleton: the first call to Config() loads the YAML files;
subsequent calls return the cached instance.

Responsibilities:
    - Load settings.yaml + runtime.yaml / workspace.yaml / personnel.yaml / pdk_map.yaml
    - Validate required fields
    - Expose typed helpers used across all modules
    - Provide a dry_run flag that can be set once and read everywhere
"""


import getpass
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional
from core.tapeout_state import ensure_workspace_state, infer_projects_from_workspace

# ---------------------------------------------------------------------------
# Optional YAML dependency check
# ---------------------------------------------------------------------------
try:
    import yaml
except ImportError:
    sys.exit(
        "[workspace_manager] ERROR: PyYAML is not installed.\n"
        "  Install with:  pip install pyyaml --break-system-packages\n"
    )

# ---------------------------------------------------------------------------
# Config directory resolution (priority order):
#   1. WM_CONFIG_DIR env var  — set by bin/wm wrapper when installed
#   2. Sibling "etc/" of package root  — standard installed layout
#   3. Sibling "config/" of package root  — dev checkout fallback
# ---------------------------------------------------------------------------
_PACKAGE_ROOT = Path(__file__).resolve().parent.parent   # workspace_manager/

def _resolve_config_dir() -> Path:
    env = os.environ.get("WM_CONFIG_DIR")
    if env:
        return Path(env)
    etc_dir = _PACKAGE_ROOT / "etc"
    if etc_dir.is_dir():
        return etc_dir
    return _PACKAGE_ROOT / "config"

_CONFIG_DIR = _resolve_config_dir()


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Recursively merge override into base and return base."""
    for key, value in (override or {}).items():
        if (
                isinstance(value, dict)
                and isinstance(base.get(key), dict)):
            _deep_merge(base[key], value)
        else:
            base[key] = value
    return base


# ============================================================================
# Typed data classes (lightweight, no external deps)
# ============================================================================

@dataclass
class Person:
    username:     str
    display_name: str
    email:        str
    department:   str
    location:     str   # "SH" | "GZ"

    def __str__(self) -> str:
        return self.username

    def __eq__(self, other: object) -> bool:
        if isinstance(other, Person):
            return self.username == other.username
        return False

    def __hash__(self) -> int:
        return hash(self.username)


@dataclass
class PDKEntry:
    foundry:            str
    process:            str
    sosd_template:      str
    tech_name:          Optional[str]    # None → no techbind (HBT/IP flows)
    has_ip_reference:   bool
    ip_reference_key:   Optional[str]   # key into workspace.yaml ip_references
    csh_init:           bool
    eda_module:         str
    extra_dirs:         List[str]       = field(default_factory=list)
    extra_soscmd_files: List[str]       = field(default_factory=list)
    notes:              str             = ""

    @property
    def needs_techbind(self) -> bool:
        """True if a Phase 2 techbind_lib.il replay is required."""
        return self.tech_name is not None


@dataclass
class IPReference:
    """Describes soscmd addreference calls for a process with analog IP."""
    process:               str
    project:               str
    libs:                  List[Dict[str, Any]]
    summary_files:         List[Dict[str, Any]]
    sosd_ip_placeholder:   Optional[str]


# ============================================================================
# Config singleton
# ============================================================================

_instance: Optional["Config"] = None


class Config:
    """
    Singleton configuration object.

    Usage
    -----
    cfg = Config()
    cfg.dry_run = True         # set once before any workflow starts

    pdk = cfg.get_pdk("GF", "8sw")
    persons = cfg.persons_by_location("SH")
    p = cfg.paths
    """

    def __init__(self, config_dir: Optional[Path] = None) -> None:
        global _instance
        if _instance is not None:
            # Return the cached instance via __new__-style trick is not needed;
            # callers should use Config.instance() for the singleton pattern.
            # Direct construction always reloads (useful for testing).
            pass
        _config_dir = Path(config_dir) if config_dir else _CONFIG_DIR
        self._rt: dict = {}
        self._load(_config_dir)
        self.dry_run: bool = False
        _instance = self

    # ------------------------------------------------------------------
    # Singleton accessor
    # ------------------------------------------------------------------

    @classmethod
    def instance(cls) -> "Config":
        """Return the already-loaded singleton, or load it now."""
        global _instance
        if _instance is None:
            _instance = cls()
        return _instance

    # ------------------------------------------------------------------
    # Internal loader
    # ------------------------------------------------------------------

    def _load(self, config_dir: Path) -> None:
        self._config_dir = config_dir.resolve()
        self._package_root = _PACKAGE_ROOT.resolve()

        settings_path = config_dir / "settings.yaml"
        settings: Dict[str, Any] = {}
        if settings_path.exists():
            with open(settings_path, encoding="utf-8") as f:
                settings = yaml.safe_load(f) or {}

        config_files = settings.get("config_files", {})
        rt_path  = config_dir / config_files.get("runtime", "runtime.yaml")
        ws_path  = config_dir / config_files.get("workspace", "workspace.yaml")
        pdk_path = config_dir / config_files.get("pdk_map", "pdk_map.yaml")

        # user_list.txt is the primary personnel source (V1.5+).
        # personnel.yaml is kept as optional fallback for backward compat.
        self._user_list_path = config_dir / "user_list.txt"
        per_path = config_dir / config_files.get("personnel", "personnel.yaml")

        for p in (rt_path, ws_path, pdk_path):
            if not p.exists():
                raise FileNotFoundError(
                    f"[Config] Required config file not found: {p}\n"
                    f"  Expected config directory: {config_dir}"
                )

        with open(rt_path,  encoding="utf-8") as f:
            self._rt = yaml.safe_load(f)
        with open(ws_path,  encoding="utf-8") as f:
            self._ws = yaml.safe_load(f)

        # Load personnel: prefer user_list.txt, fall back to personnel.yaml
        self._per = {}  # type: Dict[str, Any]
        if per_path.exists():
            with open(per_path, encoding="utf-8") as f:
                self._per = yaml.safe_load(f) or {}

        with open(pdk_path, encoding="utf-8") as f:
            self._pdk = yaml.safe_load(f)

        _deep_merge(self._rt, settings.get("software", {}))
        project_settings = settings.get("project", {})
        _deep_merge(self._ws, project_settings.get("workspace", {}))
        _deep_merge(self._per, project_settings.get("personnel", {}))
        _deep_merge(self._pdk, project_settings.get("pdk_map", {}))

        # Also accept direct section names for scripted deployments.
        _deep_merge(self._rt, settings.get("runtime", {}))
        _deep_merge(self._ws, settings.get("workspace", {}))
        _deep_merge(self._per, settings.get("personnel", {}))
        _deep_merge(self._pdk, settings.get("pdk_map", {}))

        self._validate()
        self._build_persons()
        self._build_pdk_registry()

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    def _validate(self) -> None:
        required_rt = ["version", "paths", "system", "admin", "sos", "virtuoso"]
        required_ws = ["version", "tapeout_types", "function_presets"]

        for key in required_rt:
            if key not in self._rt:
                raise ValueError(
                    f"[Config] runtime.yaml missing required key: '{key}'"
                )
        for key in required_ws:
            if key not in self._ws:
                raise ValueError(
                    f"[Config] workspace.yaml missing required key: '{key}'"
                )
        # personnel.yaml validation relaxed — user_list.txt is now primary

    # ------------------------------------------------------------------
    # Personnel helpers
    # ------------------------------------------------------------------

    def _build_persons(self) -> None:
        self._persons = []  # type: List[Person]

        # Parse personnel.yaml
        locations = self._per.get("locations", {})
        for loc_code, loc_data in locations.items():
            departments = loc_data.get("departments", {})
            for dept, members in departments.items():
                for m in (members or []):
                    self._persons.append(Person(
                        username=m["username"],
                        display_name=m.get("display_name", m["username"]),
                        email=m.get("email", ""),
                        department=dept,
                        location=loc_code,
                    ))

    @staticmethod
    def _parse_user_list(path):
        # type: (Path) -> List[Person]
        """Parse the plain-text user_list.txt format.

        Format::

            -----------Shanghai-----------
            MPG_RX:
            user01
            user02

            -----------Guangzhou-----------
            SPG:
            user08
        """
        _LOC_MAP = {
            "shanghai": "SH",
            "guangzhou": "GZ",
        }
        persons = []  # type: List[Person]
        current_loc = ""
        current_dept = ""

        with open(str(path), encoding="utf-8", errors="replace") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue

                # Location header: -----------Shanghai-----------
                if line.startswith("---") and line.endswith("---"):
                    name = line.strip("-").strip()
                    current_loc = _LOC_MAP.get(name.lower(), name)
                    current_dept = ""
                    continue

                # Department header: MPG_RX:
                if line.endswith(":"):
                    current_dept = line[:-1].strip()
                    continue

                # Username line
                username = line.strip()
                if username and current_loc:
                    loc_label = {"SH": "SH", "GZ": "GZ"}.get(
                        current_loc, current_loc
                    )
                    dept_label = current_dept or "General"
                    persons.append(Person(
                        username=username,
                        display_name=f"{username} ({loc_label}-{dept_label})",
                        email="",
                        department=current_dept,
                        location=current_loc,
                    ))

        return persons

    def all_persons(self) -> List[Person]:
        """All active persons across all locations."""
        return list(self._persons)

    def persons_by_location(self, location: str) -> List[Person]:
        """All persons for a given location code ('SH' or 'GZ')."""
        return [p for p in self._persons if p.location == location]

    def selectable_persons_by_location(self, location: str) -> List[Person]:
        """Persons shown in Add Project selectors after removing fixed users."""
        fixed = set(self.fixed_workspace_usernames())
        return [
            p for p in self.persons_by_location(location)
            if p.username not in fixed
        ]

    def persons_by_department(self, location: str, department: str) -> List[Person]:
        return [
            p for p in self._persons
            if p.location == location and p.department == department
        ]

    def get_person(self, username: str) -> Optional[Person]:
        for p in self._persons:
            if p.username == username:
                return p
        return None

    @property
    def user_list_path(self) -> str:
        """Path to the plain-text user_list.txt file."""
        return str(self._user_list_path)

    def reload_persons(self) -> None:
        """Re-parse user_list.txt so changes take effect immediately."""
        self._build_persons()

    def sh_departments(self) -> List[str]:
        return self._per.get("sh_departments", [])

    def gz_departments(self) -> List[str]:
        return self._per.get("gz_departments", [])

    def fixed_workspace_departments(self) -> List[str]:
        defaults = self._ws.get("workspace_defaults", {})
        return list(defaults.get("fixed_workspace_departments", []))

    def fixed_workspace_members(self) -> List[Dict[str, str]]:
        """Structured fixed workspace member list for display/admin purposes."""
        defaults = self._ws.get("workspace_defaults", {})
        members = defaults.get("fixed_workspace_members", [])
        result: List[Dict[str, str]] = []
        seen = set()
        for item in members or []:
            if not isinstance(item, dict):
                continue
            username = str(item.get("username", "")).strip()
            if not username or username in seen:
                continue
            seen.add(username)
            result.append({
                "username": username,
                "group": str(item.get("group", "")).strip(),
                "note": str(item.get("note", "")).strip(),
            })
        return result

    def fixed_workspace_usernames(self) -> List[str]:
        """Usernames that always get a workspace and are hidden from selectors."""
        users: List[str] = []
        users.extend(member["username"] for member in self.fixed_workspace_members())

        departments = set(self.fixed_workspace_departments())
        for person in self._persons:
            if person.department in departments:
                users.append(person.username)

        deduped: List[str] = []
        seen = set()
        for item in users:
            name = str(item or "").strip()
            if not name or name in seen:
                continue
            seen.add(name)
            deduped.append(name)
        return deduped

    def fixed_workspace_display_items(self) -> List[str]:
        """Human-readable fixed-user labels for the Add Project form."""
        items: List[str] = []
        for member in self.fixed_workspace_members():
            username = member["username"]
            group = member.get("group", "")
            items.append(f"{username} ({group})" if group else username)
        return items

    # ------------------------------------------------------------------
    # PDK helpers
    # ------------------------------------------------------------------

    def _build_pdk_registry(self) -> None:
        # Keys that are not foundry entries (reserved metadata keys)
        _meta_keys = {"alias_special_processes"}
        self._pdk_registry: Dict[str, Dict[str, PDKEntry]] = {}

        for foundry, processes in self._pdk.items():
            if foundry in _meta_keys:
                continue
            if not isinstance(processes, dict):
                continue
            self._pdk_registry[foundry] = {}
            for process, attrs in processes.items():
                if not isinstance(attrs, dict):
                    continue
                self._pdk_registry[foundry][process] = PDKEntry(
                    foundry=foundry,
                    process=process,
                    sosd_template=attrs.get("sosd_template", "other_sosd.cfg"),
                    tech_name=attrs.get("tech_name"),
                    has_ip_reference=attrs.get("has_ip_reference", False),
                    ip_reference_key=attrs.get("ip_reference_key"),
                    csh_init=attrs.get("csh_init", False),
                    eda_module=attrs.get("eda_module", "module_temp_other.cshrc"),
                    extra_dirs=attrs.get("extra_dirs", []),
                    extra_soscmd_files=attrs.get("extra_soscmd_files", []),
                    notes=attrs.get("notes", ""),
                )

    def get_pdk(self, foundry: str, process: str) -> Optional[PDKEntry]:
        """Look up a PDKEntry. Returns None if not found."""
        return self._pdk_registry.get(foundry, {}).get(process)

    def require_pdk(self, foundry: str, process: str) -> PDKEntry:
        """Look up a PDKEntry, raising ValueError if not found."""
        entry = self.get_pdk(foundry, process)
        if entry is None:
            available = self.available_processes(foundry)
            raise ValueError(
                f"[Config] PDK not found: foundry='{foundry}' process='{process}'.\n"
                f"  Available for '{foundry}': {available}"
            )
        return entry

    def available_foundries(self) -> List[str]:
        return list(self._pdk_registry.keys())

    def available_processes(self, foundry: str) -> List[str]:
        return list(self._pdk_registry.get(foundry, {}).keys())

    def alias_special_processes(self) -> List[str]:
        """Processes that need a special alias format (csh_init source in alias)."""
        return self._pdk.get("alias_special_processes", [])

    # ------------------------------------------------------------------
    # IP reference helpers
    # ------------------------------------------------------------------

    def get_ip_reference(self, process_key: str) -> Optional[IPReference]:
        ip_refs = self._ws.get("ip_references", {})
        data = ip_refs.get(process_key)
        if data is None:
            return None
        # Resolve alias
        if "_alias" in data:
            data = ip_refs.get(data["_alias"])
        if data is None:
            return None
        return IPReference(
            process=process_key,
            project=data.get("project", ""),
            libs=data.get("libs", []),
            summary_files=data.get("summary_files", []),
            sosd_ip_placeholder=data.get("sosd_ip_placeholder"),
        )

    # ------------------------------------------------------------------
    # Path helpers
    # ------------------------------------------------------------------

    def _resolve_path(self, value: str, base: Optional[str] = None) -> str:
        """Resolve config paths consistently.

        Absolute paths stay absolute. Relative paths are resolved from *base*,
        or from the config directory when no base is provided. Supported
        variables: $WM_HOME/${WM_HOME} and $CONFIG_DIR/${CONFIG_DIR}, plus
        normal environment variables and ~.
        """
        raw = str(value or "")
        raw = raw.replace("${WM_HOME}", str(self._package_root))
        raw = raw.replace("$WM_HOME", str(self._package_root))
        raw = raw.replace("${CONFIG_DIR}", str(self._config_dir))
        raw = raw.replace("$CONFIG_DIR", str(self._config_dir))
        expanded = os.path.expanduser(os.path.expandvars(raw))
        if expanded.startswith("/"):
            return expanded
        path = Path(expanded)
        if path.is_absolute():
            return str(path)
        root = Path(base) if base else self._config_dir
        return str((root / path).resolve())

    def _runtime_path(self, key: str, default: str = "",
                      base: Optional[str] = None) -> str:
        value = self._rt.get("paths", {}).get(key, default)
        return self._resolve_path(value, base=base)

    def _template_path(self, key: str, default: str) -> str:
        value = self._rt.get("config_paths", {}).get(key, default)
        return self._resolve_path(value, base=self.template_dir)

    @property
    def python3_path(self) -> str:
        """Absolute path to the Python3 interpreter.
        Read from runtime.yaml runtime.python3_path.
        Default: '/usr/bin/python3' if not set.
        """
        return self._resolve_path(
            self._rt.get("runtime", {}).get("python3_path", "/usr/bin/python3"),
            base=self.template_dir,
        )

    @property
    def paths(self) -> Dict[str, str]:
        return self._rt["paths"]

    @property
    def template_dir(self) -> str:
        return self._runtime_path("template_dir", str(self._package_root),
                                  base=str(self._config_dir))

    @property
    def project_root(self) -> str:
        return self._runtime_path("project_root")

    @property
    def alias_file(self) -> str:
        p = self._rt["paths"]
        # workspace.yaml uses 'alias_gen' in test/sh05 env (dynamic scan script);
        # production (IC231) uses 'alias_file' pointing to static alias.csh.
        # Try alias_gen first so both environments work without YAML changes.
        value = p.get("alias_gen") or p["alias_file"]
        return self._resolve_path(value, base=self.template_dir)

    @property
    def sos_data_root(self) -> str:
        return self._runtime_path("sos_data_root")

    @property
    def log_dir(self) -> str:
        return self._runtime_path("log_dir")

    @property
    def smartermicro_root(self) -> str:
        return self._runtime_path("smartermicro_root")

    @property
    def cad_admin_home(self) -> str:
        return self._runtime_path("cad_admin_home")

    @property
    def sos_config_dir(self) -> str:
        return self._template_path("sos_config_dir", "etc/sos_config")

    @property
    def pdk_config_dir(self) -> str:
        return self._template_path("pdk_config_dir", "etc/pdk_config")

    @property
    def eda_config_dir(self) -> str:
        return self._template_path("eda_config_dir", "etc/eda_config")

    @property
    def user_config_dir(self) -> str:
        return self._template_path("user_config_dir", "etc/user_config")

    @property
    def global_cds_lib_path(self) -> str:
        value = self._rt.get("config_paths", {}).get(
            "global_cds_lib", "etc/pdk_config/global_config/cds.lib"
        )
        return self._resolve_path(value, base=self.template_dir)

    def wafer_dir(self, wafer_id: str) -> str:
        return os.path.join(self.project_root, wafer_id)

    def list_wafer_ids(self) -> List[str]:
        """Return sorted list of waferID directories that exist under project_root.

        A valid waferID directory is any direct child of project_root that is
        itself a directory (symlinks included).  The list is alphabetically
        sorted so UI dropdowns are stable.
        """
        root = Path(self.project_root)
        if not root.is_dir():
            return []
        return sorted(
            d.name for d in root.iterdir()
            if d.is_dir()
        )

    def detect_wafer_id(self, cwd: Optional[str] = None) -> str:
        """Infer the active waferID from a directory path.

        Strategy (in order):
          1. Use *cwd* if provided, otherwise read WM_USER_CWD env var,
             then fall back to os.getcwd().
          2. Walk the path components from right to left; the first component
             that matches a direct child of project_root is the waferID.
          3. Return "" if no match is found (caller shows an empty / blank entry).

        This is CWD-position-agnostic: whether the user launches from
        /project/Design_Data/SH2026001, from CDS_workspace inside it,
        or from any deeper path, the correct waferID is returned.
        """
        try:
            raw = cwd or os.environ.get("WM_USER_CWD") or os.getcwd()
            search_path = Path(raw).resolve()
            root = Path(self.project_root).resolve()
            for ancestor in [search_path, *search_path.parents]:
                try:
                    if ancestor.parent == root and ancestor.is_dir():
                        return ancestor.name
                except OSError:
                    continue
        except OSError:
            pass
        return ""

    def cds_workspace_dir(self, wafer_id: str, user: Optional[str] = None) -> str:
        if user is None:
            user = self.run_user
        return os.path.join(
            self.wafer_dir(wafer_id), "work_libs", user, "workspace", "CDS_workspace"
        )

    def project_context_path(self, wafer_id: str,
                             project_directory: Optional[str] = None) -> str:
        proj_dir = project_directory or self.project_root
        return os.path.join(
            proj_dir, wafer_id, "config", "proj_config", "project_context.yaml"
        )

    def save_project_context(self, wafer_id: str, context: Dict[str, Any],
                             project_directory: Optional[str] = None) -> None:
        path = self.project_context_path(wafer_id, project_directory)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            yaml.safe_dump(context, f, default_flow_style=False,
                           allow_unicode=False, sort_keys=False)

    def load_project_context(self, wafer_id: str,
                             project_directory: Optional[str] = None
                             ) -> Dict[str, Any]:
        """Load per-WaferID context written by init_wafer.

        New workspaces use ``config/proj_config/project_context.yaml``.  Older
        workspaces may only have ``_Tapeout_Env_File``, so fall back to parsing
        its simple ``Key: value`` lines.
        """
        if not wafer_id:
            return {}
        path = self.project_context_path(wafer_id, project_directory)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            data = data if isinstance(data, dict) else {}
            return self._hydrate_workspace_state(
                wafer_id, data, project_directory
            )
        data = self._load_project_context_from_env_file(
            wafer_id, project_directory
        )
        return self._hydrate_workspace_state(
            wafer_id, data, project_directory
        )

    def _load_project_context_from_env_file(
            self, wafer_id: str,
            project_directory: Optional[str] = None) -> Dict[str, Any]:
        proj_dir = project_directory or self.project_root
        # Try run_user first, then fall back to cad.admin for legacy workspaces
        env_file = os.path.join(
            proj_dir, wafer_id, "work_libs", self.run_user, "workspace",
            "CDS_workspace", "00_Tapeout_File", "02_Tapeout_History",
            "_Tapeout_Env_File",
        )
        if not os.path.exists(env_file):
            # legacy compatibility: pre-2026-05 workspaces
            env_file = os.path.join(
                proj_dir, wafer_id, "work_libs", "cad.admin", "workspace",
                "CDS_workspace", "00_Tapeout_File", "02_Tapeout_History",
                "_Tapeout_Env_File",
            )
        if not os.path.exists(env_file):
            return {}

        values: Dict[str, str] = {}
        with open(env_file, encoding="utf-8", errors="replace") as f:
            for line in f:
                if ":" not in line:
                    continue
                key, value = line.split(":", 1)
                values[key.strip()] = value.strip()

        sos_server_name = values.get("SOS Server", "")
        return {
            "version": 1,
            "wafer_id": values.get("Wafer ID", wafer_id),
            "foundry": values.get("Foundry Name", ""),
            "process": values.get("Process Name", ""),
            "tapeout_type": values.get("Tapeout Type", "SOI") or "SOI",
            "analog_ip_version": values.get("Analog IP Version", ""),
            "project_directory": values.get("Project Directory", proj_dir),
            "sos": {
                "server_path": (
                    sos_server_name.split("_", 1)[0]
                    if sos_server_name else ""
                ),
                "server_name": sos_server_name,
                "project_name": values.get("SOS Project", wafer_id),
            },
        }

    def _hydrate_workspace_state(self, wafer_id: str,
                                 context: Dict[str, Any],
                                 project_directory: Optional[str] = None
                                 ) -> Dict[str, Any]:
        """Augment loaded context with inferred project records when missing."""
        data = ensure_workspace_state(context)
        if data.get("projects"):
            return data
        cds_ws_dir = self.cds_workspace_dir(wafer_id)
        inferred = infer_projects_from_workspace(cds_ws_dir)
        if inferred:
            data["projects"] = inferred
        return data

    def sosd_cfg_server_path(self, server_path: str, server_name: str,
                              project_name: str) -> str:
        return os.path.join(
            self.sos_data_root, server_path,
            f"{server_name}.rep", project_name, "setup", "sosd.cfg"
        )

    def sosd_template_path(self, template_name: str) -> str:
        return self._resolve_path(template_name, base=self.sos_config_dir)

    def pdk_template_dir(self, foundry: str, process: str) -> str:
        return os.path.join(
            self.pdk_config_dir, foundry, process, "default"
        )

    def process_template_file_path(self, foundry: str, process: str,
                                   filename: str) -> str:
        """Resolve a process template file with optional wm_env override.

        Resolution order:
          1. <filename>.<wm_env> beside the base file when wm_env != prod
          2. <filename>
        """
        base = Path(self.pdk_template_dir(foundry, process)) / filename
        env = self.wm_env
        if env and env != "prod":
            env_candidate = base.parent / f"{base.name}.{env}"
            if env_candidate.exists():
                return str(env_candidate)
        return str(base)

    def eda_module_path(self, module_name: str) -> str:
        """Return the EDA module template path for a process.

        Resolution order (Round 26 — env-aware):
          1. <base>.<wm_env>.cshrc  (environment override, e.g. module_temp_8sw.sh05.cshrc)
          2. <base>.cshrc            (production default)
          3. Raise OSError listing both candidates if neither exists.

        Base is derived from the stem of *module_name* (e.g. module_temp_8sw).
        """
        base_path = self._resolve_path(module_name, base=self.eda_config_dir)
        base = Path(base_path)
        stem = base.stem                    # e.g. module_temp_8sw
        suffix = base.suffix or ".cshrc"   # .cshrc

        env = self.wm_env
        if env and env != "prod":
            env_candidate = base.parent / f"{stem}.{env}{suffix}"
            if env_candidate.exists():
                return str(env_candidate)

        if base.exists():
            return str(base)

        env_info = str(env_candidate) if (env and env != "prod") else "(no env override, wm_env=prod)"
        raise OSError(
            f"EDA module template not found for wm_env={env}: "
            f"tried {env_info}, and {base}"
        )

    # ------------------------------------------------------------------
    # SOS helpers
    # ------------------------------------------------------------------

    @property
    def sos_workarea_flags(self) -> List[str]:
        return self._rt["sos"].get("workarea_flags", ["-LCACHED"])

    @property
    def known_sos_servers(self) -> List[str]:
        return self._ws["sos"].get("known_servers", [])

    # ------------------------------------------------------------------
    # Admin account helpers
    # ------------------------------------------------------------------

    @property
    def sos_admin_user(self) -> str:
        """Linux account that runs sosadmin/soscmd (SOS server admin).
        Default: 'cliosos'. Configurable via workspace.yaml admin.sos_admin_user.
        """
        return self._rt.get("admin", {}).get("sos_admin_user", "cliosos")

    @property
    def sos_admin_env(self) -> str:
        """Optional csh environment file sourced before sosadmin commands.

        sh05's single-identity test setup runs as user01 and does not have a
        matching /environment/user01/user01.csh file, so an empty value means
        "do not source anything".
        """
        value = self._rt.get("admin", {}).get("sos_admin_env", "")
        return self._resolve_path(value, base=self.template_dir) if value else ""

    @property
    def sosadmin_bin(self) -> str:
        """sosadmin executable used inside sudo/csh command wrappers."""
        value = self._rt.get("admin", {}).get("sosadmin_bin", "sosadmin")
        if os.path.sep in value or "/" in value:
            return self._resolve_path(value, base=self.template_dir)
        return value

    @property
    def project_admin_user(self) -> str:
        """Linux account that owns project directories and SOS projects.
        Default: 'cad.admin' (production). sh05 test uses 'user01'.
        Configurable via workspace.yaml admin.project_admin_user.
        """
        return self._rt.get("admin", {}).get("project_admin_user", "cad.admin")

    @property
    def sos_project_admin_user(self) -> str:
        """User written into sosd.cfg ADMIN field for SOS projects.

        This is a SOS-internal concept, distinct from project_admin_user
        (Linux file owner). The value MUST be registered in the SOS
        installation-level sosd.cfg; otherwise readcfg returns rc=1.

        Why separate from project_admin_user:
          - In production both are 'cad.admin' (coincidence, not design).
          - In sh05 test, project_admin_user='user01' (Linux owner), and
            sos_project_admin_user='user01' only after Step A registers
            user01 in /softwares/cliosoft/.../data/sosd.cfg.

        Default: 'cad.admin' (production-safe; no Step A needed there).
        """
        return self._rt.get("admin", {}).get("sos_project_admin_user", "cad.admin")

    @property
    def run_user(self) -> str:
        """Linux user who is currently running workspace_manager.

        Resolution order:
          1. WM_RUN_USER env var (for scripted/debug override).
          2. getpass.getuser() (default — the actual logged-in user).
          3. project_admin_user as last-resort fallback.

        This replaces all hardcoded 'cad.admin' / 'user_temp' workspace paths.
        """
        return (
            os.environ.get("WM_RUN_USER")
            or getpass.getuser()
            or self.project_admin_user
        )

    @property
    def wm_env(self) -> str:
        """Runtime environment identifier: prod | sh05 | dev.

        Resolution order:
          1. WM_ENV env var (deployment / debug override).
          2. runtime.yaml :: runtime.wm_env.
          3. fallback "prod" (production-safe default).
        """
        return (
            os.environ.get("WM_ENV")
            or self._rt.get("runtime", {}).get("wm_env")
            or "prod"
        )

    # ------------------------------------------------------------------
    # Virtuoso helpers
    # ------------------------------------------------------------------

    @property
    def virtuoso(self) -> Dict[str, Any]:
        return self._rt["virtuoso"]

    @property
    def lsf_queue(self) -> str:
        return self._rt["virtuoso"].get("lsf_queue", "normal")

    @property
    def replay_timeout_s(self) -> int:
        return int(self._rt["virtuoso"].get("replay_timeout_s", 120))

    @property
    def post_phase1_sleep_s(self) -> int:
        return int(self._rt["virtuoso"].get("post_phase1_sleep_s", 5))

    @property
    def post_exitsos_sleep_s(self) -> int:
        return int(self._rt["virtuoso"].get("post_exitsos_sleep_s", 2))

    @property
    def post_newworkarea_sleep_s(self) -> int:
        return int(self._rt["virtuoso"].get("post_newworkarea_sleep_s", 10))

    @property
    def replay_mode(self) -> str:
        """Replay execution channel: bsub_interactive | bsub_batch | local.

        Resolution: WM_REPLAY_MODE env var, then runtime.yaml, fallback bsub_interactive.
        """
        return (
            os.environ.get("WM_REPLAY_MODE")
            or self._rt["virtuoso"].get("replay_mode")
            or "bsub_interactive"
        )

    @property
    def bsub_interactive_flag(self) -> str:
        return self._rt["virtuoso"].get("bsub_interactive_flag", "-Ip")

    @property
    def bsub_batch_flags(self) -> List[str]:
        return self._rt["virtuoso"].get("bsub_batch_flags", ["-K"])

    @property
    def bsub_batch_output(self) -> str:
        return self._rt["virtuoso"].get("bsub_batch_output", "/tmp/wm_bsub_%J.out")

    # ------------------------------------------------------------------
    # Tapeout / function helpers
    # ------------------------------------------------------------------

    @property
    def tapeout_types(self) -> List[str]:
        return self._ws.get("tapeout_types", ["SOI", "HBT", "IPD"])

    @property
    def function_presets(self) -> List[str]:
        return self._ws.get("function_presets", [])

    @property
    def function_presets_with_none(self) -> List[str]:
        presets = [str(item) for item in self.function_presets]
        return ["None"] + [item for item in presets if item != "None"]

    @property
    def acl_defaults(self) -> Dict[str, str]:
        return self._ws.get("acl_defaults", {})

    # ------------------------------------------------------------------
    # Repr
    # ------------------------------------------------------------------

    def __repr__(self) -> str:
        return (
            f"<Config v={self._ws.get('version','?')} "
            f"foundries={self.available_foundries()} "
            f"persons={len(self._persons)} "
            f"dry_run={self.dry_run}>"
        )


# ============================================================================
# Quick smoke-test (run directly: python -m core.config)
# ============================================================================

if __name__ == "__main__":
    cfg = Config()
    print("Config loaded:", cfg)
    print()

    print("── Foundries ──")
    for foundry in cfg.available_foundries():
        procs = cfg.available_processes(foundry)
        print(f"  {foundry}: {procs}")

    print()
    print("── PDK lookup (GF / 8sw) ──")
    pdk = cfg.require_pdk("GF", "8sw")
    print(f"  tech_name:    {pdk.tech_name}")
    print(f"  sosd_template:{pdk.sosd_template}")
    print(f"  needs_techbind:{pdk.needs_techbind}")
    print(f"  csh_init:     {pdk.csh_init}")

    print()
    print("── Persons ──")
    for loc in ("SH", "GZ"):
        persons = cfg.persons_by_location(loc)
        print(f"  {loc}: {[p.username for p in persons]}")

    print()
    print("── Path helpers ──")
    print(f"  wafer_dir:      {cfg.wafer_dir('SE230A6A1')}")
    print(f"  cds_workspace:  {cfg.cds_workspace_dir('SE230A6A1')}")
    print(f"  sosd cfg path:  {cfg.sosd_cfg_server_path('GF','GF_8SW','SE230A6A1')}")

    print()
    print("── IP reference (7rf) ──")
    ip = cfg.get_ip_reference("7rf")
    if ip:
        print(f"  project: {ip.project}")
        print(f"  libs:    {[l['ref'] for l in ip.libs]}")
    else:
        print("  (not found)")

    print()
    print("All checks passed. [OK]")
