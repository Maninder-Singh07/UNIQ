# UniQ Packet Autofill (Chrome extension MVP)

Fills a university portal form from a UniQ application packet — on your
click, in your browser, and **never submits**. This is the supported
alternative to portal automation: Common App / UCAS / uni-assist have no
public submission API for third parties (partner/counsellor integrations
only), and their terms require the applicant to submit themselves.

## Install (developer mode, 1 minute)

1. Open `chrome://extensions`, switch on **Developer mode**.
2. **Load unpacked** → pick this `tools/extension` folder.
3. Open `demo-form.html` in a tab to try it safely first.

## Use

1. In UniQ, export the application packet JSON for a university
   (`build_packet()` output, or the `uniq.packet.v1` export).
2. Click the extension icon → import the packet file (or paste JSON).
3. Open the official portal form, click the extension → **Fill this page**.
4. Identity fields (date of birth, nationality) fill only if you tick the
   confirmation box. Check every green-outlined field, fill anything the
   popup lists as not found, then **submit yourself**.

## Safety design

- Permissions are exactly `activeTab`, `scripting`, `storage` — no host
  permissions, no content script running as you browse, no network calls.
  Access exists only for the tab you clicked on, only when you click Fill.
- Packet is stored only in `chrome.storage.local` on your device;
  "Forget imported packet" deletes it.
- Never touches: password / OTP / captcha / payment / passport-number
  fields, file uploads, checkboxes, radios, hidden or disabled fields.
- Never overwrites anything already typed. Low-confidence (`ask`) packet
  fields are dropped at import — never guessed.
- React/Vue-safe value setting (native setter + bubbling `input`/`change`),
  select matching by option text/value, date inputs converted to ISO using
  the packet's system format (US `MM/DD/YYYY`, else `DD/MM/YYYY`).
- There is no submit/click code path at all; a test greps for it.

## Tests

```bash
node --test tools/extension/tests/fill-core.test.js
```
