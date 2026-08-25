/**
 * Lightweight queue daemon for Ethereal Reference.
 *
 * Actions & Tags:
 * - Event: mainWindowLoad
 * - Operation: custom script
 * - Enabled: true
 * - Menu label: blank
 */
const Zotero = require("Zotero");

const PROJECT_ID = "zotero-reference";
const SOURCE_MODE = "auto"; // auto | pdf-current-reader | api
const POLL_SECONDS = 10;
const MAX_PER_TICK = 4;
const LIBRARY_IDS = []; // Empty means the personal library.

const QUEUE_TAG = `Codex/Queue/Reference/${PROJECT_ID}`;
const PROCESSING_TAG = `Codex/Reference-Processing/${PROJECT_ID}`;
const RESULT_TAG = `Codex/Reference-Result/${PROJECT_ID}`;
const DONE_TAG = `Codex/Reference-Done/${PROJECT_ID}`;
const ERROR_TAG = `Codex/Reference-Error/${PROJECT_ID}`;
const REVIEW_TAG = "review/needs-review";
const MARKER_PREFIX = `codex-reference-result:${PROJECT_ID}:`;
const DAEMON_KEY = `reference:${PROJECT_ID}`;

function escapeHTML(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function shortError(error) {
  return String(error?.message || error || "unknown_error")
    .replace(/[A-Za-z]:[\\/][^\n\r]*/g, "<PATH>")
    .slice(0, 500);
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

function parentRegularItem(rawItem) {
  if (rawItem?.isRegularItem?.()) return rawItem;
  if (rawItem?.parentID) {
    const parent = Zotero.Items.get(rawItem.parentID);
    if (parent?.isRegularItem?.()) return parent;
  }
  return null;
}

function creatorText(value) {
  if (typeof value === "string") return value;
  if (!value || typeof value !== "object") return "";
  return value.name || [value.firstName, value.lastName].filter(Boolean).join(" ");
}

function normalizeReference(reference, index, fallbackSource) {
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
    source: String(reference?.source || fallbackSource || "").trim(),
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
    return `<tr><td>${ref.index}</td><td><strong>${escapeHTML(ref.title || ref.text || "Untitled reference")}</strong><br>${escapeHTML(ref.authors.join("; "))}</td><td>${escapeHTML(ref.year)}</td><td>${escapeHTML(ids)}</td><td>${escapeHTML(ref.localItemKey)}</td></tr>`;
  }).join("\n");
  return `<h1>Reference extraction — ${escapeHTML(title)}</h1>
<p><strong>Source:</strong> ${escapeHTML(source)}; <strong>Count:</strong> ${references.length}; <strong>Generated:</strong> ${escapeHTML(generatedAt)}</p>
<p><strong>Review status:</strong> needs_review. These are parser/API candidates, not verified citations.</p>
<table><thead><tr><th>#</th><th>Reference</th><th>Year</th><th>Identifiers</th><th>Local item</th></tr></thead><tbody>${rows}</tbody></table>
<h2>Raw candidates</h2><ol>${references.map((ref) => `<li>${escapeHTML(ref.text || ref.title)}</li>`).join("\n")}</ol>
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

function referenceViews() {
  const root = Zotero.ZoteroReference;
  return [root?.views, root?.api?.views, root?.api]
    .find((candidate) => candidate?.utils) || null;
}

function requireReferenceViews() {
  const views = referenceViews();
  if (!views) throw new Error("reference_api_unavailable_or_initializing");
  return views;
}

function activeReaderForParent(parent) {
  const win = Zotero.getMainWindow();
  const tabID = win?.Zotero_Tabs?.selectedID;
  const reader = tabID ? Zotero.Reader.getByTabID(tabID) : null;
  if (!reader) return null;
  const attachment = reader._item || Zotero.Items.get(reader._itemID);
  const activeParent = attachment?.parentItem || (attachment?.parentID ? Zotero.Items.get(attachment.parentID) : null);
  return activeParent?.id === parent.id ? reader : null;
}

async function extractByPDF(parent, reader) {
  const views = requireReferenceViews();
  const pdfAPI = views.utils.PDF?.getReferences;
  if (typeof pdfAPI !== "function") throw new Error("reference_pdf_api_unavailable");
  const raw = await views.utils.PDF.getReferences(reader, false);
  return { source: "PDF/current-reader", references: (raw || []).map((ref, index) => normalizeReference(ref, index, "PDF")) };
}

async function extractByAPI(parent) {
  const doi = String(parent.getField("DOI") || "").trim();
  if (!doi) return { deferred: true, reason: "doi_missing" };
  const api = requireReferenceViews().utils.API;
  if (typeof api?.getDOIInfoByCrossref !== "function") throw new Error("reference_crossref_api_unavailable");
  const info = await api.getDOIInfoByCrossref(doi);
  const raw = info?.references || [];
  return { source: "API/Crossref", references: raw.map((ref, index) => normalizeReference(ref, index, "API/Crossref")) };
}

function extractionPlan(parent) {
  const reader = activeReaderForParent(parent);
  const doi = String(parent.getField("DOI") || "").trim();
  if (SOURCE_MODE === "pdf-current-reader") {
    return reader ? { method: "pdf", reader } : { deferred: true, reason: "target_pdf_not_current_reader" };
  }
  if (SOURCE_MODE === "api") {
    return doi ? { method: "api" } : { deferred: true, reason: "doi_missing" };
  }
  if (SOURCE_MODE !== "auto") throw new Error(`invalid_source_mode:${SOURCE_MODE}`);
  if (reader) return { method: "pdf", reader };
  return doi ? { method: "api" } : { deferred: true, reason: "target_pdf_not_current_reader_and_doi_missing" };
}

async function extractReferences(parent, plan) {
  if (plan.method === "pdf") return extractByPDF(parent, plan.reader);
  if (plan.method === "api") return extractByAPI(parent);
  throw new Error("invalid_extraction_plan");
}

async function queuedItemsForLibrary(libraryID) {
  const search = new Zotero.Search();
  search.libraryID = libraryID;
  search.addCondition("tag", "is", QUEUE_TAG);
  const ids = await search.search();
  return Zotero.Items.get(ids || []).filter((candidate) => candidate && !candidate.deleted && hasTag(candidate, QUEUE_TAG));
}

async function getQueuedItems() {
  const libraryIDs = LIBRARY_IDS.length ? LIBRARY_IDS : [Zotero.Libraries.userLibraryID];
  const queued = [];
  for (const libraryID of libraryIDs) {
    for (const candidate of await queuedItemsForLibrary(libraryID)) {
      queued.push(candidate);
      if (queued.length >= MAX_PER_TICK) return queued;
    }
  }
  return queued;
}

function ensureState() {
  if (!globalThis.__codexReferenceTimers || typeof globalThis.__codexReferenceTimers.get !== "function") {
    globalThis.__codexReferenceTimers = new Map();
  }
  if (!globalThis.__codexReferenceBusy || typeof globalThis.__codexReferenceBusy.has !== "function") {
    globalThis.__codexReferenceBusy = new Set();
  }
  if (!globalThis.__codexReferenceItemLocks || typeof globalThis.__codexReferenceItemLocks.has !== "function") {
    globalThis.__codexReferenceItemLocks = new Set();
  }
}

async function processOne(rawItem) {
  const parent = parentRegularItem(rawItem);
  if (!parent) throw new Error("queued_item_has_no_regular_parent");
  const lockKey = `${PROJECT_ID}:${parent.libraryID}:${parent.id}`;
  if (globalThis.__codexReferenceItemLocks.has(lockKey)) return { deferred: true, reason: "item_locked" };
  globalThis.__codexReferenceItemLocks.add(lockKey);
  try {
    const plan = extractionPlan(parent);
    if (plan.deferred) return plan;

    addTagOnce(parent, PROCESSING_TAG);
    await parent.saveTx();

    const extracted = await extractReferences(parent, plan);
    if (!extracted.references?.length) throw new Error("reference_result_empty");

    const note = await upsertResultNote(parent, extracted.references, extracted.source);
    removeTagIfPresent(parent, QUEUE_TAG);
    removeTagIfPresent(parent, PROCESSING_TAG);
    removeTagIfPresent(parent, ERROR_TAG);
    addTagOnce(parent, DONE_TAG);
    await parent.saveTx();
    if (rawItem.id !== parent.id) {
      removeTagIfPresent(rawItem, QUEUE_TAG);
      removeTagIfPresent(rawItem, ERROR_TAG);
      addTagOnce(rawItem, DONE_TAG);
      await rawItem.saveTx();
    }
    return { ok: true, count: extracted.references.length, noteKey: note.key, source: extracted.source };
  } catch (error) {
    removeTagIfPresent(parent, PROCESSING_TAG);
    removeTagIfPresent(parent, DONE_TAG);
    addTagOnce(parent, ERROR_TAG);
    try { await parent.saveTx(); } catch (saveError) { Zotero.debug("[Codex Reference Queue] failed to save error state: " + shortError(saveError)); }
    if (rawItem.id !== parent.id) {
      removeTagIfPresent(rawItem, DONE_TAG);
      addTagOnce(rawItem, ERROR_TAG);
      try { await rawItem.saveTx(); } catch (saveError) { Zotero.debug("[Codex Reference Queue] failed to save raw-item error state: " + shortError(saveError)); }
    }
    throw error;
  } finally {
    globalThis.__codexReferenceItemLocks.delete(lockKey);
  }
}

async function processQueueOnce() {
  ensureState();
  if (globalThis.__codexReferenceBusy.has(DAEMON_KEY)) return;
  globalThis.__codexReferenceBusy.add(DAEMON_KEY);
  try {
    if (!referenceViews()) {
      Zotero.debug("[Codex Reference Queue] Ethereal Reference API unavailable or still initializing");
      return;
    }
    const queued = await getQueuedItems();
    for (const rawItem of queued) {
      try {
        const result = await processOne(rawItem);
        Zotero.debug(`[Codex Reference Queue] item=${rawItem.key}; result=${JSON.stringify(result)}`);
      } catch (error) {
        Zotero.debug(`[Codex Reference Queue] item=${rawItem.key}; error=${shortError(error)}`);
      }
    }
  } catch (error) {
    Zotero.debug("[Codex Reference Queue] tick failed: " + shortError(error));
  } finally {
    globalThis.__codexReferenceBusy.delete(DAEMON_KEY);
  }
}

ensureState();
if (globalThis.__codexReferenceTimers.has(DAEMON_KEY)) {
  clearInterval(globalThis.__codexReferenceTimers.get(DAEMON_KEY));
}
globalThis.__codexReferenceTimers.set(DAEMON_KEY, setInterval(processQueueOnce, POLL_SECONDS * 1000));
Zotero.debug(`[Codex Reference Queue] daemon started; project=${PROJECT_ID}; mode=${SOURCE_MODE}; interval=${POLL_SECONDS}s`);
await processQueueOnce();
return `[Codex Reference Queue] active; project=${PROJECT_ID}; mode=${SOURCE_MODE}; queue=${QUEUE_TAG}`;
