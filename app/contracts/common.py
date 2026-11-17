"""Shared vocabulary for the versioned contracts (Format Playbook v1.11)."""
from __future__ import annotations

import re
from enum import Enum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

PLAYBOOK_VERSION = "1.11"

EpisodeCode = Annotated[str, Field(pattern=r"^CS-[0-9]{3,}$", examples=["CS-001"])]
ClaimId = Annotated[str, Field(pattern=r"^CS-[0-9]{3,}-C[0-9]{2,}$", examples=["CS-001-C01"])]
ReferenceId = Annotated[str, Field(pattern=r"^CS-REF-[0-9]{2}-M[0-9]{2,}$", examples=["CS-REF-01-M01"])]
BeatId = Annotated[str, Field(pattern=r"^B[0-9]{2}$", examples=["B01"])]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Seconds = Annotated[float, Field(ge=0)]
Unit = Annotated[float, Field(ge=0, le=1)]

TIMESTAMP_RE = re.compile(r"^(\d{1,2}:)?\d{1,2}:\d{2}(\.\d{1,3})?$")


class Contract(BaseModel):
    """Base for every handoff payload: strict about unknown fields, immutable once built."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class FormatId(str, Enum):
    F01 = "F01"
    F02 = "F02"
    F03 = "F03"
    F04 = "F04"
    F05 = "F05"


# Pilot timing targets in seconds (Playbook "Choose the format").
FORMAT_TARGETS: dict[FormatId, tuple[int, int]] = {
    FormatId.F01: (15, 25),
    FormatId.F02: (20, 30),
    FormatId.F03: (35, 50),
    FormatId.F04: (25, 40),
    FormatId.F05: (25, 40),
}

FORMAT_NAMES: dict[FormatId, str] = {
    FormatId.F01: "Blink and You'll Miss It",
    FormatId.F02: "One Question, One Reveal",
    FormatId.F03: "One Movie, Five Details",
    FormatId.F04: "Details That Tell the Story",
    FormatId.F05: "Same Movie, Different Version",
}


class Owner(str, Enum):
    """Who a blocker or defect routes to."""

    lead = "lead"
    research = "research"
    script = "script"
    production = "production"
    editorial = "editorial"
    publishing = "publishing"
    merchandising = "merchandising"
    editor = "editor"
    channel_owner = "channel_owner"
    operator = "operator"


class KristenPose(str, Enum):
    """Approved narrator references (Content Formatting Guide)."""

    reference_portrait = "reference_portrait"
    walking_toward_camera = "walking_toward_camera"
    inspecting_clue = "inspecting_clue"
    looking_over_shoulder = "looking_over_shoulder"
    resting_crossed_paws = "resting_crossed_paws"
    leaping_rooftops = "leaping_rooftops"
    adjusting_glasses = "adjusting_glasses"
    reading_comic = "reading_comic"


def parse_timestamp(value: str) -> float:
    """'1:02.5' or '00:01:02' -> seconds."""
    if not TIMESTAMP_RE.match(value):
        raise ValueError(f"not a timestamp: {value!r}")
    seconds = 0.0
    for part in value.split(":"):
        seconds = seconds * 60 + float(part)
    return seconds
