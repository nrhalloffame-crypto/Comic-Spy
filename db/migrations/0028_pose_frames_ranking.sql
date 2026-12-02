-- 0028 · Stop-motion pose frames for Ranking Shorts (owner's pilot, 2026-12-02).
--
-- A Ranking Short (RK-001, …) is built from entries E1…E12 rather than the five panels of a screen-vs-comic
-- episode, so pose_frames accepts those codes too. Nothing else changes; rows stay immutable.
ALTER TABLE pose_frames DROP CONSTRAINT IF EXISTS pose_frames_episode_code_check;
ALTER TABLE pose_frames DROP CONSTRAINT IF EXISTS pose_frames_panel_id_check;
ALTER TABLE pose_frames ADD CONSTRAINT pose_frames_episode_code_check CHECK (episode_code ~ '^(CS|RK)-[0-9]{3}$');
ALTER TABLE pose_frames ADD CONSTRAINT pose_frames_panel_id_check CHECK (panel_id ~ '^(P[1-5]|E([1-9]|1[0-2]))$');
