"""Stage name -> handler, grouped by the process that runs them (Implementation Guide §1):
production workers, a separate render process (FFmpeg, its own CPU/disk limits) and the
isolated publisher (the only holder of YouTube credentials)."""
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
    "editorial_animatic": EditorialHandler("animatic"),
    "reporting": ReportingHandler(),
    "memory": MemoryHandler(),
}

RENDER_HANDLERS = {
    "animatic": AnimaticHandler(),
    "render": FinalRenderHandler(),
    # Watches the final cut with Gemini, so it runs where the Vertex key is.
    "editorial_final": EditorialHandler("final"),
}

PUBLISHER_HANDLERS = {"publish": PublishHandler()}

ROLES = {"production": PRODUCTION_HANDLERS, "render": RENDER_HANDLERS, "publisher": PUBLISHER_HANDLERS}
ALL_HANDLERS = {**PRODUCTION_HANDLERS, **RENDER_HANDLERS, **PUBLISHER_HANDLERS}
