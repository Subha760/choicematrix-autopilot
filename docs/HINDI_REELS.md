# Hindi Reels on free Kaggle compute

For the illustrated mythology format, Gemini **Charon** delivery, reference analysis and corrected stage contracts, see [MYTHOLOGY_PIPELINE.md](MYTHOLOGY_PIPELINE.md). That profile uses source-constrained storyboards, reusable character descriptions, per-beat emotion metadata, measured scene durations and short emphasis titles. Flow MCP and Antigravity are not required.

The VM is a controller only. Gemini writes the Hindi script and narration, Groq Whisper supplies word timestamps, and Gemini chooses an instrumental track ID from the existing approved music catalog. Private Kaggle batch jobs run the tested native ComfyUI / Wan 2.2 TI2V 5B workflow, then FFmpeg assembles the Reel, subtitles and soundtrack. Wan 2.1 T2V 1.3B is a bounded fallback if native scene generation fails. No API keys are included in Kaggle sources, datasets or outputs.

The preset produces a 120-second, 1080×1920 H.264/AAC file below 48 MiB. It generates twelve short 480×832 shots with 49 frames each, then loops and slows each to ten seconds. This is a montage, not a continuous two-minute generated scene. Upscaling does not add native 1080p detail. The models have passed short clip tests; a complete GPU-generated two-minute Reel still requires validation with the chosen brief.

Music credits are added to the published caption only. Subtitle frames contain narration text only. The composer catalog and audio URL allowlist remain authoritative; AI cannot invent a song or license. Sensitive subjects default to silence.

## Setup

Create a separate Python environment and install `requirements-reels.txt`. Install `deploy/reel-worker.service` after adjusting its user and absolute paths for the host. The existing daily bot remains the sole Telegram consumer. The Reel service has a separate private SQLite database under `state/reels/`, a 256 MiB memory cap and a 20% CPU cap. It installs no video models, ComfyUI, Torch or FFmpeg on the VM.

The controller reads the existing `.env` for Gemini, Groq and publishing credentials. Install the correct Kaggle account credential in that service user's `~/.kaggle/access_token` (permissions 0600), or use Kaggle's supported environment credentials. Never commit credentials. The authenticated API username must exactly match `kaggle_owner`; another signed-in browser account does not authorize using an unrelated API account.

Configuration lives in private SQLite, seeded from `reels.example.json`. New installations have generation and automatic publishing disabled and no content brief. The suggested weekly slot is Sunday 18:00 IST; it is not active until explicitly enabled.

```sh
python reel_worker.py --configure '{"kaggle_owner":"YOUR_ACCOUNT"}'
python reel_worker.py --preflight --online
python reel_worker.py --command 'reels'
```

Before setting `free_api_projects_confirmed: true`, verify that **both** the Gemini and Groq keys belong to free projects without paid overage. An API key/model listing cannot prove billing tier. The application cannot force a paid API project to become free. The reviewed model allowlist, explicit verification gate, one weekly slot, one active job, a three-hour Kaggle session limit and a five-hour rolling weekly reservation cap limit requests. They do not provide unlimited GPU availability or a future price guarantee. No paid video provider or automatic model upgrade is used. Provider quota exhaustion fails or waits; it never buys more compute.

## Owner controls

The existing Telegram bot accepts:

- `/reels`: status and controls.
- `/reel brief <topic and style>`: save the brief for future jobs.
- `/reel create`: queue one Reel using the current brief and settings.
- `/reel publish <job-id>`: explicitly publish a ready Reel.
- `/reel schedule on`: enable one weekly Reel and automatic publishing.
- `/reel schedule off`: pause weekly generation and new automatic publication. An already running Kaggle job can finish rendering; an already sent social publishing request cannot be recalled.

The Reels bottom button appears when the reply keyboard next refreshes. Command-menu upgrades happen quietly without sending unsolicited setup messages. Every command is checked against the daily bot's existing owner/private-chat authorization.

## Publishing and deletion

Each job has its own private input dataset and notebook, named `cm-reel-input-<job-id>` and `cm-reel-<job-id>`. The VM uploads only the prepared render plan, Hindi voice WAV, word timings and Hindi font. Model weights, frames, music downloads and render intermediates live in Kaggle temporary storage and are removed by the worker. The batch exits after completion, releasing the session's GPU allocation.

The controller checks the output manifest and anonymous ranged access to Kaggle's signed storage URL, following redirects only across approved Kaggle/Google storage hosts, then supplies the resolved URL directly to Instagram/Facebook. The video never downloads to the VM and never enters Git history. Fresh URLs are obtained when publishing starts/resumes.

Publishing saves a checkpoint before and after every external mutation. Existing container IDs are polled on restart. An uncertain upload or publish response enters `needs_reconciliation`, preventing automatic duplicate posts. Definitively rejected calls and interrupted AI preparation require attention rather than repeated API spending. Failed renders are not automatically rerun on a GPU.

After **all selected platforms confirm publication**, cleanup deletes only that job's exact private Kaggle notebook and dataset, then removes its local temporary voice and plan files. Publication IDs, caption, manifest and status remain for audit and duplicate prevention. Cleanup is resumable and never deletes the reusable benchmark notebook. Failed or partially published jobs retain inputs for diagnosis; inspect those resources and delete them explicitly when abandoning a job. Deleting a Kaggle resource removes application access; Kaggle controls its own backend retention.

## Verification

Run the existing test suite plus `tests/test_reels.py`. The Reel tests exercise the whole controller lifecycle using fake providers, interrupted mutations, scoped/resumable deletion, private input filtering, native model graphs, subtitle escaping, scheduling and zero-call free-tier gates. Offline tests do not establish live Kaggle authorization, GPU availability, voice quality or Meta acceptance. A local synthetic two-minute assembly can verify encoding and Hindi subtitle rendering without consuming GPU or paid API calls.

Live setup validation on 2026-12-07: authenticated as `subhajit6`; Gemini script response and 16-second Hindi TTS succeeded; Groq returned 43 Hindi word timings. A private CPU-only Kaggle fixture assembled a 120-second 1080×1920 H.264/AAC video. Anonymous ranged access succeeded, and Instagram processed that signed URL to `FINISHED` in an unpublished Reel container. No social publishing call was made. The fixture used synthetic visuals/silent narration, not a full Wan-generated Reel. The first complete AI-generated Reel and its creative quality remain to be validated after the owner supplies a brief. Meta controls expiration of the unpublished test container.
