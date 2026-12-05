# 0003: The fast Ranking format (owner, 2026-12-03)

## Why
Studio data for CS-001 and CS-002: about 48-50% stayed to watch (half swiped away in the first second), the retention
graph holds about 3 s, then falls to about 45% by second 8, then leaks to about 10% by the end; average view duration
16-17 s on 40-44 s Shorts (40-42% viewed). The youtube-video-skills research (yt_research.py, 2026-12-03) found the
Spider-Man Shorts that win this month mostly run 5-30 s; the biggest outlier, a ranking, ran 26 s (about 5 s an entry).
ScriptForge's channel data: openings that set a scene before the viewer is in it keep 35-37%; openings in the moment
keep 65-76%.

## The format (assets/ranking/<CODE>.yaml with `format: fast`)
- Second 0: the number 1 moment's peak frame and a line of 10 words or fewer that confirms the title (`tease`).
  The line asks the viewer a fan challenge (owner, 2026-12-03), e.g. "Are you fan enough to know these iconic Batman entrances?"
- Count down 5 to 1, one line of 12 words or fewer per entry, about 3 s each; number 1 holds half a second longer.
- A big rank badge per entry instead of the leaderboard sidebar; the source tag (title and year) and the
  reconstruction label stay; captions stay.
- No closing segment: the comment prompt is on-screen text only in the last 1.6 s, and the video ends on number 1's
  last frame, which is the tease frame, so the replay loops.
- The narrator (Orus) is voice only, at 1.25x. Target length 20-25 s.

Measured against: stayed-to-watch above 50% and average percentage viewed above 60% (check in Studio a day after).

## Update 2026-12-04: the tight pace (owner, from CS-006's Studio data read with ScriptForge)
CS-006 (25 s): average percentage viewed 78.1% (was 40-42%), average view duration 0:19, stayed to watch 44.9% (was
48-50%). The chart opens at ~140% (the loop gets replays), drops when #5 starts (~0:05) and again when #1, already
shown at second 0, returns (~0:19), with a slow slide between. ScriptForge: the hook lands in 2 s or less; the
countdown keeps #1 as the payoff and the setup opens a curiosity loop; a slow slide is pacing (cut, don't rewrite).
`pace: tight` (CS-008 on):
- the opening line is 8 words or fewer (owner's wording, CS-008: "Can you name Leo's hardest fight? Comment below!"); frame 0 punches in with a hit (pattern interrupt);
- the opening shows #1 hidden as a dark silhouette with "GUESS #1?" (`tease: {hide: true, prompt: ...}`); #1 is
  revealed at the end with a hit and held 0.9 s longer;
- entry lines are 8 words or fewer, entries ~2.3-2.6 s; target 16-20 s.
Measure against CS-006: stayed to watch above 50%, no drop at the #1 return.
