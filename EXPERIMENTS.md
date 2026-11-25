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
