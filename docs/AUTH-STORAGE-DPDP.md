# UniQ auth, storage and DPDP design (batch 3, gate stays closed)

Status: design + safe parts only. No account system is live, no real
documents are accepted, and `UNIQ_ENABLE_DOCUMENT_UPLOAD_SOP` must stay
unset until every gate-open check below passes with tests.

## Decision (free tier, verify limits again before signup)
- Supabase free: Postgres + auth + storage + row level security in one
  place. Known limits from batch 1 research: about 50k monthly active
  users, 500 MB database, 1 GB storage, project pauses after about a
  week idle, custom SMTP needed for production email. Re-verify on the
  official pricing page the day of signup; do not trust this note.
- Clerk only if auth alone is needed. Neon only as database fallback.
- No paid plan, no card, without Maninder's explicit yes.

## Data model draft (not executed)
- profiles: user_id (auth uuid, primary key), display_name, created_at,
  consent_notice_version, consented_at, deleted_at.
- student_profiles: id, user_id, payload jsonb (anonymised fields only
  until consent), created_at, updated_at.
- documents: id, user_id, storage_path, kind, sha256, created_at,
  delete_after. Files live in a private bucket, never public URLs;
  access only through short-lived signed URLs after ownership check.
- consent_records: id, user_id, purpose, notice_version, granted_at,
  revoked_at. One row per purpose; revocation stops that purpose.
- correction_reports and feedback: no identity fields required.

Row level security on every user table: select/insert/update/delete
only where user_id = auth.uid(). Service-role key server-only, never
in frontend env. Publishable/anon key is public by design and must be
useless without RLS.

## DPDP consent, in plain terms
- Notice before collection: what, why, how long, who can see it, how
  to withdraw and delete. Separate consent per purpose (profile,
  documents, SOP generation, sharing with a counsellor).
- Under 18: parent/guardian consent flow, or keep the beta rule.
- Retention: documents deleted on request and after a stated period;
  account deletion deletes rows and storage objects, with a log that
  deletion happened (no document content in the log).
- No sale of leads or student data. No sharing with agents without a
  separate, named consent.

## Gate-open checklist (all required, tested)
1. Auth live, email verification, session expiry, logout everywhere.
2. Ownership check on every personal route; test user B cannot read,
   edit or delete user A data by changing an ID (403/404).
3. Private storage, signed URLs expire, upload type/size caps,
   malware/OCR sandbox limits kept.
4. Consent notice versioned, recorded, revocable; deletion works
   end to end including storage objects.
5. Rate limits on auth, upload, SOP and apply; audit log without
   document content or secrets.
6. Privacy page replaced with the full notice; beta wording removed
   only where the real flow exists.
7. Guard scan clean, full test suite green, then Maninder approves
   setting the gate env var. Until then it stays unset.
