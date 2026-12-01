// One drawing per frame. Remotion's ThreeCanvas and our FrameSync both ask the scene to advance on a
// frame change; drawing twice (each with an ink-outline pass) roughly halved render speed. Only
// FrameSync, which runs after every scene part has updated, opens the gate.
export const renderGate = {open: false};
