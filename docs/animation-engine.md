# Reusable Hindi mythology animation engine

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

On the controller, select the engine once, then queue any supported source-reviewed story:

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

The output contract is 120 seconds, 1080×1920, 24 fps, H.264/AAC, 48 kHz audio, below 48 MiB. A worker alarm,
Kaggle run timeout and rolling conservative GPU reservations bound work. There is no paid fallback. Free Kaggle
GPU capacity and API limits can pause jobs; this is not an unlimited service or a guarantee of identical quality
from every AI generation. Media remains private until an authorized publishing step. Cleanup is restricted to
the app-owned job resources and requires confirmed publication on every selected destination.

The first rig supports two-armed humanoids and an animated serpent prop. Other anatomy, including multiarmed
deities and animal characters, stops for a new reviewed rig. It must not be silently simplified into incorrect
religious iconography. Stories must exist in the evidence catalog; the script generator cannot invent sources
or promise an endless supply of researched stories. Adding anatomy templates and evidence records extends the
same engine rather than creating a separate one-off video script.

## Validation status

The offline tests cover unrelated casts, reference dependencies, timeline continuity, unsupported anatomy,
cached-stage identity, source allowlisting and fail-closed publishing. Actual Kaggle-generated artwork and a
completed render must also be reviewed before enabling the weekly schedule. Unit tests alone do not establish
reference-level visual quality.
