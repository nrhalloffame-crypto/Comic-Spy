-- 0020 · Kristen walks through the scene (owner's choice 2026-11-22: Veo reference-to-video)
--
-- A clip can now be made from reference images instead of a first frame: the panel's art as the scene plus
-- Kristen's approved reference poses, so she can appear in panels she isn't drawn in. The reference assets are
-- part of what makes a clip, so a clip is only reused when they match too. Image-to-video clips have none.
ALTER TABLE panel_clips ADD COLUMN reference_assets text[] NOT NULL DEFAULT '{}';
