"""候选和库内条目的规范化工具。"""

from __future__ import annotations

import html
import re
import unicodedata
from typing import Any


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


def normalize_text(value: Any) -> str:
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    value = re.sub(r"[^\w\u4e00-\u9fff]+", " ", value, flags=re.UNICODE)
    return " ".join(value.split())


def normalize_title(value: Any) -> str:
    return normalize_text(value)


def normalize_doi(value: Any) -> str:
    value = html.unescape(str(value or "")).strip().casefold()
    value = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value)
    return value.rstrip(".,;)]} ")


def normalize_identifier(value: Any) -> str:
    return re.sub(r"\s+", "", html.unescape(str(value or "")).strip().casefold())


def tokens(value: Any) -> set[str]:
    return {
        TOKEN_ALIASES.get(token, token)
        for token in re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]{2,}", normalize_text(value))
        if len(token) > 1 and token not in STOPWORDS
    }


def token_matches(left: str, right: str) -> bool:
    if left == right:
        return True
    return min(len(left), len(right)) >= 5 and (left.startswith(right) or right.startswith(left))


def clean_html(value: Any) -> str:
    without_tags = re.sub(r"<[^>]+>", " ", str(value or ""))
    return " ".join(html.unescape(without_tags).split())


def creator_last_names(data: dict[str, Any]) -> set[str]:
    names = set()
    for creator in data.get("creators", []) or []:
        if isinstance(creator, str):
            name = creator
        else:
            name = creator.get("lastName") or creator.get("name") or ""
        normalized = normalize_text(name)
        if normalized:
            names.add(normalized)
    return names


def first_author(value: Any) -> str:
    if isinstance(value, list):
        value = value[0] if value else ""
    text = clean_html(value)
    text = re.split(r";|\band\b|,", text, maxsplit=1, flags=re.I)[0].strip()
    parts = normalize_text(text).split()
    return parts[-1] if parts else ""
