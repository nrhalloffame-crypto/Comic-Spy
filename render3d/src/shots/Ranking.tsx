// Ranking Short (owner's pilot, 2026-12-02), after the "Ranking Best ___ Moments" Shorts: a comic leaderboard
// down the left fills as each stop-motion entry plays, in a scrambled order with #1 revealed last. Kristen voices
// the intro and one short line per entry; captions pop word by word; sound effects ride on the comic effects.
import React from 'react';
import {AbsoluteFill, Audio, Img, interpolate, Sequence, useCurrentFrame, useVideoConfig} from 'remotion';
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
/** Kristen on screen (Content Formatting Guide, 2026-12-03): the hook beside the title and criterion, and the close
 *  beside the full ranking. Each is a short pose sequence of her. */
export type KristenPart = {id: string; start: number; duration: number; manifest: PoseManifest; dir: string;
  line?: string; voice_seconds?: number};
export type RankingProps = {
  code: string; title: string; slots: number; intro: string; intro_seconds: number; duration: number;
  dir: string;           // episode folder under public/: voice/, sfx files
  entries: RankEntry[];
  criterion?: string;    // "Ranked by Peter's personal risk": shown in the hook and the close
  hook?: KristenPart;
  close?: KristenPart;
  // The fast format (owner, 2026-12-03, retention): open on the number 1 moment, a big rank badge per entry instead of
  // the leaderboard, the comment prompt on screen only, and a loop (the last frame is the first frame).
  fast?: boolean;
  tease?: {id: string; start: number; duration: number; hide?: boolean; prompt?: string; look?: 'page'; sub?: string};  // hide: #1 hidden;
  // look 'page' (owner, CS-009): a comic page of the other entries with #1 as a halftone box holding the prompt
  comment?: string;
};

export const RANKING_DEFAULT: RankingProps = {
  code: 'RK-000', title: 'RANKING', slots: 6, intro: '', intro_seconds: 0, duration: 5, dir: 'assets3d/episodes/RK-000',
  entries: [],
};

/** Stretch a pose sequence to fill its time on screen (up to 2.2x slower), so the drawings keep moving while Kristen
 *  talks instead of freezing on the last frame. Effects move with their frames; their own length is kept. */
const fit = (m: PoseManifest, span: number): PoseManifest => {
  const k = Math.min(2.2, Math.max(1, (span - 0.25) / m.duration));
  if (k === 1) return m;
  return {...m, duration: m.duration * k, frames: m.frames.map((fr) => ({...fr, at: fr.at * k})),
    fx: (m.fx ?? []).map((x) => ({...x, at: x.at * k}))};
};

const outBack = (k: number) => 1 + 2.70158 * Math.pow(k - 1, 3) + 1.70158 * Math.pow(k - 1, 2);

/** The title, as a tilted yellow comic caption box with an off-register red plate. */
const TitleBox: React.FC<{text: string; size?: number}> = ({text, size = 58}) => (
  <div style={{position: 'absolute', left: 40, right: 40, top: 46, display: 'flex', justifyContent: 'center'}}>
    <div style={{position: 'relative', transform: 'rotate(-1.5deg)'}}>
      <div style={{position: 'absolute', inset: 0, background: RED, transform: 'translate(9px, 8px)'}} />
      <div style={{position: 'relative', background: YEL, border: `6px solid ${INK}`, padding: '10px 26px 6px',
        fontFamily: LETTERING, fontSize: size, lineHeight: 1.02, color: INK, textAlign: 'center', letterSpacing: 1.5}}>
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

/** The ranking criterion, a red banner under the title: in the hook and the close. */
const Criterion: React.FC<{text: string; k: number}> = ({text, k}) => (
  <div style={{position: 'absolute', left: 0, right: 0, top: 236, display: 'flex', justifyContent: 'center',
    opacity: k, transform: `translateY(${(1 - k) * -20}px)`}}>
    <div style={{background: RED, border: `5px solid ${INK}`, padding: '6px 22px 2px', transform: 'rotate(1.2deg)',
      fontFamily: LETTERING, fontSize: 44, color: '#ffffff', letterSpacing: 1.5, whiteSpace: 'nowrap',
      WebkitTextStroke: `2px ${INK}`, paintOrder: 'stroke fill'}}>
      {text.toUpperCase()}
    </div>
  </div>
);

/** The number 1 reveal: a big stamp across the frame for the first 1.3 s of the winning entry (the splash panel). */
const NumberOne: React.FC<{e: RankEntry; t: number}> = ({e, t}) => {
  const since = t - e.start;
  if (since < 0 || since > 1.3) return null;
  const k = clamp(since / 0.2, 0, 1);
  const s = 0.4 + 0.6 * outBack(k);
  const fade = since > 1.0 ? 1 - (since - 1.0) / 0.3 : 1;
  return (
    <div style={{position: 'absolute', left: 0, right: 0, top: 640, display: 'flex', justifyContent: 'center',
      opacity: fade}}>
      <div style={{transform: `rotate(-8deg) scale(${s})`, fontFamily: LETTERING, fontSize: 230, lineHeight: 1,
        color: YEL, WebkitTextStroke: `16px ${INK}`, paintOrder: 'stroke fill', textShadow: '0 14px 0 rgba(0,0,0,0.5)'}}>
        #1
      </div>
    </div>
  );
};

/** Fast format: a big "#5" badge that slams in at the start of each entry and stays, top left under the title. */
const BigRank: React.FC<{e: RankEntry; t: number}> = ({e, t}) => {
  const since = t - e.start;
  const k = clamp(since / 0.16, 0, 1);
  const s = 1.6 - 0.6 * outBack(k);
  const one = e.rank === 1;
  return (
    <div style={{position: 'absolute', left: 34, top: 168, transform: `rotate(-6deg) scale(${s})`, transformOrigin: 'left top',
      fontFamily: LETTERING, fontSize: one ? 190 : 160, lineHeight: 1, color: one ? YEL : '#ffffff',
      WebkitTextStroke: `14px ${INK}`, paintOrder: 'stroke fill', textShadow: '0 10px 0 rgba(0,0,0,0.45)'}}>
      #{e.rank}
    </div>
  );
};

/** Tight pace: over the hidden #1 at the start, a big "GUESS #1?" that pops in (the payoff stays a surprise). */
const GuessPrompt: React.FC<{text: string; t: number}> = ({text, t}) => {
  const k = clamp((t - 0.08) / 0.18, 0, 1);
  const pulse = 1 + 0.04 * Math.sin(t * 9);
  return (
    <div style={{position: 'absolute', left: 0, right: 0, top: 700, display: 'flex', justifyContent: 'center',
      transform: `rotate(-4deg) scale(${(0.6 + 0.4 * outBack(k)) * pulse})`, opacity: k}}>
      <div style={{fontFamily: LETTERING, fontSize: 190, lineHeight: 1, color: YEL, WebkitTextStroke: `16px ${INK}`,
        paintOrder: 'stroke fill', textShadow: '0 12px 0 rgba(0,0,0,0.5)', whiteSpace: 'nowrap'}}>
        {text.toUpperCase()}
      </div>
    </div>
  );
};

/** Hidden #1, comic-page look (owner's pick for CS-009): stills of the other entries as panels that pop in one by one,
 *  then the #1 slot as a big yellow halftone box with the prompt in red. Nothing of #1 is shown. */
const ComicPageTease: React.FC<{entries: RankEntry[]; hiddenId: string; prompt: string; sub?: string; t: number}> = ({entries, hiddenId, prompt, sub, t}) => {
  const others = entries.filter((e) => e.id !== hiddenId).sort((a, b) => b.rank - a.rank).slice(0, 4);
  const g = 28;
  const pw = (1080 - 3 * g) / 2;
  const ph = 500;
  const top = 190;
  const boxTop = top + 2 * ph + 2 * g;
  const pop = (at: number) => clamp((t - at) / 0.16, 0, 1);
  const kb = pop(0.32);
  return (
    <AbsoluteFill style={{background: '#faf6ec'}}>
      {others.map((e, i) => {
        const k = pop(i * 0.07);
        const last = e.manifest.frames[e.manifest.frames.length - 1];
        return (
          <div key={e.id} style={{position: 'absolute', left: g + (i % 2) * (pw + g), top: top + Math.floor(i / 2) * (ph + g),
            width: pw, height: ph, border: `9px solid ${INK}`, overflow: 'hidden', background: '#111', boxSizing: 'border-box',
            transform: `scale(${0.5 + 0.5 * outBack(k)}) rotate(${(i % 2 ? 1 : -1) * (1 - k) * 6}deg)`, opacity: k > 0 ? 1 : 0}}>
            <Img src={asset(`${e.dir}/${last.file}`)} style={{width: '100%', height: '100%', objectFit: 'cover', objectPosition: '50% 38%'}} />
            <div style={{position: 'absolute', left: 16, top: 6, fontFamily: LETTERING, fontSize: 72, color: YEL,
              WebkitTextStroke: `10px ${INK}`, paintOrder: 'stroke fill'}}>#{e.rank}</div>
          </div>
        );
      })}
      <div style={{position: 'absolute', left: g, right: g, top: boxTop, bottom: g, border: `11px solid ${INK}`,
        background: `radial-gradient(circle, #ffa800 34%, transparent 37%) 0 0 / 30px 30px, ${YEL}`,
        transform: `scale(${0.4 + 0.6 * outBack(kb)})`, opacity: kb > 0 ? 1 : 0,
        display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: 34, boxSizing: 'border-box'}}>
        <div style={{transform: `rotate(-3deg) scale(${1 + 0.03 * Math.sin(t * 9)})`, fontFamily: LETTERING, fontSize: 132,
          lineHeight: 1.0, color: RED, textAlign: 'center', whiteSpace: 'pre-line', WebkitTextStroke: `12px ${INK}`, paintOrder: 'stroke fill',
          textShadow: '0 8px 0 rgba(0,0,0,0.35)'}}>
          {prompt.toUpperCase()}
        </div>
        {sub ? (
          <div style={{background: INK, color: '#ffffff', fontFamily: LETTERING, fontSize: 64, letterSpacing: 2,
            padding: '8px 26px 2px', transform: 'rotate(1.5deg)', opacity: clamp((t - 0.6) / 0.15, 0, 1)}}>
            💬 {sub.toUpperCase()}
          </div>
        ) : null}
      </div>
    </AbsoluteFill>
  );
};

/** Fast format: the comment prompt as on-screen text only, in the last 1.6 s (the audio loops instead). */
const CommentCard: React.FC<{text: string; t: number; end: number}> = ({text, t, end}) => {
  const since = t - (end - 1.6);
  if (since < 0) return null;
  const k = clamp(since / 0.18, 0, 1);
  return (
    <div style={{position: 'absolute', left: 0, right: 0, top: 1230, display: 'flex', justifyContent: 'center',
      transform: `scale(${0.7 + 0.3 * outBack(k)})`, opacity: k}}>
      <div style={{background: YEL, border: `5px solid ${INK}`, padding: '8px 22px 4px', transform: 'rotate(-1.5deg)',
        fontFamily: LETTERING, fontSize: 46, color: INK, letterSpacing: 1, whiteSpace: 'nowrap'}}>
        💬 {text.toUpperCase()}
      </div>
    </div>
  );
};

/** Original illustrations of film and comic moments are labelled as reconstructions (the guide). */
const Reconstruction: React.FC = () => (
  <div style={{position: 'absolute', right: 30, top: 1384, fontFamily: LETTERING, fontSize: 24, letterSpacing: 1.5,
    color: '#ffffff', WebkitTextStroke: `4px ${INK}`, paintOrder: 'stroke fill', opacity: 0.92}}>
    ILLUSTRATED RECONSTRUCTION · COMIC SPY
  </div>
);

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
    ...p.entries.map((e) => ({start: e.start + e.voice_at, end: e.start + e.voice_at + e.voice_seconds, text: e.line})),
    ...(p.close?.line ? [{start: p.close.start, end: p.close.start + (p.close.voice_seconds ?? 0), text: p.close.line}] : [])];
  const chunks = captionChunks(lines, 6);
  const firstEntry = p.entries.length ? p.entries[0].start : 0;
  const inEntries = t >= firstEntry && (!p.close || t < p.close.start);
  const winner = p.entries.find((e) => e.rank === 1);
  // a quick white flash on every entry change, like a hard cut on a punchline
  const cuts = [...p.entries.map((e) => e.start), ...(p.close ? [p.close.start] : [])].filter((x) => x > 0);
  const cut = cuts.find((c) => t >= c && t < c + 2 / fps);
  const kristen = (part0: KristenPart | undefined) => {
    if (!part0) return null;
    const part = {...part0, manifest: fit(part0.manifest, part0.duration)};
    return (
    <Sequence from={f(part.start)} durationInFrames={f(part.duration)} name={`Kristen ${part.id}`}>
      <AbsoluteFill>
        <Poses m={part.manifest} dir={part.dir} comic />
        <ComicFX fx={part.manifest.fx ?? []} w={1080} h={1920} id={part.id} />
      </AbsoluteFill>
      {part0 === p.close ? <Audio src={asset(`${p.dir}/sfx_whoosh.wav`)} volume={0.35} /> : null}
      {part0 === p.close && (part.voice_seconds ?? 0) > 0 ? <Audio src={asset(`${p.dir}/voice/close.wav`)} /> : null}
    </Sequence>
    );
  };
  const teaseEntry = p.tease ? p.entries.find((e) => e.id === p.tease!.id) : undefined;
  const teaseManifest = teaseEntry ? (() => {
    const last = teaseEntry.manifest.frames[teaseEntry.manifest.frames.length - 1];
    return {...teaseEntry.manifest, duration: p.tease!.duration, frames: [{...last, at: 0}], fx: []};
  })() : undefined;
  const current = p.entries.find((e) => t >= e.start && t < e.start + e.duration);
  const inHook = p.hook && t < p.hook.start + p.hook.duration;
  const inClose = p.close && t >= p.close.start;
  const critK = inHook ? clamp((t - 0.35) / 0.25, 0, 1) : inClose ? clamp((t - p.close!.start - 0.2) / 0.25, 0, 1) : 0;
  return (
    <AbsoluteFill style={{background: '#111'}}>
      {kristen(p.hook)}
      {p.tease && teaseEntry && teaseManifest ? (
        <Sequence from={0} durationInFrames={f(p.tease.duration)} name="Tease (#1)">
          {/* frame 0 punches in (a pattern interrupt before the first word); a hidden #1 is a dark silhouette */}
          {p.tease.hide && p.tease.look === 'page' ? (
            <ComicPageTease entries={p.entries} hiddenId={p.tease.id} prompt={p.tease.prompt ?? 'GUESS #1?'} sub={p.tease.sub} t={t} />
          ) : (<>
          <AbsoluteFill style={{transform: `scale(${interpolate(t, [0, 0.3], [1.16, 1], {extrapolateRight: 'clamp'})})`}}>
            {/* shapes stay readable (who's fighting is the guess), detail and colour are hidden */}
            <AbsoluteFill style={p.tease.hide ? {filter: 'grayscale(1) blur(5px) brightness(0.55) contrast(1.5)'} : undefined}>
              <Poses m={teaseManifest} dir={teaseEntry.dir} comic />
            </AbsoluteFill>
            {p.tease.hide ? (
              <AbsoluteFill style={{background: 'radial-gradient(ellipse at 50% 45%, rgba(255,196,40,0.22) 0%, rgba(255,120,0,0.08) 40%, rgba(0,0,0,0.25) 80%)'}} />
            ) : null}
          </AbsoluteFill>
          {p.tease.hide ? <GuessPrompt text={p.tease.prompt ?? 'GUESS #1?'} t={t} /> : null}
          </>)}
          <Audio src={asset(`${p.dir}/sfx_impact.wav`)} volume={0.55} />
        </Sequence>
      ) : null}
      {p.entries.map((e0) => ({...e0, manifest: fit(e0.manifest, e0.duration)})).map((e) => (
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
          {e.rank === 1 && (p.hook || p.tease?.hide) ? <Audio src={asset(`${p.dir}/sfx_impact.wav`)} volume={0.6} /> : null}
          {e.voice_seconds > 0 ? (
            <Sequence from={f(e.voice_at)}><Audio src={asset(`${p.dir}/voice/${e.id}.wav`)} /></Sequence>
          ) : null}
        </Sequence>
      ))}
      {kristen(p.close)}
      <Audio src={asset(`${p.dir}/voice/intro.wav`)} />
      {/* a soft dark band behind the leaderboard so labels read over any drawing */}
      {!p.fast && (!p.hook || t >= firstEntry) ? (
        <AbsoluteFill style={{background: 'linear-gradient(90deg, rgba(0,0,0,0.38) 0px, rgba(0,0,0,0.18) 380px, rgba(0,0,0,0) 560px)'}} />
      ) : null}
      {!p.fast && (!p.hook || t >= firstEntry) ? <Leaderboard entries={p.entries} slots={p.slots} t={t} /> : null}
      <TitleBox text={p.title} size={p.fast ? 46 : 58} />
      {p.fast && current ? <BigRank e={current} t={t} /> : null}
      {p.fast ? <CommentCard text={p.comment ?? 'Which one is your #1?'} t={t} end={p.duration} /> : null}
      {p.criterion && critK > 0 ? <Criterion text={p.criterion} k={critK} /> : null}
      {inEntries ? <SourceTag entries={p.entries} t={t} /> : null}
      {inEntries && (p.hook || p.fast) ? <Reconstruction /> : null}
      {winner && p.hook ? <NumberOne e={winner} t={t} /> : null}
      {p.tease?.look === 'page' && t < p.tease.start + p.tease.duration ? null : <Captions chunks={chunks} y={() => 1500} />}
      {cut !== undefined ? <AbsoluteFill style={{background: '#fffbe8', opacity: interpolate(t - cut, [0, 2 / fps], [0.6, 0])}} /> : null}
    </AbsoluteFill>
  );
};
