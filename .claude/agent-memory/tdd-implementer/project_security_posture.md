---
name: project-security-posture
description: Security hardening decisions and accepted-risk list for the edit/ video editor
metadata:
  type: project
---

The `edit/` app is a LOCAL single-user MVP. Security fixes must be simple and proportionate.

**Hardening applied (2026-05-17):**
- `app/api/routes.py` — `job_id` is validated as a uuid4 (`_is_valid_job_id`) at the
  start of `GET /jobs/{id}` and `/output`; `/output` also does an `os.path.realpath`
  + `os.path.commonpath` containment check against the storage root before serving.
- `app/jobs/runner.py` — stage failures log full detail server-side via `logger.exception`
  but persist only a generic `"Processing failed during the <stage> stage."` to the job row.
- `app/db/jobs.py` — `_set_field` validates `column` against `_UPDATABLE_COLUMNS` frozenset.

**Accepted-as-is for the MVP (do NOT "fix" these):** client-trusted MIME type (no
content sniffing), no disk quota/cleanup, unvalidated `EDIT_STORAGE_ROOT` env var,
no CSRF protection, broad localhost CORS, OpenAI errors masked by the 0.5 fallback.

**Why:** owner classified these as acceptable for a local single-user app; "fixing"
them is out of scope and adds churn.

**How to apply:** When touching the API/runner/db, keep the hardening above intact.
Do not change the REST contract shape, DTOs, or pipeline behavior. Before adding a
security control, check it is not on the accepted-risk list.
