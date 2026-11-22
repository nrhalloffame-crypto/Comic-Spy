-- 0021 · Animation course Module 7 "Host on location" (Gate 1 approved 2026-11-22)
--
-- The second catalogue (data/course/m7_host_staging.yaml) comes from creators other than Pixar and Khan Academy
-- (Okay Samurai, TipTut, Animation Mentor, StudioBinder), so the channel list becomes "any named channel": Gate 1
-- is where channels are approved. Module M7 joins M1-M6.
ALTER TABLE course_videos DROP CONSTRAINT course_videos_channel_check;
ALTER TABLE course_videos ADD CONSTRAINT course_videos_channel_check CHECK (length(btrim(channel)) > 0);
ALTER TABLE course_videos DROP CONSTRAINT course_videos_module_check;
ALTER TABLE course_videos ADD CONSTRAINT course_videos_module_check
    CHECK (module IN ('M1', 'M2', 'M3', 'M4', 'M5', 'M6', 'M7', 'reference'));
