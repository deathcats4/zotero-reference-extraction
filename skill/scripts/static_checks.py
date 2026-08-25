"""Static regression checks for the experimental Reference bridge."""

from __future__ import annotations

import ast
import pathlib
import re
import sys


ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def require(text: str, pattern: str, label: str) -> None:
    if re.search(pattern, text, re.MULTILINE) is None:
        raise AssertionError(f"missing {label}: {pattern}")


def check_javascript() -> None:
    inspect = (SCRIPTS / "actions-tags-reference-inspect.js").read_text(encoding="utf-8")
    manual = (SCRIPTS / "actions-tags-reference-current-reader.js").read_text(encoding="utf-8")
    daemon = (SCRIPTS / "actions-tags-reference-queue-daemon.js").read_text(encoding="utf-8")

    require(inspect, r"Zotero\.ZoteroReference", "read-only Reference root probe")
    require(inspect, r"pdfGetReferences", "PDF API probe")
    require(inspect, r"getDOIInfoByCrossref", "Crossref API probe")

    require(manual, r"utils\.PDF\.getReferences\(reader, false\)", "manual PDF extraction")
    require(manual, r"await note\.saveTx\(\)", "manual result-note save")
    require(manual, r"codex-reference-result-json", "versioned JSON result marker")
    note_save = manual.index("await note.saveTx()")
    queue_remove = manual.index("removeTagIfPresent(parent, QUEUE_TAG)")
    assert note_save < queue_remove, "manual action must save the note before clearing the queue"

    require(daemon, r"const SOURCE_MODE = \"auto\"", "safe default source mode")
    require(daemon, r"new Zotero\.Search\(\)", "queue tag search")
    require(daemon, r"setInterval\(processQueueOnce", "resident queue poller")
    require(daemon, r"globalThis\.__codexReferenceItemLocks", "per-item lock")
    require(daemon, r"utils\.PDF\.getReferences\(reader, false\)", "daemon PDF extraction")
    require(daemon, r"getDOIInfoByCrossref\(doi\)", "daemon API extraction")
    require(daemon, r"function extractionPlan\(parent\)", "write-free deferred preflight")
    require(daemon, r"if \(plan\.deferred\) return plan", "deferred queue preservation")
    require(daemon, r"if \(!extracted\.references\?\.length\) throw", "empty result failure")
    require(daemon, r"await note\.saveTx\(\)", "daemon result-note save")
    require(daemon, r"codex-reference-result-json", "versioned JSON result marker")
    require(daemon, r"removeTagIfPresent\(parent, QUEUE_TAG\)", "queue completion transition")
    require(daemon, r"addTagOnce\(parent, ERROR_TAG\)", "error state")
    assert "Zotero.Reader.open" not in daemon, "phase-one daemon must not open or close user reader tabs"
    assert "relatedItems" not in daemon, "phase-one daemon must not mutate Related relations"
    assert "createItemByZotero" not in daemon, "phase-one daemon must not auto-import references"

    daemon_note_save = daemon.index("await note.saveTx()")
    daemon_queue_remove = daemon.index("removeTagIfPresent(parent, QUEUE_TAG)")
    assert daemon_note_save < daemon_queue_remove, "daemon must save the result note before clearing the queue"


def check_python() -> None:
    source = (SCRIPTS / "queue_reference_items.py").read_text(encoding="utf-8")
    ast.parse(source)
    require(source, r"Codex/Queue/Reference/", "queue tag prefix")
    require(source, r"ZOTERO_API_KEY", "API key from environment")
    require(source, r"--dry-run", "dry-run support")
    assert "api_key =" not in source.lower(), "do not hard-code API keys"

    runner = (SCRIPTS / "run_reference_extraction.py").read_text(encoding="utf-8")
    ast.parse(runner)
    require(runner, r"exact_parent_match_failed", "exact-title parent resolution")
    require(runner, r"Codex/Queue/Reference/", "runner queue tag")
    require(runner, r"Codex/Reference-Done/", "runner done verification")
    require(runner, r"codex-reference-result:", "result marker verification")
    require(runner, r"queue_tag not in tags and done_tag in tags and notes", "compound success check")
    require(runner, r"resolve_project_id", "installed daemon namespace detection")
    assert "api_key =" not in runner.lower(), "do not hard-code API keys"

    triage = (SCRIPTS / "triage_reference_candidates.py").read_text(encoding="utf-8")
    package = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (ROOT / "reference_extraction").glob("*.py")
    )
    ast.parse(triage)
    for source in (triage, package):
        require(source, r"sharedSeedCount", "cross-seed recurrence")
    require(triage, r"Codex/Reference-Result/", "triage result-note tag")
    require(triage, r"--project-profile", "triage project profile")
    require(package, r"exact_doi", "conservative DOI matching")
    require(package, r"exact_title_year_first_author", "title/year/author matching")
    require(package, r"last_modified_version", "version-aware library cache")
    require(package, r"readOnly", "read-only report marker")
    require(triage, r"--fixture", "offline fixture mode")
    require(triage, r"resolve_project_id", "triage daemon namespace detection")
    assert "reference-" + "lab" not in (triage + package), "do not retain project-specific default namespace"
    assert "update_item(" not in (triage + package), "triage must not update Zotero items"
    assert "create_items(" not in (triage + package), "triage must not create Zotero items"
    assert "delete_item(" not in (triage + package), "triage must not delete Zotero items"


def main() -> int:
    check_javascript()
    check_python()
    print("Reference bridge static checks: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
