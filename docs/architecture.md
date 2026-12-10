# Architecture

This document describes the internal system design of `edu_media_engine`: component responsibilities, end-to-end data
flow, persistent state and file locking, and failure handling.

## System components

The package is structured into six subpackages plus an offline demonstration entry point (`edu_media_engine/demo.py`):

1. **Planning (`edu_media_engine.planning`)**
   - `scene_planner.py`: Converts timed narration scripts into contiguous scenes. Supports two modes:
     - *Lexicon matching* (`plan(script, events)`): Splits clauses on ellipses (`…` or `...`) weighted by normalized
       character count (`animation.arabic_norm.plain`), merges fragments shorter than `MIN_SEG` (`1.0` s) within a line,
       matches ordered regex patterns (applying `question_variant` on `?` or `؟`), and pads the final scene by
       `TAIL = 0.6` s (or `audio.end`).
     - *Explicit storyboard* (`plan_storyboard(script, storyboard)`): Validates an exact one-to-one ordered mapping from
       `line_id.clause_index` keys to shots, preserves fixed camera moves (`camera_fixed=True`), and computes contiguous
       shot intervals.
   - `motion_director.py`: Enforces animation and continuity policy (`direct(plan)`):
     - Upgrades `STILL` scenes flagged `must_animate` to `FULL`, and `STILL` scenes longer than `6` s to `CINEMATIC`.
     - Selects non-repeating camera movements from per-mode `CAMERAS` pools (unless `camera_fixed=True` with a
       storyboard move, in which case repeats emit a warning).
     - Assigns transitions (`fade_out` at end, `dip_black` across state prefixes or dark events, `cut` for matching
       recipes/states, `crossfade` otherwise).
     - Evaluates duration shares against targets (`FULL` 60%, `CINEMATIC` 30%, `STILL` 10%, tolerance ±20%), rejecting
       plans with `> 50%` still duration or unmatched `fact` narration (`needs_direction`).

2. **Verification (`edu_media_engine.verification`)**
   - `gate.py`: Validates policy JSON (`load_policy`) and evaluates claims, narration lines, unverified details, and
     scenes (`verify`). Citations in each claim's `support` list are looked up in the caller's `sources` map and
     deduplicated by case-folded `independence_group`. Unregistered references, under-supported claims, uncovered `fact`
     lines, `restricted_topics` threshold violations, `unverified_details`, and `forbidden_depictions` produce structured
     `Finding` records and set `passed=False`.

3. **Animation (`edu_media_engine.animation`)**
   - `canvas.py`, `text.py`, `arabic_norm.py`, `reveals.py`: Provide a 1080×1920 portrait RGB canvas (`DefaultTheme`,
     `Canvas`, `render_frame_rgb`), LRU-cached text ink masks with hard word wrapping and optional RAQM RTL layout,
     Arabic normalization (`skeleton`, `words`, `exact_form`, `plain`), and easing/cue-clock primitives.
   - `comparison_table.py`, `timeline.py`: Procedural scene renderers (`ComparisonTableScene`, `HorizontalTimelineScene`)
     that verify geometry bounds against safe frame margins before drawing frames deterministically for any timestamp `t`.

4. **Alignment and Subtitles (`edu_media_engine.alignment`)**
   - `forced_align.py`, `text.py`: Implement `AcousticModel` (`emissions(samples, sample_rate) -> (log_probs, edges)`),
     CTC Viterbi backtracking (`ctc_viterbi`) with wildcard (`STAR = -1`) frame absorption and mandatory blank separation
     for repeated labels, word-level timestamp aggregation (`align_words`), and 16 kHz overlapped window partitioning
     (`windows`) anchored near detected silences.
   - `word_subtitles.py`, `subtitles.py`: Partition aligned words into balanced 1–2 line cues (`build_cues`) via dynamic
     programming (`timed_pages`, capped at `MAX_PAGE_WORDS = 8` and `MAX_PAGE_SECONDS = 3.2`), adjust cue lead-in/out
     boundaries, validate script word parity (`coverage_errors`), and atomically write `.ass` and `.srt` sidecars
     (`write_subtitles`).

5. **Rendering and Queue (`edu_media_engine.rendering`)**
   - `common.py`: Wraps local `ffmpeg`/`ffprobe` execution (`-nostdin`, `-threads 1`, `-protocol_whitelist file`) and
     provides `atomic_text` / `write_json` (temp file in target directory followed by `Path.replace` with `allow_nan=False`).
   - `render_queue.py`, `render_pool.py`: Provide single-coordinator batch execution (`run_queue`) guarded by OS file
     locks (`locked`), job recovery, bounded thread pooling, and retries.
   - `render_final.py`, `sfx.py`, `segment_narration.py`: Pipe raw `rgb24` frames into `ffmpeg` (`libx264`, `yuv420p`,
     `+faststart`), synthesize deterministic 48 kHz effects and ducked ambience from seed `61206`, master AAC audio to
     `-14.0 ± 0.5` LUFS and `<= -1.0` dBTP in up to 3 constant-gain iterations (`prepare_audio`), and slice mono PCM
     narration at quiet pauses (`choose_boundaries`, `segment`, optional `EdgeTranscriber` verification).

6. **Quality Control (`edu_media_engine.quality`)**
   - `motion.py`, `scenes.py`, `video.py`: Compute camera-compensated residual motion and moving-pixel area on 270×480
     smoothed grayscale frames (`motion_metrics`) using 48×48 block FFT phase correlation, 4-round IRLS similarity fitting,
     and coordinate refinement; aggregate per-scene checks (`inspect_scene`) and full-video delivery + gate status
     (`inspect_video`).
   - `final.py`, `sync.py`, `parsers.py`: Inspect `ffprobe` streams (`inspect_streams`), FFmpeg `blackdetect`,
     `freezedetect`, `astats`, and `loudnorm` outputs (`inspect_diagnostics`, `inspect_file`), subtitle cue timing offsets
     (`check_cues`), and 48 kHz SFX onset accuracy (`check_audio`).

## Data flow

```mermaid
flowchart TD
    InScript[Script JSON + Events / Storyboard] --> SP[scene_planner.plan]
    SP --> MD[motion_director.direct]
    MD --> ScenePlan[scene_plan dict + director_report]

    InPolicy[Policy JSON + Sources Map] --> VG[verification.gate.verify]
    ScenePlan --> VG
    VG --> VerReport[verification dict + findings]

    AudioPCM[Audio / AcousticModel] --> FA[forced_align.align_audio]
    FA --> Words[Timed word list]
    Words --> WS[word_subtitles.build_cues]
    WS --> Cues[Caption cues]
    Cues --> SubOut[write_subtitles: .ass + .srt]
    Cues --> SyncC[quality.sync.check_cues]

    NarPCM[Mono narration + SFX events] --> PA[render_final.prepare_audio]
    PA --> AudioM4A[Mastered narration.m4a]
    SceneDraw[Procedural draw callback] --> RC[render_final.render_clip]
    AudioM4A --> RC
    RC --> MP4[Atomic output .mp4]

    MP4 --> QCFin[quality.final.inspect_file]
    MP4 --> QCVid[quality.video.inspect_video]
    VerReport --> QCVid
```

## State and persistence

All persistent state lives on the local filesystem inside caller-chosen directories; there is no daemon or database:

- **Render queue state (`queue.json` and `queue.json.lock`)**:
  - Schema: `{"version": 1, "jobs": {<job_id>: {"status": "pending" | "running" | "done" | "failed", "attempts": int, "error"?: str}}}`.
  - Exclusivity: `render_queue.locked(path)` acquires a non-blocking exclusive lock on `<path>.lock` using
    `msvcrt.locking(..., LK_NBLCK, 1)` on Windows and `fcntl.flock(..., LOCK_EX | LOCK_NB)` on POSIX. Closing the file
    descriptor releases the lock automatically, including on process termination.
  - Batch identity: `load_queue` requires `version == 1` and exact tuple equality between persisted job keys and the
    caller's `jobs` dictionary; mismatched batches raise `ValueError`.
- **Atomic artifact updates**:
  - `atomic_text` and `write_json` create a temporary file in the destination parent directory and call
    `temporary.replace(path)`, cleaning up the temp file in `finally`.
  - `render_clip` and `prepare_audio` write intermediate outputs (`clip.mp4`, `encoder.log`, `audio.m4a`) inside a
    `TemporaryDirectory(dir=output.parent)` on the same filesystem so final `.replace(output)` is atomic and never leaves
    half-written `.mp4` or `.m4a` artifacts at the destination path.

## Failure handling

- **Queue interruption & retries (`render_pool.py` / `render_queue.py`)**:
  - If a previous coordinator crashed mid-job, any entry left in `"running"` state is reset on `load_queue` back to
    `"pending"` with `attempts` decremented by 1 so the interrupted attempt is not penalized.
  - Jobs already marked `"done"` are skipped on resume.
  - Exceptions raised by a job callback record `status="failed"` and `error="<ExcType>: <msg>"`. If `attempts <= retries`,
    the job is immediately re-queued as `"pending"`; otherwise it remains `"failed"` until a subsequent run passes
    `retry_failed=True` (which resets `attempts` to `0`).
  - Competing coordinators attempting to claim an active queue immediately raise `RuntimeError("The render queue is already active.")`.
- **FFmpeg / FFprobe failures and optional availability**:
  - `demo.py` checks `shutil.which("ffmpeg")` and `shutil.which("ffprobe")` before invoking subprocesses. When `ffmpeg` is
    missing, video rendering is cleanly skipped (`{"status": "skipped", "reason": "FFmpeg unavailable"}`); when `ffprobe`
    is missing, post-render QC is cleanly skipped without failing the run.
  - Inside `render_clip`, `BrokenPipeError` or caller exceptions kill/wait the FFmpeg child process and surface captured
    `encoder.log` diagnostics as `RuntimeError`.
  - `prepare_audio` fails fast with `ValueError` if loudness or true-peak targets cannot be satisfied within 3
    constant-gain encoding passes.
- **Input & layout validation**:
  - Planners, CTC Viterbi, subtitle paginators, scene layouts, and audio segmenters raise `ValueError` on non-finite or
    non-monotonic timings, unalignable transcripts, text overflow past safe portrait bounds, or missing quiet cut windows.
  - Policy and quality gates return structured `passed: bool` reports with granular `findings`, `errors`, or `problems`
    lists rather than silently ignoring violations.
