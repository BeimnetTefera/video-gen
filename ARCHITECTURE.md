# Architecture

```
                 storyboard.json  ── validated against schema/storyboard.schema.json before every command
                        │
   ┌──────────┬─────────┼──────────────┬───────────────┐
Director   Characters  Audio          Scenes          Mixer
 edits      R1–R4      narration      keyframes       assemble
 (versions) refs       subtitles      shots           film
                       music
   │           │         │               │               │
   └───────────┴────► outputs/<stage>/  (files named by input hash + manifest.json) ◄──┘
                        │
                    runs.jsonl  (one line per call or cache hit)
```

## The five modules

| Module | Package | Reads | Writes | Commands |
|---|---|---|---|---|
| Core | `pipeline/core/` | storyboard, `.env`, `providers_catalog.json` | `runs.jsonl`, the user's `.env` | `validate status approve redo setup keys smoke costs kaggle merge-kaggle` |
| Director | `pipeline/director/` | storyboard, the author's instruction | a new version in `storyboard_history/`, shown as a diff | `direct --edit`, `direct --new` |
| Characters | `pipeline/characters/` | character blocks, `references/` | `outputs/characters/`, provenance lines in ETHICS.md | `characters --import`, `characters --id R1` |
| Audio | `pipeline/audio/` | narration lines, music cues | `outputs/narration/`, `outputs/subtitles/`, `outputs/music/` | `narration subtitles radio-cut music` |
| Scenes | `pipeline/scenes/` | shots, character references | `outputs/keyframes/` (+ `masters/`), `outputs/shots/` (+ `wan/`) | `keyframes shots` |
| Mixer | `pipeline/mixer/` | storyboard + the manifests above | `outputs/film/` | `assemble film` |

The CLI (`pipeline/cli.py`) and the Studio server (`pipeline/web/server.py`) are thin: both call the same functions in these packages.

## The storyboard contract

`storyboard.json` is the only thing modules share. It holds the story's shots (time, method, characters, picture and motion prompts, camera, Ken Burns move, transition, seed, status), the narration lines and their translations, the characters and their reference images, the style blocks, the music cues, the end card, and one `providers` block per stage (mode, model, endpoint, parameters). Model ids and endpoints live there, not in code.

Modules never read each other's internal state. Where one stage needs another's results, it reads a manifest the other stage wrote: `outputs/keyframes/manifest.json`, `outputs/shots/manifest.json`, `outputs/narration/manifest.json`, `outputs/music/manifest.json`. Every save validates against the schema and keeps the previous version in `storyboard_history/`.

## Caching

`pipeline/core/cache.py`. An output's file name ends in a 12-character hash of everything that affects it:

```
outputs/keyframes/masters/S03_master_<hash>.png   prompt, model, seed, size, parameters, reference images (by content)
outputs/keyframes/S03_16x9_<hash>.png             the master's name, the crop box
outputs/shots/S03_16x9_<hash>.mp4                 source file (keyframe or Wan clip), Ken Burns move, duration, size
outputs/narration/S05_<hash>.wav                  text, language, engine, voice, style
outputs/tmp/mix_<hash>.wav                        voice files, score and cut, cues, mute windows, loudness target
outputs/film/.the_20_birr_16x9.hash               every clip, the mix, all text, grades, encoder settings
```

If the file exists, the stage logs a cache hit and moves on. Files are written to a temporary name and renamed only on success, so a crash never leaves a half-file that looks finished. Changing one shot's prompt changes only that shot's hashes: its master, two crops, two clips, then the two exports. `python -m pipeline film --report` prints what a run rebuilt and what it reused; `tests/test_proof.py` checks that changing one narration line rebuilds exactly that line, the subtitles, the mix and the two exports.

## Retries and logging

`pipeline/core/retry.py`: every network call gets 3 attempts with exponential backoff (1 s, 2 s, plus jitter) and honours the server's `Retry-After`. Errors that retrying can't fix stop at once: a wrong key, a bad request, and a used-up daily quota (`QuotaExceeded`), which ends a batch cleanly so the next run resumes from the cache.

`pipeline/core/runlog.py`: one JSON line per call or cache hit in `runs.jsonl`: `ts, module, stage, shot_id, model, params, seed, latency_s, gpu_minutes, cost_estimate_usd, status, error, cache_hit, output`. Keys are redacted from every line. The Kaggle notebooks write the same lines, merged by `merge-kaggle`. `python -m pipeline costs` turns the log into COSTS.md.

## Mock and real modes

Each stage has a mode in `providers.<stage>.mode`. Mock providers make correct-shaped placeholders instantly (grey labelled images, silent WAVs of the estimated length, tone beds), so the whole film builds with no keys. A stage set to real but missing its key falls back to mock and names the key and where to get it. `pipeline/core/providers.py` holds the registry; `providers_catalog.json` lists each provider's signup link, key names and a test call.

Narration picks its engine by language: Amharic, Afaan Oromo and Tigrinya use Addis AI, everything else Gemini TTS.

## Status lifecycle

Every shot and character: `draft → generated → approved`, or `needs_redo`. Generating sets `generated`; `approve` and `redo` are the author's. `needs_redo` forces regeneration on the next run; approved shots are skipped by `--all` runs unless forced.

## Kaggle hand-off

Wan 2.2 (video) and ACE-Step (music) need a GPU, which runs on the user's own Kaggle account:

1. `pipeline/core/kaggle_runner.py` uploads a dataset (storyboard, keyframe manifest, the WAN keyframes), pushes the notebook with `enable_gpu`, `enable_internet` and the T4 x2 accelerator, and polls its status.
2. The notebooks (`notebooks/*.ipynb`) are generated by `notebooks/build_notebooks.py`, which copies the pipeline's own hashing functions into them, so a clip made on Kaggle has exactly the name the local `shots` stage looks for. A test runs the notebook's cells against an unpacked upload and compares the names.
3. When the run completes, only the result files (`.mp4`, `.flac`, `runs.jsonl`) are downloaded and merged into `outputs/shots/wan/` or `outputs/music/`.

The same notebooks can be run by hand: `shots --kaggle-pack` makes the upload zip and `merge-kaggle` brings the download in.

## Fallbacks

The film always assembles:

| Missing | What happens |
|---|---|
| a key | that stage runs in mock mode, with a message naming the key |
| a daily quota | the batch stops cleanly; finished items are cached; rerun after the reset |
| a Wan clip | the shot uses a Ken Burns move over its keyframe |
| a keyframe | the clip is a Ken Burns move over a grey labelled still |
| a clip at assembly | a grey placeholder for the shot's length, with a warning |
| a narration line | left out, with a warning; subtitles follow the lines that exist |
| a chosen score | no music, and the AI disclosure drops "music" |

Shot timing never moves: dissolves hold the outgoing frame instead of overlapping, so narration, subtitles and music cues stay where the storyboard puts them.
