"""The slate file format imported by `comic-spy slate import`."""
from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from .common import Contract

PUBLISHER_ORDER = ("Marvel", "DC Comics", "Image Comics", "IDW Publishing", "Dark Horse Comics")


class SlateClip(Contract):
    clip_key: str = Field(pattern=r"^CLIP-[0-9]{3,}$")
    film: str
    title: str
    channel: Literal["Movieclips", "Prime Video", "Other"]
    url: str = Field(pattern=r"^https://")


class SlateEpisode(Contract):
    slate_number: int = Field(ge=1)
    publisher: Literal["Marvel", "DC Comics", "Image Comics", "IDW Publishing", "Dark Horse Comics"]
    character: str
    clip_key: str
    topic: str = Field(min_length=5)
    moment_to_verify: str = Field(min_length=3)
    comic_lead: str = Field(min_length=3)
    source_hold: bool


class SlateDocument(Contract):
    slate: str
    source_document: str
    publisher_order: list[str]
    holds: dict[str, str] = Field(default_factory=dict)
    clips: list[SlateClip] = Field(min_length=1)
    episodes: list[SlateEpisode] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> "SlateDocument":
        if tuple(self.publisher_order) != PUBLISHER_ORDER:
            raise ValueError(f"publisher order must be {PUBLISHER_ORDER}")
        clips = {c.clip_key: c for c in self.clips}
        if len(clips) != len(self.clips):
            raise ValueError("duplicate clip keys")
        numbers = [e.slate_number for e in self.episodes]
        if len(numbers) != len(set(numbers)):
            raise ValueError("duplicate slate numbers")
        if numbers != sorted(numbers):
            raise ValueError("episodes must be listed in slate order")
        ranks = [PUBLISHER_ORDER.index(e.publisher) for e in self.episodes]
        if ranks != sorted(ranks):
            raise ValueError("slate numbers must follow publisher order")
        for e in self.episodes:
            clip = clips.get(e.clip_key)
            if clip is None:
                raise ValueError(f"Short {e.slate_number:03d} references unknown clip {e.clip_key}")
            if e.source_hold != (clip.channel != "Movieclips"):
                raise ValueError(f"Short {e.slate_number:03d}: hold must match whether the lead is a Movieclips upload")
        return self
