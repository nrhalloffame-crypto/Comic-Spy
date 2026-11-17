"""Versioned handoffs between agents (Format Playbook v1.11).

research_brief/1   Agent 1 -> lead and Agent 2
storyboard/1       Agent 2 -> Agent 3 (five-panel Round 1 record + shot list)
editorial/1        Agent 4 -> owner of the next step
affiliate/1        Agent 6 -> Agent 4, Agent 2, Agent 5
"""
from __future__ import annotations

from enum import Enum
from typing import Annotated, Literal, Union

from pydantic import Field, model_validator

from .common import (
    FORMAT_TARGETS,
    BeatId,
    ClaimId,
    Contract,
    EpisodeCode,
    FormatId,
    KristenPose,
    Owner,
    ReferenceId,
    Seconds,
    Unit,
)

# ---------------------------------------------------------------------------
# Agent 1 · Research brief
# ---------------------------------------------------------------------------


class ClaimKind(str, Enum):
    observation = "observation"
    interpretation = "interpretation"
    thematic_parallel = "thematic_parallel"


class VerificationStatus(str, Enum):
    verified = "verified"
    needs_research = "needs_research"
    unsupported = "unsupported"


class ScreenLocator(Contract):
    film: str
    release_or_cut: str = Field(description="Specific release or cut the timestamp refers to")
    source_url: str | None = None
    timestamp_start: str | None = None
    timestamp_end: str | None = None
    scene_locator: str | None = None

    @model_validator(mode="after")
    def _reproducible(self) -> "ScreenLocator":
        if not (self.timestamp_start or self.scene_locator):
            raise ValueError("screen evidence needs a timestamp or a reproducible scene locator")
        return self


class Continuity(str, Enum):
    earth_616 = "Earth-616"
    mirage = "Mirage"
    idw = "IDW"
    other = "other"


class ComicLocator(Contract):
    title: str
    issue: str
    continuity: Continuity | str
    page: str | None = None
    panel: str | None = None
    scene_locator: str | None = None

    @model_validator(mode="after")
    def _reproducible(self) -> "ComicLocator":
        if not (self.page or self.scene_locator):
            raise ValueError("comic evidence needs a page/panel or a reproducible scene locator")
        return self


class SourceFinding(Contract):
    """One finding with its source attached (deep-research results are reshaped into these)."""

    url: str
    source_type: Literal["firsthand_screen", "firsthand_comic", "publisher", "database", "secondary", "other"]
    excerpt: str = Field(max_length=500)
    supports_claim: ClaimId | None = None
    conflicts_with: list[ClaimId] = Field(default_factory=list)


class Claim(Contract):
    claim_id: ClaimId
    statement: str
    kind: ClaimKind
    status: VerificationStatus
    screen: ScreenLocator | None = None
    comic: ComicLocator | None = None
    screen_shows: str | None = None
    comic_shows: str | None = None
    gap: str | None = Field(default=None, description="Specific missing claim, release or locator")
    findings: list[SourceFinding] = Field(default_factory=list)

    @model_validator(mode="after")
    def _status_rules(self) -> "Claim":
        if self.status is VerificationStatus.verified:
            if not (self.screen and self.comic and self.screen_shows and self.comic_shows):
                raise ValueError(f"{self.claim_id}: verified claims need both locators and what each shows")
        elif not self.gap:
            raise ValueError(f"{self.claim_id}: {self.status.value} claims must state the gap")
        return self


class AssetClearanceNeed(Contract):
    description: str
    intended_use: Literal["production", "release"]
    note: str | None = None


class ResearchBrief(Contract):
    schema_version: Literal["research_brief/1"] = "research_brief/1"
    episode_code: EpisodeCode
    slate_number: int = Field(ge=1)
    character: str
    status: Literal["verified", "needs_research"]
    claims: list[Claim] = Field(min_length=1)
    supported_comparison: str | None = None
    observations: list[str] = Field(default_factory=list)
    interpretations: list[str] = Field(default_factory=list)
    clearance_needs: list[AssetClearanceNeed] = Field(default_factory=list)
    failed_searches: list[str] = Field(default_factory=list)
    lesson_note: str | None = None

    @model_validator(mode="after")
    def _brief_rules(self) -> "ResearchBrief":
        verified = [c for c in self.claims if c.status is VerificationStatus.verified]
        if self.status == "verified":
            if not verified:
                raise ValueError("a verified brief needs at least one verified claim")
            if not self.supported_comparison:
                raise ValueError("a verified brief must state the comparison the sources support")
        if self.status == "needs_research" and all(c.status is VerificationStatus.verified for c in self.claims):
            raise ValueError("needs_research brief must include the unresolved claim")
        ids = [c.claim_id for c in self.claims]
        if len(ids) != len(set(ids)):
            raise ValueError("claim IDs must be unique")
        if any(not cid.startswith(self.episode_code + "-") for cid in ids):
            raise ValueError("claim IDs must be prefixed with the episode code")
        return self


# ---------------------------------------------------------------------------
# Agent 2 · Storyboard and shot list
# ---------------------------------------------------------------------------

PANEL_PURPOSES = ("question", "screen_setup", "comic_evidence", "comparison_reveal", "character_payoff")


class Box(Contract):
    """Normalized rectangle, origin top-left."""

    x: Unit
    y: Unit
    w: Unit
    h: Unit
    space: Literal["source", "output"] = Field(description="Whether coordinates refer to the source or the cropped output")

    @model_validator(mode="after")
    def _inside(self) -> "Box":
        if self.w == 0 or self.h == 0 or self.x + self.w > 1.0001 or self.y + self.h > 1.0001:
            raise ValueError("box must have area and stay inside the frame")
        return self


class Span(Contract):
    start: Seconds
    end: Seconds

    @model_validator(mode="after")
    def _ordered(self) -> "Span":
        if self.end <= self.start:
            raise ValueError("span end must be after start")
        return self


class CropEffect(Contract):
    effect: Literal["crop"] = "crop"
    asset_id: str
    source: Span
    framing_target: str
    bounds: Box
    output_aspect: Literal["9:16"] = "9:16"
    keyframes: list[Box] = Field(default_factory=list)


class HighlightEffect(Contract):
    effect: Literal["highlight"] = "highlight"
    target: Box
    cue_type: Literal["circle", "arrow", "outline", "spotlight", "underline"]
    style: str = "default"
    short: Span
    narration_anchor: str | None = None


class ReplayEffect(Contract):
    effect: Literal["replay"] = "replay"
    asset_id: str
    source: Span
    speed: float = Field(gt=0, le=4)
    framing_target: str
    bounds: Box
    short: Span
    source_audio: Literal["mute", "duck", "keep"] = "mute"

    @model_validator(mode="after")
    def _duration_matches_speed(self) -> "ReplayEffect":
        expected = (self.source.end - self.source.start) / self.speed
        actual = self.short.end - self.short.start
        if abs(expected - actual) > 0.05:
            raise ValueError(f"replay at {self.speed}x of {self.source.end - self.source.start:.2f}s "
                             f"must take {expected:.2f}s in the Short, not {actual:.2f}s")
        return self


class FreezeEffect(Contract):
    effect: Literal["freeze"] = "freeze"
    asset_id: str
    source_frame: Seconds
    hold: float = Field(gt=0)
    insert_at: Seconds
    framing_target: str
    overlay_cue: str | None = None
    audio: Literal["mute", "duck", "keep"] = "duck"


class SideBySideEffect(Contract):
    effect: Literal["side_by_side"] = "side_by_side"
    layout: Literal["stacked", "side_by_side", "sequential"] = "stacked"
    left_asset_id: str
    right_asset_id: str
    left_source: Span
    right_source: Span
    sync_points: list[tuple[Seconds, Seconds]] = Field(min_length=1)
    left_bounds: Box
    right_bounds: Box
    left_label: str
    right_label: str
    short: Span
    audio: Literal["left", "right", "mute", "narration_only"] = "narration_only"


Effect = Annotated[
    Union[CropEffect, HighlightEffect, ReplayEffect, FreezeEffect, SideBySideEffect],
    Field(discriminator="effect"),
]


class Panel(Contract):
    panel_id: Literal["P1", "P2", "P3", "P4", "P5"]
    purpose: Literal["question", "screen_setup", "comic_evidence", "comparison_reveal", "character_payoff"]
    kristen_line: str | None = None
    kristen_pose: KristenPose | None = Field(default=None, description="Only when Kristen is visible")
    source_labels: list[str] = Field(default_factory=list)
    claim_ids: list[ClaimId] = Field(default_factory=list)
    locators: list[str] = Field(default_factory=list)
    illustration_direction: str
    reconstruction_label: str | None = None
    framing: str
    hold_seconds: float = Field(ge=0)
    captions: list[str] = Field(default_factory=list)
    transition: str


class Beat(Contract):
    beat_id: BeatId
    panel_id: Literal["P1", "P2", "P3", "P4", "P5"]
    short: Span
    voiceover: str
    claim_ids: list[ClaimId] = Field(default_factory=list)
    evidence_locator: str | None = None
    asset_id: str | None = None
    asset_source: Span | None = None
    graphic_instructions: str | None = None
    layout: str
    effects: list[Effect] = Field(default_factory=list)
    captions: list[str] = Field(default_factory=list)
    transition: str | None = None

    @model_validator(mode="after")
    def _has_visual(self) -> "Beat":
        if not (self.asset_id or self.graphic_instructions):
            raise ValueError(f"{self.beat_id}: give an approved asset ID or original graphic instructions")
        if self.asset_id and self.asset_source is None:
            raise ValueError(f"{self.beat_id}: an asset cut needs its source in/out")
        return self


class ReferenceUsed(Contract):
    reference_id: ReferenceId
    technique: str
    beat_id: BeatId


class EvidenceLine(Contract):
    claim_id: ClaimId
    script_line: str
    kind: Literal["observation", "interpretation"]
    source_ref: str


class AssetNote(Contract):
    asset_id: str | None = None
    description: str
    kind: Literal["footage", "still", "illustration", "music", "voice", "graphic"]
    clearance_ref: str | None = None
    needed: str | None = Field(default=None, description="Replacement or clearance still required")

    @model_validator(mode="after")
    def _cleared_or_needed(self) -> "AssetNote":
        if not (self.clearance_ref or self.needed):
            raise ValueError("asset note needs a clearance reference or the clearance/replacement needed")
        return self


class EditorialCopy(Contract):
    hook: str
    narration: str
    payoff: str
    title_options: list[str] = Field(min_length=2, max_length=2)


class StoryboardStatus(str, Enum):
    ready_for_production = "ready_for_production"
    needs_research = "needs_research"
    needs_assets = "needs_assets"


class Storyboard(Contract):
    schema_version: Literal["storyboard/1"] = "storyboard/1"
    episode_code: EpisodeCode
    slate_number: int = Field(ge=1)
    revision: int = Field(ge=1)
    playlist: str = Field(description="Publisher and character playlist, e.g. 'Marvel · Peter Parker'")
    screen_release: str
    comic_issue: str
    comic_continuity: str
    format_id: FormatId | None = None
    playbook_version: str
    target_duration: float = Field(gt=0, le=60)
    brief_revision_id: int
    panels: list[Panel] = Field(min_length=5, max_length=5)
    beats: list[Beat] = Field(min_length=1)
    editorial: EditorialCopy
    evidence: list[EvidenceLine] = Field(min_length=1)
    asset_notes: list[AssetNote] = Field(default_factory=list)
    references_used: list[ReferenceUsed] = Field(default_factory=list)
    lesson_ids: list[str] = Field(default_factory=list)
    status: StoryboardStatus
    blocker: str | None = None
    blocker_owner: Owner | None = None
    lesson_note: str | None = None

    @model_validator(mode="after")
    def _storyboard_rules(self) -> "Storyboard":
        problems: list[str] = []
        if [p.purpose for p in self.panels] != list(PANEL_PURPOSES):
            problems.append("panels must run question, screen setup, comic evidence, comparison reveal, payoff")
        if [p.panel_id for p in self.panels] != ["P1", "P2", "P3", "P4", "P5"]:
            problems.append("panels must be numbered P1-P5 in order")

        beat_ids = [b.beat_id for b in self.beats]
        if len(beat_ids) != len(set(beat_ids)):
            problems.append("beat IDs must be unique")
        ordered = sorted(self.beats, key=lambda b: b.short.start)
        if [b.beat_id for b in ordered] != beat_ids:
            problems.append("beats must be listed in Short order")
        for a, b in zip(ordered, ordered[1:]):
            if b.short.start < a.short.end - 1e-6:
                problems.append(f"{a.beat_id} overlaps {b.beat_id}")
        runtime = ordered[-1].short.end if ordered else 0
        if runtime > self.target_duration + 0.5:
            problems.append(f"shot list runs {runtime:.1f}s, past the {self.target_duration:.1f}s target")

        if self.format_id is not None:
            lo, hi = FORMAT_TARGETS[self.format_id]
            if not lo <= self.target_duration <= hi:
                problems.append(f"{self.format_id.value} target is {lo}-{hi}s")
            if self.format_id is FormatId.F03:
                distinct = {c for b in self.beats for c in b.claim_ids}
                if len(distinct) < 5:
                    problems.append("F03 needs five separately verified claims")

        known_beats = set(beat_ids)
        for ref in self.references_used:
            if ref.beat_id not in known_beats:
                problems.append(f"reference {ref.reference_id} points at unknown beat {ref.beat_id}")

        used_claims = {c for p in self.panels for c in p.claim_ids} | {c for b in self.beats for c in b.claim_ids}
        mapped = {e.claim_id for e in self.evidence}
        if missing := used_claims - mapped:
            problems.append(f"claims used without an evidence line: {sorted(missing)}")
        if any(not c.startswith(self.episode_code + "-") for c in used_claims):
            problems.append("claim IDs must belong to this episode")

        if self.status is StoryboardStatus.ready_for_production:
            if self.blocker:
                problems.append("ready_for_production cannot carry a blocker")
            if any(n.needed for n in self.asset_notes):
                problems.append("ready_for_production with outstanding asset clearance")
        else:
            if not (self.blocker and self.blocker_owner):
                problems.append(f"{self.status.value} must name the blocking claim or shot and its owner")

        if problems:
            raise ValueError("; ".join(problems))
        return self


# ---------------------------------------------------------------------------
# Agent 4 · Editorial decision
# ---------------------------------------------------------------------------


class EditorialDecision(Contract):
    schema_version: Literal["editorial/1"] = "editorial/1"
    episode_code: EpisodeCode
    render_id: int
    render_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    stage: Literal["animatic", "final"]
    decision: Literal["pass", "revise", "hold"]
    format_id: FormatId | None = None
    beat_id: BeatId | None = None
    start: Seconds | None = None
    end: Seconds | None = None
    defect: str | None = None
    evidence: str | None = None
    next_owner: Owner | None = None
    required_change: str | None = None
    release_checks: dict[str, bool] = Field(default_factory=dict)
    lesson_note: str | None = None

    @model_validator(mode="after")
    def _routing(self) -> "EditorialDecision":
        if self.decision == "pass":
            if self.stage == "final" and not self.release_checks:
                raise ValueError("a final pass records its release checks")
            if self.release_checks and not all(self.release_checks.values()):
                raise ValueError("cannot pass with a failed release check")
        else:
            if not (self.defect and self.next_owner and self.required_change):
                raise ValueError("revise/hold must state the defect, next owner and required change")
            if self.beat_id is None and self.start is None:
                raise ValueError("revise/hold must point at a beat or timestamp")
        return self


# ---------------------------------------------------------------------------
# Agent 6 · Affiliate package
# ---------------------------------------------------------------------------


class AffiliatePackage(Contract):
    schema_version: Literal["affiliate/1"] = "affiliate/1"
    episode_code: EpisodeCode
    revision: int = Field(ge=1)
    format_id: FormatId | None = None
    placement: Literal["in_short", "shop_only", "none"]
    product_name: str | None = None
    variant: str | None = None
    marketplace: str | None = None
    asin: str | None = Field(default=None, pattern=r"^[A-Z0-9]{10}$")
    fit_reason: str | None = None
    tracked_link: str | None = None
    destination_url: str | None = None
    click_path: str | None = None
    wording: str | None = None
    call_to_action: str | None = None
    disclosure: str | None = None
    beat_id: BeatId | None = None
    no_match_reason: str | None = None

    @model_validator(mode="after")
    def _complete(self) -> "AffiliatePackage":
        if self.placement == "none":
            if not self.no_match_reason:
                raise ValueError("no_product_match needs a brief reason")
            return self
        required = ("product_name", "variant", "marketplace", "asin", "fit_reason",
                    "tracked_link", "destination_url", "click_path", "disclosure")
        if missing := [f for f in required if not getattr(self, f)]:
            raise ValueError(f"incomplete affiliate package: {missing}")
        if self.placement == "in_short" and not (self.wording and self.beat_id):
            raise ValueError("in-Short placement needs exact wording and its beat")
        return self
