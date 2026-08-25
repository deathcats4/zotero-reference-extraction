"""人类可读 triage 报告。"""

from __future__ import annotations

from typing import Any


LIBRARY_STATUS_LABELS = {
    "missing": "库中缺失",
    "possible_match": "疑似匹配",
    "duplicate_in_library": "库内重复",
    "in_library": "库内已有",
    "unknown": "未知",
}


def localize_library_status(value: Any) -> str:
    return LIBRARY_STATUS_LABELS.get(str(value or "unknown"), str(value or "未知"))


def localize_reason(value: Any) -> str:
    reason = str(value or "").strip()
    if reason.startswith("title topics: "):
        return "标题包含课题词：" + reason.removeprefix("title topics: ").replace(", ", "、")
    if reason.startswith("title terms: "):
        return "标题包含相关词：" + reason.removeprefix("title terms: ").replace(", ", "、")
    if reason.startswith("abstract topics: "):
        return "摘要包含课题词：" + reason.removeprefix("abstract topics: ").replace(", ", "、")
    if reason.startswith("cited by ") and reason.endswith(" seed papers"):
        return "被 " + reason.removeprefix("cited by ").removesuffix(" seed papers") + " 篇种子论文共同引用"
    return {
        "reliable identifier available": "存在可靠标识符",
        "no strong project-topic evidence": "暂无明确课题相关证据",
        "outside priority-review cap": "超出优先审查数量上限",
        "shared by two seed papers": "被两篇种子论文共同引用",
        "DOI available": "存在 DOI",
    }.get(reason, reason)

def markdown_cell(value: Any) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ").strip()


def candidate_table(candidates: list[dict[str, Any]]) -> str:
    lines = [
        "|分数|共同种子|标题|年份|标识符|库内状态|判断依据|",
        "|---:|---:|---|---|---|---|---|",
    ]
    for candidate in candidates:
        identifier = candidate.get("doi") or candidate.get("arxiv") or candidate.get("isbn") or candidate.get("pmid") or candidate.get("cnki") or ""
        lines.append(
            "|{score}|{shared}|{title}|{year}|{identifier}|{library}|{reason}|".format(
                score=candidate.get("relevanceScore", 0),
                shared=candidate.get("sharedSeedCount", 1),
                title=markdown_cell(candidate.get("title")),
                year=markdown_cell(candidate.get("year")),
                identifier=markdown_cell(identifier),
                library=markdown_cell(localize_library_status(candidate.get("libraryMatch", {}).get("status"))),
                reason=markdown_cell("；".join(localize_reason(reason) for reason in candidate.get("reasons", []))),
            )
        )
    return "\n".join(lines)


def build_markdown(report: dict[str, Any]) -> str:
    candidates = report["candidates"]
    priority = sorted(
        [item for item in candidates if item["triage"]["tier"] == "priority_review" and item["libraryMatch"]["status"] == "missing"],
        key=lambda item: item["triage"]["score"], reverse=True,
    )
    existing = sorted(
        [item for item in candidates if item["triage"]["tier"] == "priority_review" and item["libraryMatch"]["status"] != "missing"],
        key=lambda item: item["triage"]["score"], reverse=True,
    )
    watch = sorted([item for item in candidates if item["triage"]["tier"] == "watch"], key=lambda item: item["triage"]["score"], reverse=True)[:25]
    uncertain = [item for item in candidates if item["triage"]["tier"] == "uncertain"]
    summary = report["summary"]
    return "\n".join([
        "# 参考文献候选审查", "",
        f"生成时间：{report['generatedAt']}", f"运行编号：{report['runId']}", "",
        "课题画像：" + "；".join(report["projectProfile"]), "",
        "## 摘要", "",
        f"- 种子论文：{summary['seedPapers']}",
        f"- 去重后候选：{summary['uniqueCandidates']}",
        f"- 库内已有或重复：{summary['inLibrary']}",
        f"- 疑似匹配：{summary['possibleMatches']}",
        f"- 库中缺失且需优先审查：{summary['priorityReviewMissing']}",
        f"- 观察名单：{summary['watch']}",
        f"- 低优先级：{summary['lowPriority']}",
        f"- 待核验：{summary['uncertain']}", "",
        "## 库中缺失且需优先审查", "",
        candidate_table(priority) if priority else "无。", "",
        "## 高相关候选：库内已有或疑似匹配", "",
        candidate_table(existing) if existing else "无。", "",
        "## 观察名单", "", candidate_table(watch) if watch else "无。", "",
        "## 元数据待核验", "", candidate_table(uncertain) if uncertain else "无。", "",
        "本次未导入或修改任何条目。分数仅用于安排审查顺序，不代表最终研究判断。", "",
    ])
