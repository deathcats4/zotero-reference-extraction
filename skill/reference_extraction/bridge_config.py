"""Discover the namespace used by the installed Zotero Reference daemon."""

from __future__ import annotations

import json
import os
import pathlib
import re
from typing import Iterable


DEFAULT_PROJECT_ID = "zotero-reference"
PREF_NAME = "extensions.actionsTags.rules.codex_reference_queue_daemon"
PREF_RE = re.compile(
    rf'user_pref\("{re.escape(PREF_NAME)}",\s*("(?:\\.|[^"\\])*")\);'
)
PROJECT_RE = re.compile(r'const\s+PROJECT_ID\s*=\s*["\']([^"\']+)["\']')


def _candidate_profile_roots() -> Iterable[pathlib.Path]:
    explicit = os.environ.get("ZOTERO_PROFILE_DIR", "").strip()
    if explicit:
        yield pathlib.Path(explicit)

    appdata = os.environ.get("APPDATA", "").strip()
    if appdata:
        yield pathlib.Path(appdata) / "Zotero" / "Zotero" / "Profiles"

    home = pathlib.Path.home()
    yield home / "Library" / "Application Support" / "Zotero" / "Profiles"
    yield home / ".zotero" / "zotero"


def candidate_prefs_files() -> list[pathlib.Path]:
    found: dict[pathlib.Path, None] = {}
    for root in _candidate_profile_roots():
        if root.is_file() and root.name == "prefs.js":
            found[root.resolve()] = None
        elif root.is_dir() and (root / "prefs.js").is_file():
            found[(root / "prefs.js").resolve()] = None
        elif root.is_dir():
            for path in root.glob("*/prefs.js"):
                found[path.resolve()] = None
    return sorted(found, key=lambda path: path.stat().st_mtime, reverse=True)


def project_id_from_prefs(path: pathlib.Path) -> str | None:
    text = path.read_text(encoding="utf-8", errors="replace")
    match = PREF_RE.search(text)
    if not match:
        return None
    try:
        rule_text = json.loads(match.group(1))
        rule = json.loads(rule_text)
    except (json.JSONDecodeError, TypeError):
        return None
    if not rule.get("enabled", True):
        return None
    project = PROJECT_RE.search(str(rule.get("data", "")))
    return project.group(1).strip() if project else None


def installed_project_ids() -> list[tuple[str, pathlib.Path]]:
    return [
        (project_id, path)
        for path in candidate_prefs_files()
        if (project_id := project_id_from_prefs(path))
    ]


def resolve_project_id(requested: str | None = None) -> str:
    explicit = (requested or os.environ.get("ZOTERO_REFERENCE_PROJECT_ID", "")).strip()
    installed = installed_project_ids()
    installed_ids = list(dict.fromkeys(project_id for project_id, _path in installed))

    if explicit:
        if installed_ids and explicit not in installed_ids:
            raise ValueError(
                f"Reference daemon namespace mismatch: requested '{explicit}', "
                f"installed {installed_ids}. Reinstall the bridge or use the installed namespace."
            )
        return explicit
    if len(installed_ids) == 1:
        return installed_ids[0]
    if len(installed_ids) > 1:
        raise ValueError(
            f"Multiple Zotero Reference daemon namespaces found: {installed_ids}. "
            "Pass --project-id explicitly."
        )
    return DEFAULT_PROJECT_ID
