# Prompt Design

No prompt in this project is written by hand per shot. Every prompt is **built in code from `storyboard.json`**, so that the same character always gets the same words, and one rule change applies to every shot at once.

![Prompt assembly](prompt_assembly.svg)

## 1. Picture prompts (FLUX.2 klein)

Built by `build_prompt()` in [pipeline/scenes/keyframes.py](../pipeline/scenes/keyframes.py), always in this order:

  1. **Shot:** what the frame shows, from `shots[].keyframe_prompt`.
  2. **Camera:** lens, angle and move, from `shots[].camera`.
  3. **Characters:** each character's description, word for word, ending with "as in reference image *n*", so the model knows which uploaded image is which person.
  4. **Style:** the present-day or flashback look, chosen by the shot's timeline.
  5. **Constraints:** the rules for every shot.
  6. **Fixes:** only when the critic asks for a redo.

The real prompt for shot S10b:

```text
He stands still holding the folded frash, looking down at the floor. Camera: medium close-up,
very slow push. Characters: Younger protagonist (the same Ethiopian man at about 19, slim, short
neat black hair, clean-shaven, thin rectangular black glasses, dark-green crew-neck sweater, blue
jeans, dark sneakers, black backpack), as in reference image 1. photorealistic cinematic film
still, warmer and slightly desaturated, soft contrast, fine film grain, static framing, candlelight,
window light or a single warm bulb. no readable text, letters or numbers anywhere, no logos, subject
centered so both 9:16 and 16:9 framings work, not an illustration, not a 3D render.
```

The prompt goes to the model together with the **front panel** of the character's reference image, and the result is one square picture that is cropped to both shapes.

**Rules we learned the hard way:**
- **Describe the place concretely.** "A thin mattress on a concrete floor" works; "a modest room" lets the reference image's studio backdrop take over ([F-21](../FAILURES.md), [E-11](../EXPERIMENTS.md)).
- **References are for identity only.** Say so in the prompt, and leave them out where no face shows: given a reference, the model tends to draw the whole person even for a close-up of hands or shoes ([E-11](../EXPERIMENTS.md)).
- **"No text" is a wish, not a guarantee.** The image model keeps drawing licence plates and banknote numbers. The critic catches them; a person decides.

## 2. Motion prompts (Wan 2.2)

Motion prompts describe **only movement and camera**, never the subject again, because the starting picture already shows who and where:

```text
S03: He stops, his hand moves to his pocket, and he slowly turns his head to look back over his
shoulder. Static camera
```

Repeating the subject in a motion prompt invites the video model to redraw it, which breaks the match with the keyframe.

## 3. Voice direction (Gemini TTS)

The narration style is written like a note to an actor, and stored in `providers.narration.params.style`:

```text
One adult male narrator: calm, low, warm and slow, like a documentary narrator remembering something
personal. Unhurried, with space between sentences. Every sentence ends softly and falls; never an
announcer's upward lift. Intimate, not performing.
```

- A `…` inside a line splits it into separate voice clips joined by a 0.6 s pause, so the pause is exact instead of left to the model.
- The words are the author's. Translations into Amharic are machine drafts, marked as such until he approves them.

## 4. The critic prompt (Gemini vision)

The critic is told to be "the strictest continuity supervisor on a film set" and gets the candidate picture, the reference images and a checklist. Three design choices made it useful ([E-15](../EXPERIMENTS.md)):

- **One question per rule.** One big "is it good?" passes almost everything. Separate questions about content, setting, each character's identity, readable text, anatomy, style and dignity each get their own yes or no.
- **The code decides, not the model.** The picture passes only if every required check passes; a check the model skips counts as a fail.
- **Fixes are positive phrases.** "Clean-shaven face", never "no beard", because image models handle negations badly. The fix is appended to the next picture prompt.

Two wording bugs in the checklist caused false alarms, not the model: the identity check took the reference's pose as a rule ("parents should be seated"), and failed a shot that shows only a hand. One sentence each fixed both.

## 5. The story agent (Director)

The Director (Gemini, JSON mode) edits the storyboard from a plain instruction, such as `direct --edit "make S07 two seconds shorter"`. Its system prompt ([pipeline/director/prompts.py](../pipeline/director/prompts.py)) puts the story-integrity rules above any instruction:

```text
1. Shots with "timeline": "memory" depict REAL events from the author's life. Never add
   events, dialogue, people, places or details to them that the author has not stated.
2. If an instruction needs a fact you don't have about the real events, do not guess:
   leave the storyboard unchanged and put your question in "questions".
```

The second rule matters most: a model that asks instead of guessing can't invent a memory. The reply must validate against the schema (one repair attempt if not), and it is saved only as a **new version with a diff** for the author to accept ([D-29](../DECISIONS.md), [D-32](../DECISIONS.md)).
