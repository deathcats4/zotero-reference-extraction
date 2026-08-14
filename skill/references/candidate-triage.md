# Candidate triage

Use triage to reduce a large extracted reference list before any import decision.

## Project profile

Describe the active research scope as semicolon-separated phrases. Include materials, processes, methods, deposit or study types, and the main scientific question. Avoid broad terms that apply to most papers in the field.

Example:

```text
roll-front uranium deposits; pyrite microstructure; sulfur isotopes; sulfate-reducing bacteria; Fe-Ti oxides; uranium reduction and precipitation
```

## Run

Use parent item keys whose Reference result child notes already exist:

```powershell
python scripts/triage_reference_candidates.py ITEM_KEY_1 ITEM_KEY_2 `
  --project-profile "TOPIC 1; TOPIC 2; METHOD 1" `
  --output-json triage-evidence.json `
  --output-markdown triage-report.md
```

Use `--collection-key COLLECTION_KEY` for a processed collection. Add `--enrich-crossref --max-enrich 25` when abstracts are needed for the leading DOI candidates. Crossref enrichment is read-only but can be incomplete.

The first run builds a lightweight library index. Later runs compare Zotero's library version and load or incrementally update the cache. Use `--no-library-cache` only for diagnostics.

## Interpretation

The script combines:

- exact DOI, Reference local-item-key, and normalized-title library matches;
- topic phrase and token evidence from titles and optional Crossref abstracts;
- recurrence across seed papers;
- metadata completeness;
- a hard cap on missing candidates recommended for review.

Treat tiers as queue management:

- `priority_review`: ask Codex to inspect semantically before any import decision;
- `watch`: retain in the candidate report;
- `low_priority`: do not import by default;
- `uncertain`: repair or verify metadata first.

Scores are not publication-quality relevance judgments. Codex should read the evidence bundle, check the highest-ranked titles against the research question, explain promotions or demotions, and ask for approval before any import workflow.

## Safety

This script does not update Zotero. Keep matching conservative. Enable `--fuzzy-title` only to surface possible matches; never treat them as confirmed duplicates. Do not infer relevance from citation counts alone.
