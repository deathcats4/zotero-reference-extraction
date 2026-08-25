"""Queue one Zotero paper by exact title/key and verify Reference extraction."""

from __future__ import annotations

import argparse
import html
import json
import os
import pathlib
import re
import sys
import time
import unicodedata
from typing import Any

from pyzotero import zotero

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from reference_extraction.bridge_config import resolve_project_id  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--title", help="Exact paper title (case/spacing insensitive)")
    target.add_argument("--key", help="Zotero parent item or attachment key")
    parser.add_argument(
        "--project-id",
        help="Queue namespace; auto-detected from the installed Zotero daemon by default",
    )
    parser.add_argument("--timeout", type=float, default=120.0, help="Wait timeout in seconds")
    parser.add_argument("--poll-interval", type=float, default=5.0)
    parser.add_argument("--retry-errors", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-wait", action="store_true")
    return parser.parse_args()


def emit(value: dict[str, Any]) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"Missing required environment variable: {name}")
    return value


def normalize_title(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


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


def resolve_parent(client: zotero.Zotero, args: argparse.Namespace) -> dict[str, Any]:
    if args.key:
        item = client.item(args.key.strip())
        data = item.get("data", {})
        parent_key = data.get("parentItem")
        return client.item(parent_key) if parent_key else item

    requested = normalize_title(args.title)
    candidates = client.items(q=args.title, qmode="titleCreatorYear", limit=100)
    exact = [
        item
        for item in candidates
        if item.get("data", {}).get("itemType") not in {"attachment", "note"}
        and normalize_title(item.get("data", {}).get("title", "")) == requested
    ]
    if len(exact) != 1:
        emit(
            {
                "ok": False,
                "error": "exact_parent_match_failed",
                "requestedTitle": args.title,
                "exactParentCount": len(exact),
                "candidates": [
                    {
                        "key": item.get("key"),
                        "itemType": item.get("data", {}).get("itemType"),
                        "title": item.get("data", {}).get("title"),
                    }
                    for item in candidates[:20]
                ],
            }
        )
        raise SystemExit(2)
    return exact[0]


def tag_names(item: dict[str, Any]) -> set[str]:
    return {entry.get("tag", "") for entry in item.get("data", {}).get("tags", [])}


def add_tag(item: dict[str, Any], tag: str) -> bool:
    if tag in tag_names(item):
        return False
    item["data"].setdefault("tags", []).append({"tag": tag, "type": 0})
    return True


def remove_tag(item: dict[str, Any], tag: str) -> bool:
    tags = item.get("data", {}).get("tags", [])
    kept = [entry for entry in tags if entry.get("tag") != tag]
    if len(kept) == len(tags):
        return False
    item["data"]["tags"] = kept
    return True


def clean_html(value: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", value)).strip()


def summarize_note(note: dict[str, Any], parent_key: str, project_id: str) -> dict[str, Any]:
    note_html = note.get("data", {}).get("note", "")
    meta = re.search(
        r"<strong>Source:</strong>\s*(.*?);\s*<strong>Count:</strong>\s*(\d+);"
        r"\s*<strong>Generated:</strong>\s*(.*?)</p>",
        note_html,
        re.DOTALL,
    )
    rows = re.findall(
        r"<tr><td>(\d+)</td><td><strong>(.*?)</strong><br>(.*?)</td>"
        r"<td>(.*?)</td><td>(.*?)</td><td>(.*?)</td></tr>",
        note_html,
        re.DOTALL,
    )
    return {
        "key": note.get("key"),
        "version": note.get("version"),
        "noteLength": len(note_html),
        "source": clean_html(meta.group(1)) if meta else None,
        "count": int(meta.group(2)) if meta else len(rows),
        "generated": clean_html(meta.group(3)) if meta else None,
        "markerPresent": f"codex-reference-result:{project_id}:{parent_key}" in note_html,
        "tags": sorted(tag_names(note)),
        "sample": [
            {
                "index": int(index),
                "reference": clean_html(title),
                "authors": clean_html(authors),
                "year": clean_html(year),
                "identifiers": clean_html(identifiers),
                "localItemKey": clean_html(local_key),
            }
            for index, title, authors, year, identifiers, local_key in rows[:5]
        ],
    }


def result_notes(
    client: zotero.Zotero, parent_key: str, result_tag: str
) -> list[dict[str, Any]]:
    return [
        child
        for child in client.children(parent_key)
        if child.get("data", {}).get("itemType") == "note" and result_tag in tag_names(child)
    ]


def main() -> int:
    args = parse_args()
    if args.timeout < 0 or args.poll_interval <= 0:
        raise SystemExit("--timeout must be non-negative and --poll-interval must be positive")

    try:
        project_id = validate_project_id(resolve_project_id(args.project_id))
    except ValueError as exc:
        emit({"ok": False, "error": "daemon_namespace_mismatch", "detail": str(exc)})
        return 2
    queue_tag = f"Codex/Queue/Reference/{project_id}"
    done_tag = f"Codex/Reference-Done/{project_id}"
    error_tag = f"Codex/Reference-Error/{project_id}"
    processing_tag = f"Codex/Reference-Processing/{project_id}"
    result_tag = f"Codex/Reference-Result/{project_id}"

    client = new_client()
    parent = resolve_parent(client, args)
    data = parent.get("data", {})
    if data.get("itemType") in {"attachment", "note"}:
        emit({"ok": False, "error": "target_has_no_regular_parent", "key": parent.get("key")})
        return 2

    queued = add_tag(parent, queue_tag)
    error_cleared = remove_tag(parent, error_tag) if args.retry_errors else False
    changed = queued or error_cleared
    if changed and not args.dry_run:
        client.update_item(parent)

    queued_summary = {
        "key": parent.get("key"),
        "title": data.get("title"),
        "itemType": data.get("itemType"),
        "DOI": data.get("DOI"),
        "queueTag": queue_tag,
        "queued": queued,
        "errorCleared": error_cleared,
        "updated": bool(changed and not args.dry_run),
    }
    if args.dry_run or args.no_wait:
        emit({"ok": True, "dryRun": args.dry_run, "waiting": False, "item": queued_summary})
        return 0

    deadline = time.monotonic() + args.timeout
    last_state: dict[str, Any] = {}
    while True:
        current = client.item(parent["key"])
        tags = tag_names(current)
        notes = result_notes(client, parent["key"], result_tag)
        last_state = {
            "queue": queue_tag in tags,
            "processing": processing_tag in tags,
            "done": done_tag in tags,
            "error": error_tag in tags,
            "resultNoteCount": len(notes),
        }

        if error_tag in tags:
            emit({"ok": False, "error": "daemon_reported_error", "item": queued_summary, "state": last_state})
            return 3
        if queue_tag not in tags and done_tag in tags and notes:
            note = max(notes, key=lambda value: value.get("version", 0))
            summary = summarize_note(note, parent["key"], project_id)
            valid = bool(summary["markerPresent"] and summary["count"] > 0)
            emit({"ok": valid, "item": queued_summary, "state": last_state, "resultNote": summary})
            return 0 if valid else 5
        if time.monotonic() >= deadline:
            emit({"ok": False, "error": "wait_timeout", "item": queued_summary, "state": last_state})
            return 4
        time.sleep(args.poll_interval)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
