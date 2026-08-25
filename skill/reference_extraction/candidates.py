"""候选 identity、跨种子合并和 occurrence 证据。"""

from __future__ import annotations

import re
from typing import Any

from .normalize import first_author, normalize_doi, normalize_identifier, normalize_title


def candidate_identity(candidate: dict[str, Any], parent_key: str) -> str:
    doi = normalize_doi(candidate.get("doi", ""))
    if doi:
        return f"doi:{doi}"
    arxiv = normalize_identifier(candidate.get("arxiv", ""))
    if arxiv:
        return f"arxiv:{arxiv}"
    title = normalize_title(candidate.get("title", ""))
    if title:
        year = re.search(r"\d{4}", str(candidate.get("year", "")))
        author = first_author(candidate.get("authors", ""))
        return "title:" + title + (f"|year:{year.group(0)}" if year else "") + (f"|author:{author}" if author else "")
    return f"unresolved:{parent_key}:{candidate.get('index', 0)}"


def _as_author_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value or "").strip()
    return [part.strip() for part in re.split(r";|\s+and\s+", text, flags=re.I) if part.strip()]


def merge_candidate(merged: dict[str, dict[str, Any]], candidate: dict[str, Any], parent: dict[str, Any], note: dict[str, Any]) -> None:
    parent_data = parent.get("data", {})
    parent_key = parent.get("key") or parent_data.get("key") or "unknown-seed"
    identity = candidate_identity(candidate, parent_key)
    occurrence = {
        "seedKey": parent_key,
        "seedTitle": parent_data.get("title", ""),
        "referenceIndex": int(candidate.get("index") or 0),
        "resultNoteKey": note.get("key"),
        "source": candidate.get("source") or "unknown",
    }
    if identity not in merged:
        merged[identity] = {
            **candidate,
            "identity": identity,
            "candidateId": identity,
            "authors": _as_author_list(candidate.get("authors", "")),
            "abstract": "",
            "crossrefTitle": "",
            "crossrefCitationCount": None,
            "occurrences": [occurrence],
        }
        return
    current = merged[identity]
    current["occurrences"].append(occurrence)
    if not isinstance(current.get("authors"), list):
        current["authors"] = _as_author_list(current.get("authors", ""))
    for field in ("title", "year", "doi", "arxiv", "isbn", "pmid", "cnki", "url", "localItemKey"):
        if not current.get(field) and candidate.get(field):
            current[field] = candidate[field]
    if not current.get("authors"):
        current["authors"] = _as_author_list(candidate.get("authors", ""))


def finalize_candidates(merged: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    candidates = list(merged.values())
    for candidate in candidates:
        candidate["sharedSeedCount"] = len({item["seedKey"] for item in candidate["occurrences"]})
    return candidates
