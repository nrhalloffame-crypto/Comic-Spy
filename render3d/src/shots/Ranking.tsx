// Ranking Short (owner's pilot, 2026-12-02), after the "Ranking Best ___ Moments" Shorts: a comic leaderboard
// down the left fills as each stop-motion entry plays, in a scrambled order with #1 revealed last. Kristen voices
// the intro and one short line per entry; captions pop word by word; sound effects ride on the comic effects.
import React from 'react';
import {AbsoluteFill, Audio, interpolate, Sequence, useCurrentFrame, useVideoConfig} from 'remotion';
import {asset} from '../kit/assets';
import {ComicFX, INK, LETTERING, RED, YEL} from '../kit/ComicFX';
import {clamp} from '../kit/rng';
import {Captions, captionChunks} from '../kit/Overlay';
import {Poses, type PoseManifest} from './PoseShot';

const EMOJI = "'Noto Color Emoji', 'Apple Color Emoji', sans-serif";

export type RankEntry = {
  id: string; rank: number; label: string; emoji: string; line: string;
  source?: string; source_kind?: 'comic' | 'movie' | 'tv';   // where the fact comes from, with its year
  start: number; duration: number; voice_at: number; voice_seconds: number;
  manifest: PoseManifest; dir: string;
};
export type RankingProps = {
  code: string; title: string; slots: number; intro: string; intro_seconds: number; duration: number;
  dir: string;           // episode folder under public/: voice/, sfx files
  entries: RankEntry[];
};

export const RANKING_DEFAULT: RankingProps = {
  code: 'RK-000', title: 'RANKING', slots: 6, intro: '', intro_seconds: 0, duration: 5, dir: 'assets3d/episodes/RK-000',
  entries: [],
};

const outBack = (k: number) => 1 + 2.70158 * Math.pow(k - 1, 3) + 1.70158 * Math.pow(k - 1, 2);

/** The title, as a tilted yellow comic caption box with an off-register red plate. */
const TitleBox: React.FC<{text: string}> = ({text}) => (
  <div style={{position: 'absolute', left: 40, right: 40, top: 46, display: 'flex', justifyContent: 'center'}}>
    <div style={{position: 'relative', transform: 'rotate(-1.5deg)'}}>
      <div style={{position: 'absolute', inset: 0, background: RED, transform: 'translate(9px, 8px)'}} />
      <div style={{position: 'relative', background: YEL, border: `6px solid ${INK}`, padding: '10px 26px 6px',
        fontFamily: LETTERING, fontSize: 58, lineHeight: 1.02, color: INK, textAlign: 'center', letterSpacing: 1.5}}>
        {text}
      </div>
    </div>
  </div>
);

/** Leaderboard: every rank is listed from the start; an entry's label slams in when it plays. */
const Leaderboard: React.FC<{entries: RankEntry[]; slots: number; t: number}> = ({entries, slots, t}) => {
  const top = 330;
  const row = 132;
  return (
    <div style={{position: 'absolute', left: 22, top, width: 470}}>
      {Array.from({length: slots}, (_, i) => {
        const rank = i + 1;
        const e = entries.find((x) => x.rank === rank);
        const shown = e && t >= e.start;
        const current = e && t >= e.start && t < e.start + e.duration;
        const k = shown ? clamp((t - e!.start) / 0.22) : 0;
        const s = shown ? outBack(k) : 0;
        return (
          <div key={rank} style={{position: 'absolute', left: 0, top: i * row, height: row - 14, display: 'flex',
            alignItems: 'center', gap: 12}}>
            <div style={{width: 76, textAlign: 'right', fontFamily: LETTERING, fontSize: 84, color: rank === 1 ? YEL : '#ffffff',
              WebkitTextStroke: `9px ${INK}`, paintOrder: 'stroke fill', textShadow: '0 5px 0 rgba(0,0,0,0.45)'}}>
              {rank}
            </div>
            {shown ? (
              <div style={{position: 'relative', transform: `scale(${s}) rotate(${current ? -2 : 0}deg)`,
                transformOrigin: 'left center'}}>
                <div style={{position: 'absolute', inset: 0, background: RED, transform: 'translate(6px, 5px)'}} />
                <div style={{position: 'relative', display: 'flex', alignItems: 'center', gap: 8,
                  background: current ? YEL : '#fffbe8', border: `5px solid ${INK}`, padding: '6px 14px 2px',
                  fontFamily: LETTERING, fontSize: current ? 52 : 44, color: INK, whiteSpace: 'nowrap'}}>
                  <span>{e!.label}</span>
                  <span style={{fontFamily: EMOJI, fontSize: current ? 44 : 38, lineHeight: 1}}>{e!.emoji}</span>
                </div>
              </div>
            ) : null}
          </div>
        );
      })}
    </div>
  );
};

/** Where the current entry's fact comes from (comic issue and year, or film/show and year): a small white comic
 *  caption that slaps in when the entry starts and stays while it plays (owner, 2026-12-03). */
const SOURCE_ICON = {comic: '📖', movie: '🎬', tv: '📺'} as const;
const SourceTag: React.FC<{entries: RankEntry[]; t: number}> = ({entries, t}) => {
  const e = entries.find((x) => t >= x.start && t < x.start + x.duration);
  if (!e || !e.source) return null;
  const k = clamp((t - e.start - 0.1) / 0.18, 0, 1);
  const s = k < 1 ? 0.6 + 0.4 * outBack(k) : 1;
  return (
    <div style={{position: 'absolute', left: 0, right: 0, top: 1318, display: 'flex', justifyContent: 'center',
      opacity: k > 0 ? 1 : 0}}>
      <div style={{position: 'relative', transform: `rotate(1deg) scale(${s})`}}>
        <div style={{position: 'absolute', inset: 0, background: INK, transform: 'translate(6px, 6px)'}} />
        <div style={{position: 'relative', background: '#fffdf4', border: `5px solid ${INK}`, padding: '6px 20px 2px',
          fontFamily: LETTERING, fontSize: e.source.length > 40 ? 32 : 40, color: INK, letterSpacing: 1, whiteSpace: 'nowrap',
          display: 'flex', alignItems: 'center', gap: 12}}>
          <span style={{fontFamily: EMOJI, fontSize: 34, lineHeight: 1}}>{SOURCE_ICON[e.source_kind ?? 'comic']}</span>
          {e.source.toUpperCase()}
        </div>
      </div>
    </div>
  );
};

export const Ranking: React.FC<RankingProps> = (p) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const t = frame / fps;
  const f = (s: number) => Math.round(s * fps);
  const lines = [{start: 0.05, end: p.intro_seconds, text: p.intro},
    ...p.entries.map((e) => ({start: e.start + e.voice_at, end: e.start + e.voice_at + e.voice_seconds, text: e.line}))];
  const chunks = captionChunks(lines, 6);
  // a quick white flash on every entry change, like a hard cut on a punchline
  const cut = p.entries.find((e) => t >= e.start && t < e.start + 2 / fps && e.start > 0);
  return (
    <AbsoluteFill style={{background: '#111'}}>
      {p.entries.map((e) => (
        <Sequence key={e.id} from={f(e.start)} durationInFrames={f(e.duration)} name={`#${e.rank} ${e.label}`}>
          <AbsoluteFill>
            <Poses m={e.manifest} dir={e.dir} comic />
            <ComicFX fx={e.manifest.fx ?? []} w={1080} h={1920} id={e.id} />
          </AbsoluteFill>
          {(e.manifest.fx ?? []).map((x, i) => (
            <Sequence key={i} from={f(x.at)} durationInFrames={f(1.2)}>
              <Audio src={asset(`${p.dir}/${x.kind === 'impact' ? 'sfx_impact.wav' : 'sfx_pop.wav'}`)}
                volume={x.kind === 'impact' ? 0.7 : 0.45} />
            </Sequence>
          ))}
          <Audio src={asset(`${p.dir}/sfx_whoosh.wav`)} volume={0.35} />
          {e.voice_seconds > 0 ? (
            <Sequence from={f(e.voice_at)}><Audio src={asset(`${p.dir}/voice/${e.id}.wav`)} /></Sequence>
          ) : null}
        </Sequence>
      ))}
      <Audio src={asset(`${p.dir}/voice/intro.wav`)} />
      {/* a soft dark band behind the leaderboard so labels read over any drawing */}
      <AbsoluteFill style={{background: 'linear-gradient(90deg, rgba(0,0,0,0.38) 0px, rgba(0,0,0,0.18) 380px, rgba(0,0,0,0) 560px)'}} />
      <Leaderboard entries={p.entries} slots={p.slots} t={t} />
      <TitleBox text={p.title} />
      <SourceTag entries={p.entries} t={t} />
      <Captions chunks={chunks} y={() => 1500} />
      {cut ? <AbsoluteFill style={{background: '#fffbe8', opacity: interpolate(t - cut.start, [0, 2 / fps], [0.6, 0])}} /> : null}
    </AbsoluteFill>
  );
};
