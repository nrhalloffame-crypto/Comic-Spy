-- 0025 · Use a practice cut as the final cut (owner's choice, 2026-11-30).
-- The station asks the render service to promote a practice video: it stores the exact file, records it as a new
-- final render and queues Agent 4's final review (app/control/promote.py).

ALTER TABLE station_tasks DROP CONSTRAINT station_tasks_kind_check;
ALTER TABLE station_tasks ADD CONSTRAINT station_tasks_kind_check CHECK (kind IN ('panel_images', 'promote_practice'));
