# 0001 · Pilot dependencies (Implementation Guide §1.1)

**Status:** accepted · 2026-11-17 · updated 2026-11-18 for the local-pilot guide · decided by the channel owner (operator and editor for the pilot)

| Area | Decision | Notes |
| --- | --- | --- |
| Hosting | **Local pilot** on the owner's Apple Silicon Mac | Docker Compose runs PostgreSQL 16, an S3-compatible storage emulator (MinIO build), the scheduler and the workers, all with persistent named volumes. The updated Implementation Guide (2026-11-18) makes this the plan. Cloud hosting, shared staging and a standalone app come after the local pilot. |
| Database | PostgreSQL 16 in Docker (`infra/compose.yaml`) | Managed PostgreSQL comes with the cloud move. Back up with `pg_dump` until then (Section 6). |
| Media storage | MinIO (S3-compatible), bucket `comic-spy-local` | Same write-once (`If-None-Match`) code path as S3. |
| Language model | **Claude** via the Anthropic API for Agents 1 and 2 (Agent 4 assists later) | `ANTHROPIC_API_KEY` from a Claude Console organization linked to the owner's **Ultra** plan. It's paid from the plan's included monthly API credit ($200, refreshed each billing cycle, no rollover). Auto-reload stays **off**, so when the credit runs out, requests stop instead of charging. The worker turns that into a transient failure and retries after the next refresh. Decided 2026-11-18 over plan login through Claude Code (shares chat limits) and manual chat steps. |
| Deep research | **Firecrawl** for the pinned deep-research wrapper | `FIRECRAWL_API_KEY`. |
| Illustration | **Google Gemini image** (Gemini 3.1 Flash Image), one provider, called through **Vertex AI** | Chosen 2026-11-20 over the two-provider bake-off and a free local model. Updated 2026-11-20: images go through **Vertex AI** so they're paid from the **Google Cloud Free Trial** $300 credit (90 days, new Google Cloud accounts only). That credit can't pay for Gemini API in AI Studio. The trial account is **never upgraded to paid** during the pilot: an unupgraded trial isn't billed, which is the spending cap. Credentials: a service-account key file kept outside the repo, mounted only into the render service (`VERTEX_KEY_FILE`), plus `GOOGLE_CLOUD_PROJECT`. **Fallback** after the trial (`GEMINI_BACKEND=studio`): the AI Studio `GEMINI_API_KEY` with prepaid credit and auto-reload off ($10–15). Comic Spy also caps attempts per panel (`MAX_IMAGE_ATTEMPTS_PER_PANEL`, default 3) and records each job's cost. |
| Voice | **Qwen3-TTS through Voice Studio**, running locally | See below. |
| Roles | The owner is both **operator and editor** | Approvals are still recorded under the editor identity and bound to the render checksum. |
| Trace (§1.3) | Synthetic **CS-001 fixture**, ending at a **simulated private upload** | No YouTube contact. Real Short 001 is Milestone 3. |

## Voice: Qwen3-TTS through Voice Studio

- Voice Studio (debpalash/voicestudio, AGPL-3.0) runs as a **separate local service** on port 3900. Comic Spy calls its OpenAI-compatible `POST /v1/audio/speech` and doesn't include or modify its code. AGPL's source-sharing obligation applies only to modified versions offered to others over a network.
- **Don't use Voice Studio's default engine.** OmniVoice's weights are CC-BY-NC (non-commercial), and Voice Studio itself marks it "noncommercial".
- Use **Qwen3-TTS**. The Qwen team released its models and tokenizers under Apache-2.0.
  1. Design Kristen once with *Qwen3-TTS-12Hz-1.7B-VoiceDesign* from a written description. The editor picks a sample.
  2. Save that sample as Kristen's reference recording, with its checksum and provenance recorded.
  3. Narrate every Short with *Qwen3-TTS Base* (reference-based cloning of that synthetic voice) for consistency.
- On Apple Silicon, Voice Studio runs these through MLX (`mlx-community/Qwen3-TTS-12Hz-*` conversions).
- **Before the first published narration:** read the license on the exact MLX conversions Voice Studio downloads (it lists them as "unreviewed"). Record the evidence URL and revision on the narration asset's provenance.
- Voice Studio adds an invisible AudioSeal watermark by default. Keep it, since it supports AI-content disclosure.
- **Fallback:** the same model hosted on DeepInfra (pay-per-use), if the local service is unavailable.

## Consequences

- There's no staging environment or infrastructure-as-code during the pilot (the updated guide removes `infra/iac/`). CI is kept as an extra safety net. The guide adds it "after the local pilot", but it costs nothing and catches regressions.
- Config: `ANTHROPIC_API_KEY`, `FIRECRAWL_API_KEY`, `VOICESTUDIO_URL`, `VOICESTUDIO_API_KEY`, `YOUTUBE_CHANNEL_ID`. Publisher OAuth is read only by the publisher, from `PUBLISHER_CREDENTIALS_FILE`.
