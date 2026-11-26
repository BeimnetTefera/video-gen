# Experiments

Format: `## E-NN title` / Hypothesis / Change (one variable, seed fixed) / Result / Decision. Numbers come from runs.jsonl.

## E-01 FLUX.2 klein with one reference image (first live image)

- **Hypothesis:** `flux-2-klein-4b` accepts our multipart fields and keeps R1's identity when R1's reference sheet is passed as `input_image_0`.
- **Change:** one call, S03-like prompt (minibus, golden hour, looking back), present style block and global constraints, 768×1024, seed 1004, R1 sheet (2752×1536, three views) downscaled to 512 px on the long side.
- **Result:** HTTP 200 in 5.4 s. Clothing and props carried over well (glasses, short beard, dark jacket, light-blue collar, black backpack, black shoes). The scene matched the prompt. **Identity drifted:** similar man, but lighter skin tone and a different face shape from R1. A licence plate and a small sticker are readable. Image: `outputs/experiments/E-01_flux2_klein_R1_ref_512.png`.
- **Decision:** the API path is verified (closes the "pending" item in DECISIONS.md). For step 8, test in order, one variable at a time with seed fixed: (a) crop the front-view panel or face close-up instead of the whole sheet; (b) raise the 512 px reference size if the API allows; (c) add "no licence plates, no signs, no stickers" to the global constraints.

## E-02 Narrator voice audition (choice pending the author's ear)

- **Hypothesis:** a "smooth" or "warm" prebuilt voice best fits the brief: calm, warm, slow, like someone remembering, not performing.
- **Change:** one variable, the voice. Same line (S08, "They didn't have much themselves. But they gave us their own sleeping space."), same model (`gemini-3.8-flash-tts`), same style annotation.
- **Result (durations from the WAV files, latency from runs.jsonl):** Algieba 8.01 s; Sulafat 7.05 s (5.1 s to generate); Enceladus 6.86 s (4.9 s); Charon 6.39 s (4.9 s). Algieba reads slowest, which suits "remembering"; Charon is the fastest. Files: `outputs/experiments/E-02_voices/`.
- **Decision:** pending, to be chosen by ear. Changing `providers.narration.params.voice` regenerates all 7 lines (the voice is in the cache key) and nothing else.

## E-03 Real narration timing vs. the planned timeline

- **Hypothesis:** the start times in CLAUDE.md section 7 leave room for each spoken line.
- **Change:** none. First real TTS run (Algieba), durations measured from the WAVs.
- **Result:** S01a 1.45 s, S01b 4.64 s, S05 **8.42 s**, S06 4.24 s, S07 5.93 s, S08 8.01 s, S11 2.33 s (35.0 s of voice in an 85 s film). Only S05 doesn't fit: it starts at 0:25 and runs to 0:33.4, but S06's line starts at 0:31, an overlap of 2.42 s. The mock estimate (2.3 words/s) predicted 6.5 s for S05; the real voice is slower, about 1.8 words/s.
- **Decision:** pending the author. Options: (a) move S06's line to 0:34; (b) start S05's line at 0:24 and accept a 1.4 s overlap; (c) shorten the S05 wording (a memory line, so only the author can reword it). For the mock, 1.8 words/s would predict this voice better than 2.3.

## E-04 Whole reference sheet vs. its front panel (keyframes)

- **Hypothesis:** the reference sheets hold three views side by side; sending only the front panel stops the model drawing a character several times, and keeps identity closer (E-01 option a).
- **Change:** S03, seed 1004, same prompt, 576×1024 and 1024×576, references R1 and R3 downscaled to 512 px. Only the crop changed: whole sheet → `reference_crop` [0, 0, 0.3333, 1].
- **Result:** whole sheet: 16:9 showed the mother **three times** (one per panel), 9:16 dropped the glasses. Front panel: one mother with her three children in 9:16; glasses, beard and backpack carried over in both ratios. The 16:9 front-panel frame lost the seated family (children stand at the minibus door) and has readable marks on the minibus. Latency 8–10 s per frame either way. Images: `outputs/experiments/E-04_S03_*`.
- **Decision:** keep the front-panel crop for all four characters (D-64). Then all 38 draft frames were made: 40 live calls on 2026-11-25, 0 errors, 0 retries, mean 6.6 s, max 10.2 s, and the Cloudflare free daily allowance was not reached.

## E-05 First full keyframe pass: review (pending the author's approval)

- **What was made:** 19 shots × 2 ratios, draft size, front-panel references. Contact sheets: `outputs/tmp/review_16x9.jpg`, `outputs/tmp/review_9x16.jpg` (not committed).
- **Usable as drafts:** S01a, S02, S05, S07, S10a, S13a (both ratios); S03 9:16; S12b 16:9.
- **Wrong:** (1) the reference panel's **studio look leaks in**: plain grey or peach backdrop and a full-body standing pose in S04a, S11, S12a, S12c, S10b, S13b (F-21); (2) S10b 16:9 and S11 16:9 are split into two side-by-side panels; (3) S11 shows the 19-year-old (R2 is reference image 1) instead of the present-day man; (4) S04b shows the whole host family standing instead of the children on the doorstep (R4 front panel copied); (5) S13b shows him standing, not his shoes on the road at ground level, so the S10a/S13b rhyme is lost; (6) S09 is a bed, not a frash on the floor; S08 doesn't read as five students side by side; S06 is him posing, not shoulders in gabis.
- **Decision:** pending. Proposed next experiment (one variable, seeds fixed): add one sentence to `build_prompt`, "The reference images show who the people are and what they wear; do not copy their pose, background or framing", and remake S04a, S11, S12c and S13b only.

## E-06 Ken Burns render speed: still upscale and encoder preset

- **Hypothesis:** zoompan on a 3x upscaled still is smooth but slow at 1080p; 2x is still smooth, and the x264 preset matters more than the upscale because the Mixer re-encodes anyway.
- **Change:** S03, both ratios, 5 s, zoom in 1.05, same keyframe. (a) 3x still + `medium`; (b) 2x + `medium`; (c) 2x + `veryfast` (crf 17).
- **Result (runs.jsonl, seconds 9:16 / 16:9):** (a) 27.3 / 22.6; (b) 23.0 / 16.2; (c) 10.1 / 13.3. The first and last frames of (b) show a clean slow push with no visible judder (`outputs/tmp/S03_kb_first_last.jpg`, not committed). All 38 clips with (c): 5 min 3 s in total, mean 9.2 s per clip, 45 MB.
- **Decision:** 2x upscale, `veryfast`, crf 17. Intermediate clips are re-encoded by the Mixer, so their size doesn't matter; render time does when one shot is changed and remade.

## E-07 Final export speed: x264 preset

- **Hypothesis:** most of the 6.5–7.5 min per ratio is the H.264 encoder at `medium`, not the filters.
- **Change:** first 20 s of the 16:9 film, same graph; one variable at a time: (a) baseline `medium`; (b) no text overlays; (c) `veryfast`; (d) no flashback grain.
- **Result:** (a) 97.3 s; (b) 72.6 s; (c) 41.8 s; (d) 70.4 s. (d) can't be a real gain: the first 20 s contain no flashback shot, so ±25 s is run-to-run noise on this laptop. Full film after the change: 196 s (9:16) and 146 s (16:9), down from 388 s and 441 s; 45 MB per file.
- **Decision:** `veryfast` at crf 18 for the exports. A re-run with nothing changed is a cache hit and takes seconds.

## E-08 Same picture in both ratios: separate generations vs. crops of one master

- **Hypothesis:** generating 9:16 and 16:9 separately with the same prompt and seed (D-63) gives the same scene; the author saw it doesn't.
- **Change:** keyframe method only; prompts, seeds and references unchanged. (a) two generations per shot (576×1024 and 1024×576); (b) one 1024×1024 master per shot, cropped to 576×1024 and 1024×576.
- **Result:** (a) different people, places and poses in the two ratios for every shot (contact sheets `outputs/tmp/review_*.jpg`, 2026-11-25); the seed fixes the starting noise, and noise of a different shape is a different picture. (b) both ratios are pixel-identical crops of one image (tested in `tests/test_keyframes.py`), 19 model calls instead of 38, 2 min 21 s for all masters. A centred 16:9 band cut off heads in full-body shots, so the band was moved to 42% of the height.
- **Decision:** (b), D-76.

## E-09 Amharic narration (Addis AI) vs. English (Gemini TTS): timing

- **Hypothesis:** Amharic lines would run longer than English and overrun the next line.
- **Change:** language only: English with Gemini `Enceladus` → Amharic with Addis AI `am-hamen` (machine-drafted translation, D-80). Same start times.
- **Result (manifests, the five lines with unchanged English: S05, S06, S07, S08, S11):** English 27.16 s in total, Amharic 19.33 s (29% shorter). S05 went from 8.09 s (ran 2.1 s into S06) to 4.82 s (ends 1.2 s before S06). No line overruns now. Addis AI took about 5 s per line.
- **Decision:** keep the start times. The music now has more room between lines (D-56 mute windows are shorter).

## E-10 Narration pace: Addis AI `speed` vs. the studio's own tempo

- **Hypothesis:** Addis AI's `speed` (documented as "currently applied") slows the narrator down.
- **Change:** S11, voice `am-yohanes-calm`, one variable: `speed` 0.85 vs. 1.15 (after fixing F-26, so each request was really new).
- **Result:** 3.19 s vs. 3.16 s, no audible or measurable difference. A take without `speed` was 3.66 s, so takes vary more than `speed` moves them. The studio's FFmpeg `atempo` (pitch kept) applied after download did what was asked: in the test, a 1.5 s line at pace 0.8 became 1.875 s. A live try-out of S11 at pace 0.90 came out at 4.41 s.
- **Decision:** pace is set by the studio (`providers.narration.params.tempo`, 0.75–1.25, in each line's hash); tone comes from the choice of Addis voice (D-82).

## E-11 Re-prompting the problem shots: references for identity only

- **Hypothesis:** the studio look, standing poses and wrong settings (F-21) come from the reference images dominating vague prompts. Telling the model the references are for identity only, describing each setting concretely, and dropping references where no face shows will fix most shots.
- **Change:** 9 shots (S01b, S04a, S04b, S09, S10b, S11, S12a, S12c, S13b), 2 seeds each (7101, 7202), 1024×1024, same model. Prompts in `outputs/candidates/*_prompt.txt`, script `outputs/candidates/make_candidates.py`. The first attempt failed because the PC lost its internet connection (DNS errors, nothing charged); the rerun made all 18.
- **Result:** fixed in at least one take: S04a, S09 (a frash on the floor at last), S10b, S11 (now the present-day man), S12a, S12c, S13b (shoes on the road, matching S10a), S01b (take 1 hides the note's printing). Not fixed: S04b, where both takes still show the parents. S11 is still full-body, not a close-up.
- **Decision:** the author chooses takes on the review page and sets them per shot in the Studio (upload + crop, D-83). The prompt changes belong in the storyboard if the takes are approved.

## E-12 Amharic (Addis AI) vs English (Gemini TTS) narration

- **Hypothesis:** a narration in the author's own language will feel more personal than English, as long as the voice sounds natural.
- **Change:** same seven-to-eleven lines, same calm and slow direction; Addis AI Amharic (`am-yohanes-calm`, studio pace 0.9) against Gemini TTS English ("Enceladus", style text in `storyboard.json`). Judged by ear by the author, in the Studio scene player with subtitles.
- **Result:** the Amharic voice was clear but did not sound natural for an intimate memory (F-27). The English voice sounded calm and human, with soft sentence ends. English lines run longer than the Amharic ones at the same pace: three of the first seven measured English lines overrun the next start (N01 6.70 s from 0 s, N02 5.68 s from 5 s, N05 7.45 s from 24.5 s).
- **Decision:** narrate in English with English subtitles. The script and start times are locked by the author; overruns are reported, never fixed by moving lines. Amharic remains available through the `language` field.

## E-13 Narrator voice: Enceladus vs Charon vs Algieba

- **Hypothesis:** another stock male Gemini voice will sound more like a person remembering, given the same style direction.
- **Change:** one variable, the voice. Same line (N10, two segments joined by a 0.6 s pause) and same style text. Enceladus and Charon on `gemini-3.8-flash-tts`; Algieba on `gemini-3.8-flash-lite-tts`, because the first model's daily quota was used up. Files: `outputs/narration/auditions/N10_*`.
- **Result:** N10 length: Enceladus 11.17 s, Charon 10.00 s, Algieba 12.36 s. The author preferred Algieba by ear. It is also the slowest voice, about 10% longer than Enceladus across the voiced lines.
- **Decision:** Algieba (D-87). Its pace is why the film runs over 90 s instead of fitting by speeding it up.

## E-14 The vertical film without losing the picture: crop vs fit+blur vs pan vs big fit

- **Hypothesis:** a plain centre crop of the 16:9 pictures loses the story in two-shots and wide shots. A different framing method can keep the whole moment in 9:16.
- **Change:** one variable, the 9:16 framing method. Same sources, 540x960 output. Two stills (S12a two-shot, part-15; S07 wide welcome, part-8) and one Veo clip (S13a). Methods: A centre crop (current); B whole picture fitted, with a blurred, darkened copy filling top and bottom; C a 9:16 window panning left to right; D picture at 1.6x the fit, sides trimmed, blurred fill. Script and results: `outputs/experiments/vertical/` (`*_compare.mp4`, `*_compare.jpg`).
- **Result:**
  - **A crop** loses the story. In S12a the mother's face is half cut off. In S07 the host parents, the point of the shot, are gone. In S13a he is pushed to the edge.
  - **B fit+blur** keeps everything, but the picture uses only about a third of the screen height.
  - **C pan** fills the screen and reveals the scene over time. S07 works beautifully (students, then the parents at the door). In S13a, panning the default direction leaves him behind, so the direction has to be chosen per shot.
  - **D big fit** keeps the whole moment readable in all three tests (both people in S12a, the parents and the students in S07, the man and the minibus in S13a) at about half the screen height.
- **Decision:** the author chose **B fit+blur** for the whole 9:16 film (D-88). (Suggested before: D as the default for the 9:16 film; C with a chosen direction on wide establishing stills; A only for close-ups whose subject is already centred (S10b, S11, S12b). Best quality, at the cost of manual work: regenerate a native 9:16 picture or clip for the key shots.

## E-15 Generator -> critic -> redo loop for keyframes

- **Hypothesis:** a vision model that checks every keyframe against a fixed checklist (content, setting, each character's identity, no readable text, anatomy, style, dignity, composition) catches the problems the author has been finding by eye, and feeding its fixes back into the prompt turns failed frames into passing ones.
- **Change:** new `python -m pipeline critic` (`pipeline/scenes/critic.py`). Generator: FLUX.2 klein 4B (unchanged). Critic: Gemini vision, sees the candidate plus the reference sheets. The pass is computed in code (every blocking check must pass), not taken from the model. Attempt 1 is exactly the normal keyframe (same prompt, same seed) and is the baseline; attempts 2–3 add the critic's fixes **and** a new seed (two variables at once: the point was to measure the loop, not each lever). Max 3 attempts.
- **Result, part 1: the critic as a reviewer** (`--judge-only`, the 19 pictures the film uses now). Ground truth: 5 problems the author already knew about. Final checklist: **5/5 caught**: S01b "100" on the banknote, the bearded young man in S09 and S10b (R2 is clean-shaven), minibus numbers in S03 and S11. It also found new real ones: calendar digits in S01a, readable banknote digits in S12a/S12c, and S12b is a medium shot where the storyboard asks for a close-up. The first checklist missed S11 and raised two false alarms (S07: "parents should be seated", taken from the reference description's pose; S12b: "man only partly visible"). Two wording fixes to the identity question (ignore pose and setting from the description, judge only the visible parts, a group only needs the members the shot mentions) removed both.
- **Result, part 2: the loop** (6 hard FLUX shots: S03, S06, S09, S10b, S12c, S13a). Pass on attempt 1: **1/6**. After the loop: **3/6**, with **14 images instead of 6** (2.3x). Checked by eye:
  - S09: attempt 2 does sit up, but on a Western bed with his backpack on, not a frash on the floor. The critic passed it (a false pass).
  - S12c: both attempts are studio portraits (F-21). The critic passed attempt 2 until a separate `setting` check was added; now it correctly fails.
  - S03 and S13a: the critic flagged licence plates on every attempt, but FLUX drew new ones every time. The feedback cannot fix what the generator cannot do.
  - S06: the retry added the gabi the critic asked for, but every attempt stayed a posed portrait.
- **Cost:** 9 new FLUX images (median 8.2 s each), 42 successful critic calls (gemini-3.5-flash-lite, median about 4–6 s), and about 150 failed or retried calls on models with no quota left (F-28). Free tier, $0.
- **Decision:** keep the critic as a **reviewer** that flags pictures for the author (`--judge-only`: 19 calls, a few minutes). It found every known problem plus new ones. Do **not** put the redo loop in `film` by default: with this generator it fixed a missing action (S09 sitting up) and a missing garment (S06 gabi), but not the recurring faults (plates, studio backdrop), and a weak judge also lets wrong pictures through. Re-test the loop with a stronger judge (gemini-3.8-flash once its quota resets) and a stronger generator.
