# 3D pipeline

Comic Spy can draw scenes in 3D: Remotion renders React + Three.js scenes frame by frame in Chrome
Headless Shell, on the CPU, inside the `render3d` container. The look is comic-style:
- toon (cel) shading;
- ink outlines;
- noir rain, fog and lamp glow.

## Phases
| Phase | What | Status |
|---|---|---|
| 0 | Quaternius CC0 packs in `assets3d/quaternius/` (outside git) | done |
| 1 | Render engine: `render3d` service, toolkit, test shot, self-test; look C "noir" chosen as default | this PR |
| 2 | 3D cast in `assets/cast/cast.yaml` (Peter, Flash), turnaround approval | next |
| 3 | Sound finishing: music under the voice, SFX cues, −14 LUFS | |
| 4 | Kristen built by a Blender script, owner-approved | |
| 5 | Agents: Agent 2 beat fields, Agent 3 "3D scenes" path, Agent 4 3D cards, station toggle | |
| 6 | CS-002 end to end in 3D, compared with the 2D cut | |

## Rules
- **Same frame, same picture.** Scene code may not use unseeded randomness or wall-clock time. Use `rng(seed)` and the frame number. `tests/unit/test_render3d.py` checks the source, and `scripts/render3d.sh selftest` checks real renders.
- **Offline and keyless.** The `render3d` service runs with `network_mode: none`, has no secrets, and mounts models read-only.
- **Every shot moves.** Each shot uses `CameraMove` keyframes, plus a shake on impacts.
- **Characters are files, not prompts.** They're rigged models that play named animation clips on a timeline (`Character`). The same model is used in every shot, so the cast cannot drift.
- **Models stay out of git.** `assets3d/` and `*.glb`, `*.gltf`, `*.fbx` and `*.blend` files are ignored. Approved models are pinned by SHA-256 (Phase 2).

## Toolkit (`render3d/src/kit/`)
| File | What it does |
|---|---|
| `look.ts` | The 3 looks compared in the style grid: `toon`, `ink`, `noir` |
| `toon.ts` | Toon materials with hard gradient bands; per-part colour overrides (outfits) |
| `InkRenderer.tsx` | Ink outlines (Three's OutlineEffect, works on animated characters) |
| `Character.tsx` | Rigged model + clips by name, cross-faded, posed from the frame number |
| `Camera.tsx` | Eased camera keyframes and impact shake |
| `Atmosphere.tsx` | Rain (seeded) and lamp glow |
| `Street.tsx` | Reusable noir street set |
| `assets.ts` | Model and animation paths under `assets3d/` |

Animation clips available (shared skeleton): 86 clips across Universal Animation Library 1 and 2. They include:
- `Idle_Loop`, `Idle_Talking_Loop`, `Walk_Loop`, `Jog_Fwd_Loop`;
- `Punch_Cross`, `Punch_Jab`, `Melee_Hook`;
- `Hit_Head`, `Hit_Chest`, `Hit_Knockback`, `Death01`, `LayToIdle`;
- `Idle_FoldArms_Loop`, `Idle_No_Loop`, `Yes`.

## Commands
```bash
scripts/render3d.sh build        # first build: ~5–10 min, downloads Chrome Headless Shell and packages
scripts/render3d.sh selftest     # Stage 0: identical fingerprints + speed estimate for a 40 s Short
scripts/render3d.sh grid         # Stage 1: toon · ink · noir side by side → build/render3d/style_grid.png
scripts/render3d.sh still noir 75
scripts/render3d.sh video noir 5
```
Speed knobs (in `.env`): `RENDER3D_CPUS` (default 4), `RENDER3D_MEMORY` (6g), `RENDER3D_CONCURRENCY` (2 browser tabs).

## Licences
- Remotion is free for individuals and teams of up to 3 people.
- Three.js and React Three Fiber are MIT-licensed.
- Quaternius packs are CC0.
