# Candidate triage

Use triage to turn extracted reference entries into a compact, evidence-backed review shortlist. It is a discovery step, not an import decision.

## Research profile

Describe the active research scope as semicolon-separated phrases. Include materials, processes, methods, deposit or study types, and the main scientific question. Avoid broad terms that apply to most papers in the field. Include compact equivalents in the languages used by candidate titles. The scoring layer uses lexical evidence and cannot infer that a Chinese phrase and an English title are equivalent.

Example shape:

```text
main material or setting; process or mechanism; method; target observation; competing interpretation
```

## Run

Use parent item keys whose Reference result child notes already exist. If the notes do not exist, run the extraction stage first:

```powershell
python scripts/triage_reference_candidates.py ITEM_KEY_1 ITEM_KEY_2 `
  --project-profile "TOPIC 1; TOPIC 2; METHOD 1" `
  --output-json triage-evidence.json `
  --output-markdown triage-report.md
```

Use `--collection-key COLLECTION_KEY` for a processed collection. Add `--enrich-crossref --max-enrich N` when abstracts are needed for the leading DOI candidates. Crossref enrichment is read-only but can be incomplete; `N` is a cost/coverage choice, not a relevance threshold.

The first run builds a lightweight library index. Later runs compare Zotero's library version and load or incrementally update the cache. Use `--no-library-cache` only for diagnostics.

## Interpretation

The script combines:

- exact DOI, Reference local-item-key, and normalized-title library matches;
- topic phrase and token evidence from titles and optional Crossref abstracts;
- recurrence across seed papers;
- metadata completeness;
- source occurrences across the selected seeds.

Treat tiers as queue management:

- `priority_review`: ask Codex to inspect semantically before any import decision;
- `watch`: retain in the candidate report;
- `low_priority`: do not import by default;
- `uncertain`: repair or verify metadata first.

Scores are ordering signals, not publication-quality relevance judgments and not key-paper labels. Codex should use the evidence bundle to inspect the highest-ranked candidates against the research question, explain promotions or demotions, and state what remains unknown. If the title/abstract evidence is insufficient, mark the candidate uncertain instead of pretending to have read the paper.

Do not hand the user the raw `priority_review` or `watch` table as the final
answer. Produce a compact decision view with four outcomes: `建议导入`, `库内已有`,
`暂不导入`, and `信息不足`. For each suggested import, include the title, DOI and
DOI URL, the scientific branch it adds, and the evidence used. If no candidate
survives semantic review, say so; never promote papers merely to fill a quota.
The number of suggestions is determined by distinct value, not by a fixed top-N.

## Evidence output

The JSON output is `reference-evidence.schema.json` version `1.0.0`. Each
candidate records `candidateId`, normalized identifiers, every seed occurrence
(`seedKey`, result-note key, reference index, source), a conservative
`libraryMatch` (`status`, `method`, `confidence`, `matchedKeys`), and separate
`triage` evidence (`tier`, `score`, `reasons`, `uncertainties`). The report is
not an import list.

The JSON evidence bundle is the reproducible machine-readable output. It records
the seed occurrences, library matching method, confidence, topic evidence, and
uncertainties. The Markdown report is a compact human view. Neither output
changes Zotero or constitutes an import plan.

Failure downgrades are explicit: a missing result note makes the seed a
warning, malformed/truncated PDF rows remain uncertain, missing Crossref
abstracts enter `uncertainties`, a fuzzy title is only `possible_match`, and
network enrichment failure does not prevent offline triage.

## Safety

This script does not update Zotero. Keep matching conservative. Enable `--fuzzy-title` only to surface possible matches; never treat them as confirmed duplicates. Do not infer relevance from citation counts alone.

The documented fixture acceptance counts that distinguish `possible_match` from
`missing` use `--fuzzy-title` explicitly; without it, the conservative title
suggestion branch is not included.
