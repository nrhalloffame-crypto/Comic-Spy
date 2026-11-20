-- 0007 · Comic side verified from sources (decision 0001, 2026-11-20)
--
-- The editor confirms the screen side first-hand. The comic side may instead rest on published
-- summaries: comic_basis = 'sources' needs no page or panel. The worker accepts it only when the
-- claim already carries at least two quoted findings from different websites, at least one of
-- them a publisher page or comic database (enforced in app/workers/research.py).

ALTER TABLE research_confirmations
    ADD COLUMN comic_basis text NOT NULL DEFAULT 'firsthand' CHECK (comic_basis IN ('firsthand', 'sources'));

DO $$
DECLARE c record;
BEGIN
    FOR c IN SELECT conname FROM pg_constraint
             WHERE conrelid = 'research_confirmations'::regclass AND contype = 'c'
               AND pg_get_constraintdef(oid) LIKE '%comic_page IS NOT NULL%'
    LOOP
        EXECUTE format('ALTER TABLE research_confirmations DROP CONSTRAINT %I', c.conname);
    END LOOP;
END $$;

ALTER TABLE research_confirmations ADD CONSTRAINT research_confirmations_confirmed_fields CHECK (
    decision <> 'confirmed' OR (
        screen_release IS NOT NULL AND screen_start IS NOT NULL AND screen_shows IS NOT NULL
        AND (comic_basis = 'sources' OR (comic_page IS NOT NULL AND comic_shows IS NOT NULL))));
