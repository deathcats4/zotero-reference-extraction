/**
 * Read-only Actions & Tags diagnostic for Ethereal Reference.
 * Event: none
 * Operation: custom script
 */
const Zotero = require("Zotero");

function methodNames(value) {
  if (!value) return [];
  const own = Object.keys(value);
  let proto = [];
  try {
    proto = Object.getOwnPropertyNames(Object.getPrototypeOf(value) || {});
  } catch (_) {}
  return [...new Set([...own, ...proto])].sort();
}

const root = Zotero.ZoteroReference;
function resolveViews(value) {
  return [value?.views, value?.api?.views, value?.api]
    .find((candidate) => candidate?.utils) || null;
}

let views = resolveViews(root);
let waitedMs = 0;
while (root && !views && waitedMs < 15000) {
  await Zotero.Promise.delay(500);
  waitedMs += 500;
  views = resolveViews(root);
}
const apiRoot = root?.api;
const utils = views?.utils;

function targetFunctionPaths(start) {
  const targets = new Set(["refreshReferences", "getReferences", "getDOIInfoByCrossref"]);
  const found = [];
  const seen = new Set();
  const queue = [{ value: start, path: "root", depth: 0 }];
  while (queue.length) {
    const current = queue.shift();
    if (!current?.value || (typeof current.value !== "object" && typeof current.value !== "function")) continue;
    if (seen.has(current.value) || current.depth > 5) continue;
    seen.add(current.value);

    let names = [];
    try { names = Object.getOwnPropertyNames(current.value); } catch (_) {}
    for (const name of names) {
      let child;
      try { child = current.value[name]; } catch (_) { continue; }
      const childPath = `${current.path}.${name}`;
      if (typeof child === "function" && targets.has(name)) found.push(childPath);
      if (child && typeof child === "object" && !["data", "hooks", "ztoolkit"].includes(name)) {
        queue.push({ value: child, path: childPath, depth: current.depth + 1 });
      }
    }
  }
  return found;
}

const report = {
  rootAvailable: !!root,
  apiAvailable: !!apiRoot,
  viewsAvailable: !!views,
  waitedMs,
  initializationDeferred: !!root && !views,
  refreshReferences: typeof views?.refreshReferences === "function",
  pdfGetReferences: typeof utils?.PDF?.getReferences === "function",
  crossref: typeof utils?.API?.getDOIInfoByCrossref === "function",
  rootMethods: methodNames(root),
  rootApiMethods: methodNames(apiRoot),
  apiKeys: (() => { try { return Object.getOwnPropertyNames(apiRoot || {}).sort(); } catch (_) { return []; } })(),
  viewMethods: methodNames(views),
  pdfMethods: methodNames(utils?.PDF),
  referenceApiMethods: methodNames(utils?.API),
  targetFunctionPaths: targetFunctionPaths(root),
};

const output = "[Codex Reference Inspect]\n" + JSON.stringify(report, null, 2);
Zotero.debug(output);
return output;
