"""Stage name -> handler. The publisher is listed separately so it can run in its own process."""
from __future__ import annotations

from app.workers.editorial import EditorialHandler
from app.workers.memory import MemoryHandler
from app.workers.merchandising import MerchandisingHandler
from app.workers.publish import PublishHandler
from app.workers.render import AnimaticHandler, FinalRenderHandler
from app.workers.reporting import ReportingHandler
from app.workers.research import ResearchHandler
from app.workers.script import ScriptHandler

PRODUCTION_HANDLERS = {
    "research": ResearchHandler(),
    "script": ScriptHandler(),
    "merchandising": MerchandisingHandler(),
    "animatic": AnimaticHandler(),
    "editorial_animatic": EditorialHandler("animatic"),
    "render": FinalRenderHandler(),
    "editorial_final": EditorialHandler("final"),
    "reporting": ReportingHandler(),
    "memory": MemoryHandler(),
}

PUBLISHER_HANDLERS = {"publish": PublishHandler()}

ALL_HANDLERS = {**PRODUCTION_HANDLERS, **PUBLISHER_HANDLERS}
