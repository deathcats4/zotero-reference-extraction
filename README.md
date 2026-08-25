# Zotero Reference Extraction Skill

A Codex skill that extracts reference lists in Zotero, compares the resulting
candidates with the local library, and produces a compact review shortlist.

It uses a two-process bridge:

```text
Codex / pyzotero
  -> queue tag in Zotero
  -> Actions & Tags daemon
  -> Ethereal Reference PDF or Crossref extraction
  -> Zotero child note with candidates
  -> multi-seed merge and local-library matching
  -> evidence bundle and review shortlist
```

The queue supports one paper, multiple Zotero item keys, or an entire
collection. Extracted references are saved as **candidates for review**; they
are not automatically imported as authoritative citations. The skill does not
depend on a separate research workspace.

> 中文简介：这个项目把 Codex、pyzotero、Actions & Tags 和 Ethereal Reference 串起来，让 AI 能通过队列自动处理 Zotero 文献的参考文献提取，并把结果写回子笔记。

## Requirements

- Zotero Desktop
- [Actions & Tags for Zotero](https://github.com/windingwind/zotero-actions-tags)
- [Ethereal Reference](https://github.com/MuiseDestiny/zotero-reference)
- Python 3.10+ and `pyzotero`
- A Zotero Web API key with write access to the target library
- Codex, if you want the agent-driven workflow

The bridge calls internal Ethereal Reference APIs. Plugin upgrades can change those APIs, so run the included inspect action after upgrading either Zotero plugin.

## Install the Codex skill

Clone the repository and copy the `skill` directory into your personal Codex skills directory:

```powershell
git clone https://github.com/deathcats4/zotero-reference-extraction.git
Copy-Item -Recurse -Force `
  .\zotero-reference-extraction\skill `
  "$env:USERPROFILE\.codex\skills\zotero-reference-extraction"
pip install -r .\zotero-reference-extraction\requirements.txt
```

Restart Codex after installing the skill.

## Install the Zotero bridge

Fully close Zotero first, then run:

```powershell
node .\skill\scripts\install_actions_tags_reference_bridge.js `
  "C:\path\to\your\Zotero\Profiles\profile.default" `
  ".\skill"
```

The installer backs up `prefs.js`, preserves unrelated Actions & Tags rules, and installs three rules:

- `codex_reference_inspect`
- `codex_reference_current_reader`
- `codex_reference_queue_daemon`

Restart Zotero so the daemon loads. See [setup and compatibility](skill/references/setup-and-compatibility.md) for runtime probes and troubleshooting.

## Configure pyzotero

Set credentials in the process environment; do not commit them to this repository:

```powershell
$env:ZOTERO_LIBRARY_ID = "your-library-id"
$env:ZOTERO_LIBRARY_TYPE = "user"
$env:ZOTERO_API_KEY = "your-api-key"
```

For a group library, set `ZOTERO_LIBRARY_TYPE` to `group` and use the group library ID.

## Usage

Process one paper and wait for a verified Zotero result note:

```powershell
python .\skill\scripts\run_reference_extraction.py `
  --title "Exact paper title"
```

You can also use a Zotero parent-item or attachment key:

```powershell
python .\skill\scripts\run_reference_extraction.py --key ITEM_KEY
```

Queue a batch of items:

```powershell
python .\skill\scripts\queue_reference_items.py ITEM_KEY_1 ITEM_KEY_2 ITEM_KEY_3
```

Queue all top-level items in a collection:

```powershell
python .\skill\scripts\queue_reference_items.py --collection-key COLLECTION_KEY
```

Use `--dry-run` to resolve targets without writing to Zotero. Use `--retry-errors` only after reviewing the failure and fixing its cause.

After extracting one or more seed papers, merge their candidates, compare them
with the current Zotero library, and generate a review report:

```powershell
python .\skill\scripts\triage_reference_candidates.py `
  ITEM_KEY_1 ITEM_KEY_2 `
  --project-profile "TOPIC; MATERIAL; PROCESS; METHOD" `
  --output-json .\triage-evidence.json `
  --output-markdown .\triage-report.md
```

The evidence bundle records extraction provenance, cross-seed recurrence,
matching method, confidence, and uncertainty. The report is an ordering aid;
the final decision should distinguish `suggested import`, `already in library`,
`do not import yet`, and `insufficient information`.

For offline regression without Zotero credentials, use the included fixture:

```powershell
python .\skill\scripts\triage_reference_candidates.py `
  --fixture .\skill\tests\fixtures\two-seed-input.json `
  --project-profile "TOPIC; MATERIAL; PROCESS; METHOD" `
  --output-json .\triage-evidence.json `
  --output-markdown .\triage-report.md
```

## Extraction routes

- **PDF route:** when the queued item is open in the current Zotero Reader, the daemon asks Ethereal Reference to parse the PDF.
- **Crossref route:** otherwise, if the parent item has a DOI, the daemon requests Crossref reference data through Ethereal Reference.
- **Deferred:** when neither route is available, the queue stays in place instead of fabricating a result.

## Safety model

- Credentials come only from environment variables.
- Existing Zotero metadata and Related items are not overwritten.
- A run counts as successful only when the queue tag is removed, the Done tag exists, no Error tag exists, and a matching child note contains a positive candidate count.
- PDF truncation and unstructured Crossref entries remain marked for review.
- A candidate missing from Zotero is not automatically worth importing.
- Triage is read-only and requires explicit approval before any later import or download.

## Validation

```powershell
python .\skill\scripts\static_checks.py
python -m unittest discover -s .\skill\tests -v
```

The repository also runs these checks in GitHub Actions.

## License

[MIT](LICENSE)
