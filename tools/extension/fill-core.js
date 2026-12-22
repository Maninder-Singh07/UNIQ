"use strict";
/* UniQ autofill core. Two halves:
   1. normalizePacket() - runs in popup / Node tests. Accepts the real
      build_packet() JSON from systems.py, the extension export
      ({schema:"uniq.packet.v1", entries:[...]}), or a flat {field:value} map.
   2. fillInPage(entries, opts) - MUST stay fully self-contained (no closure
      references): chrome.scripting.executeScript serialises the function
      source into the page. It fills, highlights and reports. It never
      clicks, never submits, never touches password/OTP/payment/file/
      checkbox/radio/hidden fields, and never overwrites typed values. */

const SENSITIVE_CANONICAL = new Set(["date_of_birth", "nationality", "passport_number"]);

function normalizePacket(raw) {
  if (!raw || typeof raw !== "object") throw new Error("Packet must be a JSON object.");
  const entries = [];
  const push = (canonical, label, value, sensitive) => {
    if (!canonical || value === null || value === undefined || String(value).trim() === "") return;
    entries.push({
      canonical: String(canonical),
      label: String(label || canonical),
      value: String(value),
      sensitive: Boolean(sensitive) || SENSITIVE_CANONICAL.has(String(canonical)),
    });
  };
  if (Array.isArray(raw.entries)) {                       // uniq.packet.v1 export
    for (const e of raw.entries) push(e.canonical, e.label, e.value, e.sensitive);
  } else if (Array.isArray(raw.fields)) {                 // build_packet() shape
    for (const f of raw.fields) {
      if (f.present === false) continue;
      const action = f.confidence && f.confidence.action;
      if (action === "ask") continue;                     // low confidence: never guess
      push(f.canonical, f.portal_label, f.value, action === "explicit_confirm");
    }
    if (raw.essay && raw.essay.text) push("sop", raw.essay.label || "Personal statement", raw.essay.text, false);
  } else {                                                // flat {canonical: value}
    for (const [k, v] of Object.entries(raw)) {
      if (typeof v === "string" || typeof v === "number") push(k, k, v, false);
    }
  }
  if (!entries.length) throw new Error("No fillable fields found in this packet.");
  return {
    schema: "uniq.packet.v1",
    university: raw.university || null,
    system: (raw.system && (raw.system.key || raw.system)) || null,
    entries,
  };
}

/* Self-contained: everything it needs is declared inside. */
function fillInPage(entries, opts) {
  opts = opts || {};
  var SYN = {
    full_name: ["full name", "legal name", "applicant name", "name"],
    first_name: ["first name", "given name", "forename", "legal name section first name", "sys first"],
    last_name: ["last name", "family name", "surname", "legal name section last name", "sys last"],
    email: ["email", "e mail", "email address", "primary email"],
    phone: ["phone", "mobile", "telephone", "contact number", "cell"],
    date_of_birth: ["date of birth", "dob", "birth date", "birthdate"],
    nationality: ["nationality", "citizenship", "country of citizenship"],
    address: ["home address", "permanent address", "mailing address", "street address", "address"],
    highest_qualification: ["highest qualification", "qualification", "degree", "education level"],
    gpa: ["gpa", "cgpa", "grade point average", "overall percentage", "percentage"],
    sop: ["personal statement", "statement of purpose", "sop", "essay", "motivation letter"],
    predicted_grades: ["predicted grades", "predicted grade"],
    qualifications_history: ["qualifications history", "qualifications"],
    aps_certificate: ["aps certificate", "aps number"],
    activities: ["activities", "extracurricular"],
    honours: ["honours", "honors", "awards"],
  };
  var BLOCKED = /(pass(word|code)?|otp|one.?time|captcha|card|cvv|cvc|bank|iban|ssn|social security|aadhaar|pan number|passport (number|no)|security question)/i;
  var SKIP_TYPES = { password: 1, hidden: 1, file: 1, checkbox: 1, radio: 1, submit: 1, button: 1, image: 1, reset: 1 };

  function norm(s) { return String(s || "").replace(/([a-z0-9])([A-Z])/g, "$1 $2").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim(); }
  function labelText(el) {
    var parts = [el.name, el.id, el.placeholder, el.getAttribute && el.getAttribute("aria-label"),
                 el.getAttribute && el.getAttribute("autocomplete"), el.getAttribute && el.getAttribute("data-field"),
                 /* Workday: data-automation-id="legalNameSection_firstName";
                    Slate: sys:first-style names/ids. norm() splits both. */
                 el.getAttribute && el.getAttribute("data-automation-id"),
                 el.getAttribute && el.getAttribute("title")];
    var labelledBy = el.getAttribute && el.getAttribute("aria-labelledby");
    if (labelledBy && typeof document !== "undefined" && document.getElementById) {
      labelledBy.split(/\s+/).forEach(function (id) {
        var n = document.getElementById(id); if (n) parts.push(n.textContent);
      });
    }
    if (el.id && typeof document !== "undefined" && document.querySelector) {
      var lab = document.querySelector('label[for="' + el.id + '"]');
      if (lab) parts.push(lab.textContent);
    }
    if (el.closest) { var wrap = el.closest("label"); if (wrap) parts.push(wrap.textContent); }
    return norm(parts.filter(Boolean).join(" "));
  }
  function score(entry, hay) {
    var syns = SYN[entry.canonical] || [norm(entry.canonical), norm(entry.label)];
    var best = 0;
    for (var i = 0; i < syns.length; i++) {
      var s = norm(syns[i]); if (!s) continue;
      if (hay === s) best = Math.max(best, 1);
      else if ((" " + hay + " ").indexOf(" " + s + " ") >= 0) best = Math.max(best, 0.85);
      else if (hay.indexOf(s) >= 0) best = Math.max(best, 0.6);
    }
    /* "name" alone must not steal first/last-name fields, and vice versa. */
    if (entry.canonical === "full_name" && /\b(first|last|given|family|sur)name\b|\b(first|last|given|family) name\b/.test(hay)) best = Math.min(best, 0.4);
    if ((entry.canonical === "first_name" || entry.canonical === "last_name") && hay === "name") best = Math.min(best, 0.4);
    return best;
  }
  function toIsoDate(v) {
    var m = String(v).match(/^(\d{4})-(\d{2})-(\d{2})$/); if (m) return v;
    m = String(v).match(/^(\d{1,2})[\/.\-](\d{1,2})[\/.\-](\d{4})$/);
    if (!m) return null;
    var a = +m[1], b = +m[2];
    /* Packet DOB is already portal-formatted; >12 disambiguates, else the
       system hint decides (US = MM/DD, everywhere else DD/MM). */
    var day, mon;
    if (a > 12) { day = a; mon = b; } else if (b > 12) { mon = a; day = b; }
    else if (opts.system === "us_common_app") { mon = a; day = b; } else { day = a; mon = b; }
    function p(n) { return (n < 10 ? "0" : "") + n; }
    return m[3] + "-" + p(mon) + "-" + p(day);
  }
  function setValue(el, value) {
    var proto = el.tagName === "TEXTAREA" ? (typeof HTMLTextAreaElement !== "undefined" && HTMLTextAreaElement.prototype)
              : el.tagName === "SELECT" ? null
              : (typeof HTMLInputElement !== "undefined" && HTMLInputElement.prototype);
    var desc = proto && Object.getOwnPropertyDescriptor(proto, "value");
    if (desc && desc.set) desc.set.call(el, value); else el.value = value;
    ["input", "change", "blur"].forEach(function (t) {
      try { el.dispatchEvent(new Event(t, { bubbles: true })); } catch (e) { /* fake DOM in tests */ }
    });
  }

  var controls = Array.prototype.slice.call(
    document.querySelectorAll("input, textarea, select"));
  var report = { filled: [], skipped: [], unmatched: [], manual: [] };
  var used = new Set();

  entries.forEach(function (entry) {
    if (entry.sensitive && !opts.includeSensitive) {
      report.skipped.push({ canonical: entry.canonical, reason: "sensitive-not-confirmed" }); return;
    }
    var bestEl = null, bestScore = 0;
    controls.forEach(function (el) {
      if (["INPUT", "TEXTAREA", "SELECT"].indexOf(el.tagName) < 0) return;
      if (used.has(el) || el.disabled || el.readOnly) return;
      var type = (el.type || "text").toLowerCase();
      if (SKIP_TYPES[type]) return;
      var hay = labelText(el);
      if (!hay || BLOCKED.test(hay) || BLOCKED.test(el.name || "") || BLOCKED.test(el.id || "")) return;
      if (el.value && String(el.value).trim() !== "") return;   // never overwrite typed data
      var s = score(entry, hay);
      if (type === "email" && entry.canonical === "email") s = Math.max(s, 0.9);
      if (type === "tel" && entry.canonical === "phone") s = Math.max(s, 0.9);
      if (type === "date" && entry.canonical === "date_of_birth") s = Math.max(s, 0.9);
      if (s > bestScore) { bestScore = s; bestEl = el; }
    });
    if (!bestEl || bestScore < 0.6) {
      /* Slate/Workday custom dropdowns (role=combobox divs) are reported
         for manual selection - clicking through them is out of scope and
         one wrong click can change a consent/choice field. */
      var combo = null;
      try {
        Array.prototype.forEach.call(document.querySelectorAll('[role="combobox"], [role="listbox"]'), function (c) {
          if (!combo && score(entry, labelText(c)) >= 0.6) combo = c;
        });
      } catch (e) { /* fake DOM */ }
      if (combo) report.manual.push({ canonical: entry.canonical, reason: "custom-dropdown-select-manually" });
      else report.unmatched.push(entry.canonical);
      return;
    }

    var value = entry.value;
    if (bestEl.tagName === "SELECT") {
      var want = norm(value), chosen = null;
      Array.prototype.forEach.call(bestEl.options || [], function (o) {
        if (!chosen && (norm(o.textContent) === want || norm(o.value) === want)) chosen = o;
      });
      if (!chosen) { report.unmatched.push(entry.canonical); return; }
      value = chosen.value;
    } else if ((bestEl.type || "").toLowerCase() === "date") {
      value = toIsoDate(value);
      if (!value) { report.skipped.push({ canonical: entry.canonical, reason: "unparseable-date" }); return; }
    } else if ((bestEl.type || "").toLowerCase() === "number") {
      var num = String(value).match(/-?\d+(?:\.\d+)?/);
      if (!num) { report.skipped.push({ canonical: entry.canonical, reason: "not-a-number" }); return; }
      value = num[0];
    }
    setValue(bestEl, value);
    used.add(bestEl);
    if (bestEl.style) { bestEl.style.outline = "2px solid #2e7d32"; bestEl.style.outlineOffset = "1px"; }
    report.filled.push({ canonical: entry.canonical, label: entry.label, score: bestScore });
  });
  return report;
}

const UniQFill = { normalizePacket, fillInPage, SENSITIVE_CANONICAL };
if (typeof module !== "undefined" && module.exports) module.exports = UniQFill;
if (typeof window !== "undefined") window.UniQFill = UniQFill;
