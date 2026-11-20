"""reference_study/1: what the reference study records about one inspiration Short.

Technique notes only: how the Short hooks, paces, cues and reveals. No transcripts; any quoted
span longer than MAX_QUOTE_WORDS is replaced, so another creator's narration never lands in
Comic Spy's records or scripts.
"""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

FormatId = Literal["F01", "F02", "F03", "F04", "F05"]
MAX_QUOTE_WORDS = 8
TIMESTAMP = re.compile(r"^\d{1,2}:\d{2}(\.\d)?$")


def strip_long_quotes(text: str) -> str:
    def repl(m: re.Match) -> str:
        return m.group(0) if len(m.group(2).split()) <= MAX_QUOTE_WORDS else "[quote removed]"
    return re.sub(r"([\"“”])([^\"“”]+)([\"“”])", repl, text or "")


class _Base(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    @model_validator(mode="before")
    @classmethod
    def _no_long_quotes(cls, data):
        if isinstance(data, dict):
            return {k: strip_long_quotes(v) if isinstance(v, str) else
                    [strip_long_quotes(x) if isinstance(x, str) else x for x in v] if isinstance(v, list) else v
                    for k, v in data.items()}
        return data


class Beat(_Base):
    start: str
    end: str
    purpose: str


class StyleGuide(_Base):
    hook_seconds: float | None = Field(default=None, ge=0, le=60)
    hook_pattern: str = Field(min_length=3, description="How the opening grabs attention, paraphrased")
    narration_pace: str
    sentence_style: str
    caption_style: str
    sound: str = ""
    structure: list[Beat] = Field(default_factory=list)
    ending_pattern: str
    borrow: list[str] = Field(default_factory=list)
    avoid: list[str] = Field(default_factory=list)


class Moment(_Base):
    start: str
    end: str
    format_ids: list[FormatId] = Field(min_length=1)
    evidence_type: str
    setup: str
    reveal: str
    cue: str
    hold_timing: str
    technique: str
    when_it_helps: str

    @field_validator("start", "end")
    @classmethod
    def _ts(cls, v: str) -> str:
        if not TIMESTAMP.match(v):
            raise ValueError(f"timestamp must look like 0:07, got {v!r}")
        return v

    @model_validator(mode="after")
    def _order(self):
        def secs(t: str) -> float:
            m, s = t.split(":")
            return int(m) * 60 + float(s)
        if secs(self.end) < secs(self.start):
            raise ValueError("end is before start")
        return self


class StudyResult(_Base):
    schema_version: Literal["reference_study/1"] = "reference_study/1"
    video_title: str = ""
    duration_seconds: float | None = None
    style_guide: StyleGuide
    moments: list[Moment] = Field(default_factory=list, max_length=8)
