# Reusable Hindi mythology AI-video pipeline

## Text-to-video candidate test

At the owner's request, `engine.t2v` qualifies Wan 2.1 T2V 1.3B using three source-reviewed narrative
shots, repeated canonical character descriptions and the existing Charon narration. It generates the entire
native shot duration directly from text, without image generation, loops or slowed footage. The fixed
30-step native ComfyUI workflow uses pinned FP16 weights and no custom or paid nodes. Model work remains
on Kaggle; the VM only submits and polls. This is a candidate test, not a claim of consistent character quality.

The result is `t2v-preview.mp4` plus `benchmark-manifest.json`, explicitly marked unpublished and unqualified.
It cannot pass the full Reel contract or unlock the weekly publishing gate. Inspect real motion, faces,
costumes, anatomy and style before promoting this model into the full two-minute pipeline. It still needs
a free Kaggle GPU allocation; changing model weights does not bypass the allocation queue.

## Active direction: actual AI-generated moving shots

The owner selected `ai_video_v1`. This is the default for `/reel engine` and the engine CLI. It generates
real moving clips on Kaggle, guided by automatically generated character references and a shared drawing-style
reference. The articulated cutout implementation below is an inactive alternative, not the selected renderer.

The active pipeline is: source-reviewed Gemini Hindi script → emotional Charon narration → Groq word alignment
→ source-reviewed Gemini storyboard with 36 shots → Klein character anchors and coherent shot starting frames
→ Wan 2.2 I2V A14B high/low-noise video generation → 120-second Reel with narration and approved music →
visual/motion review → authorized publication and cleanup. Starting images are intermediate inputs to the video
model. The final scenes are generated temporal frames; there is no puppet, image-loop or paid-provider fallback.

The candidate video preset uses pinned Q4_K_M high/low-noise GGUF experts and LightX2V four-step I2V LoRAs.
Only the pinned ComfyUI-GGUF custom node is allowlisted; paid partner nodes remain disabled. Character, reference,
image and video model work all runs on Kaggle. Image models are unloaded before video models are loaded.
The previous Wan 5B visual proof was rejected for face drift and flicker. The 14B preset must pass a live GPU
qualification before weekly production; it is not claimed to be visually validated by the offline tests.

Automatic native storyboard preparation uses no manual story artwork. Each narrative beat produces three
2–6-second shots covering the actual measured voice timeline. The same character/style anchors guide every shot.
The final review includes beginning/middle/end samples from all 36 generated clips. An actual MP4 motion review
is still required before automation can be enabled. Models do not guarantee perfect anatomy or identity on every
attempt; failed checks stop publishing.

Kaggle's [queue update](https://www.kaggle.com/discussions/product-feedback/766456) describes free GPU contention
and limitations on non-data-science services. This account's quota alone does not guarantee an allocation or a
reliable weekly production service. No quota circumvention, account rotation, paid scaling or public model server
is part of this implementation. Keep automation off until a full native render and publishing validation pass.

## Inactive alternative: articulated cutout implementation

This is an application pipeline, not an asset pack for a particular story. The `cutout_v1` direction replaces
manually supplied keyframes with automatic artwork generation and articulated 2D animation. Each job uses
the same versioned [style contract](../autoposter/reels/engine/style.json), pinned model revisions, rig geometry,
font, title treatment, pacing and visual review rules. A new story supplies its cast, environments and actions.

```mermaid
flowchart LR
  A[Reviewed mythology evidence] --> B[Gemini Hindi script]
  B --> C[Source review]
  C --> D[Charon narration]
  D --> E[Groq word alignment]
  E --> F[Gemini stage direction]
  F --> G[Kaggle: Klein character anchors and parts]
  G --> H[Keying, part QC and rig assembly]
  H --> I[Jointed animation and 36 cuts]
  I --> J[Charon and approved music mix]
  J --> K[Media validation and Gemini visual review]
  K --> L[Ready for owner review]
  L --> M[Publish when authorized]
  M --> N[Delete job-owned temporary media]
```

## Reuse

On the controller, select the active native-video engine once, then queue a source-reviewed story:

```bash
python -m autoposter.reels.engine configure
python -m autoposter.reels.engine queue --story ruru-pramadvara-half-life
python -m autoposter.reels.engine status
```

Telegram has the same path: `/reel engine`, `/reel stories`, `/reel story <id>`, `/reel create`, `/reels`.
Changing a story does not replace the global visual style. Weekly generation and automatic publication retain
their existing separate controls; installing/selecting this engine does not switch them on.
Scheduled jobs rotate through reviewed evidence records and exclude stories already published. When the
catalog is exhausted the worker stops for more researched evidence; it does not silently repeat a story.

## What runs where

The VM runs script/source review, Charon TTS, Groq alignment and small JPEG visual-review requests. It uploads
only the prepared JSON, audio and fonts. It never installs Torch, downloads model weights, renders frames or
downloads the finished MP4. Kaggle runs native ComfyUI with FLUX.2 Klein 4B, reference-conditioned part generation,
keying, rigging, frame rendering, encoding and mixing. No Flow, Antigravity, paid image-generation API or custom
Comfy node is used. The controller has no provider-key callback inside the Kaggle worker.

## Consistent characters and movement

Each character first gets a full-body identity anchor. Every body part is generated against that anchor;
concern and blink heads use the neutral head as their image reference. The assembled textures are reused
throughout the film. Movement comes from shoulder/elbow joints, facial-expression swaps, breathing, head
motion, acting presets, foreground parallax, particles and camera compositions. This avoids diffusion-driven
face/ornament drift across independently generated video clips.
The private shared PNG style reference is installed once with `configure --style-reference <file.png>`.
Its fingerprint is frozen into every job and compared during visual review. It conditions each new character
anchor for drawing style; it does not replace the new character's actual face, costume or religious identity.

Speech timestamps determine twelve narrative beats and three cuts per beat. Coordinates, asset paths and
render commands come from code. The model chooses supported acting and staging, without executing commands.
Source/music credits remain in the post description and are excluded from generated artwork and narration.

## Quality, costs and recovery

Generated parts must have a clean keyed background, valid foreground size, clean margins and no substantial
extra disconnected objects. A failed structural check gets at most two targeted part repairs. Successful assets
are cached against task, reference-image, style and model fingerprints. The full pipeline binds script, voice,
stage and output hashes. The final contact sheets receive an additional Gemini visual review for character
identity, anatomy, costume, compositing, source/scene accuracy, style and readability. A failed or incomplete
review stops publication; restarting cannot reuse a decision for changed media.
Source review can request two bounded script corrections before TTS. A selected take must last 102–138 seconds
before the small final speed adjustment to 120 seconds. An unusably fast/slow take can receive two Charon pacing
corrections with unchanged words; previous ASR/timing files are invalidated when the selected take changes.
Stage direction has a separate cached Groq alignment screen before GPU work. Ambiguous synthesis interruptions
require inspection rather than automatically repeating a possibly successful call.

The output contract is 120 seconds, 1080×1920, 24 fps, H.264/AAC, 48 kHz audio, below 48 MiB. A worker alarm,
Kaggle run timeout and rolling conservative GPU reservations bound work. There is no paid fallback. Free Kaggle
GPU capacity and API limits can pause jobs; this is not an unlimited service or a guarantee of identical quality
from every AI generation. Media remains private until an authorized publishing step. Cleanup is restricted to
the app-owned job resources and requires confirmed publication on every selected destination.

Rig templates support two-armed humanoids, vanaras with proper face/fur/tail, and four-armed deities with
explicit hand-to-attribute mappings. Generated props and gripping forearms attach to animated hands. Deity
handedness is preserved rather than mirrored when a composition changes. Supported effects include tail fire
and a soft gold glow; acting includes resting, revival, prayer and drawing a bow. Other forms, such as a
ten-headed figure, stay offscreen or require a new reviewed template; they must never become an inaccurate
human substitute. Stories must exist in the evidence catalog; the script generator cannot invent sources or
promise an endless supply of researched stories.

## Validation status

The offline tests cover unrelated casts, reference dependencies, timeline continuity, unsupported anatomy,
cached-stage identity, source allowlisting and fail-closed publishing. Actual Kaggle-generated artwork and a
completed render must also be reviewed before enabling the weekly schedule. Unit tests alone do not establish
reference-level visual quality.
The `/reel schedule on` command checks for a completed same-style Reel, passed deity/vanara template review,
and an actual-motion review bound to that MP4's hash. A queued job or contact sheets alone cannot enable it.

Cloudflare was investigated as an alternative for asset generation, but the owner selected native AI video on
Kaggle. No Cloudflare image inference or production deployment was performed, and that alternative is not active.
