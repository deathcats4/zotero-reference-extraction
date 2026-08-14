"""Triage extracted Zotero Reference candidates without modifying the library."""

from __future__ import annotations

import argparse
import difflib
import html
import json
import os
import pathlib
import re
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from pyzotero import zotero


STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in",
    "into", "is", "of", "on", "or", "the", "to", "using", "via", "with",
    "study", "analysis", "role", "roles", "evidence", "new", "based",
}

TOKEN_ALIASES = {
    "sulphur": "sulfur",
    "sulphide": "sulfide",
    "sulphides": "sulfides",
    "sulphate": "sulfate",
    "mineralisation": "mineralization",
    "mineralised": "mineralized",
    "behaviour": "behavior",
    "paragenetic": "paragenesis",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("keys", nargs="*", help="Zotero parent item or attachment keys")
    parser.add_argument("--collection-key", help="Use top-level items from this collection")
    parser.add_argument("--limit", type=int, default=0, help="Collection item limit; 0 means all")
    profile = parser.add_mutually_exclusive_group(required=True)
    profile.add_argument(
        "--project-profile",
        help="Semicolon-separated project topics, methods, materials, and settings",
    )
    profile.add_argument("--profile-file", help="UTF-8 text file with one topic per line")
    parser.add_argument(
        "--project-id",
        default=os.environ.get("ZOTERO_REFERENCE_PROJECT_ID", "reference-lab"),
    )
    parser.add_argument(
        "--max-priority-review",
        "--max-recommendations",
        dest="max_priority_review",
        type=int,
        default=15,
        help="Maximum missing candidates sent to semantic priority review",
    )
    parser.add_argument("--fuzzy-title", action="store_true", help="Report conservative title suggestions")
    parser.add_argument("--library-cache", help="Override the lightweight library-index cache path")
    parser.add_argument("--no-library-cache", action="store_true", help="Rebuild the library index without caching")
    parser.add_argument("--enrich-crossref", action="store_true", help="Fetch abstracts for leading DOI candidates")
    parser.add_argument("--max-enrich", type=int, default=25)
    parser.add_argument("--output-json", help="Write the full evidence bundle as JSON")
    parser.add_argument("--output-markdown", help="Write a compact review report as Markdown")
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


def new_client() -> zotero.Zotero:
    return zotero.Zotero(
        required_env("ZOTERO_LIBRARY_ID"),
        os.environ.get("ZOTERO_LIBRARY_TYPE", "user").strip() or "user",
        required_env("ZOTERO_API_KEY"),
    )


def normalize_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", value or "").casefold()
    value = re.sub(r"[^\w\u4e00-\u9fff]+", " ", value, flags=re.UNICODE)
    return " ".join(value.split())


def normalize_title(value: str) -> str:
    return normalize_text(value)


def normalize_doi(value: str) -> str:
    value = html.unescape(value or "").strip().casefold()
    value = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value)
    return value.rstrip(".,; ")


def tokens(value: str) -> set[str]:
    return {
        TOKEN_ALIASES.get(token, token)
        for token in re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]{2,}", normalize_text(value))
        if len(token) > 1 and token not in STOPWORDS
    }


def token_matches(left: str, right: str) -> bool:
    if left == right:
        return True
    return min(len(left), len(right)) >= 5 and (left.startswith(right) or right.startswith(left))


def clean_html(value: str) -> str:
    without_tags = re.sub(r"<[^>]+>", " ", value or "")
    return " ".join(html.unescape(without_tags).split())


def load_profile(args: argparse.Namespace) -> list[str]:
    if args.profile_file:
        raw = pathlib.Path(args.profile_file).read_text(encoding="utf-8")
    else:
        raw = args.project_profile or ""
    terms = []
    for part in re.split(r"[;\n]+", raw):
        term = part.strip().strip("-*")
        if term and not term.startswith("#"):
            terms.append(term)
    unique = list(dict.fromkeys(terms))
    if not unique:
        raise SystemExit("Project profile must contain at least one topic.")
    return unique


def tag_names(item: dict[str, Any]) -> set[str]:
    return {entry.get("tag", "") for entry in item.get("data", {}).get("tags", [])}


def resolve_parent(client: zotero.Zotero, item: dict[str, Any]) -> dict[str, Any]:
    data = item.get("data", {})
    parent_key = data.get("parentItem")
    return client.item(parent_key) if parent_key else item


def fetch_parents(client: zotero.Zotero, args: argparse.Namespace) -> list[dict[str, Any]]:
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


def parse_identifiers(value: str) -> dict[str, str]:
    result = {"doi": "", "arxiv": "", "cnki": ""}
    for label, raw in re.findall(r"(DOI|arXiv|CNKI):\s*([^;]+)", clean_html(value), re.IGNORECASE):
        key = label.casefold()
        result[key] = normalize_doi(raw) if key == "doi" else raw.strip()
    return result


def parse_result_note(note: dict[str, Any]) -> list[dict[str, Any]]:
    note_html = note.get("data", {}).get("note", "")
    rows = re.findall(
        r"<tr><td>(\d+)</td><td><strong>(.*?)</strong><br>(.*?)</td>"
        r"<td>(.*?)</td><td>(.*?)</td><td>(.*?)</td></tr>",
        note_html,
        re.DOTALL,
    )
    candidates = []
    for index, title, authors, year, identifiers, local_key in rows:
        candidate = {
            "index": int(index),
            "title": clean_html(title),
            "authors": clean_html(authors),
            "year": clean_html(year),
            "localItemKey": clean_html(local_key),
        }
        candidate.update(parse_identifiers(identifiers))
        candidates.append(candidate)
    return candidates


def newest_result_note(
    client: zotero.Zotero, parent_key: str, result_tag: str
) -> dict[str, Any] | None:
    notes = [
        child
        for child in client.children(parent_key)
        if child.get("data", {}).get("itemType") == "note" and result_tag in tag_names(child)
    ]
    return max(notes, key=lambda item: item.get("version", 0)) if notes else None


def candidate_identity(candidate: dict[str, Any], parent_key: str) -> str:
    if candidate.get("doi"):
        return f"doi:{candidate['doi']}"
    if candidate.get("arxiv"):
        return f"arxiv:{normalize_text(candidate['arxiv'])}"
    title = normalize_title(candidate.get("title", ""))
    if title:
        return f"title:{title}"
    return f"unresolved:{parent_key}:{candidate.get('index', 0)}"


def collect_candidates(
    client: zotero.Zotero,
    parents: list[dict[str, Any]],
    result_tag: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    merged: dict[str, dict[str, Any]] = {}
    seeds: list[dict[str, Any]] = []
    for parent in parents:
        parent_data = parent.get("data", {})
        note = newest_result_note(client, parent["key"], result_tag)
        seed = {
            "key": parent["key"],
            "title": parent_data.get("title", ""),
            "resultNoteKey": note.get("key") if note else None,
            "candidateCount": 0,
            "error": None,
        }
        if not note:
            seed["error"] = "result_note_missing"
            seeds.append(seed)
            continue
        parsed = parse_result_note(note)
        seed["candidateCount"] = len(parsed)
        if not parsed:
            seed["error"] = "result_note_has_no_parseable_rows"
        seeds.append(seed)
        for candidate in parsed:
            identity = candidate_identity(candidate, parent["key"])
            occurrence = {
                "seedKey": parent["key"],
                "seedTitle": parent_data.get("title", ""),
                "referenceIndex": candidate["index"],
                "resultNoteKey": note.get("key"),
            }
            if identity not in merged:
                merged[identity] = {
                    **candidate,
                    "identity": identity,
                    "abstract": "",
                    "crossrefTitle": "",
                    "crossrefCitationCount": None,
                    "occurrences": [occurrence],
                }
            else:
                current = merged[identity]
                current["occurrences"].append(occurrence)
                for field in ("title", "authors", "year", "doi", "arxiv", "cnki", "localItemKey"):
                    if not current.get(field) and candidate.get(field):
                        current[field] = candidate[field]
    for candidate in merged.values():
        candidate["sharedSeedCount"] = len({item["seedKey"] for item in candidate["occurrences"]})
    return list(merged.values()), seeds


def creator_last_names(data: dict[str, Any]) -> set[str]:
    names = set()
    for creator in data.get("creators", []):
        name = creator.get("lastName") or creator.get("name") or ""
        normalized = normalize_text(name)
        if normalized:
            names.add(normalized)
    return names


def default_cache_path() -> pathlib.Path:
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
            "date": data.get("date", ""),
            "creators": data.get("creators", []),
        },
    }


def load_library_records(
    client: zotero.Zotero,
    cache_path: pathlib.Path,
    use_cache: bool,
) -> tuple[list[dict[str, Any]], str, int]:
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
            changed = client.everything(
                client.items(since=cached_version, itemType="-attachment || note")
            )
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
        cache_path.write_text(
            json.dumps({"libraryVersion": remote_version, "items": items}, ensure_ascii=False),
            encoding="utf-8",
        )
    return items, source, remote_version


def build_library_index(
    client: zotero.Zotero,
    cache_path: pathlib.Path,
    use_cache: bool,
) -> dict[str, Any]:
    items, source, library_version = load_library_records(client, cache_path, use_cache)
    by_key = {item["key"]: item for item in items}
    by_doi: dict[str, list[dict[str, Any]]] = {}
    by_title: dict[str, list[dict[str, Any]]] = {}
    titles_by_token: dict[str, set[str]] = {}
    for item in items:
        data = item.get("data", {})
        doi = normalize_doi(data.get("DOI", ""))
        title = normalize_title(data.get("title", ""))
        if doi:
            by_doi.setdefault(doi, []).append(item)
        if title:
            by_title.setdefault(title, []).append(item)
            for token in tokens(title):
                if len(token) >= 6:
                    titles_by_token.setdefault(token, set()).add(title)
    return {
        "items": items,
        "byKey": by_key,
        "byDOI": by_doi,
        "byTitle": by_title,
        "titlesByToken": titles_by_token,
        "source": source,
        "libraryVersion": library_version,
    }


def embedded_title_matches(candidate: dict[str, Any], index: dict[str, Any]) -> list[dict[str, Any]]:
    raw_title = normalize_title(candidate.get("title", ""))
    if len(raw_title) < 30:
        return []
    possible_titles: set[str] = set()
    for token in tokens(raw_title):
        if len(token) >= 6:
            possible_titles.update(index["titlesByToken"].get(token, set()))
    candidate_year = re.search(r"\d{4}", str(candidate.get("year", "")))
    matches = []
    for local_title in possible_titles:
        if len(local_title) < 28 or local_title not in raw_title:
            continue
        for item in index["byTitle"][local_title]:
            if candidate_year and candidate_year.group(0) not in str(item.get("data", {}).get("date", "")):
                continue
            matches.append(item)
    return matches


def library_match(candidate: dict[str, Any], index: dict[str, Any], fuzzy: bool) -> dict[str, Any]:
    matches: list[dict[str, Any]] = []
    reason = ""
    local_key = candidate.get("localItemKey", "")
    if local_key and local_key in index["byKey"]:
        matches = [index["byKey"][local_key]]
        reason = "reference_local_item_key"
    elif candidate.get("doi") and candidate["doi"] in index["byDOI"]:
        matches = index["byDOI"][candidate["doi"]]
        reason = "exact_doi"
    else:
        title = normalize_title(candidate.get("title", ""))
        if title and title in index["byTitle"]:
            matches = index["byTitle"][title]
            reason = "exact_normalized_title"
        elif title:
            matches = embedded_title_matches(candidate, index)
            if matches:
                reason = "embedded_exact_title"

    status = "missing"
    confidence = 0.0
    if matches:
        status = "duplicate_in_library" if len(matches) > 1 else "in_library"
        confidence = {
            "reference_local_item_key": 1.0,
            "exact_doi": 1.0,
            "exact_normalized_title": 0.96,
            "embedded_exact_title": 0.93,
        }.get(reason, 0.9)
    elif fuzzy:
        title = normalize_title(candidate.get("title", ""))
        close = difflib.get_close_matches(title, index["byTitle"].keys(), n=1, cutoff=0.97) if title else []
        if close:
            suggested = index["byTitle"][close[0]]
            candidate_year = re.search(r"\d{4}", str(candidate.get("year", "")))
            same_year = not candidate_year or any(
                candidate_year.group(0) in str(item.get("data", {}).get("date", ""))
                for item in suggested
            )
            if same_year:
                matches = suggested
                reason = "fuzzy_title_same_year"
                status = "possible_match"
                confidence = difflib.SequenceMatcher(None, title, close[0]).ratio()

    return {
        "status": status,
        "reason": reason or "no_reliable_match",
        "confidence": round(confidence, 3),
        "items": [
            {
                "key": item["key"],
                "title": item.get("data", {}).get("title", ""),
                "year": item.get("data", {}).get("date", ""),
                "firstAuthors": sorted(creator_last_names(item.get("data", {})))[:3],
            }
            for item in matches
        ],
    }


def topic_evidence(candidate: dict[str, Any], profile: list[str]) -> dict[str, Any]:
    title = normalize_text(candidate.get("title", ""))
    abstract = normalize_text(candidate.get("abstract", ""))
    normalized_terms = [(term, normalize_text(term)) for term in profile]
    title_phrase_hits = [original for original, term in normalized_terms if term and term in title]
    abstract_phrase_hits = [
        original for original, term in normalized_terms
        if term and term in abstract and original not in title_phrase_hits
    ]
    profile_tokens = sorted(set().union(*(tokens(term) for term in profile)))
    title_tokens = tokens(title)
    abstract_tokens = tokens(abstract)
    title_token_hits = sorted(
        profile_token for profile_token in profile_tokens
        if any(token_matches(profile_token, title_token) for title_token in title_tokens)
    )
    abstract_token_hits = sorted(
        profile_token for profile_token in profile_tokens
        if profile_token not in title_token_hits
        and any(token_matches(profile_token, abstract_token) for abstract_token in abstract_tokens)
    )
    coverage = len(set(title_token_hits + abstract_token_hits)) / max(1, len(profile_tokens))
    return {
        "titlePhraseHits": title_phrase_hits,
        "abstractPhraseHits": abstract_phrase_hits,
        "titleTokenHits": title_token_hits,
        "abstractTokenHits": abstract_token_hits,
        "profileTokenCoverage": round(coverage, 3),
    }


def score_candidate(candidate: dict[str, Any], profile: list[str]) -> None:
    evidence = topic_evidence(candidate, profile)
    score = 0.0
    score += min(36, 18 * len(evidence["titlePhraseHits"]))
    score += min(24, 6 * len(evidence["titleTokenHits"]))
    score += min(18, 7 * len(evidence["abstractPhraseHits"]))
    score += min(12, 3 * len(evidence["abstractTokenHits"]))
    score += min(15, 8 * max(0, candidate.get("sharedSeedCount", 1) - 1))
    score += 3 if candidate.get("doi") or candidate.get("arxiv") or candidate.get("cnki") else 0
    score += min(7, 14 * evidence["profileTokenCoverage"])
    candidate["topicEvidence"] = evidence
    candidate["relevanceScore"] = round(min(100, score), 1)


def crossref_message(doi: str) -> dict[str, Any] | None:
    url = "https://api.crossref.org/works/" + urllib.parse.quote(doi, safe="")
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "zotero-reference-extraction/0.2 (mailto:anonymous@example.invalid)"},
    )
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            payload = json.load(response)
        return payload.get("message", {})
    except (OSError, ValueError, urllib.error.HTTPError, urllib.error.URLError):
        return None


def enrich_leading_candidates(candidates: list[dict[str, Any]], limit: int) -> int:
    ranked = sorted(
        (candidate for candidate in candidates if candidate.get("doi")),
        key=lambda item: (item.get("relevanceScore", 0), item.get("sharedSeedCount", 1)),
        reverse=True,
    )[:limit]
    enriched = 0
    for candidate in ranked:
        message = crossref_message(candidate["doi"])
        if not message:
            continue
        abstract = clean_html(message.get("abstract", ""))
        crossref_title = message.get("title") or []
        candidate["abstract"] = abstract
        candidate["crossrefTitle"] = clean_html(crossref_title[0]) if crossref_title else ""
        candidate["crossrefCitationCount"] = message.get("is-referenced-by-count")
        enriched += 1
    return enriched


def classification_reason(candidate: dict[str, Any]) -> list[str]:
    evidence = candidate["topicEvidence"]
    reasons = []
    if evidence["titlePhraseHits"]:
        reasons.append("title topics: " + ", ".join(evidence["titlePhraseHits"][:4]))
    elif evidence["titleTokenHits"]:
        reasons.append("title terms: " + ", ".join(evidence["titleTokenHits"][:6]))
    if evidence["abstractPhraseHits"]:
        reasons.append("abstract topics: " + ", ".join(evidence["abstractPhraseHits"][:3]))
    if candidate.get("sharedSeedCount", 1) > 1:
        reasons.append(f"cited by {candidate['sharedSeedCount']} seed papers")
    if candidate.get("doi"):
        reasons.append("DOI available")
    if not reasons:
        reasons.append("no strong project-topic evidence")
    return reasons


def classify_candidates(candidates: list[dict[str, Any]], max_priority_review: int) -> None:
    for candidate in candidates:
        score = candidate["relevanceScore"]
        unresolved = not candidate.get("title") or (
            not candidate.get("doi") and len(normalize_title(candidate.get("title", ""))) < 12
        )
        if unresolved:
            tier = "uncertain"
        elif score >= 28 or (candidate.get("sharedSeedCount", 1) > 1 and score >= 20):
            tier = "priority_review"
        elif score >= 12 or candidate.get("sharedSeedCount", 1) > 1:
            tier = "watch"
        else:
            tier = "low_priority"
        candidate["tier"] = tier
        candidate["reasons"] = classification_reason(candidate)
        candidate["suggestedAction"] = (
            "already_in_library"
            if candidate["libraryMatch"]["status"] in {"in_library", "duplicate_in_library"}
            else "semantic_review_required" if tier == "priority_review"
            else "keep_in_candidate_report" if tier in {"watch", "uncertain"}
            else "do_not_import_by_default"
        )

    missing_priority = sorted(
        (
            candidate for candidate in candidates
            if candidate["tier"] == "priority_review" and candidate["libraryMatch"]["status"] == "missing"
        ),
        key=lambda item: (item["relevanceScore"], item.get("sharedSeedCount", 1)),
        reverse=True,
    )
    for candidate in missing_priority[max_priority_review:]:
        candidate["tier"] = "watch"
        candidate["suggestedAction"] = "keep_in_candidate_report"
        candidate["reasons"].append("outside priority-review cap")


def markdown_cell(value: Any) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ").strip()


def candidate_table(candidates: list[dict[str, Any]]) -> str:
    lines = [
        "|Score|Shared|Title|Year|Identifier|Library|Reason|",
        "|---:|---:|---|---|---|---|---|",
    ]
    for candidate in candidates:
        identifier = candidate.get("doi") or candidate.get("arxiv") or candidate.get("cnki") or ""
        lines.append(
            "|{score}|{shared}|{title}|{year}|{identifier}|{library}|{reason}|".format(
                score=candidate["relevanceScore"],
                shared=candidate.get("sharedSeedCount", 1),
                title=markdown_cell(candidate.get("title")),
                year=markdown_cell(candidate.get("year")),
                identifier=markdown_cell(identifier),
                library=markdown_cell(candidate["libraryMatch"]["status"]),
                reason=markdown_cell("; ".join(candidate["reasons"])),
            )
        )
    return "\n".join(lines)


def build_markdown(report: dict[str, Any]) -> str:
    candidates = report["candidates"]
    priority = sorted(
        [item for item in candidates if item["tier"] == "priority_review" and item["libraryMatch"]["status"] == "missing"],
        key=lambda item: item["relevanceScore"],
        reverse=True,
    )
    existing = sorted(
        [item for item in candidates if item["tier"] == "priority_review" and item["libraryMatch"]["status"] != "missing"],
        key=lambda item: item["relevanceScore"],
        reverse=True,
    )[:15]
    watch = sorted(
        [item for item in candidates if item["tier"] == "watch"],
        key=lambda item: item["relevanceScore"],
        reverse=True,
    )[:25]
    uncertain = [item for item in candidates if item["tier"] == "uncertain"][:15]
    summary = report["summary"]
    sections = [
        "# Reference candidate triage",
        "",
        f"Generated: {report['generated']}",
        "",
        "Project profile: " + "; ".join(report["projectProfile"]),
        "",
        "## Summary",
        "",
        f"- Seed papers: {summary['seedPapers']}",
        f"- Unique candidates: {summary['uniqueCandidates']}",
        f"- Already in library: {summary['inLibrary']}",
        f"- Missing candidates for priority review: {summary['priorityReviewMissing']}",
        f"- Watch list: {summary['watch']}",
        f"- Low priority: {summary['lowPriority']}",
        f"- Uncertain: {summary['uncertain']}",
        "",
        "## Missing candidates for priority review",
        "",
        candidate_table(priority) if priority else "None.",
        "",
        "## High-relevance items already in Zotero",
        "",
        candidate_table(existing) if existing else "None.",
        "",
        "## Watch list",
        "",
        candidate_table(watch) if watch else "None.",
        "",
        "## Uncertain metadata",
        "",
        candidate_table(uncertain) if uncertain else "None.",
        "",
        "No items were imported or modified. Scores are triage evidence, not final research judgments.",
        "",
    ]
    return "\n".join(sections)


def main() -> int:
    args = parse_args()
    if args.limit < 0 or args.max_priority_review < 0 or args.max_enrich < 0:
        raise SystemExit("Numeric limits must be non-negative.")
    project_id = validate_project_id(args.project_id)
    profile = load_profile(args)
    client = new_client()
    parents = fetch_parents(client, args)
    result_tag = f"Codex/Reference-Result/{project_id}"
    candidates, seeds = collect_candidates(client, parents, result_tag)
    if not candidates:
        print(json.dumps({"ok": False, "error": "no_candidates", "seeds": seeds}, ensure_ascii=False, indent=2))
        return 2

    cache_path = pathlib.Path(args.library_cache) if args.library_cache else default_cache_path()
    library_index = build_library_index(client, cache_path, not args.no_library_cache)
    for candidate in candidates:
        candidate["libraryMatch"] = library_match(candidate, library_index, args.fuzzy_title)
        score_candidate(candidate, profile)
    enriched = enrich_leading_candidates(candidates, args.max_enrich) if args.enrich_crossref else 0
    if enriched:
        for candidate in candidates:
            score_candidate(candidate, profile)
    classify_candidates(candidates, args.max_priority_review)
    candidates.sort(key=lambda item: (item["relevanceScore"], item.get("sharedSeedCount", 1)), reverse=True)

    tier_counts = Counter(candidate["tier"] for candidate in candidates)
    library_counts = Counter(candidate["libraryMatch"]["status"] for candidate in candidates)
    report = {
        "ok": True,
        "readOnly": True,
        "semanticReviewRequired": True,
        "generated": datetime.now(timezone.utc).isoformat(),
        "projectId": project_id,
        "projectProfile": profile,
        "summary": {
            "seedPapers": len(seeds),
            "seedsWithoutResults": sum(1 for seed in seeds if seed["error"]),
            "rawCandidates": sum(seed["candidateCount"] for seed in seeds),
            "uniqueCandidates": len(candidates),
            "inLibrary": library_counts["in_library"] + library_counts["duplicate_in_library"],
            "possibleMatches": library_counts["possible_match"],
            "priorityReviewMissing": sum(
                1 for item in candidates
                if item["tier"] == "priority_review" and item["libraryMatch"]["status"] == "missing"
            ),
            "watch": tier_counts["watch"],
            "lowPriority": tier_counts["low_priority"],
            "uncertain": tier_counts["uncertain"],
            "crossrefEnriched": enriched,
            "libraryIndexSource": library_index["source"],
            "libraryItemCount": len(library_index["items"]),
            "libraryVersion": library_index["libraryVersion"],
        },
        "seeds": seeds,
        "candidates": candidates,
    }
    markdown = build_markdown(report)
    if args.output_json:
        pathlib.Path(args.output_json).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.output_markdown:
        pathlib.Path(args.output_markdown).write_text(markdown, encoding="utf-8")

    top = [
        {
            "score": item["relevanceScore"],
            "title": item["title"],
            "sharedSeedCount": item["sharedSeedCount"],
            "libraryStatus": item["libraryMatch"]["status"],
            "reasons": item["reasons"],
        }
        for item in candidates
        if item["tier"] == "priority_review" and item["libraryMatch"]["status"] == "missing"
    ]
    print(json.dumps({"ok": True, "summary": report["summary"], "topPriorityReview": top}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
