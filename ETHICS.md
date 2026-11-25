# Ethics

## Consent and the real story

The Woldia part of the film is the author's own memory: in his first year at Woldia University, conflict broke out, the students left and spent a night in a church, and the next morning a local family took five of them in, gave them their own bedding, and slept on the floor themselves. It is told by the author, about himself, with his consent. Nothing is added to it: the facts are fixed in CLAUDE.md section 3, and the studio's Director module may propose changes only as a new storyboard version the author must approve (DECISIONS D-44). The narration is spoken in Amharic. The Amharic is a machine draft of the author's English lines (Gemini, with a brief that forbids adding or changing facts), marked as a draft in `storyboard.json` until the author reviews and edits each line (D-80); the English lines, which are the subtitles, are his own.

The present-day scene (the 20 birr at the minibus stop) is fiction, written to carry the memory.

## Fictional characters

Every person on screen is fictional and AI-generated. R1–R4 are invented characters described in `storyboard.json`; no real person's face is reproduced, and prompts never name a real person.

Dignity rules from the brief are applied in every prompt and checked in review: the present-day mother is calm and composed, not begging or selling; there are no tears, rags or hardship imagery; the host family is shown as generous people with modest means, never as poor or helpless; the protagonist crouches to her eye level to give.

## The real host family

The real family is not depicted. The host family in the film (R4) is invented; their faces, clothes and home are not based on the real people, whom the film does not name or locate beyond the university town the author attended.

## Voice

The narration voice is not a clone of anyone. The film is narrated in English with a stock Gemini TTS voice, **"Enceladus"** (recorded in `storyboard.json` at `providers.narration.params.voice`), directed as one calm adult male documentary narrator. The earlier Amharic version used a stock Addis AI catalogue voice (`am-yohanes-calm`); it was dropped because it did not sound natural (FAILURES F-27). Neither is trained on or imitates the author or any real person.

## Reference image provenance
- <!-- ref:R1 --> **R1** (Adult protagonist): `references/R1_adult.jpg`, sha256 `2f852c95730e`, imported by the author. SOURCE AND TERMS: fill in (who made it, which tool, licence). Recorded 2026-11-25.
- <!-- ref:R2 --> **R2** (Younger protagonist): `references/R2_young.jpg`, sha256 `fee893775170`, imported by the author. SOURCE AND TERMS: fill in (who made it, which tool, licence). Recorded 2026-11-25.
- <!-- ref:R3 --> **R3** (Present-day mother and children): `references/R3_mother_children.jpg`, sha256 `35f8c6910d67`, imported by the author. SOURCE AND TERMS: fill in (who made it, which tool, licence). Recorded 2026-11-25.
- <!-- ref:R4 --> **R4** (Host family): `references/R4_host_family.jpg`, sha256 `07b6d093b20c`, imported by the author. SOURCE AND TERMS: fill in (who made it, which tool, licence). Recorded 2026-11-25.

The four reference images were supplied by the author (step 5). The studio writes each line above when an image is imported or generated, with its content hash, so any change is visible.

## Model and output licences

| Used for | Model / service | Licence or terms | Checked |
|---|---|---|---|
| Keyframes | FLUX.2 klein 4B (Black Forest Labs) via Cloudflare Workers AI | model licence: see the model card; the hosted API is used under Cloudflare's terms | **author to confirm** |
| Moving shots | Wan 2.2 TI2V-5B (Wan-AI) | Apache 2.0; "We claim no rights over the your generated contents" (model card) | 2026-11-25 |
| Score | ACE-Step 1.5 | MIT | step 7 |
| English narration, story agent | Gemini API (Google) | Gemini API Terms of Service; free tier | step 6 |
| Amharic narration | Addis AI (Addis Voices 2) | Addis AI terms of service | **author to confirm** |
| Assembly | FFmpeg | LGPL/GPL tool, used locally; no licence on the output | step 10 |
| Imported music (if any) | named in the end card | its own licence, recorded with title, artist and link (D-59) | per track |

## Labelling

- **In the film:** the end card always says "This film was made with AI-generated images, video, voice and music." The studio writes this line from what the cut actually uses (D-60), so it can't overclaim or underclaim: with no score it drops "music", and an imported human-made track is credited by name instead.
- **When posting:** the description says the film is AI-generated, that the Woldia memory is the author's own and the present-day story is fiction, and that all characters are fictional.
- **In the repository:** every generated file is named by its inputs and logged in `runs.jsonl`, with model, seed and parameters, so anyone can trace how each picture and sound was made.
