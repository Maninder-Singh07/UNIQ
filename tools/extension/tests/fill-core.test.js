"use strict";
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const { normalizePacket, fillInPage } = require("../fill-core.js");

function el(props) {
  return Object.assign({
    tagName: "INPUT", type: "text", name: "", id: "", placeholder: "",
    value: "", disabled: false, readOnly: false, style: {}, options: [],
    getAttribute: () => null, closest: () => null,
    dispatchEvent: () => true,
  }, props);
}
function withDom(controls, fn) {
  global.document = {
    querySelectorAll: (sel) => (sel.includes("role=") ? controls.filter((c) => c.role) : controls),
    querySelector: () => null,
  };
  try { return fn(); } finally { delete global.document; }
}
const sample = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "sample-packet.json"), "utf8"));

test("normalizePacket accepts build_packet shape, drops missing/ask, flags sensitive", () => {
  const p = normalizePacket(sample);
  assert.equal(p.schema, "uniq.packet.v1");
  assert.equal(p.system, "us_common_app");
  assert.ok(!p.entries.some((e) => e.canonical === "address"));
  assert.equal(p.entries.find((e) => e.canonical === "date_of_birth").sensitive, true);
  assert.ok(p.entries.some((e) => e.canonical === "sop"));
  assert.throws(() => normalizePacket({ fields: [] }), /No fillable/);
  assert.equal(normalizePacket({ email: "a@b.c" }).entries[0].canonical, "email");
});

test("fill: matches labels, converts US date, selects, never overwrites/blocks", () => {
  const controls = [
    el({ name: "first_name" }), el({ name: "surname" }), el({ name: "applicant_name" }),
    el({ name: "email", type: "email", value: "already-typed@example.com" }),
    el({ name: "mobile", type: "tel" }), el({ name: "dob", type: "date" }),
    el({ tagName: "SELECT", type: "select-one", name: "nationality",
         options: [{ value: "", textContent: "Select" }, { value: "Indian", textContent: "Indian" }] }),
    el({ name: "cgpa", type: "number" }),
    el({ tagName: "TEXTAREA", type: "textarea", name: "essay" }),
    el({ name: "password", type: "password" }), el({ name: "otp" }),
    el({ name: "consent", type: "checkbox" }),
  ];
  const p = normalizePacket(sample);
  const report = withDom(controls, () =>
    fillInPage(p.entries, { includeSensitive: true, system: p.system }));
  const byName = Object.fromEntries(controls.map((c) => [c.name, c.value]));
  assert.equal(byName.first_name, "Asha");
  assert.equal(byName.surname, "Example");
  assert.equal(byName.applicant_name, "Asha Example");
  assert.equal(byName.email, "already-typed@example.com"); // never overwrite
  assert.equal(byName.mobile, "+91 90000 00000");
  assert.equal(byName.dob, "2005-06-18");                  // MM/DD/YYYY -> ISO
  assert.equal(byName.nationality, "Indian");
  assert.equal(byName.cgpa, "8.4");
  assert.match(byName.essay, /Example essay/);
  assert.equal(byName.password, "");
  assert.equal(byName.otp, "");
  assert.ok(report.unmatched.includes("email"));           // occupied, reported honestly
});

test("fill: sensitive fields skipped unless explicitly confirmed", () => {
  const controls = [el({ name: "dob", type: "date" }), el({ name: "nationality" })];
  const p = normalizePacket(sample);
  const report = withDom(controls, () => fillInPage(p.entries, { system: p.system }));
  assert.equal(controls[0].value, "");
  assert.ok(report.skipped.some((s) => s.canonical === "date_of_birth"));
});

test("extension is least-privilege and has no submit/click/network path", () => {
  const dir = path.join(__dirname, "..");
  const manifest = JSON.parse(fs.readFileSync(path.join(dir, "manifest.json"), "utf8"));
  assert.deepEqual(manifest.permissions.sort(), ["activeTab", "scripting", "storage"]);
  assert.equal(manifest.host_permissions, undefined);
  assert.equal(manifest.content_scripts, undefined);
  const code = ["fill-core.js", "popup.js"].map((f) => fs.readFileSync(path.join(dir, f), "utf8")).join("\n");
  assert.doesNotMatch(code, /\.submit\s*\(|\.click\s*\(|fetch\s*\(|XMLHttpRequest|sendBeacon/);
});

test("Workday data-automation-id + Slate sys: names; custom dropdown manual", () => {
  const wd = (aid) => el({ getAttribute: (k) => (k === "data-automation-id" ? aid : null) });
  const controls = [
    wd("legalNameSection_firstName"), wd("legalNameSection_lastName"),
    el({ name: "sys:email" }),
    el({ tagName: "DIV", role: "combobox", name: "",
         getAttribute: (k) => (k === "aria-label" ? "Nationality" : null) }),
  ];
  const p = normalizePacket(sample);
  const report = withDom(controls, () =>
    fillInPage(p.entries, { includeSensitive: true, system: p.system }));
  assert.equal(controls[0].value, "Asha");
  assert.equal(controls[1].value, "Example");
  assert.equal(controls[2].value, "asha@example.com");
  assert.ok(report.manual.some((m) => m.canonical === "nationality"));
});
