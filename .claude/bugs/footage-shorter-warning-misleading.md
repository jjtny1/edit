# Bug: "Footage shorter than target" warning is misleading

- **Status:** Fixed (2026-05-18)
- **Severity:** Low (cosmetic / UX; underlying behavior is correct)
- **Area:** Pipeline — `app/pipeline/score.py`, `app/pipeline/candidates.py`
- **Found by:** Chrome browser verification of a real 7-video / 30s job

## Summary

The job warning `_REUSE_WARNING` in `app/pipeline/score.py` read:

> "Footage shorter than target; clips reused to fill duration."

It fired on a run with 7 source videos totalling **41.4s** of footage and a
**30s** target — i.e. the footage was *longer* than the target, not shorter.
The message contradicts the actual situation and can confuse users.

## Root cause

Clip reuse is not driven by total footage duration. `candidates.py` slices each
source clip into fixed **2.0s** candidate windows (~21 candidates from this
footage). `_assign()` in `score.py` then needs one candidate per beat interval
(~37 segments for a 30s reel at cadence 2). Reuse is triggered when the distinct
candidate pool is exhausted — `candidate-count < segment-count` — regardless of
how many seconds of raw footage exist. The clip-reuse behavior itself is correct
and by-design; only the warning wording was wrong.

## Reproduction

Run a job whose required segment count exceeds the number of 2.0s candidate
windows (e.g. several short clips + a longer target duration). The warning
appears even when total footage exceeds the target.

## Fix

- `_REUSE_WARNING` reworded to:
  **"Not enough distinct footage; clips were reused to fill the target duration."**
- Module docstring in `score.py` updated to attribute reuse to candidate-pool
  exhaustion.
- `docs/DESIGN.md` example JSON and `tests/test_frontend.js` notice string
  updated to the new wording.

## Verification

- TDD: two new tests in `tests/test_score.py`
  (`test_reuse_warning_describes_candidate_exhaustion_not_footage_length`,
  `test_reuse_warning_emitted_when_candidates_exhausted`).
- `pytest` — 143 passed (141 baseline + 2 new). `node tests/test_frontend.js` —
  24/24 pass. No regressions.
