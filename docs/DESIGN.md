# Beat-Synced Video Editor — DESIGN.md

## Architecture Summary

A local-first web app that ingests a set of video clips plus one audio track,
detects musical beats, scores clip frames for visual interest, and assembles a
vertical (9:16) beat-cut highlight reel trimmed to a user-specified duration.

- **Backend**: Python + FastAPI. A single in-process `ThreadPoolExecutor`
  (max 1 worker) runs one editing job at a time. Job state persists in SQLite
  so progress survives request boundaries.
- **Frontend**: Plain HTML/JS single-page app (no build step). Upload form,
  polls `GET /jobs/{id}` every ~1.5s until the job reaches a terminal state,
  then renders the output video.
- **Pipeline**: Five stages — `ingest → beats → candidates → score → assemble`
  — each with a frozen signature operating on shared DTOs. Stages are
  independently testable; only `assemble` shells out to `ffmpeg`.
- **Vision**: A `VisionScorer` ABC. `StubScorer` is the default (fully offline,
  deterministic). `OpenAIScorer` is selected automatically when
  `OPENAI_API_KEY` is present. Gemini is out of scope for MVP but the ABC keeps
  the seam open.

## Directory Layout

```
edit/
  docs/DESIGN.md
  app/
    __init__.py
    main.py              # FastAPI app, CORS, route wiring
    config.py            # env-driven settings (paths, limits, OPENAI_API_KEY)
    api/
      routes.py          # REST endpoints
      schemas.py         # Pydantic request/response models
    db/
      models.py          # SQLite schema + connection helper
      jobs.py            # job CRUD / state transitions
    jobs/
      runner.py          # ThreadPoolExecutor, job orchestration
    pipeline/
      dto.py             # shared dataclasses (frozen contracts)
      ingest.py          # stage: ingest
      beats.py           # stage: beat detection
      candidates.py      # stage: clip candidate slicing
      score.py           # stage: vision scoring + assignment
      assemble.py        # stage: ffmpeg render
      scorers/
        base.py          # VisionScorer ABC
        stub.py          # StubScorer
        openai.py        # OpenAIScorer
  web/
    index.html
    app.js
    style.css
  tests/
    conftest.py
    test_api.py  test_runner.py  test_ingest.py  test_beats.py
    test_candidates.py  test_score.py  test_assemble.py  test_scorers.py
    fixtures/            # tiny sample mp4/mp3 assets
  storage/               # gitignored runtime data
  requirements.txt
```

## SQLite Data Model

Single file `storage/edit.db`. One table; job payloads stored as JSON columns.

```sql
CREATE TABLE jobs (
  id              TEXT PRIMARY KEY,          -- uuid4
  status          TEXT NOT NULL,             -- queued|running|done|failed
  stage           TEXT,                      -- ingest|beats|candidates|score|assemble|null
  progress        REAL NOT NULL DEFAULT 0.0, -- 0.0-1.0
  target_duration REAL NOT NULL,             -- seconds, user-specified, validated 5-120
  beat_cadence    INTEGER NOT NULL DEFAULT 2,-- cut on every Nth beat
  warnings        TEXT NOT NULL DEFAULT '[]',-- JSON array of strings (non-fatal)
  error           TEXT,                      -- failure message, null unless failed
  inputs          TEXT NOT NULL,             -- JSON: {videos:[...], audio:"..."}
  output_path     TEXT,                      -- relative path to final mp4, null until done
  created_at      TEXT NOT NULL,             -- ISO-8601
  updated_at      TEXT NOT NULL
);
```

Status machine: `queued → running → (done | failed)`. `stage` and `progress`
are updated as the runner advances; both monotonic within a job.

## On-Disk Layout

```
storage/
  edit.db
  jobs/{job_id}/
    inputs/   video_00.mp4 ... video_NN.mp4   audio.mp3
    work/     frames/{clip_id}/frame_*.jpg     segments/seg_*.mp4
    output/   reel.mp4
```

Per-file cap 500MB; max 10 video files; accepted types `video/mp4`,
`video/quicktime` (mov), `audio/mpeg` (mp3), `audio/wav`. `storage/` is
gitignored.

## Frozen REST API Contract

CORS restricted to `http://localhost:*` / `http://127.0.0.1:*`. No auth.

### `POST /jobs`
Multipart form. Creates a job, persists inputs, submits to executor.
- Fields: `videos` (1-10 files), `audio` (1 file), `target_duration` (float
  seconds), `beat_cadence` (int, optional, default 2).
- Validation: file count/type/size; `5.0 <= target_duration <= 120.0`;
  `beat_cadence >= 1`.
- `201` → `{ "id": "<uuid>", "status": "queued" }`
- `400` → `{ "error": "<message>" }` on validation failure.

### `GET /jobs/{id}`
Polled by frontend every ~1.5s.
- `200` →
```json
{
  "id": "...", "status": "running", "stage": "score",
  "progress": 0.62, "target_duration": 30.0, "beat_cadence": 2,
  "warnings": ["Not enough distinct footage; clips were reused to fill the target duration."],
  "error": null,
  "output_url": null
}
```
- When `status == "done"`, `output_url` = `/jobs/{id}/output`.
- `404` → `{ "error": "job not found" }`.

### `GET /jobs/{id}/output`
- `200` streams the final `reel.mp4` (`video/mp4`) when job is `done`.
- `409` → `{ "error": "job not complete" }` otherwise.

## Frozen Pipeline Stage Signatures + Shared DTOs

`app/pipeline/dto.py` — all dataclasses are `@dataclass(frozen=True)`:

```python
@dataclass(frozen=True)
class JobConfig:
    job_id: str
    video_paths: list[str]
    audio_path: str
    target_duration: float        # seconds, validated 5-120
    beat_cadence: int = 2         # cut on every Nth beat
    work_dir: str                 # storage/jobs/{id}/work
    output_dir: str               # storage/jobs/{id}/output

@dataclass(frozen=True)
class IngestResult:
    audio_path: str               # normalized/decoded audio
    audio_duration: float
    clips: list["SourceClip"]

@dataclass(frozen=True)
class SourceClip:
    clip_id: str
    path: str
    duration: float
    width: int
    height: int

@dataclass(frozen=True)
class BeatGrid:
    bpm: float
    beat_times: list[float]       # seconds, ascending
    cut_times: list[float]        # beat_times filtered by cadence

@dataclass(frozen=True)
class ClipCandidate:
    candidate_id: str
    source_clip_id: str
    start: float                  # offset into source clip
    duration: float

@dataclass(frozen=True)
class ScoredCandidate:
    candidate: ClipCandidate
    score: float                  # 0.0-1.0

@dataclass(frozen=True)
class Timeline:
    segments: list["TimelineSegment"]
    total_duration: float
    warnings: list[str]

@dataclass(frozen=True)
class TimelineSegment:
    source_clip_id: str
    source_start: float
    out_duration: float           # exact beat-interval length
```

Stage signatures (each pure given inputs; only `assemble` touches `ffmpeg`):

```python
def ingest(cfg: JobConfig) -> IngestResult
def detect_beats(ingest: IngestResult, cadence: int) -> BeatGrid
def generate_candidates(ingest: IngestResult) -> list[ClipCandidate]
def score_and_assign(
    candidates: list[ClipCandidate],
    grid: BeatGrid,
    cfg: JobConfig,
    scorer: VisionScorer,
) -> Timeline
def assemble(timeline: Timeline, ingest: IngestResult, cfg: JobConfig) -> str  # -> output mp4 path
```

`VisionScorer` ABC (`scorers/base.py`):

```python
class VisionScorer(ABC):
    @abstractmethod
    def score_clips(self, requests: list[ClipScoreRequest]) -> dict[str, float]:
        """clip_id -> score in [0,1]. One multi-image call per clip."""
```

**Stage behavior notes (locked):**
- `detect_beats`: `librosa` beat tracking → `beat_times`; `cut_times` = every
  `cadence`-th beat (default 2nd).
- `generate_candidates`: fixed-interval slicing of each source clip into
  uniform candidates.
- `score_and_assign`: extract 1-3 frames per candidate; **cap total candidates
  scored at 60** — excess get a neutral score (0.5). One multi-image request
  per clip. Greedy: for each consecutive `cut_times` interval, pick
  highest-scoring **unused** candidate, trim to the exact interval length. If
  candidates are exhausted before the target duration is met, **reuse clips**
  and append a non-fatal warning. Timeline is truncated to `target_duration`.
- `assemble`: trim each segment, scale-fit into 1080x1920 preserving aspect,
  fill letterbox with a **blurred, scaled copy** of the same frame (`boxblur`
  on a cover-scaled background, original centered on top), concat, mux the
  audio track, trim final output to `target_duration`.

## Workstream Decomposition

All workstreams are **test-first**: write the listed failing tests, then the
minimal code to pass. Frozen DTOs and the REST contract are the
parallelization seams.

### Wave 0 — Foundations
- **WS-0**: project skeleton, `requirements.txt`, `config.py`, `dto.py`,
  `tests/conftest.py`, fixture assets. Depends on: none.

### Wave 1 — Independent units (parallel, after WS-0)
- **WS-1**: SQLite data model + job CRUD (`db/models.py`, `db/jobs.py`).
- **WS-2**: Ingest stage (`pipeline/ingest.py`, ffprobe-based).
- **WS-3**: Beat detection stage (`pipeline/beats.py`, librosa).
- **WS-4**: Candidate generation stage (`pipeline/candidates.py`).
- **WS-5**: VisionScorer ABC + StubScorer + OpenAIScorer (`scorers/`).

### Wave 2 — Composition (after Wave 1)
- **WS-6**: Score + assignment stage (`pipeline/score.py`). Depends WS-3,4,5.
- **WS-7**: Assemble stage (`pipeline/assemble.py`, ffmpeg blur-pad). Depends
  WS-2, WS-6.

### Wave 3 — Orchestration + API (after Wave 2)
- **WS-8**: Job runner / ThreadPoolExecutor (`jobs/runner.py`).
- **WS-9**: REST API (`api/routes.py`, `api/schemas.py`, `main.py`).

### Wave 4 — Frontend (after Wave 3)
- **WS-10**: Upload SPA (`web/index.html`, `app.js`, `style.css`).

## Build Order

```
WS-0
  └─ Wave 1: WS-1, WS-2, WS-3, WS-4, WS-5   (parallel)
       └─ Wave 2: WS-6, then WS-7
            └─ Wave 3: WS-8, then WS-9
                 └─ Wave 4: WS-10
```

Critical path: WS-0 → WS-3/4/5 → WS-6 → WS-7 → WS-8 → WS-9 → WS-10.
