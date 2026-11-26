# The 20 Birr: Project Brief for the Coding Agent

Read this file, CHALLENGE.md and PLAN.md before writing any code. Work one PLAN.md step at a time, following the film-studio skill. This file holds every story and production decision already made. Do not redesign the story.

## 1. What we are building

A 60–90 second AI-generated short film, **The 20 Birr** (target 85 s), and the pipeline that makes it, for the challenge described in CHALLENGE.md ("AI-Content Generation: The Heritage Short").

- One contract file, `storyboard.json`, validated against a JSON Schema in `schema/` before every run.
- Five modules in the `pipeline/` package: director, characters, audio, scenes, mixer.
- One command runs everything from a clean clone: `python -m pipeline film`.
- Cache every stage by a hash of its inputs, so changing one shot regenerates only that shot.
- Retries with backoff on every model call.
- Every model call appends one line to `runs.jsonl`: stage, shot_id, model, params, seed, latency_s, cost_estimate, status, error.
- Bring your own key: the studio never uses the author's keys. Users run `python -m pipeline setup` (or the Setup tab), which shows the free providers for each category with signup links, and saves their keys to their own local `.env` (in `.gitignore`). Without keys, everything runs in mock mode.
- Outputs: 9:16 and 16:9 MP4s, H.264 + AAC, 24 fps, English subtitles burned in, score ducked under narration, loudness about -14 LUFS with true peak about -1 dBTP, and an AI end card.

## 2. Stack (all free)

| Stage | Model | Where |
|---|---|---|
| Keyframes | FLUX.2 klein (or FLUX.1 schnell) | Cloudflare Workers AI API |
| Moving shots | Wan 2.2 TI2V-5B image-to-video, 480p drafts | Kaggle notebook (2x T4); Colab as backup |
| Narration | Gemini Flash TTS | Gemini API |
| Music | ACE-Step 1.5, instrumental, 3 candidates | Kaggle or Colab |
| Assembly | FFmpeg (zoompan for Ken Burns, xfade, sidechaincompress, loudnorm, subtitles) | Local |

Kaggle stages cannot be called from the local run. Write them as notebooks in `notebooks/` that read `storyboard.json`, write outputs named by input hash, and append to a `runs.jsonl` that is downloaded and merged. The local `shots` stage then picks up downloaded clips from `outputs/shots/`. **If a clip is missing, it falls back to a Ken Burns move over the keyframe.** The film must always assemble.

## 3. The story: real versus fictional

**Real memory (do not change, do not add events or dialogue):**
- During the narrator's first year at Woldia University, conflict broke out. Students had to leave the university and spent the night at a church.
- The following morning, a local family welcomed five students into their home. They were strangers: not the narrator's family, they lived there and did not know the students (confirmed by the author 2026-11-26). Never call them "my family".
- The family had three children and limited resources. They gave the students their own frash (thin sleeping mattress and bedding).
- The next morning, the narrator woke up and started putting the frash back in its place. While doing that, he noticed the parents had slept on the floor so the students could sleep comfortably. He never forgot it.

**Fictional dramatization:** a young professional in present-day Addis Ababa has only 20 birr for his minibus fare home. He sees a mother with three children near the minibus stop, remembers the family, gives her the 20 birr, and walks home as the minibus leaves.

**All characters are fictional and AI-generated.** No real person's face or voice is reproduced.

**Spine of the film:** the family gave up their comfort (the floor), so he gives up his (the walk). The floor in shot S10 and the road in shot S13 are filmed from the same low, ground-level angle.

**Dignity rules:** the mother is not selling anything and is not begging; she is calm and composed. No tears, rags or hardship framing. The host family is generous people with modest means, never shown as poor or helpless. He crouches to her eye level to give.

## 4. Characters (reference images in `references/`)

Use the same character text block in every prompt, and condition every keyframe on the matching reference image.

- **R1 (adult protagonist), `references/R1_adult.png`:** Ethiopian man, about 26, slim, short neat black hair, neat short black beard, thin rectangular black glasses, light-blue button-up shirt, dark-grey jacket, dark-grey trousers, black shoes, black backpack.
- **R2 (younger protagonist), `references/R2_young.png`:** the same man at about 19, clean-shaven, same glasses, dark-green crew-neck sweater, blue jeans, dark sneakers, black backpack.
- **R3 (present-day mother and children), `references/R3_mother_children.png`:** Ethiopian woman, about 30, white netela over hair, dark-brown cardigan, long dark skirt, sandals. Sleeping baby wrapped in a grey shawl on her lap; girl about 7 with braids, navy sweater, leaning on her mother's shoulder on the left; boy about 4, grey sweater, on her right. Seated on a low concrete step.
- **R4 (host family), `references/R4_host_family.png`:** father about 50, grey in his beard, olive jacket, dark shirt; mother about 45, off-white netela with a colored tibeb border, brown patterned long skirt. Children: girl about 6 in a rust-orange dress holding a toddler (about 2, mustard top) on her lap; boy about 4 in a rust sweater leaning on her shoulder on the left. Seated on a wooden doorstep.

The other four students are background figures only: ordinary clothes, bags, seen mostly from behind. No reference sheet.

## 5. Style blocks (append to every keyframe prompt)

- **Present day:** photorealistic cinematic film still, natural color, golden hour into dusk, 35mm lens look, shallow depth of field, subtle film grain, realistic skin and hands.
- **Flashback:** photorealistic cinematic film still, warmer and slightly desaturated, soft contrast, fine film grain, static framing, candlelight, window light or a single warm bulb.
- **Always:** no readable text, letters or numbers anywhere; no logos; subject centered so 9:16 and 16:9 both work; not an illustration or 3D render.

**Same picture in both versions.** Each shot gets ONE square master image; the 9:16 and 16:9 keyframes are crops of that master, so both films show the same scene and people and only the framing changes. The crop is centred; a shot can move it with `framing` (e.g. `{"9:16": 0.35}` slides the vertical crop left). Never generate the two ratios as separate images: the same seed at a different size gives a different picture. (Changed 2026-11-25 at the author's request; see DECISIONS D-76.)

## 6. Storyboard (convert into storyboard.json)

Method: **WAN** = keyframe then Wan 2.2 image-to-video (Ken Burns fallback); **KB** = still with a slow FFmpeg pan or zoom; **EDIT** = FFmpeg only.

| ID | Time | Ref | Method | Visual | Why it exists |
|---|---|---|---|---|---|
| S01a | 0:00–0:06 | R1 | WAN | Small modest Addis office, late afternoon. He slides a laptop into his black backpack on the desk, picks the bag up by its handle, walks toward the open door on the right. Static camera, side view, medium-wide. | Ordinary end of the day |
| S01b | 0:06–0:08 | R1 | KB | Top-down close-up: his open palm with one banknote folded in half, thumb covering most of it, light-blue cuff and dark sleeve. Design barely visible. | Establish the 20 birr is all he has |
| S02 | 0:08–0:16 | R1, R3 | WAN | Golden hour, Addis roadside minibus stop, blue-and-white minibuses. The mother and children sit on a low concrete step near the stop, nothing in front of them. He walks past them toward the minibuses. Wide, from across the road. | The encounter; he walks past |
| S03 | 0:16–0:21 | R1, R3 | WAN | At the minibus he stops, hand to pocket, looks back over his shoulder. Medium close-up, front, long lens, family soft behind. Static. | The hesitation |
| S04a | 0:21–0:23 | R3 | KB | His view: the three children, the eldest leaning on her mother's shoulder. Medium, eye level. | Trigger of the memory |
| S04b | 0:23–0:24 | R4 | EDIT+KB | Match dissolve to the host children on the doorstep in the same arrangement, flashback grade. | Memory surfaces |
| S05 | 0:24–0:31 | R2 | KB | Dusk. Students with bags walking away from the university along a road; he is among them; figures small. No smoke, weapons or uniforms. | Leaving the university |
| S06 | 0:31–0:36 | R2 | KB | Night. Close on candlelight and students' shoulders wrapped in gabis, a painted Ethiopian Orthodox church wall in soft focus. No pews. | Shelter at the church |
| S07 | 0:36–0:42 | R4, R2 | KB | Morning. Modest home: chika walls, corrugated roof, wooden door. The host parents at the open door; five students walking in, seen from behind. Wide. | The welcome |
| S08 | 0:42–0:48 | R2 | KB | Night inside. The family's frash on the floor; five students lying side by side under gabis. High angle, one warm bulb. | The gift of the frash |
| S09 | 0:48–0:52 | R2 | WAN | Morning window light. He wakes, sits up, begins folding the frash. Medium, low angle, static. | Leads to the discovery |
| S10a | 0:52–0:55 | none | KB | The bare floor of the room in morning light, nothing added. Ground-level camera looking along the floor. **This angle is matched in S13b.** | The discovery |
| S10b | 0:55–0:59 | R2 | KB | He stands still holding the folded frash, looking down. Medium close-up. Very slow push. | The realization, in silence |
| S11 | 0:59–1:01 | R2, R1 | EDIT | Dissolve from his young face (close-up) to his present face at the minibus stop, same framing. | Memory into decision |
| S12a | 1:01–1:05 | R1, R3 | KB | He is crouched at her eye level beside the step, holding out his hand. Medium two-shot, side angle. | Respectful giving |
| S12b | 1:05–1:07 | R1, R3 | KB | Close-up: the same folded note in her hand, his hand withdrawing, blue cuff. | Same note, given |
| S12c | 1:07–1:09 | R3 | KB | Medium close-up: she holds the note, looks at him, a small nod. Calm. | Her dignity |
| S13a | 1:09–1:13 | R1 | WAN | He stands at the curb as a blue-and-white minibus pulls away through the blurred foreground; he watches it go. | The cost |
| S13b | 1:13–1:17 | R1 | KB | Dusk. His black shoes on the road as he walks. Ground-level camera along the road, matching S10a. | Rhyme with the floor |
| S14 | 1:17–1:25 | none | EDIT | Black. "You don't have to have much to make a difference." (1:17–1:21) / "Start with what you have." (1:21–1:24) / "This film was made with AI-generated images, video, voice and music." (1:24–1:25, held) | Message and AI disclosure |

**Wan priority if GPU time runs short:** S01a, S03, S09, S02, S13a. Everything else is KB by design.

## 7. Narration (one TTS file per line)

Voice style: calm, warm, slow, like someone remembering, not performing. Not a clone of any real person.

| Start | Shot | Line |
|---|---|---|
| 0:01 | S01a | Twenty birr. |
| 0:05 | S01b | That was all I had for my journey home. |
| 0:25 | S05 | During my first year at Woldia University, conflict broke out. We had to leave. |
| 0:31 | S06 | That night, we found shelter in a church. |
| 0:37 | S07 | The following morning, a family welcomed five of us into their home. |
| 0:43 | S08 | They didn't have much themselves. But they gave us their own sleeping space. |
| 0:59 | S11 | I never forgot that moment. |

There is no narration from 0:48 to 0:59 or after 1:01. **Language decision pending:** the challenge asks for narration in "your own language" or "a language of your choice," with English subtitles. Make the language a single field in storyboard.json so Amharic and English versions can both be generated.

## 8. Music cues

- 0:00–0:18: no music (room tone, street ambience).
- 0:18: a single soft note enters (S03 into S04).
- 0:21–0:48: gentle underscore, no lead melody, ducked under narration.
- 0:48–0:59: drops to near silence for the discovery.
- 1:01–1:13: returns gently.
- 1:13–1:25: resolves, ends on one held note over the end card.

ACE-Step caption idea: instrumental, sparse, intimate, solo piano with soft strings and a quiet krar texture, warm, reflective, no drums, slow. Set tempo (about 60–70 BPM) and duration in metadata, not in the caption. Generate 3 candidates and log the choice.

## 9. Required repository files (see CHALLENGE.md)

README.md, storyboard.json, schema/, pipeline/, notebooks/, runs.jsonl, outputs/, references/, DESIGN.md, ARCHITECTURE.md, EXPERIMENTS.md (about 10 entries), FAILURES.md, COSTS.md, ETHICS.md.

ETHICS.md must state: all characters are fictional; the story is the author's own memory, told with his consent; the real host family is not depicted; the TTS voice is not a clone of a real person; where R1–R4 came from and under what terms; the licences of all models; the labelling plan.

## 10. Build order

Follow PLAN.md, one step at a time. Never start the next step without the user's go-ahead.
