"""Job envelopes exchanged between the scheduler and workers."""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from uuid import UUID

from pydantic import Field, model_validator

from .common import Contract, EpisodeCode, Owner


class Stage(str, Enum):
    research = "research"                      # Agent 1
    script = "script"                          # Agent 2
    animatic = "animatic"                      # Agent 3, rough five-panel preview
    editorial_animatic = "editorial_animatic"  # Agent 4 reviews the animatic
    render = "render"                          # Agent 3, final illustrated cut
    editorial_final = "editorial_final"        # Agent 4 reviews the exact render
    publish = "publish"                        # Agent 5 (isolated publisher)
    merchandising = "merchandising"            # Agent 6
    reporting = "reporting"                    # Agent 5, seven-day results
    memory = "memory"                          # Lead: Obsidian summary and GBrain sync


# Default next stage after a successful handoff. Human approval sits between
# editorial_final and publish and is recorded through the operator CLI.
NEXT_STAGE: dict[Stage, Stage | None] = {
    Stage.research: Stage.script,
    Stage.script: Stage.animatic,
    Stage.animatic: Stage.editorial_animatic,
    Stage.editorial_animatic: Stage.render,
    Stage.render: Stage.editorial_final,
    Stage.editorial_final: None,
    Stage.publish: Stage.reporting,
    Stage.merchandising: None,
    Stage.reporting: Stage.memory,
    Stage.memory: None,
}


class JobStatus(str, Enum):
    queued = "queued"
    claimed = "claimed"
    retry_wait = "retry_wait"
    succeeded = "succeeded"
    blocked = "blocked"
    exhausted = "exhausted"
    cancelled = "cancelled"


class JobEnvelope(Contract):
    """What a worker receives after a successful claim."""

    schema_version: str = "job/1"
    job_id: int
    stage: Stage
    episode_code: EpisodeCode
    input_revision_id: int | None
    attempt_no: int = Field(ge=1)
    claim_token: UUID
    lease_expires_at: datetime
    lesson_ids: list[str] = Field(default_factory=list)


class Blocker(Contract):
    owner: Owner
    detail: str = Field(min_length=10)
    resolves_when: str = Field(min_length=5)


class JobResult(Contract):
    """What a worker returns. The claim token must match the current lease to be accepted."""

    schema_version: str = "job-result/1"
    job_id: int
    claim_token: UUID
    outcome: str = Field(pattern="^(succeeded|failed|blocked)$")
    output_revision_id: int | None = None
    output_keys: list[str] = Field(default_factory=list)
    transient: bool = False
    error: str | None = None
    blocker: Blocker | None = None
    lesson_note: str | None = None
    provider_calls: int = 0
    est_cost_usd: float = 0.0

    @model_validator(mode="after")
    def _consistent(self) -> "JobResult":
        if self.outcome == "succeeded" and (self.error or self.blocker):
            raise ValueError("a succeeded result cannot carry an error or blocker")
        if self.outcome == "blocked" and self.blocker is None:
            raise ValueError("a blocked result must name its owner and what resolves it")
        if self.outcome == "failed" and not self.error:
            raise ValueError("a failed result must include the error")
        return self
