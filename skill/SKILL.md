---
name: zotero-reference-extraction
description: Extract, verify, and triage reference-list candidates from Zotero papers through a pyzotero queue and Zotero Actions & Tags calling Ethereal Reference's internal PDF or Crossref APIs. Use when the user gives Zotero paper titles, keys, DOIs, or a collection and asks to extract references, process a batch, compare candidates against the Zotero library, rank which missing papers deserve review, create or update result notes, inspect queue status, or install/repair the Reference bridge.
---

# Zotero Reference Extraction

Use a two-process bridge. Let pyzotero enqueue work; let the resident Actions & Tags daemon execute inside Zotero and call Ethereal Reference. Do not require Computer Use for the normal automatic path.

## Requirements

Require:

- Zotero Desktop running with Actions & Tags and Ethereal Reference enabled.
- The bundled daemon installed and loaded at Zotero startup.
- `pyzotero` plus `ZOTERO_LIBRARY_ID`, `ZOTERO_LIBRARY_TYPE`, and `ZOTERO_API_KEY`.

If setup or compatibility is uncertain, read `references/setup-and-compatibility.md` before changing anything.

## Run one paper

Prefer the deterministic title workflow:

```powershell
python scripts/run_reference_extraction.py --title "EXACT PAPER TITLE"
```

Or use a Zotero item/attachment key:

```powershell
python scripts/run_reference_extraction.py --key ITEM_KEY
```

The script must:

1. Resolve exactly one regular parent item; never queue duplicate PDF attachments when a parent exists.
2. Add `Codex/Queue/Reference/<PROJECT_ID>` through pyzotero.
3. Wait for the Zotero daemon unless `--no-wait` or `--dry-run` is requested.
4. Require Queue removal, Done, a project Result child note, the correct marker, and a positive candidate count.
5. Report the paper title plus item/note keys, extraction source, count, state tags, and a short sample.

Use `--retry-errors` when the user asks to retry a failed item. Use `--dry-run` for discovery or safety checks that must not write Zotero.

For keys or collections without waiting, use `scripts/queue_reference_items.py`.

## Triage candidates before import

After two or more extraction result notes exist, read `references/candidate-triage.md` and run:

```powershell
python scripts/triage_reference_candidates.py ITEM_KEY_1 ITEM_KEY_2 `
  --project-profile "TOPIC 1; TOPIC 2; METHOD 1" `
  --output-json triage-evidence.json `
  --output-markdown triage-report.md
```

Use the report to reduce the candidate set. Check exact library matches, shared citations, topic evidence, and uncertain metadata. Review the evidence semantically and explain recommendations in the context of the active research question. Do not equate a missing item with an item worth importing.

Keep triage read-only. Do not import from a score alone. Require explicit approval for a later import or Related-item workflow.

## Zotero-side source selection

The daemon runs every 10 seconds with `SOURCE_MODE = "auto"`:

- If the queued parent matches the current Zotero Reader, call `Zotero.ZoteroReference...utils.PDF.getReferences(reader, false)`.
- Otherwise, if the parent has a DOI, call `...utils.API.getDOIInfoByCrossref(doi)` and use `info.references`.
- Otherwise, preserve the queue as deferred; do not fabricate references.

Resolve Reference views defensively from `root.views`, `root.api.views`, or `root.api`. Treat these as unstable internal plugin APIs.

## State and persistence

Use project-scoped tags:

```text
Codex/Queue/Reference/<PROJECT_ID>
Codex/Reference-Processing/<PROJECT_ID>
Codex/Reference-Result/<PROJECT_ID>
Codex/Reference-Done/<PROJECT_ID>
Codex/Reference-Error/<PROJECT_ID>
review/needs-review
```

Save or update the result child note before clearing Queue. Reuse the existing project Result note instead of creating duplicates. On failure, retain Queue, remove Done, add Error, and report the condition.

## Safety and reporting

- Treat every extracted entry as a candidate, not a verified citation.
- Do not automatically import candidates, modify Related, or overwrite parent metadata.
- Cap recommendations and preserve low-priority candidates in the report instead of flooding the library.
- Do not claim success from Done alone; verify the child note, marker, count, Queue removal, and absence of Error.
- Report PDF parsing truncation, Crossref unstructured entries, or missing identifiers honestly.
- Keep API credentials out of logs and output.
- Use paper titles in user-facing messages; include item and note keys as machine identifiers.
- Use Computer Use only for an explicitly requested manual Reader test or UI inspection, not for normal queue processing.

## Install or repair

When installation is requested, follow `references/setup-and-compatibility.md`. Use:

- `scripts/actions-tags-reference-inspect.js`
- `scripts/actions-tags-reference-current-reader.js`
- `scripts/actions-tags-reference-queue-daemon.js`
- `scripts/install_actions_tags_reference_bridge.js`

Always close Zotero and create a profile backup before editing `prefs.js`.
