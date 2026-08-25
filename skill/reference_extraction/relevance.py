"""透明的课题相关性预筛；只决定审查顺序，不作导入决定。"""

from __future__ import annotations

import html
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .normalize import normalize_text, token_matches, tokens, clean_html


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
        "abstractAvailable": bool(abstract.strip()),
        "metadataCompleteness": sum(bool(candidate.get(key)) for key in ("title", "year", "doi", "arxiv", "isbn", "pmid")) / 6,
    }


def score_candidate(candidate: dict[str, Any], profile: list[str]) -> None:
    evidence = topic_evidence(candidate, profile)
    score = 0.0
    score += min(36, 18 * len(evidence["titlePhraseHits"]))
    score += min(24, 6 * len(evidence["titleTokenHits"]))
    score += min(18, 7 * len(evidence["abstractPhraseHits"]))
    score += min(12, 3 * len(evidence["abstractTokenHits"]))
    score += min(15, 8 * max(0, candidate.get("sharedSeedCount", 1) - 1))
    score += 3 if any(candidate.get(key) for key in ("doi", "arxiv", "isbn", "pmid", "cnki")) else 0
    score += min(7, 14 * evidence["profileTokenCoverage"])
    candidate["topicEvidence"] = evidence
    candidate["relevanceScore"] = round(min(100, score), 1)


def crossref_message(doi: str) -> dict[str, Any] | None:
    url = "https://api.crossref.org/works/" + urllib.parse.quote(doi, safe="")
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "zotero-reference-extraction/0.3 (mailto:anonymous@example.invalid)"},
    )
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            payload = json.load(response)
        return payload.get("message", {})
    except (OSError, ValueError, urllib.error.HTTPError, urllib.error.URLError):
        return None


def enrich_leading_candidates(candidates: list[dict[str, Any]], limit: int) -> tuple[int, list[str]]:
    ranked = sorted(
        (candidate for candidate in candidates if candidate.get("doi")),
        key=lambda item: (item.get("relevanceScore", 0), item.get("sharedSeedCount", 1)),
        reverse=True,
    )[:limit]
    enriched = 0
    warnings: list[str] = []
    for candidate in ranked:
        message = crossref_message(candidate["doi"])
        if not message:
            warnings.append(f"Crossref 补充失败：{candidate['doi']}")
            continue
        abstract = clean_html(message.get("abstract", ""))
        crossref_title = message.get("title") or []
        candidate["abstract"] = abstract
        candidate["crossrefTitle"] = clean_html(crossref_title[0]) if crossref_title else ""
        candidate["crossrefCitationCount"] = message.get("is-referenced-by-count")
        enriched += 1
    return enriched, warnings


def classification_reason(candidate: dict[str, Any]) -> list[str]:
    evidence = candidate["topicEvidence"]
    reasons = []
    if evidence["titlePhraseHits"]:
        reasons.append("标题包含课题词：" + "、".join(evidence["titlePhraseHits"][:4]))
    elif evidence["titleTokenHits"]:
        reasons.append("标题包含相关词：" + "、".join(evidence["titleTokenHits"][:6]))
    if evidence["abstractPhraseHits"]:
        reasons.append("摘要包含课题词：" + "、".join(evidence["abstractPhraseHits"][:3]))
    if candidate.get("sharedSeedCount", 1) > 1:
        reasons.append(f"被 {candidate['sharedSeedCount']} 篇种子论文共同引用")
    if any(candidate.get(key) for key in ("doi", "arxiv", "isbn", "pmid", "cnki")):
        reasons.append("存在可靠标识符")
    if not reasons:
        reasons.append("暂无明确课题相关证据")
    return reasons


def uncertainty_reasons(candidate: dict[str, Any]) -> list[str]:
    evidence = candidate["topicEvidence"]
    uncertainties = []
    if candidate.get("doi") and not evidence.get("abstractAvailable"):
        uncertainties.append("crossref_abstract_missing")
    if not candidate.get("title") or len(normalize_text(candidate.get("title", ""))) < 12:
        uncertainties.append("title_incomplete")
    if not any(candidate.get(key) for key in ("doi", "arxiv", "isbn", "pmid", "cnki")):
        uncertainties.append("no_reliable_identifier")
    if candidate.get("libraryMatch", {}).get("status") == "possible_match":
        uncertainties.append("possible_library_match_requires_manual_check")
    return uncertainties


def classify_candidates(candidates: list[dict[str, Any]], max_priority_review: int) -> None:
    for candidate in candidates:
        score = candidate["relevanceScore"]
        unresolved = not candidate.get("title") or len(normalize_text(candidate.get("title", ""))) < 12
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
        candidate["uncertainties"] = uncertainty_reasons(candidate)
        candidate["suggestedAction"] = (
            "already_in_library"
            if candidate["libraryMatch"]["status"] in {"in_library", "duplicate_in_library"}
            else "semantic_review_required" if tier == "priority_review"
            else "keep_in_candidate_report" if tier in {"watch", "uncertain"}
            else "do_not_import_by_default"
        )
        candidate["triage"] = {
            "tier": tier,
            "score": candidate["relevanceScore"],
            "reasons": candidate["reasons"],
            "uncertainties": candidate["uncertainties"],
        }
    if max_priority_review <= 0:
        return
    missing_priority = sorted(
        (candidate for candidate in candidates if candidate["tier"] == "priority_review" and candidate["libraryMatch"]["status"] == "missing"),
        key=lambda item: (item["relevanceScore"], item.get("sharedSeedCount", 1)),
        reverse=True,
    )
    for candidate in missing_priority[max_priority_review:]:
        candidate["tier"] = "watch"
        candidate["suggestedAction"] = "keep_in_candidate_report"
        candidate["reasons"].append("超出优先审查数量上限")
        candidate["triage"]["tier"] = "watch"
        candidate["triage"]["reasons"] = candidate["reasons"]
