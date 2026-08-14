#!/usr/bin/env node
"use strict";

/**
 * Install or update the Codex × Ethereal Reference rules in Actions & Tags.
 *
 * Preconditions:
 * - Zotero is fully closed.
 * - Run this script from a trusted local checkout.
 *
 * The installer preserves all unrelated prefs and Actions & Tags rules, writes
 * a timestamped backup beside prefs.js, and verifies the serialized result.
 */

const crypto = require("crypto");
const fs = require("fs");
const path = require("path");

const profileDir = process.argv[2];
const bridgeDir = process.argv[3] || path.resolve(__dirname, "..");

if (!profileDir) {
  throw new Error("Usage: node install_actions_tags_reference_bridge.js PROFILE_DIR [BRIDGE_DIR]");
}

const prefsPath = path.join(profileDir, "prefs.js");
if (!fs.existsSync(prefsPath)) throw new Error(`prefs.js not found: ${prefsPath}`);

const sourceFiles = {
  codex_reference_inspect: "actions-tags-reference-inspect.js",
  codex_reference_current_reader: "actions-tags-reference-current-reader.js",
  codex_reference_queue_daemon: "actions-tags-reference-queue-daemon.js",
};

const source = Object.fromEntries(
  Object.entries(sourceFiles).map(([id, filename]) => {
    const filePath = path.join(bridgeDir, "scripts", filename);
    if (!fs.existsSync(filePath)) throw new Error(`bridge script not found: ${filePath}`);
    return [id, fs.readFileSync(filePath, "utf8")];
  }),
);

const showNowhere = {
  item: false,
  collection: false,
  tools: false,
  reader: false,
  readerAnnotation: false,
};

const rules = {
  codex_reference_inspect: {
    name: "Codex Reference API Inspect",
    event: 0,
    operation: 4,
    data: source.codex_reference_inspect,
    shortcut: "",
    enabled: true,
    menu: "Codex: inspect Ethereal Reference API",
    showInMenu: { ...showNowhere, tools: true },
  },
  codex_reference_current_reader: {
    name: "Codex Reference Extract Current PDF",
    event: 0,
    operation: 4,
    data: source.codex_reference_current_reader,
    shortcut: "",
    enabled: true,
    menu: "Codex: extract references from current PDF",
    showInMenu: { ...showNowhere, reader: true },
  },
  codex_reference_queue_daemon: {
    name: "Codex Reference Queue Daemon",
    event: 9,
    operation: 4,
    data: source.codex_reference_queue_daemon,
    shortcut: "",
    enabled: true,
    menu: "",
    showInMenu: { ...showNowhere },
  },
};

function prefMap(text) {
  const map = new Map();
  for (const match of text.matchAll(/^user_pref\("([^"]+)", (.+)\);$/gm)) {
    try {
      map.set(match[1], JSON.parse(match[2]));
    } catch (error) {
      throw new Error(`Could not parse preference ${match[1]}: ${error.message}`);
    }
  }
  return map;
}

function escapeRegExp(value) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function setUserPref(text, key, value) {
  const line = `user_pref(${JSON.stringify(key)}, ${JSON.stringify(value)});`;
  const matcher = new RegExp(`^user_pref\\("${escapeRegExp(key)}", .+\\);$`, "m");
  if (matcher.test(text)) return text.replace(matcher, line);

  const anchor = /^user_pref\("extensions\.actionsTags\.rulesInit", .+\);$/m;
  if (!anchor.test(text)) throw new Error(`Cannot find insertion anchor for ${key}`);
  return text.replace(anchor, `${line}\n$&`);
}

function sha256(value) {
  return crypto.createHash("sha256").update(value, "utf8").digest("hex");
}

const originalText = fs.readFileSync(prefsPath, "utf8");
const originalPrefs = prefMap(originalText);
const rawRuleIDs = originalPrefs.get("extensions.actionsTags.rules");
if (typeof rawRuleIDs !== "string") throw new Error("Actions & Tags rule list is missing");

const existingRuleIDs = JSON.parse(rawRuleIDs);
if (!Array.isArray(existingRuleIDs)) throw new Error("Actions & Tags rule list is not an array");

const installedIDs = Object.keys(rules);
const mergedRuleIDs = [...existingRuleIDs];
for (const id of installedIDs) {
  if (!mergedRuleIDs.includes(id)) mergedRuleIDs.push(id);
}

let updatedText = setUserPref(
  originalText,
  "extensions.actionsTags.rules",
  JSON.stringify(mergedRuleIDs),
);
for (const [id, rule] of Object.entries(rules)) {
  updatedText = setUserPref(
    updatedText,
    `extensions.actionsTags.rules.${id}`,
    JSON.stringify(rule),
  );
}

const stamp = new Date().toISOString().replace(/[:.]/g, "-");
const backupPath = path.join(profileDir, `prefs.js.codex-reference-bridge-${stamp}.bak`);
const tempPath = path.join(profileDir, `prefs.js.codex-reference-bridge-${process.pid}.tmp`);

fs.copyFileSync(prefsPath, backupPath, fs.constants.COPYFILE_EXCL);
try {
  fs.writeFileSync(tempPath, updatedText, "utf8");

  const verifiedPrefs = prefMap(fs.readFileSync(tempPath, "utf8"));
  const verifiedIDs = JSON.parse(verifiedPrefs.get("extensions.actionsTags.rules"));
  for (const id of installedIDs) {
    if (!verifiedIDs.includes(id)) throw new Error(`Verification failed: rule list missing ${id}`);
    const installedRule = JSON.parse(verifiedPrefs.get(`extensions.actionsTags.rules.${id}`));
    if (installedRule.data !== rules[id].data) throw new Error(`Verification failed: script mismatch for ${id}`);
    if (installedRule.event !== rules[id].event || installedRule.operation !== 4 || !installedRule.enabled) {
      throw new Error(`Verification failed: rule settings mismatch for ${id}`);
    }
  }

  fs.copyFileSync(tempPath, prefsPath);
  fs.unlinkSync(tempPath);
} catch (error) {
  if (fs.existsSync(tempPath)) fs.unlinkSync(tempPath);
  throw error;
}

console.log(JSON.stringify({
  prefsPath,
  backupPath,
  existingRuleCount: existingRuleIDs.length,
  finalRuleCount: mergedRuleIDs.length,
  installed: Object.entries(rules).map(([id, rule]) => ({
    id,
    name: rule.name,
    event: rule.event,
    menu: rule.menu,
    scriptSHA256: sha256(rule.data),
  })),
}, null, 2));
