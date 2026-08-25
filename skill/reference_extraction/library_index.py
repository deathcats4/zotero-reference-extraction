"""Zotero 书目索引缓存与增量更新。"""

from __future__ import annotations

import json
import os
import pathlib
from typing import Any

from .normalize import normalize_doi, normalize_identifier, normalize_title, tokens


def default_cache_path(required_env) -> pathlib.Path:
    base = pathlib.Path(os.environ.get("LOCALAPPDATA", pathlib.Path.home() / ".cache"))
    library_type = os.environ.get("ZOTERO_LIBRARY_TYPE", "user").strip() or "user"
    library_id = required_env("ZOTERO_LIBRARY_ID")
    return base / "Codex" / "zotero-reference-extraction" / f"library-{library_type}-{library_id}.json"


def slim_item(item: dict[str, Any]) -> dict[str, Any]:
    data = item.get("data", {})
    return {
        "key": item.get("key") or data.get("key"),
        "data": {
            "itemType": data.get("itemType", ""),
            "title": data.get("title", ""),
            "DOI": data.get("DOI", ""),
            "arXiv": data.get("arXiv", ""),
            "ISBN": data.get("ISBN", ""),
            "PMID": data.get("PMID", ""),
            "date": data.get("date", ""),
            "creators": data.get("creators", []),
        },
    }


def load_library_records(client, cache_path: pathlib.Path, use_cache: bool, required_env) -> tuple[list[dict[str, Any]], str, int]:
    remote_version = client.last_modified_version()
    cached: dict[str, Any] | None = None
    if use_cache and cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cached = None
    if cached and isinstance(cached.get("items"), list):
        cached_version = int(cached.get("libraryVersion", 0))
        records = {item["key"]: item for item in cached["items"] if item.get("key")}
        if cached_version == remote_version:
            return list(records.values()), "cache", remote_version
        if 0 < cached_version < remote_version:
            changed = client.everything(client.items(since=cached_version, itemType="-attachment || note"))
            for item in changed:
                record = slim_item(item)
                if record.get("key"):
                    records[record["key"]] = record
            deleted = client.deleted(since=cached_version)
            for key in deleted.get("items", []):
                records.pop(key, None)
            items = list(records.values())
            source = "incremental_cache"
        else:
            items = [slim_item(item) for item in client.everything(client.top(itemType="-attachment || note"))]
            source = "rebuilt_cache"
    else:
        items = [slim_item(item) for item in client.everything(client.top(itemType="-attachment || note"))]
        source = "full_scan"
    if use_cache:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps({"libraryVersion": remote_version, "items": items}, ensure_ascii=False), encoding="utf-8")
    return items, source, remote_version


def build_library_index_from_items(items: list[dict[str, Any]], source: str = "fixture", library_version: int = 0) -> dict[str, Any]:
    by_key = {item.get("key"): item for item in items if item.get("key")}
    maps: dict[str, dict[str, list[dict[str, Any]]]] = {
        "byDOI": {}, "byArxiv": {}, "byISBN": {}, "byPMID": {}, "byTitle": {}
    }
    titles_by_token: dict[str, set[str]] = {}
    for item in items:
        data = item.get("data", {})
        values = {
            "byDOI": normalize_doi(data.get("DOI", "")),
            "byArxiv": normalize_identifier(data.get("arXiv", "")),
            "byISBN": normalize_identifier(data.get("ISBN", "")),
            "byPMID": normalize_identifier(data.get("PMID", "")),
            "byTitle": normalize_title(data.get("title", "")),
        }
        for name, value in values.items():
            if value:
                maps[name].setdefault(value, []).append(item)
        title = values["byTitle"]
        if title:
            for token in tokens(title):
                if len(token) >= 6:
                    titles_by_token.setdefault(token, set()).add(title)
    return {
        "items": items,
        "byKey": by_key,
        **maps,
        "titlesByToken": titles_by_token,
        "source": source,
        "libraryVersion": library_version,
    }


def build_library_index(client, cache_path: pathlib.Path, use_cache: bool, required_env) -> dict[str, Any]:
    items, source, library_version = load_library_records(client, cache_path, use_cache, required_env)
    return build_library_index_from_items(items, source, library_version)
