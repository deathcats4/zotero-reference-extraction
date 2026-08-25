---
name: zotero-reference-extraction
description: Expand a Zotero-based literature map from user-selected seed papers or a collection through the Zotero Reference plugin, compare extracted candidates with the local Zotero library, and produce a conservative, evidence-based review shortlist. Use when the user asks to extract references, inspect a reference network, find useful follow-up papers, compare candidates with Zotero, or install/repair the Reference bridge. Missing from Zotero is only a library status, never a reason to import.
---

# Zotero Reference Expansion

Use a two-process bridge. Let pyzotero enqueue work; let the resident Actions & Tags daemon execute inside Zotero and call Ethereal Reference. The skill is independent of any project workspace.

## Requirements

Require:

- Zotero Desktop running with Actions & Tags and Ethereal Reference enabled.
- The bundled Actions & Tags rules installed and loaded at Zotero startup.
- `pyzotero` plus `ZOTERO_LIBRARY_ID`, `ZOTERO_LIBRARY_TYPE`, and `ZOTERO_API_KEY`.

If setup or compatibility is uncertain, read `references/setup-and-compatibility.md` before changing anything.

## Choose seeds before expanding

Read [references/seed-selection.md](references/seed-selection.md) when the user has only a topic, a large collection, or asks which papers should be treated as the starting points.

- If the user provides keys, exact titles, or a collection, use those as the initial seed set unless there is a clear duplicate or irrelevant item.
- If the user provides only a topic, search the Zotero library for possible seed items and present a compact seed proposal before extracting references. A topic alone cannot produce a citation graph without at least one paper or DOI.
- For topic-only requests, prefer a matching Zotero collection as the scope anchor, inspect DOI/PDF/result state, and include bilingual concept equivalents when the topic and candidate titles use different languages.
- Do not force a fixed number of seeds. Add or remove seeds until the scientific question and the main methodological or geological branches are represented without redundant papers.
- Seed selection is separate from candidate ranking. A paper cited often, or cited by several seeds, is a clue—not proof that it is a key paper.

## Run reference extraction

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

After one or more extraction result notes exist, read `references/candidate-triage.md` and run:

```powershell
python scripts/triage_reference_candidates.py ITEM_KEY_1 ITEM_KEY_2 `
  --project-profile "TOPIC 1; TOPIC 2; METHOD 1" `
  --output-json triage-evidence.json `
  --output-markdown triage-report.md
```

Use the report to reduce the candidate set. Check exact library matches, shared citations, topic evidence, and uncertain metadata. For the compact shortlist, inspect the available title, authors, year, DOI, abstract, and source occurrences, then state why each item is useful, already covered, not relevant, or still uncertain. Do not equate a missing item with an item worth importing.
The user-facing result must be a compact decision list (`建议导入 / 库内已有 / 暂不导入 / 信息不足`) with DOI links and reasons, not the raw triage table.

Keep triage read-only. The output is a review shortlist, not an import list. Do not import from a score, recurrence count, or citation count alone. Require explicit approval before any later import, download, or Related-item workflow.

## Evidence bundle and offline regression

The triage implementation is split into the `reference_extraction/` modules:

- `note_parser.py` reads versioned JSON markers and the current HTML result-note format;
- `candidates.py` merges identity and seed occurrences;
- `library_index.py` caches and incrementally updates a lightweight read-only index;
- `matcher.py` records method, confidence, and matched Zotero keys for every match;
- `relevance.py` produces transparent ordering evidence and uncertainties;
- `schema.py` emits `reference-evidence.schema.json` compatible evidence bundles;
- `reports.py` emits the Markdown report.

For tests or a machine without Zotero
credentials, pass `--fixture` with an anonymized JSON fixture containing
`seeds`/`candidates` and optional `libraryItems`; no Zotero calls are made in
fixture mode:

```powershell
python scripts/triage_reference_candidates.py `
  --project-profile "TOPIC; MATERIAL; PROCESS; METHOD" `
  --fixture tests/fixtures/two-seed-input.json `
  --run-id 20260816T000000Z-reference-review `
  --output-json triage-evidence.json `
  --output-markdown triage-report.md
```

The evidence bundle is read-only. Keep it as the machine-readable record of
what was extracted and how local matching was performed; the human decision
belongs in the final review message or in a Zotero note chosen by the user.

## Zotero-side source selection

The daemon runs every 10 seconds with `SOURCE_MODE = "auto"`:

- If the queued parent matches the current Zotero Reader, call `Zotero.ZoteroReference...utils.PDF.getReferences(reader, false)`.
- Otherwise, if the parent has a DOI, call `...utils.API.getDOIInfoByCrossref(doi)` and use `info.references`.
- Otherwise, preserve the queue as deferred; do not fabricate references.

Resolve Reference views defensively from `root.views`, `root.api.views`, or `root.api`. Treat these as unstable internal plugin APIs.

## State and persistence

Use installation-scoped tags. The default namespace is `zotero-reference`;
pass a different `--project-id` only when the installed Actions & Tags bridge
was configured with the same namespace. This is a technical tag namespace,
not the name of a research project.
The Python entrypoints auto-detect the installed daemon namespace from the local
Zotero profile. If an explicit namespace conflicts with the installed daemon,
they fail before writing a Queue tag.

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
- Keep the full machine-readable candidate set, but make the human shortlist concise. There is no universal “top 15” rule; the number depends on the question and evidence quality.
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
When matching or triage rules change, reuse a saved evidence bundle instead of
re-extracting the seed papers:

```powershell
python scripts/triage_reference_candidates.py `
  --evidence-in saved-evidence.json `
  --project-profile "TOPIC 1; TOPIC 2; METHOD 1" `
  --output-json rerun-evidence.json `
  --output-markdown rerun-report.md
```

This reruns library matching and triage against the current Zotero index while
preserving the previously extracted reference occurrences. It does not select
new seeds and it does not import candidates.
