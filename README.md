<p align="center"><img src="docs/assets/banner.svg" alt="Intelligent Educational Media Engine" width="100%"></p>

# Intelligent Educational Media Engine

A local Python engine for **narrative scene planning, policy-based claim verification, CTC forced alignment,
procedural portrait animation and automated media quality control**, backed by a resumable file-locked render queue.

![Python](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![Dependencies](https://img.shields.io/badge/dependencies-numpy%20%2B%20Pillow-2ea44f)
![Tests](https://img.shields.io/badge/tests-unittest-informational)
![Video](https://img.shields.io/badge/video%20encoding-FFmpeg%20(optional)-0078D6)

## Overview

The engine implements the deterministic core of an automated educational short-video pipeline without embedding topic
presets, model weights, publishing credentials or external service integrations. Callers supply timed narration scripts,
visual lexicons or storyboards, local JSON verification policies, source registries, and optional acoustic or transcription
model adapters.

All intermediate artifacts—scene plans, verification findings, word timings, ASS/SRT subtitle sidecars, queue checkpoints
and rendered MP4 files—are written atomically on the local filesystem so runs can be inspected, resumed and audited
offline.

## Core engineering features

| Feature | Module | What it does |
|---|---|---|
| Clause-level scene planning | `edu_media_engine/planning/scene_planner.py` | Splits ellipses proportionally across measured narration clauses, merges short segments under 1.0 s, and maps text to an ordered visual lexicon or validates an explicit storyboard. |
| Motion direction & continuity | `edu_media_engine/planning/motion_director.py` | Promotes critical or long `STILL` shots, assigns non-repeating camera moves, selects scene transitions (`cut`, `crossfade`, `dip_black`, `fade_out`), and checks motion-mode share targets. |
| Policy & provenance gate | `edu_media_engine/verification/gate.py` | Evaluates claims against `minimum_independent_sources` (deduplicated by `independence_group`), checks line coverage, enforces `restricted_topics` overrides, and blocks `forbidden_depictions`. |
| Procedural portrait canvas & text | `edu_media_engine/animation/canvas.py`, `edu_media_engine/animation/text.py`, `edu_media_engine/animation/arabic_norm.py` | Renders deterministic 1080×1920 RGB frames with Pillow, caches wrapped text masks (including optional RAQM RTL layout), and normalizes Arabic script for matching. |
| Comparison table & timeline scenes | `edu_media_engine/animation/comparison_table.py`, `edu_media_engine/animation/timeline.py`, `edu_media_engine/animation/reveals.py` | Draws measured portrait comparison tables and 1–4 milestone horizontal timelines with smoothstep/cubic-out easing and optional cue-relative reveal timestamps. |
| CTC forced alignment & windowing | `edu_media_engine/alignment/forced_align.py`, `edu_media_engine/alignment/text.py` | Runs Viterbi CTC backtracking (with wildcard `STAR` support and mandatory repeated-label blanks) over caller-supplied log emissions and computes overlapped 16 kHz audio windows. |
| Measured caption pagination & sidecars | `edu_media_engine/alignment/word_subtitles.py`, `edu_media_engine/alignment/subtitles.py` | Partitions aligned words via dynamic programming into 1–2 line pages (max 8 words, max 3.2 s) and writes validated `.ass` and `.srt` sidecars. |
| Camera-compensated motion QC | `edu_media_engine/quality/motion.py`, `edu_media_engine/quality/scenes.py`, `edu_media_engine/quality/video.py` | Estimates 4-parameter global similarity camera motion via 48×48 block FFT phase correlation and IRLS refinement, then checks residual motion, moving area, black frames and detail. |
| Stream, sync & loudness QC | `edu_media_engine/quality/final.py`, `edu_media_engine/quality/sync.py`, `edu_media_engine/quality/parsers.py` | Validates H.264/AAC stream properties, `blackdetect`/`freezedetect` intervals, `-14.0 ± 0.5` LUFS loudness, `<= -1.0` dBTP true peaks, cue offsets (`<= 0.12` s) and SFX onset accuracy (`<= 20` ms). |
| Resumable render pool & queue | `edu_media_engine/rendering/render_pool.py`, `edu_media_engine/rendering/render_queue.py`, `edu_media_engine/rendering/common.py` | Guards batch state with non-blocking OS file locks (`msvcrt`/`fcntl`), recovers interrupted `running` jobs on restart, runs bounded worker threads with retries, and commits JSON atomically. |
| Video piping, SFX & cut selection | `edu_media_engine/rendering/render_final.py`, `edu_media_engine/rendering/sfx.py`, `edu_media_engine/rendering/segment_narration.py` | Streams `rgb24` frames to FFmpeg (`libx264`), synthesizes deterministic 48 kHz SFX and ducked ambience, masters AAC audio in up to 3 gain passes, and cuts narration at quiet pauses. |

## Architecture

```mermaid
flowchart LR
    Script[(Timed script +<br/>lexicon / storyboard)] --> Planner[scene_planner.py<br/>+ motion_director.py]
    Policy[(policy.example.json +<br/>source registry)] --> Gate[verification/gate.py]
    Planner -->|scene_plan| Gate
    Planner -->|scenes + transitions| Anim[animation/*<br/>Pillow 1080x1920 RGB]
    Emissions[(AcousticModel /<br/>CTC log scores)] --> Align[alignment/forced_align.py]
    Align --> Cues[word_subtitles.py +<br/>subtitles.py]
    Cues -->|ASS / SRT + words| SyncQC[quality/sync.py]
    Narration[(Optional mono PCM)] --> Seg[segment_narration.py<br/>+ sfx.py]
    Seg --> Render[render_final.py<br/>FFmpeg pipe + AAC master]
    Anim --> Render
    Queue[render_pool.py +<br/>render_queue.py] -->|locked retries| Render
    Render --> VideoQC[quality/final.py +<br/>quality/video.py + motion.py]
    SyncQC --> Summary[(JSON reports +<br/>artifacts)]
    VideoQC --> Summary
    Gate --> Summary
```

### System workflow

```mermaid
sequenceDiagram
    participant Caller as Caller / Demo CLI
    participant Plan as planning (scene_planner + motion_director)
    participant Gate as verification.gate
    participant Sub as alignment (word_subtitles + subtitles)
    participant Pool as rendering (render_pool + render_final)
    participant QC as quality (sync + final)

    Caller->>Plan: plan(script, events or storyboard)
    Plan-->>Caller: scenes + director_report
    Caller->>Gate: verify(script, policy, sources, scenes)
    Gate-->>Caller: passed + per-claim/line/depiction findings
    Caller->>Sub: build_cues(words, duration, width, max_width)
    Sub->>QC: check_cues + coverage_errors
    QC-->>Caller: sync_errors + max_cue_offset_seconds
    Sub->>Caller: atomic write .ass and .srt sidecars
    alt FFmpeg available
        Caller->>Pool: run_queue(queue.json, render_final callback)
        Pool->>Pool: lock queue, stream rgb24 to libx264, atomic replace MP4
        Pool-->>Caller: queue state (done / failed)
        opt FFprobe available
            Caller->>QC: inspect_file(mp4, duration, fps)
            QC-->>Caller: stream, blackdetect & freezedetect report
        end
    else FFmpeg unavailable
        Caller->>Caller: record clean video skip in summary.json
    end
```

More detail: [docs/architecture.md](docs/architecture.md) · technical notes: [docs/TECHNICAL_NOTES.md](docs/TECHNICAL_NOTES.md).

## Technology stack

- Python 3.12 (`json`, `os`, `subprocess`, `argparse`, `dataclasses`, `concurrent.futures`, `tempfile`, `unicodedata`, `difflib`).
- `numpy` for acoustic emission scoring, 2D FFT phase correlation, similarity warping, and 48 kHz audio synthesis/mixing.
- `Pillow>=10.1` for 1080×1920 portrait rendering, wrapped text measurement, and optional RAQM RTL shaping.
- Optional `ffmpeg` (`libx264` + `aac`) and `ffprobe` for MP4 encoding, loudness mastering, and stream/frame diagnostics.
- `unittest` for the automated test suite.

## Demonstration

The offline demo builds a synthetic 5.4-second three-scene script (`planet-sizes`), plans scenes, verifies two sample
claims against `config/policy.example.json` (one passes with two independent fixture sources; one deliberately fails
with empty support), paginates 15 synthetic word timings into three cues, validates subtitle sync, and renders a silent
1080×1920 comparison-table preview at 10 fps when FFmpeg is installed (or cleanly skips video rendering when absent).

```powershell
python -m edu_media_engine.demo --out demo-output
```

Output of the demo on the author's machine (with FFmpeg and FFprobe installed):

```json
{
  "topic": "Solar system: planet sizes",
  "scenes": 3,
  "plan_ok": true,
  "claims_passed": 1,
  "claims_failed": 1,
  "verification_passed": false,
  "subtitle_words": 15,
  "subtitle_cues": 3,
  "sync_errors": [],
  "max_cue_offset_seconds": 0.05,
  "video": {
    "status": "rendered",
    "duration": 5.4,
    "frames": 54,
    "passed": true,
    "errors": [],
    "black": [],
    "frozen": []
  }
}
```

Artifacts written to the output directory: `summary.json`, `scene_plan.json`, `verification.json`, `words.json`,
`planet-sizes.ass`, `planet-sizes.srt`, and (when FFmpeg is available) `queue.json`, `queue.json.lock`, and
`planet-sizes.mp4`.

## Installation and quick start

```powershell
git clone https://github.com/mohammedazzouzi1/intelligent-educational-media-engine.git
cd intelligent-educational-media-engine
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m unittest discover -s tests -t . -v
python -m edu_media_engine.demo --out demo-output
```

FFmpeg (with `libx264`) and FFprobe are optional; place them on `PATH` to enable MP4 encoding, AAC loudness mastering,
and post-render stream inspection.

## Configuration

`config/policy.example.json` defines the non-secret verification policy schema consumed by `verification.gate.load_policy`:

- `minimum_independent_sources`: positive integer required per claim (default `2` in the example).
- `forbidden_depictions`: list of rules (`id`, plus `tag` and/or regex `pattern`) matched against scene `depiction_tags`
  and `visual_description`.
- `restricted_topics`: list of topic rules (`id`, `tag`/`pattern`, and topic-specific `minimum_independent_sources`)
  applied to both claims and narration lines.

All source registries, scripts, visual lexicons, storyboards, and optional `AcousticModel` / `EdgeTranscriber` adapters
are supplied programmatically by the caller.

## Testing and quality assurance

```powershell
python -m unittest discover -s tests -t . -v
```

The test suite runs offline using temporary directories and synthetic fixtures (with FFmpeg/FFprobe-conditional tests):

- CTC Viterbi forced alignment, wildcard alignment, overlapped context windowing, subtitle pagination, and SFX timing (`tests/test_alignment_sync.py`).
- Camera-compensated 2D FFT motion estimation, synthetic film-grain resilience, and localized object/gesture detection (`tests/test_motion.py`).
- Clause segmentation, storyboard validation, motion-director constraints, source independence deduplication, and policy gate rules (`tests/test_planning_gate.py`).
- FFmpeg diagnostic parsing (`blackdetect`, `freezedetect`, `silencedetect`, `loudnorm`, `astats`), stream validation, and scene QC checks (`tests/test_quality.py`).
- Arabic text normalization, deterministic comparison-table and timeline rendering, H.264 pipe encoding, offline demo fallback when FFmpeg is missing, file-locked queue retries/recovery, and quiet-cut narration segmentation (`tests/test_rendering.py`).

GitHub Actions (`.github/workflows/tests.yml`) runs the full test suite and offline demo on `ubuntu-latest` with Python
3.12 and FFmpeg on every push and pull request.

## Security considerations

- **No credentials or network calls**: the engine runs strictly offline and reads only local JSON/media files passed by
  the caller. `.example.*` files contain sample thresholds only.
- **Subprocess safety**: FFmpeg and FFprobe invocations use argument lists (`shell=False`), `-filter_threads 1` and
  `-nostdin` on FFmpeg calls, and `-protocol_whitelist file` when reading local media files (`render_clip`,
  `prepare_audio`, and `probe`). Output helpers also reject symbolic links and Windows junctions.
- **Atomic writes & OS locking**: JSON and subtitle outputs write to temporary files in the destination directory before
  atomic `Path.replace`, and queue coordinators hold non-blocking OS locks (`msvcrt.locking` / `fcntl.flock`).
- **Verification before publication**: `quality.video.inspect_video` requires both `technical_ok` and `gate["passed"]`
  before setting `publishable=True`.
- See [SECURITY.md](SECURITY.md).

## Limitations and roadmap

Implemented: everything listed in the Core engineering features table above.

Current limitations:

- **Caller-supplied inputs and models**: `AcousticModel` (`forced_align.py`) and `EdgeTranscriber`
  (`segment_narration.py`) are Python `Protocol` interfaces; no speech recognition or TTS model weights are bundled.
- **RTL rendering prerequisites**: RTL text layout via Pillow requires a caller-supplied font path containing the needed
  glyphs and a Pillow build with RAQM enabled.
- **Local single-machine queue**: `render_queue.py` uses single-host filesystem locks (`msvcrt`/`fcntl`) and requires
  stable job IDs across restarts for the same batch file.
- **No publishing or asset library**: topic-specific scene builders, visual asset libraries, and upload/scheduling
  connectors are intentionally excluded.

Planned (not implemented):

- Built-in CLI subcommands for standalone scene planning, verification, and QC inspection outside the demo module.
- Pluggable reference adapters for local acoustic alignment and narration transcription models.
- Additional procedural scene templates beyond comparison tables and horizontal timelines.

## License

No license has been selected yet. All rights reserved until a license file is added.
