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
| 1 | Render engine: `render3d` service, toolkit, test shot, self-test; look C "noir" chosen as default | done (#59) |
| 2a | Blender container + `blender/build_cast.py`: Peter and Flash from `model3d:` recipes, turnarounds | this PR |
| 2b | Owner approval card in the station (Approvals → 3D cast); approvals pinned by SHA-256 (migration 0026) | this PR |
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

## 3D cast (Phase 2)
Each recurring character has a `model3d:` recipe in `assets/cast/cast.yaml`:
- base body, height, `slim`, `head_scale`;
- skin and hair colours, hairstyle, glasses;
- outfit.

`blender/build_cast.py` turns a recipe into one GLB in `assets3d/cast/`. It runs in the offline `blender` container: Debian's Blender build, because official Linux builds are x86 only.
- **Body:** stays the CC0 Quaternius base body. Teen proportions come from pulling the arms and torso toward their bones and enlarging the head.
- **Clothes:** grown from the body itself. Body regions are copied and pushed out along the normals, so the clothes keep the body's skin weights and move with every animation.
- **Hair:** a Quaternius hairstyle bound to the Head bone, with an optional seeded "messy" effect or a lifted quiff.
- **Glasses:** built from boxes and bound to the Head bone.
- **Skeleton guard:** `blender/skeleton_guard.py` compares the exported skeleton with the original. If Blender re-oriented any bones, it restores the original joint transforms and inverse bind matrices. If it can't do that safely, it refuses to write the file. This keeps all 86 animation clips working.

```bash
scripts/cast3d.sh build               # Blender image, one-time ~400 MB
scripts/cast3d.sh make                # all models → assets3d/cast/*.glb + manifest.json (SHA-256)
scripts/cast3d.sh turnaround peter_parker   # front · side · back · side · noir action → build/render3d/
scripts/cast3d.sh all                 # make + every turnaround
```
To change a character, edit its recipe and run `make` + `turnaround` again (or leave `scripts/cast3d_watch.sh` running: it rebuilds on every pushed commit).

**Approval (Phase 2b).** The station's Approvals tab has a **3D cast** section:
- it shows each model's turnaround picture;
- **Approve model** records the decision against the file's exact SHA-256 (`cast3d_decisions`, insert-only);
- **Request changes** records a note instead.

`app/control/cast3d.py` reports each model as `missing`, `waiting`, `approved` or `rejected`. Rebuilding a model changes its fingerprint, so it waits for approval again, and `approved_file()` refuses unapproved bytes. The 3D path in Agent 3 (Phase 5) only loads approved files.
