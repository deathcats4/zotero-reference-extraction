"""Queue Zotero items for the Actions & Tags Ethereal Reference daemon."""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
from typing import Any

from pyzotero import zotero

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from reference_extraction.bridge_config import resolve_project_id  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("keys", nargs="*", help="Zotero item or attachment keys")
    parser.add_argument("--collection-key", help="Queue top-level items from a collection")
    parser.add_argument("--limit", type=int, default=0, help="Maximum collection items; 0 means all")
    parser.add_argument(
        "--project-id",
        help="Queue namespace; auto-detected from the installed Zotero daemon by default",
    )
    parser.add_argument("--retry-errors", action="store_true", help="Clear this project's error tag")
    parser.add_argument("--dry-run", action="store_true", help="Show changes without updating Zotero")
    return parser.parse_args()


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


def add_tag(data: dict[str, Any], tag: str) -> bool:
    tags = data.setdefault("tags", [])
    if any(entry.get("tag") == tag for entry in tags):
        return False
    tags.append({"tag": tag, "type": 0})
    return True


def remove_tag(data: dict[str, Any], tag: str) -> bool:
    tags = data.get("tags", [])
    kept = [entry for entry in tags if entry.get("tag") != tag]
    if len(kept) == len(tags):
        return False
    data["tags"] = kept
    return True


def item_title(item: dict[str, Any]) -> str:
    data = item.get("data", {})
    return data.get("title") or data.get("filename") or data.get("note", "")[:80] or item.get("key", "")


def fetch_items(client: zotero.Zotero, args: argparse.Namespace) -> list[dict[str, Any]]:
    by_key: dict[str, dict[str, Any]] = {}
    for key in args.keys:
        item = client.item(key)
        by_key[item["key"]] = item
    if args.collection_key:
        params: dict[str, Any] = {"itemType": "-attachment || note"}
        if args.limit > 0:
            params["limit"] = args.limit
        for item in client.collection_items_top(args.collection_key, **params):
            by_key[item["key"]] = item
    return list(by_key.values())


def main() -> int:
    args = parse_args()
    if not args.keys and not args.collection_key:
        raise SystemExit("Pass item keys or --collection-key.")
    try:
        project_id = validate_project_id(resolve_project_id(args.project_id))
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": "daemon_namespace_mismatch", "detail": str(exc)}, ensure_ascii=False, indent=2))
        return 2
    queue_tag = f"Codex/Queue/Reference/{project_id}"
    error_tag = f"Codex/Reference-Error/{project_id}"

    client = zotero.Zotero(
        required_env("ZOTERO_LIBRARY_ID"),
        os.environ.get("ZOTERO_LIBRARY_TYPE", "user").strip() or "user",
        required_env("ZOTERO_API_KEY"),
    )
    items = fetch_items(client, args)
    results: list[dict[str, Any]] = []
    for item in items:
        data = item["data"]
        queued = add_tag(data, queue_tag)
        error_cleared = remove_tag(data, error_tag) if args.retry_errors else False
        changed = queued or error_cleared
        updated = False
        error = None
        if changed and not args.dry_run:
            try:
                client.update_item(item)
                updated = True
            except Exception as exc:  # noqa: BLE001 - continue the batch and report all failures.
                error = str(exc)
        results.append(
            {
                "key": item["key"],
                "title": item_title(item),
                "itemType": data.get("itemType"),
                "queued": queued,
                "error_cleared": error_cleared,
                "updated": updated,
                "dry_run": args.dry_run,
                "error": error,
            }
        )

    failed = sum(1 for result in results if result["error"])
    print(
        json.dumps(
            {
                "queue_tag": queue_tag,
                "project_id": project_id,
                "count": len(results),
                "failed": failed,
                "items": results,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
