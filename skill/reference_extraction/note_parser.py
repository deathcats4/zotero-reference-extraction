"""读取 Zotero Reference 结果子笔记的兼容适配器。

优先支持版本化 JSON marker；当前 Actions & Tags bridge 的 HTML 表格仍作为
兼容路径保留。解析器不向 Zotero 写回任何内容。
"""

from __future__ import annotations

import json
import re
from typing import Any

from .normalize import clean_html, normalize_doi, normalize_identifier


JSON_MARKER = "codex-reference-result-json:"


def tag_names(item: dict[str, Any]) -> set[str]:
    return {entry.get("tag", "") for entry in item.get("data", {}).get("tags", [])}


def parse_identifiers(value: str) -> dict[str, str]:
    result = {"doi": "", "arxiv": "", "isbn": "", "pmid": "", "cnki": "", "url": ""}
    for label, raw in re.findall(
        r"(DOI|arXiv|ISBN|PMID|CNKI|URL):\s*([^;]+)", clean_html(value), re.IGNORECASE
    ):
        key = label.casefold()
        result[key] = normalize_doi(raw) if key == "doi" else normalize_identifier(raw)
    return result


def _json_marker(note_html: str) -> dict[str, Any] | None:
    pattern = rf"<!--\s*{re.escape(JSON_MARKER)}(.*?)\s*-->"
    match = re.search(pattern, note_html or "", re.DOTALL | re.IGNORECASE)
    if not match:
        return None
    try:
        value = json.loads(match.group(1))
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _from_json_marker(payload: dict[str, Any]) -> list[dict[str, Any]]:
    raw_rows = payload.get("candidates") or payload.get("references") or []
    rows: list[dict[str, Any]] = []
    for position, raw in enumerate(raw_rows, 1):
        if not isinstance(raw, dict):
            continue
        identifiers = raw.get("identifiers") if isinstance(raw.get("identifiers"), dict) else raw
        authors = raw.get("authors", "")
        if isinstance(authors, list):
            authors_value: Any = authors
        else:
            authors_value = clean_html(authors)
        rows.append({
            "index": int(raw.get("index") or position),
            "title": clean_html(raw.get("title") or ""),
            "authors": authors_value,
            "year": clean_html(raw.get("year") or ""),
            "doi": normalize_doi(identifiers.get("doi") or identifiers.get("DOI") or ""),
            "arxiv": normalize_identifier(identifiers.get("arxiv") or identifiers.get("arXiv") or ""),
            "isbn": normalize_identifier(identifiers.get("isbn") or identifiers.get("ISBN") or ""),
            "pmid": normalize_identifier(identifiers.get("pmid") or identifiers.get("PMID") or ""),
            "cnki": normalize_identifier(identifiers.get("cnki") or identifiers.get("CNKI") or ""),
            "url": normalize_identifier(identifiers.get("url") or identifiers.get("URL") or ""),
            "localItemKey": clean_html(raw.get("localItemKey") or raw.get("zoteroKey") or ""),
            "source": clean_html(raw.get("source") or payload.get("source") or "unknown"),
            "raw": clean_html(raw.get("text") or raw.get("raw") or ""),
        })
    return rows


def parse_result_note(note: dict[str, Any]) -> list[dict[str, Any]]:
    note_html = note.get("data", {}).get("note", "")
    marked = _json_marker(note_html)
    if marked is not None:
        return _from_json_marker(marked)
    rows = re.findall(
        r"<tr>\s*<td>(\d+)</td>\s*<td><strong>(.*?)</strong><br\s*/?>(.*?)</td>"
        r"\s*<td>(.*?)</td>\s*<td>(.*?)</td>\s*<td>(.*?)</td>\s*</tr>",
        note_html,
        re.DOTALL | re.IGNORECASE,
    )
    candidates = []
    source_match = re.search(r"<strong>Source:</strong>\s*([^;<]+)", note_html, re.I)
    source = clean_html(source_match.group(1)) if source_match else "html-result-note"
    for index, title, authors, year, identifiers, local_key in rows:
        candidate = {
            "index": int(index),
            "title": clean_html(title),
            "authors": clean_html(authors),
            "year": clean_html(year),
            "localItemKey": clean_html(local_key),
            "source": source,
            "raw": clean_html(title),
        }
        candidate.update(parse_identifiers(identifiers))
        candidates.append(candidate)
    return candidates


def note_source(note: dict[str, Any]) -> str:
    html = note.get("data", {}).get("note", "")
    match = re.search(r"<strong>Source:</strong>\s*([^;<]+)", html, re.I)
    return clean_html(match.group(1)) if match else "unknown"
