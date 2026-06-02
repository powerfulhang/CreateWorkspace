"""
workspace_manager.ui.contracts
================================
Abstract base classes and data contracts for the GUI layer.

This is the **Gemini handoff point**. When this file is complete, hand it
(plus the completed workflows/) to Gemini with instructions to implement
the GUI using these interfaces.

Design philosophy:
  workflow → contracts ← GUI

Contracts are pure Python (no tkinter, no Qt, no yad).
Each abstract method must be implemented by the GUI layer.
"""


from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import List, Optional


# ============================================================================
# Data transfer objects (no UI logic, pure data)
# ============================================================================

@dataclass
class InitWaferFormData:
    """Data returned by the 'Create new WaferID workspace' form."""
    wafer_id: str
    foundry: str
    process: str
    sos_server_path: str
    sos_server_name: str
    sos_project_name: str
    tapeout_type: str           # "SOI" | "HBT" | "IPD"
    analog_ip_version: str = ""
    project_directory: str = "/project/Design_Data"


@dataclass
class AddProjectFormData:
    """Data returned by the 'Add project to WaferID' form."""
    wafer_id: str
    number: str
    project: str
    die: str
    version: str
    functions: List[str]        # selected function preset(s)
    foundry: str
    process: str
    sos_server_path: str
    sos_server_name: str
    sos_project_name: str
    tapeout_type: str
    sos_acl: str                # "owner" | "group"
    project_directory: str
    sh_persons: List[str]       # selected SH designer usernames
    gz_persons: List[str]       # selected GZ designer usernames
    create_lib_script: str = "create_lib.il"
    library_config_lib: str = "library_config.lib"


@dataclass
class WorkflowProgress:
    """Emitted by workflows during execution, consumed by IWorkflowMonitor."""
    step: int
    title: str
    msg: str
    level: str = "INFO"         # "INFO" | "WARN" | "ERROR" | "STEP"
    done: bool = False          # True on final record


# ============================================================================
# Abstract UI interfaces
# ============================================================================

class IPersonSelector(ABC):
    """
    UI widget for selecting designers by location.

    Gemini implementation: two-panel list with SH on left, GZ on right.
    Populated from Config.persons_by_location().
    """

    @abstractmethod
    def get_sh_persons(self) -> List[str]:
        """Return list of selected SH designer usernames."""

    @abstractmethod
    def get_gz_persons(self) -> List[str]:
        """Return list of selected GZ designer usernames."""

    @abstractmethod
    def set_persons(self, sh: List[str], gz: List[str]) -> None:
        """Pre-populate with these selections (used when re-opening)."""


class ISosServerSelector(ABC):
    """
    UI widget for SOS server + project selection.

    Gemini implementation: two dropdowns.
    Server list populated from sos_client.list_servers() at open time.
    Project field is free-text with optional autocomplete.
    """

    @abstractmethod
    def get_server_path(self) -> str:
        """Return the server path prefix (e.g. "GF")."""

    @abstractmethod
    def get_server_name(self) -> str:
        """Return the full server name (e.g. "GF_8SW")."""

    @abstractmethod
    def get_project_name(self) -> str:
        """Return the project name (e.g. "SE230A6A1")."""

    @abstractmethod
    def set_available_servers(self, servers: List[str]) -> None:
        """Populate the server dropdown."""


class IInitWaferForm(ABC):
    """
    Full form for creating a new WaferID workspace.

    Gemini implementation: modal dialog / full-screen form.
    Replaces the yad --form in create_workspace.sh.

    Fields:
      - SOS Server Path (dropdown: GF, AWSC, XMC, ...)
      - SOS Server Name (dropdown: populated from sosadmin list)
      - SOS Project Name (text field)
      - Foundry Name (dropdown: from Config.available_foundries())
      - Process Name (dropdown: from Config.available_processes(foundry))
      - Wafer ID (text field)
      - Tapeout Type (dropdown: SOI, HBT, IPD)
      - Analog IP Version (dropdown: populated from workspace.yaml or empty)
      - Project Directory (dropdown: /project/Design_Data, /project/smarterMicro_IP)
    """

    @abstractmethod
    def show(self) -> Optional[InitWaferFormData]:
        """
        Display the form. Returns filled InitWaferFormData on OK,
        or None if user cancelled.
        """

    @abstractmethod
    def set_sos_servers(self, servers: List[str]) -> None:
        """Pre-populate SOS server dropdown before showing."""

    @abstractmethod
    def set_foundry_options(self, foundries: List[str]) -> None:
        """Populate Foundry dropdown. Called at form open."""

    @abstractmethod
    def set_process_options(self, processes: List[str]) -> None:
        """
        Update Process dropdown when Foundry changes.
        The GUI triggers this by calling back to the presenter when the
        foundry selection changes:
            on_foundry_changed(foundry) -> presenter calls set_process_options(
                Config.available_processes(foundry))
        """


class IAddProjectForm(ABC):
    """
    Full form for adding a project to an existing WaferID workspace.

    Gemini implementation: modal dialog.
    Replaces the yad --form in add_additional_project.sh.

    Fields:
      - Number (auto-generated, e.g. "01")
      - Project Name (text, e.g. "S1234")
      - Die Name (text, e.g. "A")
      - Version Name (text, e.g. "E1")
      - Wafer context (read-only, auto-detected from CWD and
        config/proj_config/project_context.yaml)
      - Function List (single-select from Config.function_presets plus None)
      - SOS ACL (dropdown: owner, group)
      - SH/GZ Person multi-selector (IPersonSelector; fixed users removed)
    """

    @abstractmethod
    def show(self, defaults: Optional[AddProjectFormData] = None
             ) -> Optional[AddProjectFormData]:
        """
        Display the form with optional pre-filled defaults.
        Returns AddProjectFormData on OK, None on cancel.
        """

    @abstractmethod
    def set_sos_servers(self, servers: List[str]) -> None: ...

    @abstractmethod
    def set_function_presets(self, presets: List[str]) -> None: ...

    @abstractmethod
    def set_person_selector(self, selector: IPersonSelector) -> None: ...


class IWorkflowMonitor(ABC):
    """
    UI widget that displays real-time workflow progress.

    Gemini implementation: scrollable log panel with step indicators.
    The workflow calls update() after each sub-step.
    """

    @abstractmethod
    def update(self, progress: WorkflowProgress) -> None:
        """
        Called by the workflow to report progress.
        The UI should display step title, message, and level (colour-code by level).
        When progress.done is True, the run is complete — enable the Close button.
        """

    @abstractmethod
    def reset(self) -> None:
        """Clear all displayed output (called before a new run)."""
