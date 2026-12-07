# Hindi mythology Reel pipeline

This is the corrected production design for the four supplied mythology references. Gemini writes an original Hindi story, Gemini TTS uses **Charon** with emotional delivery metadata, and ComfyUI/Wan runs in private Kaggle jobs. The existing VM coordinates small API calls, state and publishing. Flow MCP, Antigravity, Android device IDs and browser-based YouTube uploads are not dependencies of this implementation.

## What the references show

The four files were inspected through sampled frames and Hindi transcripts. Their durations are 130.30 seconds (Ekadashi), 120.43 seconds (Rama/Parashurama), 131.50 seconds (Hanuman) and 124.17 seconds (Tirupati). Transcribed word counts are approximately 301, 202, 307 and 209; ASR errors and Hindi tokenization make those estimates, not exact script counts.

The shared format is illustrated 2D paper-cutout characters with expressive faces and slim articulated limbs, consistent costume colors and symbolic props, layered palace or landscape backgrounds, restrained parallax, and brief white/gold emphasis titles. It is more detailed than bare stick figures. The opening creates a question, the middle escalates it, and the ending supplies an explanation or reversal. Text usually emphasizes a short phrase rather than displaying full Hindi subtitle sentences.

Use this format with new scripts, illustrations and branding. The reference files themselves are not production footage, a voice-cloning source or an authoritative scripture database.

## Problems found in the old folder

| Component | Observed behavior | Corrected behavior |
|---|---|---|
| `modules/script_generator.py` | Selects a hard-coded story; unknown IDs silently select the first story. It never calls Gemini. | Gemini returns a validated story and storyboard. Unsupported requested stories require evidence rather than substitution. |
| `modules/voice_synthesizer.py` | Uses Edge-TTS. Its advertised alternative engine also falls back to Edge. Missing timestamps are estimated over 60 seconds. | Gemini 3.8 TTS, Charon only for this profile; emotion is metadata, not spoken bracketed directions. Groq measures the actual spoken words. |
| Voice default | `hi-IN-MadhurNeural`, without a per-scene emotional plan. | One consistent Charon speaker: curiosity, restrained tension, wonder, reveal and reflection as appropriate. |
| Flow renderer | Uses a fixed local MCP address/device ID and can produce procedural fallback shapes. Several builders reference Android storage and old Antigravity session folders. | Private Kaggle batch with the tested native ComfyUI/Wan workflow and a code-owned style prefix. No silent placeholder render is treated as a successful AI scene. |
| Timing | Roughly seven fixed 8–9 second scenes and a 140-word/~60-second assumption. | Twelve connected narrative beats, 240–320 Hindi words, timed to the actual voice. Final output remains 120 seconds. |
| Text overlays | Prompts ask the video model to draw banners and exact citation text. | Clean generated shots; FFmpeg/libass adds validated titles after generation. |
| QC | Declares `scriptural_accuracy_verified: True` and clean visuals without checking them; accepts any portrait aspect ratio and 50–75 second duration. | Media checks remain separate from source review. AI source-alignment screening is explicitly labeled as such and cannot certify scholarly authenticity or visual quality. |
| YouTube uploader | Writes metadata and returns `prepared`; it does not complete an upload. | The working production publishers remain Instagram/Facebook. No YouTube success is reported by this workflow. |
| Duplicate modules | Numbered and named versions differ; the main runner imports the named versions. | One implementation under `autoposter/reels/`, one controller entry point, tested contracts. |

The supplied folder is preserved as an input/reference. The corrected executable implementation lives in the autoposter repository, rather than relying on the old Android paths.

## Production sequence

```mermaid
flowchart TD
    A[Topic and style brief] --> B[Approved evidence record]
    B --> C[Gemini original Hindi script and storyboard]
    C --> D[Groq source-alignment screen]
    D --> E[Gemini Charon: one take with per-beat emotion]
    E --> F[Groq words and transcript comparison]
    F --> G[Measured, frame-aligned scene timeline]
    G --> H[Kaggle: ComfyUI / Wan 2.2 shots]
    H --> I[Kaggle: FFmpeg text, narration and music mix]
    I --> J[Media contract and first-video visual review]
    J --> K[Instagram / Facebook publishing checkpoints]
    K --> L[Delete temporary job media after all targets confirm]
```

### 1. Select evidence before writing

`mythology_sources.json` contains four initial evidence records, matching the subjects of the references. Their classifications matter:

- Hanuman's burning tail: a narrative in [Valmiki Ramayana, Sundara Kanda 53](https://valmikiramayan.net/utf8/sundara/sarga53/sundarasans53.htm).
- Rama and Parashurama: [Bala Kanda 76](https://sanskritdocuments.org/sites/valmikiramayan/baala/sarga76/balasans76.htm). Do not mix episodes from different tellings without attribution.
- Ekadashi Devi: a devotional retelling, labeled with its [ISKCON Newtown source](https://iskconnewtown.com/utpanna-ekadasi/). This source attributes the narrative differently from the supplied reference; an exact Purana chapter is not established by this record.
- Neela Devi and hair offerings: a [local folk explanation](https://aalayakatha.com/temple/tirumala-venkateswara). Keep it distinct from [TTD's description of tonsure as an offering to Lord Venkateswara](https://www.tirumala.org/Documents/202103221622262174.pdf). Do not turn the provocative claim “not offered to Balaji” into a factual assertion.

The code supplies the source URL and required Hindi attribution phrase. Regional tradition must be introduced as regional tradition; a devotional retelling must not masquerade as a verified verse. New topics need a source record. AI review is a consistency screen against these records, not independent authentication of a scripture edition.

### 2. Gemini writes a connected storyboard

The mythology profile's model response contains:

```json
{
  "title": "Original Hindi title",
  "caption": "One Hindi post caption",
  "story_id": "an-approved-evidence-id",
  "track_id": "an-approved-music-id-or-none",
  "characters": [{"id": "character-id", "description": "Canonical English visual description"}],
  "beats": [{
    "narration": "One Hindi narrative paragraph",
    "emotion": "curious",
    "action": "One clear English visual action",
    "character_ids": ["character-id"],
    "emphasis": ["A Short Question", "A Clear Reveal"]
  }]
}
```

There must be exactly twelve beats and 1–6 character definitions. Each beat references the same definitions instead of independently redesigning a deity's skin color, crown, costume or prop. Code joins the narration and builds the style-locked scene prompts; neither is a second competing script.

Narrative structure: curiosity hook, brief context, rising stakes, the decisive turn, explanation, then a concise reflection. Avoid repetitive introductions, forced devotional comment requests, unsupported dialogue, invented Sanskrit verses and fake chapter numbers. Caption and emphasis text are included in the source-alignment screen.

### 3. Charon narrates with emotion

Use `gemini-3.8-flash-lite-tts` and the prebuilt `Charon` voice. Each paragraph carries a `speech_metadata.style` annotation. The speech text contains only the exact Hindi words. One request keeps the same narrator across all paragraphs; no character voice cloning or automatic Edge/Kokoro substitution is used.

Supported delivery labels are `curious`, `wonder`, `serious`, `tension`, `reveal`, `reflective` and `warm`. They map to short controlled instructions: questions lift naturally, tension stays restrained, revelations receive a small emphasis, and endings become warmer. These are delivery directions; the provider's output still needs listening review. Charon is a voice identity, not an emotion guarantee. [Gemini documents this separation between transcript, voice selection and speech styling.](https://ai.google.dev/gemini-api/docs/speech-generation)

The complete take must be 102–138 seconds so fitting it to 120 seconds changes speed by at most 15%. A badly paced take is flagged rather than heavily stretched. A successful WAV is recorded with the voice, model, emotions and script hash.

### 4. Groq checks the take and measures the timeline

Groq Whisper returns actual word start/end times. A transcript comparison requires at least 0.70 normalized sequence similarity; this catches substantial omissions or the wrong take, while allowing ordinary ASR errors. It does not prove perfect pronunciation. Scene cuts are aligned to nearby recognized words and rounded to 24 fps. Each beat must cover 3–20 seconds, and the timeline must cover exactly 120 seconds.

The resulting `timing_qc.json` reports what was measured. It is not a fabricated evenly spaced SRT. In the reference-style `emphasis` mode, these timings also place two short English title phrases per beat. Full Hindi subtitles and clean/no-text output remain separate explicit options.

### 5. Kaggle generates and assembles the visuals

The tested renderer remains native ComfyUI with Wan 2.2 TI2V 5B and a bounded Wan 2.1 fallback. Every scene prompt includes the shared 2D cutout style and the character anchors referenced by that beat. Generated frames contain no requested lettering. Composition reserves space for text and platform controls.

The current GPU preset generates 49-frame shots at 480×832. The editor loops and retimes those short shots to the measured scene durations, then exports at 1080×1920. This is a practical free-compute montage. It does **not** reproduce a hand-rigged cutout animation, guarantee identical characters across shots, or create native 1080p detail. Prompt anchors reduce drift but cannot eliminate it. The previous benchmark validated short realistic footage; the new cutout look still requires its first GPU visual review before weekly publishing is enabled.

FFmpeg adds the chosen on-screen text mode. `emphasis` places two short, safe white/gold phrases per beat; `subtitles` uses the actual Hindi word timings; `none` adds no text. Music attribution and source links stay in the published description, never in visual frames or spoken narration. Music is chosen only from the existing catalog, kept low, ducked under speech and faded at the ends. The final mix targets -16 LUFS with a -1.5 dBTP ceiling through FFmpeg's loudness filter.

### 6. Keep QC claims precise

Automatic gates check schema, known source/track/character IDs, source-alignment review result, cached-plan hashes, transcript similarity, timeline continuity, output duration, 1080×1920 H.264/AAC encoding, maximum size and anonymous media access. They do not establish artistic quality, exact iconography, every pronunciation, frame-level anatomy or scholarly textual authenticity.

A failed source review stops before voice/GPU spending. A mismatched or badly paced take stops before video generation. A failed video does not become a successful report or an automatic placeholder. Previously completed stages are reused with their hashes. Existing publishing checkpoints prevent blind duplicate posts. Temporary Kaggle media is removed after all selected platforms confirm publication; failures retain diagnostic state.

Explicit temporary AI HTTP errors receive one bounded retry, with up to 15 seconds of backoff; audio uploads are rewound before retry. Authentication failures are not retried. Retries do not select another provider, enable billing or guarantee uninterrupted free service.

Validation on 2026-12-07: a live Charon take with three delivery directions completed in 24.19 seconds; Groq's normalized transcript similarity to the supplied original text was 0.855. A separate synthetic 120-second render passed the H.264/AAC/1080×1920 contract, and the emphasis overlay was inspected visually. These establish the voice API, text placement and assembly paths, not the artistic quality of a complete generated mythology Reel. The live full-story Gemini test returned HTTP 503 with `UNAVAILABLE`/high-demand information, including on a tiny control prompt. Full live script/storyboard validation remains pending provider recovery; no unrelated model/provider or hard-coded script was presented as a successful Gemini result.

## Use the corrected implementation

Production entry point: `reel_worker.py`. Heavy video work stays in Kaggle. The VM's existing daily bot is still the only Telegram consumer.

```sh
python reel_worker.py --list-stories
python reel_worker.py --command 'reel story hanuman-tail-fire'
python reel_worker.py --command 'reel create'
python reel_worker.py --command 'reels'
```

Equivalent owner-only Telegram commands are `/reel stories`, `/reel story <id>`, `/reel create`, `/reels`, and `/reel publish <job-id>` for a ready video. Selecting a story does not generate or publish it. Weekly generation/publishing stays disabled while the topic and first visual result are being reviewed. All existing free-project verification, GPU budgets, private-state storage and cleanup protections remain in force. See [HINDI_REELS.md](HINDI_REELS.md) for account and deployment details.
