/**
 * Extract references from the currently open Zotero PDF Reader and save them
 * into a project-owned Zotero child note.
 *
 * Actions & Tags:
 * - Event: none
 * - Operation: custom script
 * - Menu label: Codex: extract references from current PDF
 */
const Zotero = require("Zotero");

const PROJECT_ID = "zotero-reference";
const RESULT_TAG = `Codex/Reference-Result/${PROJECT_ID}`;
const DONE_TAG = `Codex/Reference-Done/${PROJECT_ID}`;
const ERROR_TAG = `Codex/Reference-Error/${PROJECT_ID}`;
const QUEUE_TAG = `Codex/Queue/Reference/${PROJECT_ID}`;
const REVIEW_TAG = "review/needs-review";
const MARKER_PREFIX = `codex-reference-result:${PROJECT_ID}:`;

function escapeHTML(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function hasTag(zoteroItem, tag) {
  return zoteroItem?.getTags?.().some((entry) => entry.tag === tag) || false;
}

function addTagOnce(zoteroItem, tag) {
  if (zoteroItem && !hasTag(zoteroItem, tag)) zoteroItem.addTag(tag, 0);
}

function removeTagIfPresent(zoteroItem, tag) {
  if (zoteroItem && hasTag(zoteroItem, tag)) zoteroItem.removeTag(tag);
}

function referenceViews() {
  const root = Zotero.ZoteroReference;
  const views = [root?.views, root?.api?.views, root?.api]
    .find((candidate) => candidate?.utils?.PDF?.getReferences);
  if (!views) {
    throw new Error("reference_pdf_api_unavailable");
  }
  return views;
}

function currentReaderContext() {
  const win = Zotero.getMainWindow();
  const tabID = win?.Zotero_Tabs?.selectedID;
  const reader = tabID ? Zotero.Reader.getByTabID(tabID) : null;
  if (!reader) throw new Error("current_pdf_reader_unavailable");

  const attachment = reader._item || Zotero.Items.get(reader._itemID);
  if (!attachment) throw new Error("current_reader_attachment_unavailable");
  const parent = attachment.parentItem || (attachment.parentID ? Zotero.Items.get(attachment.parentID) : null);
  if (!parent?.isRegularItem?.()) throw new Error("current_reader_parent_item_unavailable");
  return { reader, attachment, parent };
}

function creatorText(value) {
  if (typeof value === "string") return value;
  if (!value || typeof value !== "object") return "";
  return value.name || [value.firstName, value.lastName].filter(Boolean).join(" ");
}

function normalizeReference(reference, index) {
  const identifiers = reference?.identifiers || {};
  const localItem = reference?._item;
  return {
    index: index + 1,
    text: String(reference?.text || "").trim(),
    title: String(reference?.title || "").trim(),
    authors: (reference?.authors || []).map(creatorText).filter(Boolean),
    year: String(reference?.year || "").trim(),
    doi: String(identifiers.DOI || "").trim(),
    arxiv: String(identifiers.arXiv || "").trim(),
    cnki: String(identifiers.CNKI || "").trim(),
    url: String(reference?.url || "").trim(),
    source: String(reference?.source || "PDF").trim(),
    localItemKey: String(localItem?.key || "").trim(),
  };
}

function buildResultHTML(parent, references, source) {
  const title = parent.getField("title") || "Untitled";
  const generatedAt = new Date().toISOString();
  const evidenceMarker = JSON.stringify({
    schemaVersion: "1.0.0",
    source,
    references,
  }).replace(/--/g, "- -");
  const rows = references.map((ref) => {
    const ids = [ref.doi && `DOI: ${ref.doi}`, ref.arxiv && `arXiv: ${ref.arxiv}`, ref.cnki && `CNKI: ${ref.cnki}`]
      .filter(Boolean)
      .join("; ");
    return `<tr>
      <td>${ref.index}</td>
      <td><strong>${escapeHTML(ref.title || ref.text || "Untitled reference")}</strong><br>${escapeHTML(ref.authors.join("; "))}</td>
      <td>${escapeHTML(ref.year)}</td>
      <td>${escapeHTML(ids)}</td>
      <td>${escapeHTML(ref.localItemKey)}</td>
    </tr>`;
  }).join("\n");

  return `<h1>Reference extraction — ${escapeHTML(title)}</h1>
<p><strong>Source:</strong> ${escapeHTML(source)}; <strong>Count:</strong> ${references.length}; <strong>Generated:</strong> ${escapeHTML(generatedAt)}</p>
<p><strong>Review status:</strong> needs_review. These are parser/API candidates, not verified citations.</p>
<table>
  <thead><tr><th>#</th><th>Reference</th><th>Year</th><th>Identifiers</th><th>Local item</th></tr></thead>
  <tbody>${rows}</tbody>
</table>
<h2>Raw candidates</h2>
<ol>${references.map((ref) => `<li>${escapeHTML(ref.text || ref.title)}</li>`).join("\n")}</ol>
<p><!-- codex-reference-result-json:${evidenceMarker} --></p>
<p><!-- ${MARKER_PREFIX}${parent.key} --></p>`;
}

function findResultNote(parent) {
  const notes = Zotero.Items.get(parent.getNotes?.() || []);
  return notes.find((note) => note?.isNote?.() && hasTag(note, RESULT_TAG)) || null;
}

async function upsertResultNote(parent, references, source) {
  let note = findResultNote(parent);
  if (!note) {
    note = new Zotero.Item("note");
    note.libraryID = parent.libraryID;
    note.parentID = parent.id;
  }
  note.setNote(buildResultHTML(parent, references, source));
  addTagOnce(note, RESULT_TAG);
  addTagOnce(note, DONE_TAG);
  addTagOnce(note, REVIEW_TAG);
  removeTagIfPresent(note, ERROR_TAG);
  await note.saveTx();
  return note;
}

const { reader, parent } = currentReaderContext();
const views = referenceViews();
const rawReferences = await views.utils.PDF.getReferences(reader, false);
const references = (rawReferences || []).map(normalizeReference);
if (!references.length) throw new Error("reference_pdf_result_empty");

const note = await upsertResultNote(parent, references, "PDF/current-reader");
removeTagIfPresent(parent, QUEUE_TAG);
removeTagIfPresent(parent, ERROR_TAG);
addTagOnce(parent, DONE_TAG);
await parent.saveTx();

return `[Codex Reference] extracted=${references.length}; item=${parent.key}; note=${note.key}; project=${PROJECT_ID}`;
