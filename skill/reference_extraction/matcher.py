"""保守、可解释的分级库内匹配。"""

from __future__ import annotations

import difflib
import re
from typing import Any

from .normalize import creator_last_names, first_author, normalize_doi, normalize_identifier, normalize_title


def _year(value: Any) -> str:
    match = re.search(r"\d{4}", str(value or ""))
    return match.group(0) if match else ""


def _candidate_identifiers(candidate: dict[str, Any]) -> dict[str, str]:
    source = candidate.get("identifiers") if isinstance(candidate.get("identifiers"), dict) else candidate
    return {
        "doi": normalize_doi(source.get("doi") or source.get("DOI") or ""),
        "arxiv": normalize_identifier(source.get("arxiv") or source.get("arXiv") or ""),
        "isbn": normalize_identifier(source.get("isbn") or source.get("ISBN") or ""),
        "pmid": normalize_identifier(source.get("pmid") or source.get("PMID") or ""),
    }


def _item_identifiers(item: dict[str, Any]) -> dict[str, str]:
    data = item.get("data", {})
    return {
        "doi": normalize_doi(data.get("DOI", "")),
        "arxiv": normalize_identifier(data.get("arXiv", "")),
        "isbn": normalize_identifier(data.get("ISBN", "")),
        "pmid": normalize_identifier(data.get("PMID", "")),
    }


def _item_summary(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "key": item.get("key"),
        "title": item.get("data", {}).get("title", ""),
        "year": item.get("data", {}).get("date", ""),
        "firstAuthors": sorted(creator_last_names(item.get("data", {})))[:3],
    }


def _filter_year_author(candidate: dict[str, Any], items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    candidate_year = _year(candidate.get("year"))
    candidate_author = first_author(candidate.get("authors", ""))
    result = []
    for item in items:
        data = item.get("data", {})
        same_year = not candidate_year or candidate_year in str(data.get("date", ""))
        authors = creator_last_names(data)
        same_author = not candidate_author or candidate_author in authors
        if same_year and same_author:
            result.append(item)
    return result


def _title_variant_matches(candidate: dict[str, Any], index: dict[str, Any]) -> list[dict[str, Any]]:
    """Find one conservative title-truncation match in the local library.

    This is intentionally narrower than fuzzy matching: the shorter normalized
    title must be a substantial prefix of the longer title, and author/year
    must still agree. It is meant for reference-list titles that omit a
    subtitle or geographic suffix, not for general bibliographic similarity.
    """
    title = normalize_title(candidate.get("title", ""))
    if len(title.split()) < 8:
        return []
    matches: list[dict[str, Any]] = []
    for library_title, items in index["byTitle"].items():
        if not library_title or library_title == title:
            continue
        shorter, longer = sorted((title, library_title), key=len)
        shorter_tokens = shorter.split()
        longer_tokens = longer.split()
        if len(shorter_tokens) < 8 or len(shorter_tokens) / max(len(longer_tokens), 1) < 0.75:
            continue
        if not longer.startswith(shorter):
            continue
        matches.extend(_filter_year_author(candidate, items))
    unique: dict[str, dict[str, Any]] = {}
    for item in matches:
        key = str(item.get("key") or "")
        if key:
            unique[key] = item
    return list(unique.values())


def library_match(candidate: dict[str, Any], index: dict[str, Any], fuzzy: bool = False) -> dict[str, Any]:
    matches: list[dict[str, Any]] = []
    method = "no_reliable_match"
    confidence = 0.0
    local_key = str(candidate.get("localItemKey") or candidate.get("zoteroKey") or "").strip()
    if local_key and local_key in index["byKey"]:
        matches = [index["byKey"][local_key]]
        method, confidence = "local_item_key", 1.0
    else:
        identifiers = _candidate_identifiers(candidate)
        for field, label in (("doi", "doi"), ("arxiv", "arxiv"), ("isbn", "isbn"), ("pmid", "pmid")):
            value = identifiers[field]
            if not value:
                continue
            lookup = index[{"doi": "byDOI", "arxiv": "byArxiv", "isbn": "byISBN", "pmid": "byPMID"}[field]]
            if value in lookup:
                matches = lookup[value]
                method, confidence = {
                    "doi": "exact_doi",
                    "arxiv": "exact_arxiv",
                    "isbn": "exact_isbn",
                    "pmid": "exact_pmid",
                }[field], 1.0 if field == "doi" else 0.99
                break
        if not matches:
            title = normalize_title(candidate.get("title", ""))
            if title and title in index["byTitle"]:
                title_items = index["byTitle"][title]
                author_year_items = _filter_year_author(candidate, title_items)
                if author_year_items:
                    matches = author_year_items
                    method, confidence = "exact_title_year_first_author", 0.97
                else:
                    matches = title_items
                    method, confidence = "exact_normalized_title", 0.94
            elif fuzzy and title:
                close = difflib.get_close_matches(title, index["byTitle"].keys(), n=1, cutoff=0.88)
                if close:
                    ratio = difflib.SequenceMatcher(None, title, close[0]).ratio()
                    suggested = _filter_year_author(candidate, index["byTitle"][close[0]])
                    if suggested and ratio >= 0.88:
                        matches = suggested
                        method, confidence = "possible_title_same_year_author", min(0.90, round(ratio, 3))
            if not matches and title:
                variant_matches = _title_variant_matches(candidate, index)
                if len(variant_matches) == 1:
                    matches = variant_matches
                    method, confidence = "title_variant_same_year_first_author", 0.92

    if method.startswith("possible_"):
        status = "possible_match"
    elif matches:
        status = "duplicate_in_library" if len(matches) > 1 else "in_library"
    else:
        status = "missing"
    return {
        "status": status,
        "method": method,
        "reason": method,
        "confidence": round(confidence, 3),
        "matchedKeys": [item.get("key") for item in matches if item.get("key")],
        "items": [_item_summary(item) for item in matches],
    }
