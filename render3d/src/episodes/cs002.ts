// CS-002 "Peter Parker: How Does the Crowd React to Flash?" (storyboard revision 4, approved animatic render 4).
// Panel cuts and sentence timings were measured from the approved animatic's picture cuts and narration pauses
// (scripts/autopilot_job.sh: scene detection + silencedetect), so the 3D version keeps the same rhythm.
export const EPISODE = 'CS-002';
export const DURATION = 43.534;
export const DIR = 'assets3d/episodes/CS-002';

export type Panel = {id: 'P1' | 'P2' | 'P3' | 'P4' | 'P5'; start: number; end: number};
export const PANELS: Panel[] = [
  {id: 'P1', start: 0, end: 8.667},
  {id: 'P2', start: 8.667, end: 15.933},
  {id: 'P3', start: 15.933, end: 24.533},
  {id: 'P4', start: 24.533, end: 33.533},
  {id: 'P5', start: 33.533, end: DURATION},
];

// Kristen's narration (storyboard revision 4, exact wording), with when each sentence is spoken.
export const SENTENCES: {start: number; end: number; text: string}[] = [
  {start: 0.0, end: 4.38, text: 'What happens when the school bully loses in front of everyone?'},
  {start: 4.87, end: 7.93, text: 'In Spider-Man, the best part is watching the crowd.'},
  {start: 8.68, end: 12.41, text: 'Flash takes a swing, and Peter slips right past it.'},
  {start: 12.83, end: 15.39, text: 'A second later, Flash is the one hitting the floor.'},
  {start: 15.95, end: 23.85, text: 'Flash was there from the start, back in the comic book Amazing Fantasy number fifteen. ' +
    "He's already one of the classmates teasing Peter."},
  {start: 24.54, end: 26.79, text: 'Now watch those classmates in the movie.'},
  {start: 27.1, end: 30.01, text: "They stare for a beat, like they can't believe it."},
  {start: 30.38, end: 30.91, text: 'Then listen.'},
  {start: 33.54, end: 36.2, text: "They still don't know Peter's Spider-Man."},
  {start: 36.66, end: 41.29, text: 'All they saw was the kid Flash picked on turn the whole hallway in his favor.'},
];

// Sound effects (generated, nothing to license): absolute seconds.
export const SFX: {at: number; file: string; volume: number}[] = [
  {at: 8.667 + 0.95, file: 'sfx_whoosh.wav', volume: 0.55},
  {at: 8.667 + 4.55, file: 'sfx_impact.wav', volume: 0.8},
  {at: 8.667 + 5.85, file: 'sfx_thud.wav', volume: 0.7},
  {at: 30.95, file: 'sfx_cheer.wav', volume: 0.45},
];

export const LABELS = {
  screen: 'Screen · Spider-Man (2002)',
  comic: 'Comic · Amazing Fantasy #15 (1962)',
  badge: 'Illustrated reconstruction',
  credit: 'Screen · YouTube Short, panel 2 of 5. Original illustration (CS-REF-01-M03)',
  nameTag: 'Flash Thompson',
};
