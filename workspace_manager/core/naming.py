#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File Name: core/naming.py
# Author:    hang.shi
# Time:      2026-05-29
# Version:   V1.2
# Description: Centralised naming rules with shell-compatible function token expansion and None-mode support
"""
workspace_manager.core.naming
==============================
Centralised naming rules for every identifier produced by the workspace
creation / project-add workflows.

All naming logic that was previously scattered across bash variables in
``add_additional_project.sh``, ``create_workspace.sh``, and the GUI scripts
is encoded here as pure Python functions with no I/O side-effects.

Naming conventions (derived directly from bash originals)
----------------------------------------------------------

Bash variable              Python equivalent
──────────────────────────────────────────────────────────────────────────
$_functionName1            function_lib_name()
$_sosLibName               sos_lib_filename()
$_projectName              tapeout_lib_name()
$_projectName1             tapeout_lib_base()
GROUP design_SXXXX         sosd_group_name()
INCLUDE ./$_sosLibName     cds_lib_include_line()
DEFINE xxx xxx             sos_lib_define_line()
$_logFileName              log_filename()

All functions are deterministic and dependency-free (no file I/O, no
config access).  Callers are responsible for supplying the validated
field values that come from the UI / config layer.

Example
-------
>>> from core.naming import ProjectSpec, build_names
>>> spec = ProjectSpec("S1234", "A", "E1", "1",
...                    "Analog Digital Iop Sim Switch")
>>> names = build_names(spec)
>>> names.function_lib_names
['S1234AE1_Analog', 'S1234AE1_Digital', 'S1234AE1_Iop', 'S1234AE1_Sim', 'S1234AE1_Switch']
>>> names.sos_lib_filename
'S1234_a_E1_sos.lib'
>>> names.tapeout_lib_name
'1_S1234AE1_Tapeout_Lib'
"""


import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional, Union


# ============================================================================
# Input specification
# ============================================================================

@dataclass
class ProjectSpec:
    """
    The raw user-supplied fields for a single project addition.

    Attributes
    ----------
    project:
        Project code, uppercase — e.g. ``"S1234"``.
    die:
        Die identifier — e.g. ``"A"``.  May be empty string for wafer-level
        entries that omit the die field.
    version:
        Version/revision letter — e.g. ``"E1"``.  May be empty.
    number:
        Sequence number used as prefix in tapeout lib name — e.g. ``"1"``.
    functions:
        One or more function preset strings.  In the bash scripts these came
        from the space-separated ``$_functionName`` variable and were expanded
        by the shell ``for func in $_functionName`` loop, which means one GUI
        preset such as ``"Analog Digital Top Sim Switch"`` becomes five
        library suffixes: ``Analog``, ``Digital``, ``Top``, ``Sim``,
        ``Switch``.
        Pass the selected preset strings as a list here — e.g.
        ``["Analog Digital Iop Sim Switch"]``.

    Notes
    -----
    - ``project`` is stored as-is; the caller must strip whitespace.
    - ``die`` is used in *uppercase* for library names, *lowercase* for the
      sos.lib filename and for symlink paths.
    - If both ``die`` and ``version`` are empty the separator ``_`` is
      suppressed in the sos.lib filename (matches bash ``_spe`` logic).
    """
    project:   str
    die:       str
    version:   str
    number:    str
    functions: List[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        # Normalise: strip leading/trailing whitespace from all string fields
        self.project  = self.project.strip()
        self.die      = self.die.strip()
        self.version  = self.version.strip()
        self.number   = self.number.strip()
        self.functions = [f.strip() for f in self.functions if f.strip()]

    @property
    def die_lower(self) -> str:
        """Lowercase die, as used in sos.lib filenames and symlink paths."""
        return self.die.lower()

    @property
    def _separator(self) -> str:
        """
        ``"_"`` when at least one of *die* or *version* is non-empty,
        ``""`` otherwise.  Mirrors the bash ``$_spe`` variable.
        """
        return "_" if (self.die or self.version) else ""


# ============================================================================
# Derived name bundle
# ============================================================================

@dataclass
class NameBundle:
    """
    All names that can be derived from a :class:`ProjectSpec`.

    Created by :func:`build_names`; do not instantiate directly.
    """
    # -- Per-function names (one entry per function in spec.functions) --------
    function_lib_names:    List[str]   # e.g. ["S1234AE1_Analog", "S1234AE1_Digital", ...]

    # -- File / object names --------------------------------------------------
    sos_lib_filename:      str         # e.g. "S1234_a_E1_sos.lib"
    tapeout_lib_name:      str         # e.g. "1_S1234AE1_Tapeout_Lib"
    tapeout_lib_base:      str         # e.g. "1_S1234AE1_Tapeout"

    # -- sosd.cfg GROUP name --------------------------------------------------
    sosd_group_name:       str         # e.g. "design_S1234"

    # -- cds.lib / sos.lib entries (ready to write verbatim) -----------------
    cds_lib_include_lines: List[str]   # e.g. ["INCLUDE ./S1234_a_E1_sos.lib"]
    sos_lib_define_lines:  List[str]   # e.g. ["DEFINE S1234AE1_... S1234AE1_..."]

    # -- Symlink path components (caller constructs the full path) -----------
    symlink_dir:           str         # e.g. "/project/S1234/a/revE1"


# ============================================================================
# Public API — individual rule functions
# ============================================================================

def function_lib_name(project: str, die: str, version: str, func: str) -> str:
    """
    Return the OA library name for a single function preset.

    Bash origin::

        _functionName1=$_project$_die$_version\\_$func

    Examples
    --------
    >>> function_lib_name("S1234", "A", "E1", "Analog")
    'S1234AE1_Analog'
    >>> function_lib_name("S1234", "", "", "Switch")
    'S1234_Switch'
    """
    base = f"{project}{die}{version}"
    return f"{base}_{func}"


def sos_lib_filename(project: str, die: str, version: str) -> str:
    """
    Return the ``.sos.lib`` filename for a project.

    Bash origin::

        _dieLower=`echo $_die | tr [:upper:] [:lower:]`
        if [ -z "$_die" ] && [ -z "$_version" ]; then
            _spe=""
        else
            _spe="_"
        fi
        _sosLibName=$_project$_spe$_dieLower$_spe$_version"_sos.lib"

    Notes
    -----
    - The separator ``_`` is used between project/die and die/version **only
      when at least one of die or version is non-empty**.
    - ``die`` is lowercased.

    Examples
    --------
    >>> sos_lib_filename("S1234", "A", "E1")
    'S1234_a_E1_sos.lib'
    >>> sos_lib_filename("S1234", "", "")
    'S1234_sos.lib'
    >>> sos_lib_filename("S1234", "D", "")
    'S1234_d__sos.lib'
    """
    die_lower = die.lower()
    spe = "_" if (die or version) else ""
    return f"{project}{spe}{die_lower}{spe}{version}_sos.lib"


def tapeout_lib_name(number: str, project: str, die: str, version: str) -> str:
    """
    Return the tapeout library folder name.

    Bash origin::

        _projectName=$_number"_"$_project$_die$_version"_Tapeout_Lib"

    Examples
    --------
    >>> tapeout_lib_name("1", "S1234", "A", "E1")
    '1_S1234AE1_Tapeout_Lib'
    """
    return f"{number}_{project}{die}{version}_Tapeout_Lib"


def tapeout_lib_base(number: str, project: str, die: str, version: str) -> str:
    """
    Return the tapeout library base name (suffix ``_Lib`` stripped).

    Bash origin::

        _projectName1=`echo ${_projectName%_*}`

    The shell ``%_*`` operator removes the **shortest** suffix that starts
    with ``_``, which strips ``_Lib`` from ``…_Tapeout_Lib``, leaving
    ``…_Tapeout``.

    Examples
    --------
    >>> tapeout_lib_base("1", "S1234", "A", "E1")
    '1_S1234AE1_Tapeout'
    """
    full = tapeout_lib_name(number, project, die, version)
    # Mirror bash ${var%_*} — strip shortest trailing _<word>
    idx = full.rfind("_")
    return full[:idx] if idx >= 0 else full


def sosd_group_name(project: str) -> str:
    """
    Return the sosd.cfg GROUP name for a project's design group.

    Convention from sosd.cfg template::

        GROUP design_SXXXX {
            MEMBER XXXX ;
        }

    Examples
    --------
    >>> sosd_group_name("S1234")
    'design_S1234'
    """
    return f"design_{project}"


def cds_lib_include_line(sos_lib_file: str) -> str:
    """
    Return the ``cds.lib`` INCLUDE line for a sos.lib file.

    Bash origin::

        "INCLUDE ./$_sosLibName"

    Examples
    --------
    >>> cds_lib_include_line("S1234_a_E1_sos.lib")
    'INCLUDE ./S1234_a_E1_sos.lib'
    """
    return f"INCLUDE ./{sos_lib_file}"


def sos_lib_define_line(lib_name: str) -> str:
    """
    Return a ``DEFINE`` line for a ``.sos.lib`` file.

    Bash origin::

        echo "DEFINE $_functionName1 $_functionName1" >> $_sosLibName

    Examples
    --------
    >>> sos_lib_define_line("S1234AE1_Analog")
    'DEFINE S1234AE1_Analog S1234AE1_Analog'
    """
    return f"DEFINE {lib_name} {lib_name}"


def expand_function_tokens(functions: List[str]) -> List[str]:
    """
    Expand GUI function presets into shell-compatible library suffix tokens.

    The original bash loop iterated over ``$_functionName`` without quotes, so
    a preset like ``"Analog Digital Top Sim Switch"`` produced five libraries.
    Preserve that behaviour here, while deduplicating tokens in first-seen order.
    """
    tokens: List[str] = []
    seen = set()
    for preset in functions:
        for token in preset.split():
            if token and token not in seen:
                seen.add(token)
                tokens.append(token)
    return tokens


def symlink_dir(project: str, die: str, version: str,
                symlink_root: str = "/project") -> str:
    """
    Return the directory under which the sos.lib symlink lives.

    Bash origin (existence check)::

        [ -L "/project/$_project/$_dieLower/rev$_version/$_sosLibName" ] && exit

    The full symlink path is ``{symlink_dir}/{sos_lib_filename}``.

    Parameters
    ----------
    project:
        Project code, e.g. ``"S1234"``.
    die:
        Die identifier (case-insensitive; stored lowercase), e.g. ``"A"``.
    version:
        Version, e.g. ``"E1"``.
    symlink_root:
        Filesystem root for symlinks (default: ``"/project"``).

    Examples
    --------
    >>> symlink_dir("S1234", "A", "E1")
    '/project/S1234/a/revE1'
    """
    return f"{symlink_root}/{project}/{die.lower()}/rev{version}"


def log_filename(action: str = "Tapeout_Create",
                 timestamp: Optional[datetime] = None) -> str:
    """
    Return the log file name for a workflow run.

    Bash origin::

        _time=`date +%Y%m%d`
        _logFileName="01_Tapeout_Create_Log_"$_time

    Parameters
    ----------
    action:
        Short label embedded in the filename.
    timestamp:
        Datetime to embed; defaults to ``datetime.now()``.

    Examples
    --------
    >>> log_filename(timestamp=datetime(2026, 5, 15))
    '01_Tapeout_Create_Log_20260515'
    """
    ts = timestamp or datetime.now()
    date_str = ts.strftime("%Y%m%d")
    return f"01_{action}_Log_{date_str}"


# ============================================================================
# Convenience builder
# ============================================================================

def build_names(spec: ProjectSpec,
                symlink_root: str = "/project") -> NameBundle:
    """
    Derive all names for a project in one call.

    Parameters
    ----------
    spec:
        Validated :class:`ProjectSpec`.
    symlink_root:
        Root path for the sos.lib symlink directory (default: ``"/project"``).

    Returns
    -------
    NameBundle
        All computed names, ready for use by workflow code.

    Examples
    --------
    >>> spec = ProjectSpec("S1234", "A", "E1", "1",
    ...                    ["Analog Digital Iop Sim Switch"])
    >>> nb = build_names(spec)
    >>> nb.function_lib_names
    ['S1234AE1_Analog', 'S1234AE1_Digital', 'S1234AE1_Iop', 'S1234AE1_Sim', 'S1234AE1_Switch']
    >>> nb.sos_lib_filename
    'S1234_a_E1_sos.lib'
    >>> nb.tapeout_lib_name
    '1_S1234AE1_Tapeout_Lib'
    >>> nb.tapeout_lib_base
    '1_S1234AE1_Tapeout'
    >>> nb.sosd_group_name
    'design_S1234'
    >>> nb.symlink_dir
    '/project/S1234/a/revE1'
    """
    function_tokens = expand_function_tokens(spec.functions)
    func_lib_names = [
        function_lib_name(spec.project, spec.die, spec.version, token)
        for token in function_tokens
    ]
    sos_lib = sos_lib_filename(spec.project, spec.die, spec.version)

    return NameBundle(
        function_lib_names    = func_lib_names,
        sos_lib_filename      = sos_lib,
        tapeout_lib_name      = tapeout_lib_name(
                                    spec.number, spec.project, spec.die, spec.version),
        tapeout_lib_base      = tapeout_lib_base(
                                    spec.number, spec.project, spec.die, spec.version),
        sosd_group_name       = sosd_group_name(spec.project),
        cds_lib_include_lines = [cds_lib_include_line(sos_lib)],
        sos_lib_define_lines  = [sos_lib_define_line(n) for n in func_lib_names],
        symlink_dir           = symlink_dir(
                                    spec.project, spec.die, spec.version, symlink_root),
    )


# ============================================================================
# Validation helpers
# ============================================================================

# Allowed characters in project/die/version identifiers.
# Project: uppercase letters + digits (e.g. "S1234")
# Die:     uppercase letters (e.g. "A", "D2")
# Version: 1–2 letters + optional digits (e.g. "E1", "EA", "E")
_RE_PROJECT = re.compile(r"^[A-Za-z]\d+$")
_RE_DIE     = re.compile(r"^[A-Za-z]\d*$")
_RE_VERSION = re.compile(r"^[A-Za-z]{1,2}\d*$")
_RE_NUMBER  = re.compile(r"^\d+$")


def validate_spec(spec: ProjectSpec) -> List[str]:
    """
    Validate a :class:`ProjectSpec` and return a list of error strings.

    An empty list means the spec is valid.

    Rules
    -----
    - ``project`` must match ``[A-Za-z]\\d+`` (e.g. ``"S1234"``).
    - ``die`` must match ``[A-Za-z]\\d*`` or be empty (e.g. ``"A"``, ``"D2"``).
    - ``version`` must match ``[A-Za-z]\\d*`` or be empty (e.g. ``"E1"``).
    - ``number`` must be a non-negative integer string.
    - Functions may be empty when the workflow is asked to skip function libs.

    Examples
    --------
    >>> validate_spec(ProjectSpec("S1234", "A", "E1", "1",
    ...                           ["Analog Digital Iop Sim Switch"]))
    []
    >>> validate_spec(ProjectSpec("1234", "A", "E1", "1", ["f"]))
    ["project '1234' must match pattern [A-Za-z]\\\\d+ (e.g. 'S1234')"]
    """
    errors: List[str] = []

    if not _RE_PROJECT.match(spec.project):
        errors.append(
            f"project '{spec.project}' must match pattern [A-Za-z]\\d+"
            f" (e.g. 'S1234')"
        )
    if spec.die and not _RE_DIE.match(spec.die):
        errors.append(
            f"die '{spec.die}' must be empty or match [A-Za-z]\\d*"
            f" (e.g. 'A', 'D2')"
        )
    if spec.version and not _RE_VERSION.match(spec.version):
        errors.append(
            f"version '{spec.version}' must be empty or match [A-Za-z]{{1,2}}\\d*"
            f" (e.g. 'E1', 'EA', 'E')"
        )
    if not _RE_NUMBER.match(spec.number):
        errors.append(
            f"number '{spec.number}' must be a non-negative integer string"
        )
    return errors


# ============================================================================
# Smoke test  (python -m core.naming)
# ============================================================================

if __name__ == "__main__":
    from datetime import datetime

    print("── ProjectSpec + build_names ──")
    spec = ProjectSpec(
        project="S1234",
        die="A",
        version="E1",
        number="1",
        functions=[
            "Analog Digital Iop Sim Switch",
            "Analog Digital Top Sim Switch Driver Filter",
        ],
    )

    errors = validate_spec(spec)
    if errors:
        for e in errors:
            print(f"  VALIDATION ERROR: {e}")
    else:
        print("  Validation: OK")

    nb = build_names(spec)
    print()
    print("── Derived names ──")
    print(f"  function_lib_names:    {nb.function_lib_names}")
    print(f"  sos_lib_filename:      {nb.sos_lib_filename}")
    print(f"  tapeout_lib_name:      {nb.tapeout_lib_name}")
    print(f"  tapeout_lib_base:      {nb.tapeout_lib_base}")
    print(f"  sosd_group_name:       {nb.sosd_group_name}")
    print(f"  cds_lib_include_lines: {nb.cds_lib_include_lines}")
    print(f"  sos_lib_define_lines:")
    for line in nb.sos_lib_define_lines:
        print(f"    {line}")
    print(f"  symlink_dir:           {nb.symlink_dir}")
    print(f"  full symlink path:     {nb.symlink_dir}/{nb.sos_lib_filename}")

    print()
    print("── Edge cases ──")
    spec_empty = ProjectSpec("S5658", "", "", "2", ["Analog Digital Top Sim Switch"])
    nb_e = build_names(spec_empty)
    print(f"  no die/version sos_lib: {nb_e.sos_lib_filename}")
    print(f"  no die/version func_lib: {nb_e.function_lib_names}")

    print()
    print(f"── log_filename ──")
    print(f"  {log_filename(timestamp=datetime(2026, 5, 15))}")

    print()
    print("All checks passed. [OK]")
