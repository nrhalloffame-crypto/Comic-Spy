// Paths inside public/assets3d (mounted read-only from the repo's assets3d/ folder, kept out of git).
// Phase 2 moves character models into assets/cast/cast.yaml with SHA-256 pins.
import {staticFile} from 'remotion';

const Q = 'assets3d/quaternius';

export const MODELS = {
  baseMale: `${Q}/Universal Base Characters[Standard]/Base Characters/Godot - UE/Superhero_Male_FullBody.gltf`,
  baseFemale: `${Q}/Universal Base Characters[Standard]/Base Characters/Godot - UE/Superhero_Female_FullBody.gltf`,
  // 3D cast built by blender/build_cast.py (Phase 2). Previews may use them before approval; Shorts may not.
  peter: 'assets3d/cast/peter_parker.glb',
  flash: 'assets3d/cast/flash_thompson.glb',
};

/** Background students (cast.yaml `extras:`), built by blender/build_cast.py. */
export const STUDENTS = 'abcdefgh'.split('').map((k) => `assets3d/cast/student_${k}.glb`);

/** Animation libraries share one 65-bone skeleton with the base characters, so any clip fits any body. */
export const ANIMATION_LIBRARIES = [
  `${Q}/Universal Animation Library[Standard]/Unreal-Godot/UAL1_Standard.glb`,
  `${Q}/Universal Animation Library 2[Standard]/Unreal-Godot/UAL2_Standard.glb`,
];

export const asset = (path: string) => staticFile(path);
