# Beat-Synced Video Editor

A local-first web app that ingests a set of video clips plus one audio track,
detects musical beats, scores clip frames for visual interest, and assembles a
vertical (9:16) beat-cut highlight reel trimmed to a user-specified duration.

See [docs/DESIGN.md](docs/DESIGN.md) for the full architecture.

## Requirements

- Python 3.9+
- [`ffmpeg`](https://ffmpeg.org/) and `ffprobe` on your `PATH`
  (`brew install ffmpeg` on macOS).

## Install

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Run the tests

```bash
pytest
```

The test suite runs fully offline using the tiny media assets in
`tests/fixtures/`.

## Run the app

Start the FastAPI server:

```bash
uvicorn app.main:app --reload
```

Then open <http://127.0.0.1:8000/> in a browser. Upload 1–10 videos and one
audio track, pick a target duration (5–120s) and beat cadence, and the app
detects beats, scores clips, and renders a vertical 9:16 beat-cut reel you can
download. Without an `OPENAI_API_KEY` set, clip scoring runs fully offline via
the built-in `StubScorer`; set `OPENAI_API_KEY` to use the OpenAI vision model.
