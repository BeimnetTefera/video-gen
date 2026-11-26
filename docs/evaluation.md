# How Quality Is Checked

Generative models fail quietly: a wrong face, a readable licence plate or a line that runs into the next one all look like success to the code that called them. The studio checks quality in **four layers**, from the cheapest to the most expensive. Each layer catches what the one before it can't.

![Keyframe quality loop](quality_loop.svg)

## 1. Before any model is called: the contract

`python -m pipeline validate` runs before every command:
- **Schema:** `storyboard.json` must match [`schema/storyboard.schema.json`](../schema/storyboard.schema.json): IDs, types, allowed values.
- **Film rules:** shots run on from 0 with no gaps or overlaps, every narration line belongs to a real shot and doesn't start inside a planned silence (the discovery at the floor has no voice), and music cues don't overlap. Over 90 s is a warning (the challenge's limit); over 180 s is refused.
- **Timing table:** `validate` also prints when each voiced line ends against when the next one starts, so a line that runs long shows up as a FAIL row instead of being hidden.

A broken storyboard stops the run with a readable message before any quota is spent.

## 2. After every output: plain code checks

| Check | How | Result now |
|---|---|---|
| Loudness | two-pass `loudnorm` on the mix, measured after | −14.18 LUFS, −1.0 dBTP (target −14 / −1) |
| Format | ffprobe in the tests reads the built film's codecs, size and frame rate | H.264 + AAC, 24 fps, 9:16 and 16:9 |
| Subtitle timing | cues built from the real voice lengths; a cue that ends before it starts is an error ([F-12](../FAILURES.md)) | no overlaps |
| Narration fit | `retime` rebuilds shot and line times from the real voice lengths | each cut retimed to its own voice |
| Broken video | a blank or NaN Wan frame is logged as an error and not saved ([D-69](../DECISIONS.md)) | – (Wan not run yet) |
| Same picture in both shapes | a test checks the two crops are pixel-identical parts of one master | passes |

## 3. AI critic: a vision model checks the pictures

`python -m pipeline critic` asks Gemini (vision) to check each keyframe against a checklist built from the storyboard: content, setting, each character's identity, readable text, anatomy, style, dignity and composition ([prompting.md](prompting.md#4-the-critic-prompt-gemini-vision)).

**How we know it works:** before trusting it, we tested it on the film's 19 current pictures, which had 5 problems the author had already found by eye ([E-15](../EXPERIMENTS.md)):

| Known problem | Shot | Caught? |
|---|---|---|
| "100" printed on the banknote | S01b | ✅ |
| young protagonist has a beard (he should be clean-shaven) | S09 | ✅ |
| same, second shot | S10b | ✅ |
| readable numbers on the minibus | S03 | ✅ |
| "72019" on the minibus | S11 | ✅ (after a checklist fix) |

It also found real problems nobody had flagged: calendar numbers on the office wall (S01a), banknote digits (S12a, S12c), and a medium shot where the storyboard asks for a close-up (S12b).

**As a redo loop** on 6 hard FLUX shots: 1 of 6 passed at the first attempt, 3 of 6 after up to three attempts, with 14 images made instead of 6. Checked by eye, one of those passes was still wrong (a Western bed instead of a mattress on the floor).

**Decision:** the critic is a reviewer that flags pictures for the author. The redo loop is opt-in, not part of `film`.

## 4. People: the author decides

- **Every shot is approved by the author.** Shots move `draft → generated → approved` (or `needs_redo`), and only the author approves (`python -m pipeline approve S03`, or the Studio).
- **Taste is tested, not guessed.** Choices that depend on the eye or ear are run as experiments with one variable changed: the narrator's voice ([E-13](../EXPERIMENTS.md)), how the vertical film keeps two-shots readable ([E-14](../EXPERIMENTS.md)), crop versus separate generation ([E-08](../EXPERIMENTS.md)).
- **Audience tests** are planned in [DESIGN.md](../DESIGN.md): a radio cut (voice over black) to test the story by ear, then the near-final cut shown to three people. Neither has been recorded yet.

## Tests

`python -m pytest` runs 280 tests in mock mode: no keys, no network, no model calls. Every provider is faked, so the tests check the pipeline's logic (caching, retries, fallbacks, prompts, the critic's pass/fail rules), not the models.

## Known limits

- **The judge is only as good as its model.** On the free tier, the strong Flash models ran out of daily quota and the critic ran on Flash Lite, which is lenient about settings.
- **The same picture can get a different verdict.** Model answers vary between runs (S12b's readable text was flagged in one run and not in another). Verdicts are cached by the picture's content hash, so a verdict doesn't change unless the picture or the checklist does.
- **A critic can't fix what the generator can't do.** It flagged licence plates every time; FLUX drew new ones every time.
