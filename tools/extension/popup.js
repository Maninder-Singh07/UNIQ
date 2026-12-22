"use strict";
/* Popup logic. Packet lives only in chrome.storage.local on this device.
   No network calls anywhere in this extension. Filling happens only on the
   Fill click, via activeTab + scripting (temporary access to that one tab). */

const $ = (id) => document.getElementById(id);
let packet = null;

function show(msg, warn) {
  $("status").textContent = msg;
  $("status").className = warn ? "warn" : "";
}
function render() {
  if (!packet) {
    $("packetInfo").textContent = "No packet imported yet.";
    $("fill").disabled = true;
    return;
  }
  const sensitive = packet.entries.filter((e) => e.sensitive).length;
  $("packetInfo").textContent =
    `${packet.university || "Packet"} — ${packet.entries.length} fields` +
    (packet.system ? ` (${packet.system})` : "") +
    (sensitive ? `, ${sensitive} identity field(s) need the tick below` : "") + ".";
  $("fill").disabled = false;
}
async function save() {
  if (packet) await chrome.storage.local.set({ uniqPacket: packet });
  else await chrome.storage.local.remove("uniqPacket");
  render();
}
function importText(text) {
  try {
    packet = window.UniQFill.normalizePacket(JSON.parse(text));
    save();
    show("Packet imported. Open the portal form, then click Fill this page.");
  } catch (e) {
    show("Could not import: " + e.message, true);
  }
}

$("import").addEventListener("click", () => importText($("paste").value));
$("file").addEventListener("change", async () => {
  const f = $("file").files[0];
  if (f) importText(await f.text());
});
$("clear").addEventListener("click", () => { packet = null; save(); show("Packet forgotten."); });

$("fill").addEventListener("click", async () => {
  if (!packet) return;
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !tab.id || /^(chrome|about|edge):/.test(tab.url || "")) {
    show("Open the university portal form in this tab first.", true);
    return;
  }
  try {
    const results = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: window.UniQFill.fillInPage,
      args: [packet.entries, {
        includeSensitive: $("sensitive").checked,
        system: packet.system,
      }],
    });
    const r = results && results[0] && results[0].result;
    if (!r) { show("Nothing was filled (page may block extensions). Use the packet copy-paste guide.", true); return; }
    const lines = [`Filled ${r.filled.length}: ${r.filled.map((f) => f.label).join(", ") || "—"}`];
    if (r.unmatched.length) lines.push(`Not found on this page (fill manually): ${r.unmatched.join(", ")}`);
    if (r.skipped.length) lines.push(`Skipped: ${r.skipped.map((s) => `${s.canonical} (${s.reason})`).join(", ")}`);
    if (r.manual && r.manual.length) lines.push(`Select manually (custom dropdown): ${r.manual.map((s) => s.canonical).join(", ")}`);
    lines.push("Check every green-outlined field, then submit yourself. UniQ never submits.");
    show(lines.join("\n"));
  } catch (e) {
    show("Could not fill this page: " + e.message, true);
  }
});

chrome.storage.local.get("uniqPacket").then((data) => {
  packet = data.uniqPacket || null;
  render();
});
