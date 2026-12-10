# Technical notes

The engine runs locally with Python 3.12, NumPy, and Pillow. FFmpeg with the `libx264` encoder is optional for frame encoding. FFprobe is optional for inspecting encoded streams. RTL drawing through Pillow requires RAQM and a caller-supplied font with the required glyphs.

## Modules

| Module | Responsibility |
| --- | --- |
| `planning.scene_planner`, `planning.motion_director` | Split and merge measured narration clauses, match an ordered visual lexicon or storyboard, assign camera moves and transitions, and report motion shares and planning violations. |
| `verification.gate` | Check claim references, factual-line coverage, restricted topics, and forbidden depictions against local JSON policy. |
| `animation.canvas`, `animation.text`, `animation.arabic_norm` | Draw deterministic RGB frames, measure and shape text, and normalize Arabic for matching. |
| `animation.comparison_table`, `animation.timeline`, `animation.reveals` | Draw measured layouts with staggered row and cell reveals, milestone focus, and optional cue-relative reveal times. |
| `alignment.forced_align`, `alignment.word_subtitles`, `alignment.subtitles` | Backtrack a CTC Viterbi path, preserve word timing in measured caption pages, and write ASS and SRT sidecars. |
| `quality.motion`, `quality.scenes`, `quality.video` | Fit global camera motion from block shifts, measure residual motion and moving area, and check scene detail and delivery. |
| `quality.sync`, `quality.final`, `quality.parsers` | Check cue and effect timing, parse stream metadata and FFmpeg diagnostics, and evaluate loudness, peaks, black frames, and freezes. |
| `rendering.render_pool`, `rendering.render_queue` | Run bounded workers with retries, serialize updates to a JSON queue, and resume interrupted jobs. |
| `rendering.render_final`, `rendering.sfx`, `rendering.segment_narration`, `rendering.common` | Select quiet cuts, synthesize and mix effects, master optional narration, stream frames to FFmpeg, and atomically publish artifacts. |

## Data flow

1. Supply a script with measured narration clauses and either an ordered visual lexicon or a storyboard. The director populates scene timing, motion modes, camera moves, and transitions.
2. Supply claim records with `id`, `text`, `lines`, and `support`. Each reference must resolve to a registry entry with an `independence_group`. Citations in the same group count once. Apply optional policy selectors to claim or narration tags and text and to scene depiction tags and visual descriptions. The gate checks the supplied annotations and references. People or upstream systems supply the evidence and its provenance.
3. Pass CTC log-score matrices and frame edges directly to the aligner or supply an `AcousticModel` implementation. A caller can supply an `EdgeTranscriber` to check narration cuts. Synthetic matrices exercise the acoustic interface in tests. Caption pagination keeps each word whole and assigns contiguous word-index ranges to pages.
4. Render procedural scenes through one RGB pipe per job. A queue file belongs to one batch of stable job IDs. Completed IDs are skipped on resume. A job interrupted during rendering may run again, so callbacks should publish outputs atomically. The render path can mix seeded audio effects and verify the AAC master against loudness and true-peak targets.
5. Run the QC checks on frames, sidecars, probe metadata, or diagnostics. The demo emits a silent comparison preview with separate subtitle sidecars and checks its video stream, frame events, and subtitle coverage. The deliberately incomplete sample claim blocks the verification result while the local preview can still render.

The public package uses caller-supplied policies, source registries, visual lexicons, and optional model interfaces. It omits topic-specific builders, production presets and assets, publishing integrations, and model loading. Pillow supplies the procedural canvas and text layout. The motion fit, CTC recurrence, caption partitioning, quiet-cut ranking, effect placement, and delivery thresholds run deterministically on neutral inputs.

## Commands and verification

Run from the repository root.

```text
python -m unittest discover -s tests -t .
python -m edu_media_engine.demo --out demo-output
```

The test suite runs offline against temporary directories (including an FFmpeg-conditional rendering integration test). The demo outputs three scenes, one supported claim, one deliberately unsupported claim, 15 timed words in three caption cues, and subtitle sync results, writing `summary.json`, `scene_plan.json`, `verification.json`, `words.json`, and `.ass`/`.srt` sidecars. With FFmpeg and FFprobe installed, it also writes `queue.json` and a QA-verified 5.4-second 1080×1920 H.264 clip at 10 fps; without FFmpeg it reports a clean video skip.
