"""Validated environment settings.

Settings come only from the process environment (or a local .env loaded by the caller).
Publishing credentials are deliberately absent: the publishing worker loads its own
YouTube authorization at runtime and no other process can see it.
"""
from __future__ import annotations

import os
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Literal, Mapping

from pydantic import BaseModel, Field, SecretStr, ValidationError, field_validator, model_validator

# Where db/, data/, FORMAT_PLAYBOOK.md and fixtures live. Images set COMIC_SPY_HOME=/app.
REPO_ROOT = Path(os.environ.get("COMIC_SPY_HOME") or Path(__file__).resolve().parent.parent)


class AppEnv(str, Enum):
    local = "local"
    test = "test"
    staging = "staging"
    production = "production"


class StorageBackend(str, Enum):
    s3 = "s3"
    local = "local"


class Providers(str, Enum):
    fixture = "fixture"   # synthetic, clearly labeled outputs for tests and traces (local/test only)
    live = "live"         # real research, illustration and voice providers


class Settings(BaseModel, frozen=True):
    app_env: AppEnv = AppEnv.local
    database_url: str = Field(min_length=1)
    operator_identity: str | None = None

    storage_backend: StorageBackend = StorageBackend.s3
    s3_endpoint_url: str | None = None
    s3_public_endpoint_url: str | None = None  # host-reachable endpoint for preview links (e.g. localhost)
    s3_bucket: str | None = None
    s3_region: str = "us-east-1"
    local_storage_root: Path = REPO_ROOT / ".local-storage"
    preview_url_ttl_seconds: int = Field(default=900, ge=60, le=3600)
    max_upload_bytes: int = Field(default=2 * 1024**3, gt=0)

    playbook_path: Path = REPO_ROOT / "FORMAT_PLAYBOOK.md"
    slate_path: Path = REPO_ROOT / "data" / "slate" / "round1.yaml"
    vault_path: Path = REPO_ROOT / "vault"

    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"
    render_font_file: Path = REPO_ROOT / "assets" / "fonts" / "DejaVuSans-Bold.ttf"  # pinned, bundled
    render_tmp_dir: Path = Path("/tmp/comic-spy-render")
    render_tmp_max_mb: int = Field(default=4096, gt=0)

    providers: Providers | None = None   # default: fixture in local/test, live elsewhere
    anthropic_api_key: SecretStr | None = None
    firecrawl_api_key: SecretStr | None = None
    # Approved research sources (decision 0001): Wikimedia asks every API client to identify itself
    # with contact details; GCD credentials are optional (raise GCD's hourly limits).
    research_contact: str = "https://github.com/nrhalloffame-crypto/Comic-Spy"
    gcd_email: str | None = None
    gcd_password: SecretStr | None = None
    # Live research (Agent 1). Prices are the API list rates, used to estimate each job's cost.
    anthropic_model: str = "claude-sonnet-5-5"
    anthropic_usd_per_mtok_in: float = Field(default=2.0, ge=0)
    anthropic_usd_per_mtok_out: float = Field(default=10.0, ge=0)
    provider_timeout_seconds: float = Field(default=180.0, gt=0)
    research_source_chars: int = Field(default=6000, ge=500, le=40000)  # page text kept per source
    research_max_cost_usd: float = Field(default=1.0, gt=0)            # model spend cap per brief
    script_max_cost_usd: float = Field(default=1.0, gt=0)              # model spend cap per storyboard
    research_max_output_tokens: int = Field(default=24000, ge=2000, le=64000)  # includes any thinking
    # Illustrations (Google Gemini image, decision 0001). "vertex" spends the Google Cloud Free Trial
    # credit; "studio" is the AI Studio key with prepaid credit (fallback after the trial).
    gemini_backend: Literal["vertex", "studio"] = "vertex"
    gemini_api_key: SecretStr | None = None      # studio backend only
    google_cloud_project: str | None = None      # vertex backend: project ID (not a secret)
    google_cloud_location: str = "global"        # vertex backend: region for the image model
    vertex_key_file: Path | None = None  # vertex backend: service-account JSON, mounted as a secret
    # Reference study (Gemini on Vertex watching the inspiration Shorts). Google retires model IDs
    # (gemini-2.5-flash went 2026-10-20 and then answers 404); override with REFERENCE_MODEL.
    # Prices are estimates per million tokens; check Vertex AI pricing and override if they differ.
    reference_model: str = "gemini-3.8-flash"
    gemini_usd_per_mtok_in: float = Field(default=0.30, ge=0)
    gemini_usd_per_mtok_out: float = Field(default=2.50, ge=0)
    reference_max_cost_usd: float = Field(default=1.0, gt=0)
    # Panel illustrations: Gemini 3.1 Flash Image (GA 2026-05-28, global). Prices per million tokens from
    # Vertex AI pricing: input $0.50, text out $3, image out $60 (a 1K image is 1120 tokens, ~$0.067).
    image_model: str = "gemini-3.1-flash-image"
    image_size: Literal["512", "1K", "2K"] = "1K"
    image_usd_per_mtok_in: float = Field(default=0.50, ge=0)
    image_usd_per_mtok_out_text: float = Field(default=3.0, ge=0)
    image_usd_per_mtok_out_image: float = Field(default=60.0, ge=0)
    # Comic Spy's own guard, under Google's $70/month cap: stop all image requests once recorded image
    # cost (every request ever, all episodes) reaches this; and cap requests per storyboard panel.
    image_spend_limit_usd: float = Field(default=250.0, gt=0)
    # Kristen's voice: Gemini-TTS on Vertex AI (same project, credit and $70 cap as images). Prices are set
    # at the higher of Gemini 3.1 Flash TTS ($1 / $20) and Gemini 3.8 Flash TTS from 2027 ($0.50 / $18) per
    # million text-in / audio-out tokens; 25 audio tokens per second, so a 30-second Short is about $0.02.
    # Animated panels (option B test): Veo image-to-video on Vertex AI, video only (Kristen's narration replaces
    # Veo's audio). Veo 3.1 Fast video-only at 720p was $0.08/s; set a little higher so estimates err high.
    video_model: str = "veo-3.1-fast-generate-001"
    video_location: str = "us-central1"
    video_resolution: Literal["720p", "1080p"] = "720p"
    video_usd_per_second: float = Field(default=0.10, ge=0)
    video_spend_limit_usd: float = Field(default=20.0, gt=0)
    tts_model: str = "gemini-3.8-flash-tts"
    tts_usd_per_mtok_in: float = Field(default=1.0, ge=0)
    tts_usd_per_mtok_out: float = Field(default=20.0, ge=0)
    voice_spend_limit_usd: float = Field(default=20.0, gt=0)
    max_image_attempts_per_panel: int = Field(default=3, ge=1, le=10)
    voicestudio_url: str = "http://127.0.0.1:3900"
    voicestudio_api_key: SecretStr | None = None
    youtube_channel_id: str | None = None  # channel only; OAuth lives with the publisher
    # Production knowledge (migration 0017): meaning search uses Vertex text embeddings, made only in the
    # render service during `cs knowledge sync`. Price is per million input tokens; check Vertex pricing.
    embed_model: str = "gemini-embedding-001"
    embed_location: str = "us-central1"
    embed_usd_per_mtok: float = Field(default=0.15, ge=0)
    # Files indexed as house rules (repo-relative); the playbook is always included.
    knowledge_docs: str = "docs/plan/ai_production_workflow.md"
    briefing_rules: int = Field(default=6, ge=0, le=20)     # rules per briefing (lessons first)
    briefing_context: int = Field(default=4, ge=0, le=20)   # history passages per briefing
    # Animation course (docs/plan/animation_course.md): Gemini's Pixar in a Box viewings stop at this total.
    course_catalogue: Path = REPO_ROOT / "data" / "course" / "pixar_in_a_box.yaml"
    # Module 7 "Host on location" (Gate 1 approved 2026-11-22); watched after Pixar in a Box.
    course_catalogue_m7: Path = REPO_ROOT / "data" / "course" / "m7_host_staging.yaml"
    course_spend_limit_usd: float = Field(default=15.0, gt=0)

    worker_version: str = "dev"
    lease_seconds: int = Field(default=300, ge=30)
    max_attempts: int = Field(default=3, ge=1, le=10)

    @field_validator("database_url")
    @classmethod
    def _postgres_only(cls, v: str) -> str:
        if not v.startswith(("postgresql://", "postgres://")):
            raise ValueError("DATABASE_URL must be a PostgreSQL URL")
        return v

    @model_validator(mode="after")
    def _environment_rules(self) -> "Settings":
        if self.providers is None:
            fixture_ok = self.app_env in (AppEnv.local, AppEnv.test)
            object.__setattr__(self, "providers", Providers.fixture if fixture_ok else Providers.live)
        if self.providers is Providers.fixture and self.app_env not in (AppEnv.local, AppEnv.test):
            raise ValueError("fixture providers are only allowed in local and test environments")
        if self.storage_backend is StorageBackend.s3 and not self.s3_bucket:
            raise ValueError("S3_BUCKET is required when STORAGE_BACKEND=s3")
        if self.app_env in (AppEnv.staging, AppEnv.production):
            if self.storage_backend is not StorageBackend.s3:
                raise ValueError("staging and production must use private S3-compatible storage")
            if self.s3_bucket and self.app_env.value not in self.s3_bucket:
                raise ValueError(f"S3_BUCKET must be environment-specific (contain '{self.app_env.value}')")
        return self

    def redacted(self) -> dict:
        """Settings safe to print or log: credentials in the database URL are masked."""
        data = self.model_dump(mode="json")
        url = data["database_url"]
        if "@" in url:
            scheme, rest = url.split("://", 1)
            data["database_url"] = f"{scheme}://***@{rest.split('@', 1)[1]}"
        return data


_ENV_KEYS = {name: name.upper() for name in Settings.model_fields}


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env
    raw = {field: env[key] for field, key in _ENV_KEYS.items() if env.get(key) not in (None, "")}
    try:
        return Settings(**raw)
    except ValidationError as exc:  # re-raise with env var names, without echoing values
        problems = "; ".join(
            f"{_ENV_KEYS.get(str(e['loc'][0]), e['loc'][0]) if e['loc'] else 'settings'}: {e['msg']}"
            for e in exc.errors()
        )
        raise RuntimeError(f"invalid configuration: {problems}") from None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
