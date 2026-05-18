"""Assemble stage: render the final 9:16 reel with ffmpeg.

Each `TimelineSegment` is trimmed from its source clip and normalized into a
1080x1920 vertical frame using a *blur-pad* filtergraph: the clip is scaled to
FIT (contain) inside the frame, and the empty letterbox/pillarbox is filled
with a blurred, cover-scaled copy of the same video. Normalized segments are
concatenated via the ffmpeg concat demuxer, the audio track is muxed in, and
the result is trimmed to `cfg.target_duration`.

Per-segment normalization + concat demuxer is used rather than one giant
filtergraph: it is simpler, more robust, and keeps each ffmpeg invocation
small.
"""
from __future__ import annotations

import os

from app.pipeline.dto import IngestResult, JobConfig, SourceClip, Timeline
from app.pipeline.ffmpeg import FFMPEG, PipelineError, run, safe_path

_TARGET_W = 1080
_TARGET_H = 1920


class AssembleError(PipelineError):
    """Raised when a segment references an unknown clip or ffmpeg fails."""


def _blur_pad_filter() -> str:
    """Return the blur-pad filtergraph that normalizes any input to 1080x1920.

    Builds two branches from the single input video:
      * background — scaled to COVER 1080x1920 (crop overflow), then blurred;
      * foreground — scaled to FIT inside 1080x1920 preserving aspect ratio,
        with no cropping so no content is lost.
    The foreground is then overlaid, centered, on the blurred background.
    """
    return (
        "[0:v]split=2[bg][fg];"
        f"[bg]scale={_TARGET_W}:{_TARGET_H}:"
        "force_original_aspect_ratio=increase,"
        f"crop={_TARGET_W}:{_TARGET_H},boxblur=20:2[bgblur];"
        f"[fg]scale={_TARGET_W}:{_TARGET_H}:"
        "force_original_aspect_ratio=decrease[fgfit];"
        "[bgblur][fgfit]overlay=(W-w)/2:(H-h)/2,setsar=1"
    )


def _run_ffmpeg(args: list[str], context: str) -> None:
    """Run ffmpeg with `args`, raising `AssembleError` on failure."""
    try:
        run(FFMPEG, ["-y", "-v", "error", *args], context=context)
    except PipelineError as exc:
        raise AssembleError(str(exc)) from exc


def _clip_by_id(ingest: IngestResult, clip_id: str) -> SourceClip:
    """Return the `SourceClip` matching `clip_id` or raise `AssembleError`."""
    for clip in ingest.clips:
        if clip.clip_id == clip_id:
            return clip
    raise AssembleError(f"Segment references unknown source_clip_id: {clip_id}")


def _render_segment(
    clip: SourceClip, source_start: float, out_duration: float, dest: str
) -> None:
    """Trim `clip` and render it as a normalized 1080x1920 mp4 at `dest`."""
    _run_ffmpeg(
        [
            "-ss",
            str(source_start),
            "-t",
            str(out_duration),
            "-i",
            safe_path(clip.path),
            "-filter_complex",
            _blur_pad_filter(),
            "-an",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-r",
            "30",
            safe_path(dest),
        ],
        context=f"render segment from {clip.clip_id}",
    )


def assemble(timeline: Timeline, ingest: IngestResult, cfg: JobConfig) -> str:
    """Render `timeline` into a final vertical reel and return its path.

    Raises `AssembleError` if a segment references an unknown clip or any
    ffmpeg invocation fails.
    """
    if not timeline.segments:
        raise AssembleError("Timeline has no segments to assemble.")

    segments_dir = os.path.join(cfg.work_dir, "segments")
    os.makedirs(segments_dir, exist_ok=True)
    os.makedirs(cfg.output_dir, exist_ok=True)

    # 1. Normalize each segment to its own 1080x1920 mp4.
    segment_paths: list[str] = []
    for index, segment in enumerate(timeline.segments):
        clip = _clip_by_id(ingest, segment.source_clip_id)
        dest = os.path.join(segments_dir, f"seg_{index:03d}.mp4")
        _render_segment(
            clip, segment.source_start, segment.out_duration, dest
        )
        segment_paths.append(dest)

    # 2. Concatenate the normalized segments via the concat demuxer.
    concat_list = os.path.join(segments_dir, "concat.txt")
    with open(concat_list, "w") as handle:
        for path in segment_paths:
            # Escape single quotes for the concat demuxer's quoting rules.
            safe = path.replace("'", "'\\''")
            handle.write(f"file '{safe}'\n")

    concat_path = os.path.join(cfg.work_dir, "concat.mp4")
    _run_ffmpeg(
        [
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            safe_path(concat_list),
            "-c",
            "copy",
            safe_path(concat_path),
        ],
        context="concat segments",
    )

    # 3. Mux in the audio track and trim to the target duration.
    output_path = os.path.join(cfg.output_dir, "reel.mp4")
    _run_ffmpeg(
        [
            "-i",
            safe_path(concat_path),
            "-i",
            safe_path(ingest.audio_path),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-t",
            str(cfg.target_duration),
            "-shortest",
            safe_path(output_path),
        ],
        context="mux audio",
    )

    return output_path
