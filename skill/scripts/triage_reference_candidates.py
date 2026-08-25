"""Triage extracted Zotero Reference candidates without modifying the library.

The CLI remains compatible with the PR #1 arguments and adds ``--fixture`` for
fully offline regression tests. Parsing, matching, scoring, and reporting live
in ``reference_extraction`` so they can be tested without a Zotero client.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from reference_extraction.candidates import (  # noqa: E402
    candidate_identity,
    finalize_candidates,
    merge_candidate,
)
from reference_extraction.bridge_config import DEFAULT_PROJECT_ID, resolve_project_id  # noqa: E402
from reference_extraction.library_index import (  # noqa: E402
    build_library_index_from_items,
    default_cache_path as _default_cache_path,
    build_library_index as _build_library_index,
)
from reference_extraction.matcher import library_match  # noqa: E402
from reference_extraction.note_parser import (  # noqa: E402
    parse_identifiers,
    parse_result_note,
    tag_names,
)
from reference_extraction.normalize import (  # noqa: E402
    clean_html,
    normalize_doi,
    normalize_text,
    normalize_title,
    token_matches,
    tokens,
)
from reference_extraction.relevance import (  # noqa: E402
    classify_candidates,
    score_candidate,
    topic_evidence,
    enrich_leading_candidates as _enrich_leading_candidates,
)
from reference_extraction.reports import build_markdown  # noqa: E402
from reference_extraction.schema import build_evidence_bundle  # noqa: E402
from reference_extraction.zotero_client import (  # noqa: E402
    fetch_parents,
    new_client,
    collect_candidates,
    required_env,
    validate_project_id,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("keys", nargs="*", help="Zotero parent item or attachment keys")
    parser.add_argument("--collection-key", help="Use top-level items from this collection")
    parser.add_argument("--limit", type=int, default=0, help="Collection item limit; 0 means all")
    profile = parser.add_mutually_exclusive_group(required=True)
    profile.add_argument("--project-profile", help="Semicolon-separated project topics, methods, materials, and settings")
    profile.add_argument("--profile-file", help="UTF-8 text file with one topic per line")
    parser.add_argument("--topic", default="", help="Human-readable research topic stored in the evidence bundle")
    parser.add_argument("--project-id", help="Result-note namespace; auto-detected for live Zotero runs")
    parser.add_argument("--run-id", help="Stable run id; useful for controlled re-runs and fixtures")
    parser.add_argument("--max-priority-review", "--max-recommendations", dest="max_priority_review", type=int, default=0,
                        help="Optional cap for the human review shortlist; 0 keeps all priority candidates")
    parser.add_argument("--fuzzy-title", action="store_true", help="Report conservative title suggestions")
    parser.add_argument("--library-cache", help="Override the lightweight library-index cache path")
    parser.add_argument("--no-library-cache", action="store_true", help="Rebuild the library index without caching")
    parser.add_argument("--enrich-crossref", action="store_true", help="Fetch abstracts for leading DOI candidates")
    parser.add_argument("--max-enrich", type=int, default=25)
    parser.add_argument("--fixture", help="Offline JSON fixture containing seeds/candidates and optional libraryItems")
    parser.add_argument("--evidence-in", help="Reuse a saved evidence bundle; re-run matching and triage without re-extracting references")
    parser.add_argument("--output-json", help="Write the full evidence bundle as JSON")
    parser.add_argument("--output-markdown", help="Write a compact review report as Markdown")
    return parser.parse_args()


def load_profile(args: argparse.Namespace) -> list[str]:
    raw = pathlib.Path(args.profile_file).read_text(encoding="utf-8") if args.profile_file else args.project_profile or ""
    terms = []
    for part in re.split(r"[;\n]+", raw):
        term = part.strip().strip("-*")
        if term and not term.startswith("#"):
            terms.append(term)
    terms = list(dict.fromkeys(terms))
    if not terms:
        raise SystemExit("Project profile must contain at least one topic.")
    return terms


def default_cache_path() -> pathlib.Path:
    return _default_cache_path(required_env)


def build_library_index(client, cache_path: pathlib.Path, use_cache: bool) -> dict[str, Any]:
    return _build_library_index(client, cache_path, use_cache, required_env)


def enrich_leading_candidates(candidates: list[dict[str, Any]], limit: int) -> int:
    """PR #1 compatibility wrapper: return the old integer count."""
    enriched, _warnings = _enrich_leading_candidates(candidates, limit)
    return enriched


def _fixture_seed(seed: dict[str, Any], index: int) -> dict[str, Any]:
    key = seed.get("zoteroKey") or seed.get("key") or f"FIXSEED{index:02d}"[:8]
    return {
        **seed,
        "zoteroKey": key,
        "key": key,
        "title": seed.get("title", ""),
        "doi": seed.get("doi", ""),
        "resultNoteKey": seed.get("resultNoteKey") or seed.get("noteKey") or None,
        "extractionSource": seed.get("extractionSource") or seed.get("source") or "fixture",
        "candidateCount": int(seed.get("candidateCount", len(seed.get("candidates", [])))),
        "status": seed.get("status") or "ok",
        "error": seed.get("error"),
    }


def _fixture_candidate(raw: dict[str, Any]) -> dict[str, Any]:
    candidate = dict(raw)
    identifiers = candidate.get("identifiers") if isinstance(candidate.get("identifiers"), dict) else {}
    for field in ("doi", "arxiv", "isbn", "pmid", "cnki", "url"):
        if not candidate.get(field) and identifiers.get(field):
            candidate[field] = identifiers[field]
    candidate.setdefault("title", "")
    candidate.setdefault("authors", [])
    candidate.setdefault("year", "")
    candidate.setdefault("occurrences", [])
    candidate["candidateId"] = candidate.get("candidateId") or candidate.get("identity") or ""
    return candidate


def load_fixture(path: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    payload = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise SystemExit("Fixture root must be a JSON object")
    raw_seeds = payload.get("seeds") or []
    seeds = [_fixture_seed(seed, index) for index, seed in enumerate(raw_seeds, 1) if isinstance(seed, dict)]
    merged: dict[str, dict[str, Any]] = {}
    top_candidates = payload.get("candidates") or []
    if top_candidates:
        for raw in top_candidates:
            candidate = _fixture_candidate(raw)
            candidate.setdefault("candidateId", candidate_identity(candidate, "fixture"))
            if not candidate.get("candidateId"):
                candidate["candidateId"] = candidate_identity(candidate, "fixture")
            if not candidate.get("occurrences"):
                candidate["occurrences"] = [{
                    "seedKey": seeds[0]["zoteroKey"] if seeds else "FIXSEED01",
                    "resultNoteKey": seeds[0].get("resultNoteKey") if seeds else None,
                    "referenceIndex": len(merged) + 1,
                    "source": "fixture",
                }]
            merged[candidate["candidateId"]] = candidate
    else:
        for index, seed in enumerate(seeds, 1):
            parent = {"key": seed["zoteroKey"], "data": {"title": seed.get("title", "")}}
            note = {"key": seed.get("resultNoteKey") or f"FIXNOTE{index:02d}"[:8]}
            for raw in seed.get("candidates", []) or []:
                candidate = _fixture_candidate(raw)
                candidate.setdefault("index", len(merged) + 1)
                merge_candidate(merged, candidate, parent, note)
    candidates = finalize_candidates(merged)
    library_items = payload.get("libraryItems") or payload.get("library") or []
    if not isinstance(library_items, list):
        library_items = []
    library = build_library_index_from_items(library_items, source="fixture", library_version=int(payload.get("libraryVersion", 0)))
    return candidates, seeds, library


def load_evidence(path: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load previously extracted candidates for a matching-only rerun."""
    payload = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("candidates"), list):
        raise SystemExit("Evidence bundle must contain a candidates array.")
    raw_seeds = payload.get("seeds") or []
    seeds = [_fixture_seed(seed, index) for index, seed in enumerate(raw_seeds, 1) if isinstance(seed, dict)]
    candidates = [_fixture_candidate(candidate) for candidate in payload["candidates"] if isinstance(candidate, dict)]
    if not candidates:
        raise SystemExit("Evidence bundle contains no candidates.")
    return candidates, seeds


def _ensure_output_parent(path: str | None) -> None:
    if path:
        pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)


def main() -> int:
    args = parse_args()
    if args.limit < 0 or args.max_priority_review < 0 or args.max_enrich < 0:
        raise SystemExit("Numeric limits must be non-negative.")
    try:
        project_id = validate_project_id(
            (args.project_id or DEFAULT_PROJECT_ID)
            if args.fixture
            else resolve_project_id(args.project_id)
        )
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": "daemon_namespace_mismatch", "detail": str(exc)}, ensure_ascii=False, indent=2))
        return 2
    profile = load_profile(args)
    warnings: list[str] = []
    if args.fixture:
        candidates, seeds, library_index = load_fixture(args.fixture)
    elif args.evidence_in:
        candidates, seeds = load_evidence(args.evidence_in)
        client = new_client()
        cache_path = pathlib.Path(args.library_cache) if args.library_cache else default_cache_path()
        library_index = build_library_index(client, cache_path, not args.no_library_cache)
    else:
        client = new_client()
        parents = fetch_parents(client, args)
        result_tag = f"Codex/Reference-Result/{project_id}"
        candidates, seeds = collect_candidates(client, parents, result_tag)
        if not candidates:
            print(json.dumps({"ok": False, "error": "no_candidates", "seeds": seeds}, ensure_ascii=False, indent=2))
            return 2
        cache_path = pathlib.Path(args.library_cache) if args.library_cache else default_cache_path()
        library_index = build_library_index(client, cache_path, not args.no_library_cache)
    if not candidates:
        print(json.dumps({"ok": False, "error": "no_candidates", "seeds": seeds}, ensure_ascii=False, indent=2))
        return 2

    for candidate in candidates:
        candidate["libraryMatch"] = library_match(candidate, library_index, args.fuzzy_title)
        score_candidate(candidate, profile)
    enriched = 0
    if args.enrich_crossref:
        enriched, enrichment_warnings = _enrich_leading_candidates(candidates, args.max_enrich)
        warnings.extend(enrichment_warnings)
        if enriched:
            for candidate in candidates:
                score_candidate(candidate, profile)
    classify_candidates(candidates, args.max_priority_review)
    candidates.sort(key=lambda item: (item.get("triage", {}).get("score", 0), item.get("sharedSeedCount", 1)), reverse=True)
    topic = args.topic.strip() or "；".join(profile)
    report = build_evidence_bundle(
        project_id=project_id,
        topic=topic,
        profile=profile,
        seeds=seeds,
        candidates=candidates,
        library_index=library_index,
        enriched=enriched,
        warnings=warnings,
        run_id=args.run_id,
    )
    markdown = build_markdown(report)
    _ensure_output_parent(args.output_json)
    _ensure_output_parent(args.output_markdown)
    if args.output_json:
        pathlib.Path(args.output_json).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.output_markdown:
        pathlib.Path(args.output_markdown).write_text(markdown, encoding="utf-8")
    top = [
        {
            "score": item["triage"]["score"],
            "title": item["title"],
            "sharedSeedCount": item.get("sharedSeedCount", 1),
            "libraryStatus": item["libraryMatch"]["status"],
            "reasons": item["triage"]["reasons"],
        }
        for item in candidates
        if item["triage"]["tier"] == "priority_review" and item["libraryMatch"]["status"] == "missing"
    ]
    print(json.dumps({"ok": True, "summary": report["summary"], "topPriorityReview": top}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
