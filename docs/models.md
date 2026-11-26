# Model Stack

Every AI model in the studio, what it does, why it was chosen, and how it behaved. Numbers come from `runs.jsonl` (2,380 lines, 2026-11-25 to 2026-11-26). All models run on free tiers, with the user's own keys.

![How the film is made](model_pipeline.svg)

## At a glance

| Stage | Model | In → out | Runs on | Status | Live calls (ok) | Median latency |
|---|---|---|---|---|---|---|
| Director (story agent) | Gemini 3.8 Flash, with fallbacks | text → storyboard JSON | Gemini API | live | 1 (of 83 attempts)¹ | 6.8 s |
| Keyframes | FLUX.2 klein 4B | text + reference images → image | Cloudflare Workers AI | live | 93 | 7.5 s |
| Keyframe critic | Gemini 3.5 Flash Lite (end of its fallback chain) | image + references → verdict JSON | Gemini API | live | 42 | 3.7 s |
| English narration | Gemini 3.8 Flash Lite TTS, voice Algieba | text → speech | Gemini API | live | 12 (+35 on 3.8 Flash TTS) | 4.5 s |
| Amharic translation | Addis AI translate | English → Amharic text | Addis AI | live | 11 | 1.7 s |
| Amharic narration | Addis Voices 2, voice am-yohanes-calm | text → speech | Addis AI | live | 30 | 7.1 s |
| Moving shots | Wan 2.2 TI2V-5B | image → video | Kaggle T4 notebook | built, not yet run | 0 | – |
| Score | ACE-Step 1.5 | text → music | Kaggle T4 notebook | built, not yet run | 0 | – |
| This cut's stills and clips | Gemini app, Veo | text → image / video | by hand, imported | used | 20 stills, 4 clips | – |

¹ The Director's Gemini models were mostly overloaded (503) or out of daily quota when it was used; see [When a Model Fails](fallbacks.svg).

## Why each model

### FLUX.2 klein 4B for pictures
- **Need:** the same faces across about 20 shots. The main tool for that is conditioning every picture on the character's reference image.
- **Why this one:** FLUX.2 klein accepts up to four reference images with the prompt. FLUX.1 schnell, the plan's first choice, takes a prompt only ([D-36](../DECISIONS.md)).
- **What we learned:**
  - Sending a whole three-view reference sheet made the model draw the mother three times. Only the front panel is sent now ([F-20](../FAILURES.md), [E-04](../EXPERIMENTS.md)).
  - The same seed at two image sizes gives two different pictures. Each shot is one square master, cropped to both shapes ([E-08](../EXPERIMENTS.md)).
  - With vague prompts, the reference's plain studio look leaks into the scene in about 6 of 19 shots ([F-21](../FAILURES.md)). Concrete settings and "references for identity only" fixed most of them ([E-11](../EXPERIMENTS.md)).
- **Limit:** it keeps drawing readable licence plates and banknote numbers, even when told not to. For this cut, the author made most stills by hand in the Gemini app ([D-86](../DECISIONS.md)).

### Gemini Flash as a vision critic
- **Need:** check pictures against the film's rules (identity, no readable text, dignity, setting) without a person looking at every attempt.
- **Why this one:** the same key as the Director, a vision input, a JSON reply, and a free tier.
- **What we learned:** as a reviewer it caught all 5 problems already known in the film's pictures. As a redo loop it took 6 hard shots from 1/6 to 3/6 passing, but it can only push the image model as far as that model can go ([E-15](../EXPERIMENTS.md), [quality loop](quality_loop.svg)).
- **Limit:** the stronger Flash models ran out of daily quota, and the Lite model is too lenient about *where* a scene is set.

### Gemini TTS for the English voice
- **Need:** a calm, slow voice that sounds like someone remembering, not an announcer.
- **Why this one:** style is set in plain words ("calm, low, warm and slow … never an announcer's upward lift"), and voices can be auditioned on the same line ([D-42](../DECISIONS.md)).
- **What we learned:** comparing three voices on the same line, the author chose Algieba by ear. It is also about 10% slower than the others, which is why the long cut runs 120 s ([E-13](../EXPERIMENTS.md), [D-87](../DECISIONS.md)).
- **Limit:** free tier of 3 requests a minute and 10 a day, so a voice change has to be planned ([F-11](../FAILURES.md), [F-14](../FAILURES.md)).

### Addis AI for Amharic
- **Need:** Amharic narration that sounds natural, and a translation the author can review.
- **Why this one:** a dedicated English-to-Amharic endpoint and Amharic voices ([D-77](../DECISIONS.md), [D-89](../DECISIONS.md)).
- **What we learned:** Amharic speech came out 29% shorter than English for the same lines ([E-09](../EXPERIMENTS.md)). Every translation is marked as a machine draft until the author approves it.

### Wan 2.2 and ACE-Step on Kaggle
- **Need:** real motion for 5 shots, and an original score, without paying for a GPU.
- **Why these:** open models (Apache 2.0 and MIT) that fit a free Kaggle T4. Wan with float16 weights and CPU offload ([D-69](../DECISIONS.md)); ACE-Step needs under 4 GB of VRAM ([D-52](../DECISIONS.md)).
- **Status:** the notebooks are generated from the pipeline's own code and can be started from the studio (`python -m pipeline kaggle send wan`), but neither has been run yet. Until then, every moving shot falls back to the author's Veo clip or a Ken Burns move, and the film has no score.

## Swapping a model

Model IDs, endpoints and fallback chains live in `storyboard.json` under `providers`, not in code. To try another model, change one line there; the cache treats it as a new input and regenerates only what that model makes.
