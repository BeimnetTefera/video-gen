# outputs/

Everything the pipeline made is kept here, so a run can be inspected without running it again.

**Why there are several files per shot:** every output is named by a hash of everything that went into it (prompt, reference images, seed, model, parameters, duration), for example `S03_16x9_67494314e9dc.png`. Changing a shot makes a new file with a new hash, and the old one stays. The files in use right now are the ones listed in each stage's `manifest.json`. The older ones are earlier versions, kept as a record and as a cache (going back to an earlier prompt costs nothing).

| Folder | What it holds | Made by |
|---|---|---|
| `film/` | **The finished films.** `version_long_*`, `version_90s_*`, and the Amharic `*_am_*` cuts, each in 9:16 and 16:9 | `python -m pipeline assemble` |
| `keyframes/` | One picture per shot, cropped to `9x16` and `16x9` from the same square master | `keyframes` |
| `shots/` | Each shot as a moving clip (a Veo or Wan clip, or a Ken Burns move over the keyframe); `manifest.json` lists the current ones | `shots` |
| `narration/` | One voice file per narration line, English and Amharic | `narration` |
| `subtitles/` | English subtitles timed to the real voice lengths | `subtitles` |
| `music/` | The music library and the current score track (`manifest.json`); ACE-Step candidates land here too | `music` |
| `critic/` | The vision critic's verdicts (`verdicts/`), its reports, and contact sheets of each redo loop | `critic` |
| `candidates/` | Hand-compared picture candidates for hard shots, with the prompt used for each | `candidates/make_candidates.py` |
| `experiments/` | The evidence for the experiments in [EXPERIMENTS.md](../EXPERIMENTS.md) | by hand, per experiment |
| `characters/` | Generated character sheets (empty: this film uses the sheets in `references/`) | `characters` |

`tmp/` (FFmpeg scratch files) is not committed.
