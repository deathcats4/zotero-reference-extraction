"""将 triage 内部对象转换为 reference-evidence.schema.json 契约。"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any


EVIDENCE_SCHEMA_VERSION = "1.0.0"


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def make_run_id(project_id: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    suffix = "reference-review"
    return f"{stamp}-{suffix}"[:100]


def _authors(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    return [str(value)] if str(value or "").strip() else []


def _candidate(candidate: dict[str, Any]) -> dict[str, Any]:
    match = candidate.get("libraryMatch", {})
    identifiers = {
        "doi": candidate.get("doi", "") or "",
        "arxiv": candidate.get("arxiv", "") or "",
        "isbn": candidate.get("isbn", "") or "",
        "pmid": candidate.get("pmid", "") or "",
        "cnki": candidate.get("cnki", "") or "",
        "url": candidate.get("url", "") or "",
    }
    triage = candidate.get("triage") or {
        "tier": candidate.get("tier", "uncertain"),
        "score": candidate.get("relevanceScore", 0),
        "reasons": candidate.get("reasons", []),
        "uncertainties": candidate.get("uncertainties", []),
    }
    normalized_match = {
        **match,
        "status": match.get("status", "missing"),
        "method": match.get("method") or match.get("reason", "no_reliable_match"),
        "confidence": float(match.get("confidence", 0.0)),
        "matchedKeys": match.get("matchedKeys") or [item.get("key") for item in match.get("items", []) if item.get("key")],
    }
    output = {
        **candidate,
        "candidateId": candidate.get("candidateId") or candidate.get("identity"),
        "title": candidate.get("title", "") or "",
        "authors": _authors(candidate.get("authors", "")),
        "year": str(candidate.get("year", "") or ""),
        "identifiers": identifiers,
        "occurrences": candidate.get("occurrences", []),
        "libraryMatch": normalized_match,
        "triage": {
            "tier": triage.get("tier", "uncertain"),
            "score": float(triage.get("score", 0)),
            "reasons": list(triage.get("reasons", [])),
            "uncertainties": list(triage.get("uncertainties", [])),
        },
    }
    return output


def _seed(seed: dict[str, Any]) -> dict[str, Any]:
    return {
        **seed,
        "zoteroKey": seed.get("zoteroKey") or seed.get("key", ""),
        "title": seed.get("title", "") or "",
        "doi": seed.get("doi", "") or "",
        "resultNoteKey": seed.get("resultNoteKey"),
        "extractionSource": seed.get("extractionSource") or seed.get("source") or "unknown",
        "candidateCount": int(seed.get("candidateCount", 0)),
        "status": seed.get("status") or ("ok" if not seed.get("error") else "error"),
    }


def build_evidence_bundle(
    *, project_id: str, topic: str, profile: list[str], seeds: list[dict[str, Any]], candidates: list[dict[str, Any]],
    library_index: dict[str, Any], enriched: int = 0, warnings: list[str] | None = None, run_id: str | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    generated = generated_at or now_iso()
    library_counts = Counter(item.get("libraryMatch", {}).get("status", "unknown") for item in candidates)
    tier_counts = Counter((item.get("triage") or {}).get("tier", item.get("tier", "unknown")) for item in candidates)
    warnings = list(warnings or [])
    for seed in seeds:
        if seed.get("error"):
            warnings.append(f"seed {seed.get('zoteroKey') or seed.get('key')}: {seed['error']}")
    return {
        "schemaVersion": EVIDENCE_SCHEMA_VERSION,
        "runId": run_id or make_run_id(project_id),
        "generatedAt": generated,
        "generated": generated,
        "projectId": project_id,
        "topic": topic,
        "projectProfile": profile,
        "readOnly": True,
        "semanticReviewRequired": True,
        "summary": {
            "seedPapers": len(seeds),
            "seedsWithoutResults": sum(1 for seed in seeds if seed.get("error")),
            "rawCandidates": sum(int(seed.get("candidateCount", 0)) for seed in seeds),
            "uniqueCandidates": len(candidates),
            "inLibrary": library_counts["in_library"] + library_counts["duplicate_in_library"],
            "possibleMatches": library_counts["possible_match"],
            "priorityReviewMissing": sum(1 for item in candidates if (item.get("triage") or {}).get("tier") == "priority_review" and item.get("libraryMatch", {}).get("status") == "missing"),
            "watch": tier_counts["watch"],
            "lowPriority": tier_counts["low_priority"],
            "uncertain": tier_counts["uncertain"],
            "crossrefEnriched": enriched,
            "libraryIndexSource": library_index.get("source", "unknown"),
            "libraryItemCount": len(library_index.get("items", [])),
            "libraryVersion": library_index.get("libraryVersion", 0),
            "libraryMatchCounts": dict(library_counts),
            "tierCounts": dict(tier_counts),
        },
        "seeds": [_seed(seed) for seed in seeds],
        "candidates": [_candidate(candidate) for candidate in candidates],
        "warnings": list(dict.fromkeys(warnings)),
    }
