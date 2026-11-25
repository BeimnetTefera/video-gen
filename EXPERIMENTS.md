# Experiments

Format: `## E-NN title` / Hypothesis / Change (one variable, seed fixed) / Result / Decision. Numbers come from runs.jsonl.

## E-01 FLUX.2 klein with one reference image (first live image)

- **Hypothesis:** `flux-2-klein-4b` accepts our multipart fields and keeps R1's identity when R1's reference sheet is passed as `input_image_0`.
- **Change:** one call, S03-like prompt (minibus, golden hour, looking back), present style block and global constraints, 768×1024, seed 1004, R1 sheet (2752×1536, three views) downscaled to 512 px on the long side.
- **Result:** HTTP 200 in 5.4 s. Clothing and props carried over well (glasses, short beard, dark jacket, light-blue collar, black backpack, black shoes). The scene matched the prompt. **Identity drifted:** similar man, but lighter skin tone and a different face shape from R1. A licence plate and a small sticker are readable. Image: `outputs/experiments/E-01_flux2_klein_R1_ref_512.png`.
- **Decision:** the API path is verified (closes the "pending" item in DECISIONS.md). For step 8, test in order, one variable at a time with seed fixed: (a) crop the front-view panel or face close-up instead of the whole sheet; (b) raise the 512 px reference size if the API allows; (c) add "no licence plates, no signs, no stickers" to the global constraints.
