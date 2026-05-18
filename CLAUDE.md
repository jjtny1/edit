# CLAUDE.md

## Agent-First Workflow (Mandatory)

This project uses an **agent-first workflow**. Delegate work to specialized
agents wherever possible rather than doing it inline. The phases below run in
order, every time.

### Phase 1 — Plan (feature-architect-planner)

- For any non-trivial goal, launch the **feature-architect-planner** agent to
  produce a **detailed** plan.
- The planner must ask questions **iteratively** with the user, refining the
  plan until the user explicitly approves it.
- **NO WORK IS DONE UNTIL THE USER APPROVES THE PLAN.** No code, no tests, no
  files — nothing is implemented before approval.

### Phase 2 — Implement (tdd-implementer, fanned out)

- Once the plan is approved, **fan it out to multiple tdd-implementer agents**
  in parallel whenever the plan decomposes into independent workstreams.
- Each tdd-implementer follows **test-driven development** closely: write a
  failing test, write the minimal code to pass it, refactor, repeat.

### Phase 3 — Verify

After implementation, run these review agents to confirm the code is good:

- **qa-feature-verifier** — verifies the implementation against the approved
  plan and checks unit/integration/e2e test coverage.
- **security-vulnerability-auditor** — audits for security vulnerabilities.
- **code-elegance-reviewer** — reviews for elegance, simplicity, readability,
  and duplication.

Address any issues these agents raise before considering the work complete.

## Rules

1. Default to delegating to agents; only do work inline when an agent does not
   fit or the task is trivial.
2. Never skip the planning phase or implement ahead of user approval.
3. Prefer parallel fan-out of implementers over sequential work.
4. Verification (Phase 3) is not optional.

## Bug reports

Known and resolved bugs are documented under **`.claude/bugs/`**, one Markdown
file per bug (`.claude/bugs/<detailed-bug-name>.md`). Each report records
status, severity, area, root cause, reproduction, fix, and verification.

- **Any agent** should check `.claude/bugs/` for relevant context before
  diagnosing an issue or touching the affected area — a prior report may already
  explain the cause and the fix.
- When a new bug is found, add a report there. When one is fixed, update its
  report's status rather than deleting it (the history is the value).

---

## Project: Beat-Synced Video Editor

**Path:** `/Users/Satoshi/go/src/github.com/jjtny1/edit`
**Full design spec:** [docs/DESIGN.md](docs/DESIGN.md) — authoritative; read it
before any change.

A local-first web app: upload 1–10 videos + one audio track → detect beats
(librosa) → slice candidate clips → score them with a vision model → assemble
a vertical 9:16 beat-cut reel trimmed to a user-specified duration → download
the mp4.

### Architecture

- **Backend** — Python 3.9 + FastAPI. Entrypoint `app/main.py` (`app` object;
  run `uvicorn app.main:app`). One job at a time via an in-process
  single-worker `ThreadPoolExecutor` (`app/jobs/runner.py`).
- **Frontend** — plain HTML/JS SPA in `web/`, no build step, served by FastAPI
  at `/`. Polls `GET /jobs/{id}` every ~1.5s.
- **Pipeline** — five stages, frozen pure-ish signatures over frozen DTOs
  (`app/pipeline/dto.py`): `ingest → beats → candidates → score → assemble`.
  Only `assemble` shells out to ffmpeg. Shared ffmpeg helper +
  `PipelineError` hierarchy live in `app/pipeline/ffmpeg.py`.
- **Vision** — `VisionScorer` ABC in `app/pipeline/scorers/`. `StubScorer` is
  the offline default; `OpenAIScorer` is used only when `OPENAI_API_KEY` is
  set. `get_scorer()` is the factory.
- **Persistence** — SQLite at `storage/edit.db`, single `jobs` table
  (`app/db/`). Artifacts under `storage/jobs/{job_id}/` (`inputs/`, `work/`,
  `output/reel.mp4`). `storage/` is gitignored.
- **REST contract** (frozen): `POST /jobs`, `GET /jobs/{id}`,
  `GET /jobs/{id}/output`, `GET /health`. CORS limited to localhost; no auth.

### Locked design decisions

- Target duration is user-specified, validated 5–120s.
- Cuts land on every Nth beat; cadence default 2, configurable.
- Vertical framing is **blur-pad** (fit + blurred background fill), 1080×1920.
- Clip scoring caps at 60 candidates; excess get neutral 0.5. Footage shorter
  than target → clip reuse + a non-fatal warning on the job.

### Tests

`pytest` (141 tests, fully offline) + `node tests/test_frontend.js` (24
assertions). ffmpeg-dependent tests carry `@pytest.mark.ffmpeg` and auto-skip
when ffmpeg is absent. `tests/fixtures/` holds tiny generated media.
`tests/test_e2e.py` runs the whole pipeline wired together.

### Findings / learnings (carry forward)

- The `settings` singleton in `app/config.py` is frozen at import time. Use the
  singleton, not fresh `Settings()`. Tests that depend on env changes must
  rebind it (see the `tmp_storage` fixture pattern in `tests/conftest.py`).
- ffmpeg/ffprobe args: route every file path through `safe_path()` in
  `app/pipeline/ffmpeg.py` (guards against a path being read as a flag). Never
  use `shell=True`.
- Route handlers taking `{id}` validate it is a real uuid and confirm resolved
  output paths stay within the storage root before serving.
- Job `error` fields are sanitized — raw ffmpeg stderr is logged server-side,
  not returned to clients.
- Accepted, out-of-scope for the MVP: no disk quota/cleanup of `storage/`,
  client-trusted upload MIME types, no CSRF. Revisit only if exposed beyond
  localhost.
- Requires `ffmpeg`/`ffprobe` on `PATH` (`brew install ffmpeg`).
- The four SPA views (`view-upload/progress/result/failed`) are toggled by the
  `hidden` attribute in `switchView()`. The progress/result/failed sections are
  `class="panel panel--centered"`, and `.panel--centered { display: flex }`
  beats the UA `[hidden]` rule on specificity — so `web/style.css` carries an
  explicit `[hidden] { display: none !important; }` rule. Keep it; without it
  inactive views render stacked on top of each other.
- Clip reuse (`_REUSE_WARNING` in `app/pipeline/score.py`) is triggered when the
  distinct candidate pool is exhausted — i.e. `candidate-count < segment-count`,
  NOT by total footage duration. Candidates are fixed 2.0s windows
  (`candidates.py`), so footage longer than the target can still trigger reuse.
  The warning text must describe candidate exhaustion, not "footage shorter
  than target".

### Browser testing — uploading files into the page

The Claude-in-Chrome `file_upload` tool fails with `{"code":-32000,"message":
"Not allowed"}` in this environment — the CDP `DOM.setFileInputFiles` call is
blocked, so files cannot be pushed into `<input type=file>` directly. This is
an environment limitation, NOT an app bug, and retrying does not help.

Workaround that does work — make the browser fetch the files itself:

1. Copy the media somewhere readable and serve it over HTTP with CORS, e.g. a
   `python3 http.server` in the media dir with a handler that adds
   `Access-Control-Allow-Origin: *` in `end_headers()`. (`local_test/` holds 7
   sample `.MOV` clips + one `.mp3` for a full-size run.)
2. In the page, via the `javascript_tool`, `fetch()` each file, wrap the blob
   in a `File`, load them into the input through a `DataTransfer`, and dispatch
   a `change` event so the SPA's handlers fire:
   ```js
   const dt = new DataTransfer();
   files.forEach(f => dt.items.add(f));   // f = new File([blob], name, {type})
   input.files = dt.files;
   input.dispatchEvent(new Event('change', {bubbles: true}));
   ```
   The inputs' `accept` attrs are `video/mp4,video/quicktime` and
   `audio/mpeg,audio/wav` — set each `File`'s `type` accordingly (`.MOV` →
   `video/quicktime`, `.mp3` → `audio/mpeg`).

After this the normal "Cut my reel" submit sends a real multipart `FormData`,
exercising the full upload + pipeline path as a real user would.
