"""
workspace_manager.core.sosd_config
====================================
Structural in-memory parser and writer for ``sosd.cfg``.

The sosd.cfg format is a custom Cliosoft format — not YAML/TOML.
This module replaces all sed-based sosd.cfg manipulation.

Format notes:
  - Line comments: ``-- this is a comment``
  - Disabled lines: ``// REFERENCE_PROJECT ...`` (double-slash prefix)
  - Key-value: ``ADMIN cad.admin;`` (terminated by semicolon)
  - Blocks: ``GROUP digital { MEMBER user1, user2; ACL { ... } }``
  - Blocks can be nested: ACL inside GROUP
  - All active directives have a semicolon terminator
  - Preserve all comments verbatim — do not discard them on write
"""


import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union


class SosdConfig:
    """In-memory representation of a sosd.cfg file."""

    def __init__(self) -> None:
        self._lines: List[str] = []

    @classmethod
    def from_file(cls, path: Union[str, Path]) -> "SosdConfig":
        cfg = cls()
        with open(path, encoding="utf-8") as f:
            cfg._lines = f.readlines()
        return cfg

    def write(self, path: Union[str, Path]) -> None:
        with open(path, "w", encoding="utf-8") as f:
            f.writelines(self._lines)

    # ------------------------------------------------------------------
    # Query
    # ------------------------------------------------------------------

    def has_group(self, group_name: str) -> bool:
        return self._find_group_block(group_name) is not None

    def get_all_groups(self) -> List[str]:
        names: List[str] = []
        for line in self._lines:
            m = re.match(r"^\s*GROUP\s+(\S+)\s*\{", line)
            if m:
                names.append(m.group(1))
        return names

    def get_members(self, group_name: str) -> List[str]:
        block = self._find_group_block(group_name)
        if block is None:
            return []
        start, end = block
        for i in range(start, end + 1):
            members = self._parse_member_line(self._lines[i])
            if members is not None:
                return members
        return []

    def has_user(self, username: str) -> bool:
        return self._find_user_block(username) is not None

    # ------------------------------------------------------------------
    # Mutation
    # ------------------------------------------------------------------

    def add_group(self, group_name: str, members: List[str],
                  acl: Optional[Dict[str, str]] = None) -> None:
        if self.has_group(group_name):
            return

        member_str = ", ".join(members)
        block_lines: List[str] = [
            f"GROUP {group_name} {{\n",
            f"    MEMBER {member_str};\n",
        ]

        if acl is not None:
            block_lines.append("    ACL {\n")
            block_lines.append(f"        READ        {acl.get('read', 'world')};\n")
            block_lines.append(f"        WRITE       {acl.get('write', 'group')};\n")
            block_lines.append("        MODIFY_ACL  yes;\n")
            block_lines.append("    }\n")

        block_lines.append("}\n")

        insert_idx = self._find_first_user_block()
        for i, line in enumerate(block_lines):
            self._lines.insert(insert_idx + i, line)

    def remove_group(self, group_name: str) -> bool:
        block = self._find_group_block(group_name)
        if block is None:
            return False
        start, end = block
        del self._lines[start:end + 1]
        return True

    def add_member_to_group(self, group_name: str, username: str) -> bool:
        block = self._find_group_block(group_name)
        if block is None:
            return False
        start, end = block
        for i in range(start, end + 1):
            members = self._parse_member_line(self._lines[i])
            if members is not None:
                if username in members:
                    return True  # already present
                members.append(username)
                new_line = re.sub(
                    r"(MEMBER\s+).*?(;)",
                    f"MEMBER {', '.join(members)};",
                    self._lines[i],
                )
                self._lines[i] = new_line
                return True
        return False

    def remove_member_from_group(self, group_name: str, username: str) -> bool:
        block = self._find_group_block(group_name)
        if block is None:
            return False
        start, end = block
        for i in range(start, end + 1):
            members = self._parse_member_line(self._lines[i])
            if members is not None and username in members:
                members.remove(username)
                if members:
                    new_line = re.sub(
                        r"(MEMBER\s+).*?(;)",
                        f"MEMBER {', '.join(members)};",
                        self._lines[i],
                    )
                    self._lines[i] = new_line
                else:
                    self._lines[i] = re.sub(
                        r"MEMBER\s*.*?;", "MEMBER ;", self._lines[i]
                    )
                return True
        return False

    def add_user(self, username: str, populate: str = ".") -> bool:
        if self.has_user(username):
            return False
        block_lines = [
            f"USER {username} {{\n",
            f'    POPULATE "{populate}";\n',
            "}\n",
        ]
        insert_idx = self._find_end_of_user_blocks()
        for i, line in enumerate(block_lines):
            self._lines.insert(insert_idx + i, line)
        return True

    def set_reference_project(self, ref_project: str,
                              rso_default: str = "main",
                              modify: bool = True) -> None:
        # Check if active block already exists
        for i, line in enumerate(self._lines):
            if re.match(rf"^\s*REFERENCE_PROJECT\s+{re.escape(ref_project)}", line):
                return  # already active

        # Try to uncomment a disabled block
        for i, line in enumerate(self._lines):
            if re.match(
                rf"^\s*//\s*REFERENCE_PROJECT\s+{re.escape(ref_project)}", line
            ):
                # Find extent of the commented block
                j = i
                while j < len(self._lines):
                    self._lines[j] = self._lines[j].replace("//", "", 1)
                    if "}" in self._lines[j]:
                        break
                    j += 1
                return

        # Append new block
        block = [
            f"REFERENCE_PROJECT {ref_project} {{\n",
            "    RSO {\n",
            f'        DEFAULT "{rso_default}";\n',
            f"        MODIFY {'yes' if modify else 'no'};\n",
            "    }\n",
            "}\n",
        ]
        insert_idx = self._find_first_user_block()
        for i, line in enumerate(block):
            self._lines.insert(insert_idx + i, line)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _find_group_block(self, group_name: str) -> Optional[Tuple[int, int]]:
        for i, line in enumerate(self._lines):
            if re.match(rf"^\s*GROUP\s+{re.escape(group_name)}\s*\{{", line):
                end = self._find_block_end(i)
                if end is not None:
                    return (i, end)
        return None

    def _find_user_block(self, username: str) -> Optional[Tuple[int, int]]:
        for i, line in enumerate(self._lines):
            if re.match(rf"^\s*USER\s+{re.escape(username)}\s*\{{", line):
                end = self._find_block_end(i)
                if end is not None:
                    return (i, end)
        return None

    def _find_block_end(self, start: int) -> Optional[int]:
        depth = 0
        for i in range(start, len(self._lines)):
            depth += self._lines[i].count("{")
            depth -= self._lines[i].count("}")
            if depth == 0:
                return i
        return None

    def _find_first_user_block(self) -> int:
        for i, line in enumerate(self._lines):
            if re.match(r"^\s*USER\s+", line):
                return i
        return len(self._lines)

    def _find_end_of_user_blocks(self) -> int:
        first = self._find_first_user_block()
        if first == len(self._lines):
            return len(self._lines)

        i = first
        while i < len(self._lines):
            if not re.match(r"^\s*USER\s+", self._lines[i]):
                break
            end = self._find_block_end(i)
            if end is None:
                break
            i = end + 1
        return i

    def _parse_member_line(self, line: str) -> Optional[List[str]]:
        m = re.match(r"\s*MEMBER\s+(.*?);", line)
        if m is None:
            return None
        raw = m.group(1).strip()
        if not raw:
            return []
        return [u.strip() for u in raw.split(",") if u.strip()]


# ============================================================================
# Smoke test  (python -m core.sosd_config)
# ============================================================================

if __name__ == "__main__":
    import shutil
    import tempfile
    from pathlib import Path

    template = Path("etc/sos_config/other_sosd.cfg")
    with tempfile.TemporaryDirectory() as d:
        dest = Path(d) / "sosd.cfg"
        shutil.copy(template, dest)

        cfg = SosdConfig.from_file(dest)
        assert not cfg.has_group("design_S1234")

        cfg.add_group(
            "design_S1234",
            members=["user01", "user02"],
            acl={"read": "world", "write": "group"},
        )
        assert cfg.has_group("design_S1234")
        assert "user01" in cfg.get_members("design_S1234")

        cfg.add_member_to_group("design_S1234", "user03")
        assert "user03" in cfg.get_members("design_S1234")

        cfg.write(dest)
        # Round-trip: reload and verify
        cfg2 = SosdConfig.from_file(dest)
        assert cfg2.has_group("design_S1234")
        assert set(cfg2.get_members("design_S1234")) == {"user01", "user02", "user03"}

    print("All checks passed. [OK]")
