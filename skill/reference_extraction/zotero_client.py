"""只读 Zotero 客户端编排。"""

from __future__ import annotations

import os
from typing import Any

from pyzotero import zotero

from .candidates import finalize_candidates, merge_candidate
from .note_parser import note_source, parse_result_note, tag_names


def required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"Missing required environment variable: {name}")
    return value


def validate_project_id(value: str) -> str:
    project_id = value.strip()
    if not project_id or any(char in project_id for char in "\r\n\t"):
        raise SystemExit("Invalid --project-id")
    return project_id


def new_client() -> zotero.Zotero:
    return zotero.Zotero(
        required_env("ZOTERO_LIBRARY_ID"),
        os.environ.get("ZOTERO_LIBRARY_TYPE", "user").strip() or "user",
        required_env("ZOTERO_API_KEY"),
    )


def resolve_parent(client: zotero.Zotero, item: dict[str, Any]) -> dict[str, Any]:
    data = item.get("data", {})
    parent_key = data.get("parentItem")
    return client.item(parent_key) if parent_key else item


def fetch_parents(client: zotero.Zotero, args) -> list[dict[str, Any]]:
    by_key: dict[str, dict[str, Any]] = {}
    for key in args.keys:
        parent = resolve_parent(client, client.item(key.strip()))
        if parent.get("data", {}).get("itemType") not in {"attachment", "note"}:
            by_key[parent["key"]] = parent
    if args.collection_key:
        params: dict[str, Any] = {"itemType": "-attachment || note"}
        if args.limit > 0:
            params["limit"] = args.limit
        for item in client.collection_items_top(args.collection_key, **params):
            by_key[item["key"]] = item
    if not by_key:
        raise SystemExit("Pass item keys or --collection-key with at least one regular item.")
    return list(by_key.values())


def newest_result_note(client: zotero.Zotero, parent_key: str, result_tag: str) -> dict[str, Any] | None:
    notes = [
        child for child in client.children(parent_key)
        if child.get("data", {}).get("itemType") == "note" and result_tag in tag_names(child)
    ]
    return max(notes, key=lambda item: item.get("version", 0)) if notes else None


def collect_candidates(client: zotero.Zotero, parents: list[dict[str, Any]], result_tag: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    merged: dict[str, dict[str, Any]] = {}
    seeds: list[dict[str, Any]] = []
    for parent in parents:
        parent_data = parent.get("data", {})
        note = newest_result_note(client, parent["key"], result_tag)
        parsed = parse_result_note(note) if note else []
        status = "ok" if note and parsed else "missing_result" if not note else "empty_result"
        source = note_source(note) if note else "unknown"
        seed = {
            "zoteroKey": parent["key"],
            "key": parent["key"],
            "title": parent_data.get("title", ""),
            "doi": parent_data.get("DOI", ""),
            "resultNoteKey": note.get("key") if note else None,
            "extractionSource": source,
            "candidateCount": len(parsed),
            "status": status,
            "error": None if status == "ok" else status,
        }
        seeds.append(seed)
        for candidate in parsed:
            merge_candidate(merged, candidate, parent, note)
    return finalize_candidates(merged), seeds
