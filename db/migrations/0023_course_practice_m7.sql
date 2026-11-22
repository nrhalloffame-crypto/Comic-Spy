-- 0023 · Practice runs for Module 7 "Host on location" (cards C-M7-01..10, which build on M3's)
ALTER TABLE course_practice DROP CONSTRAINT course_practice_module_check;
ALTER TABLE course_practice ADD CONSTRAINT course_practice_module_check
    CHECK (module IN ('M1', 'M2', 'M3', 'M4', 'M5', 'M6', 'M7', 'exam'));
