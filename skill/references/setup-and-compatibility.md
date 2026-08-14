# Setup and compatibility

## Architecture

```text
Codex / pyzotero
  -> Codex/Queue/Reference/<PROJECT_ID>
  -> Zotero sync
  -> Actions & Tags mainWindowLoad daemon
  -> Ethereal Reference PDF or Crossref API
  -> Zotero result child note
  -> Done/Error state
  -> pyzotero verification
```

Pyzotero is the control plane. Actions & Tags is the in-process executor. Ethereal Reference is the extraction engine. This is not an MCP server.

## Install

1. Confirm Zotero, Actions & Tags, and Ethereal Reference are installed.
2. Fully close Zotero and confirm no `zotero` process remains.
3. Back up the active profile `prefs.js`.
4. Run the installer with the profile directory and this skill directory:

```powershell
node scripts/install_actions_tags_reference_bridge.js "PROFILE_DIR" "SKILL_DIR"
```

5. Confirm the installer preserved unrelated rules and installed only:
   - `codex_reference_inspect`
   - `codex_reference_current_reader`
   - `codex_reference_queue_daemon`
6. Restart Zotero so the `mainWindowLoad` daemon starts.
7. Run `Tools -> Trigger Actions -> Codex: inspect Ethereal Reference API` only when a runtime probe is needed.

Expected probe flags:

```text
rootAvailable=true
viewsAvailable=true
refreshReferences=true
pdfGetReferences=true
crossref=true
```

## Current verified environment

Verified on 2026-08-14:

| Component | Version/result |
| --- | --- |
| Zotero Desktop | 9.0.6 |
| Actions & Tags | 2.5.2 |
| Ethereal Reference | 1.7.5 |
| pyzotero | 1.11.0 |
| Installed rules | Existing 9 preserved; 12 total |

Runtime probes confirmed the PDF and Crossref methods. Live tests produced one 94-candidate PDF result and one 83-candidate Crossref result.

## Troubleshooting

- `wait_timeout`: confirm Zotero is running, synced, and the daemon loaded after restart.
- Queue remains with no Error: the item may lack both a matching current Reader and a DOI, or Reference may still be initializing.
- Error appears: run the inspect action, fix compatibility, then retry with `--retry-errors`.
- Duplicate title match: use the exact parent item key.
- PDF route truncates entries: preserve `review/needs-review`; try the DOI/Crossref route for a more structured candidate list.
- Crossref returns raw/unstructured entries: report them as information-limited; do not invent missing metadata.

After a Reference upgrade, rerun the read-only inspect action before trusting the daemon.
