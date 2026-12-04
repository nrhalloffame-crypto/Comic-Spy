"""Stop-motion pose sequences (app/control/poses.py): planning and prompts, no network."""
from pathlib import Path

import pytest

from app.control.poses import MAX_FRAMES, PoseError, frame_prompt, load_sequence, plan

SEQ = Path(__file__).resolve().parents[2] / "assets" / "poses" / "CS-002_P2.yaml"


def test_cs002_p2_is_tripled():
    seq = load_sequence(SEQ)
    keys = [f for f in seq["plan"] if f["kind"] == "key"]
    tweens = [f for f in seq["plan"] if f["kind"] == "tween"]
    assert len(keys) == 9 and len(tweens) == 16 and len(seq["plan"]) == 25
    assert seq["plan"][: len(keys)] == keys  # keys are drawn before the in-betweens that need them


def test_tweens_sit_between_their_keys():
    seq = load_sequence(SEQ)
    at = {f["id"]: f["at"] for f in seq["plan"]}
    for f in seq["plan"]:
        if f["kind"] == "tween":
            i, j = f["between"]
            assert at[f"k{i}"] < f["at"] < at[f"k{j}"]


def test_tween_prompt_names_both_keys_and_fraction():
    seq = load_sequence(SEQ)
    t = next(f for f in seq["plan"] if f["id"] == "t0_1")
    p = frame_prompt(seq, t, ["Flash Thompson", "Peter Parker"])
    assert "one third of the way" in p and "Image 3 is the key pose just after" in p
    assert "No text of any kind" in p


def test_short_gaps_get_no_tweens_and_cap_applies():
    seq = {"keys": [{"at": 0, "pose": "a"}, {"at": 0.1, "pose": "b"}], "tweens": 2}
    assert [f["id"] for f in plan(seq)] == ["k0", "k1"]


def test_too_many_frames_is_refused(tmp_path):
    keys = "\n".join(f"  - {{at: {i}, pose: p}}" for i in range(12))
    f = tmp_path / "x.yaml"
    f.write_text(f"episode: CS-002\npanel: P2\nsequence: x\nduration: 20\ntweens: 2\nkeys:\n{keys}\n")
    with pytest.raises(PoseError, match=f"at most {MAX_FRAMES}"):
        load_sequence(f)


def test_busy_vertex_is_retried_then_succeeds():
    from app.adapters.http import ProviderError
    from app.control.poses import _draw

    calls = []

    class G:
        def generate_image(self, *a, **k):
            calls.append(1)
            if len(calls) < 3:
                raise ProviderError("vertex", "transient", "Resource exhausted", 429)
            return "image"

    waits = []
    assert _draw(G(), "m", "p", [], None, "1K", waits.append) == "image"
    assert len(calls) == 3 and 20 in waits and 45 in waits


def test_refused_drawing_is_not_retried():
    from app.adapters.http import ProviderError
    from app.control.poses import _draw

    class G:
        def generate_image(self, *a, **k):
            raise ProviderError("vertex", "request", "IMAGE_PROHIBITED_CONTENT")

    with pytest.raises(ProviderError):
        _draw(G(), "m", "p", [], None, "1K", lambda s: None)


def test_effects_are_checked_and_reach_the_manifest(tmp_path):
    f = tmp_path / "x.yaml"
    base = "episode: CS-003\npanel: P2\nsequence: x\nduration: 5\nkeys:\n  - {at: 0, pose: a}\n  - {at: 2, pose: b}\n"
    f.write_text(base + "fx:\n  - {kind: burst, at: 2.1, x: 500, y: 400, r: 150, text: POW!}\n")
    assert load_sequence(f)["fx"][0]["text"] == "POW!"
    f.write_text(base + "fx:\n  - {kind: explode, at: 1}\n")
    with pytest.raises(PoseError, match="unknown effect"):
        load_sequence(f)
    f.write_text(base + "fx:\n  - {kind: impact, at: 7, cx: 1, cy: 1}\n")
    with pytest.raises(PoseError, match="outside the panel"):
        load_sequence(f)


def test_bursts_stay_off_the_captions(tmp_path):
    f = tmp_path / "x.yaml"
    f.write_text("episode: CS-003\npanel: P4\nsequence: x\nduration: 5\nkeys:\n  - {at: 0, pose: a}\n"
                 "fx:\n  - {kind: burst, at: 1, x: 540, y: 1480, r: 150, text: YEAH!}\n")
    with pytest.raises(PoseError, match="caption band"):
        load_sequence(f)


def test_new_scenes_anchor_on_their_own_first_frame(tmp_path):
    """style_only: k0 is drawn from the style picture; every later frame from k0, never the style picture."""
    import json as _json

    from app.control import poses as P

    seq = tmp_path / "E1.yaml"
    style = tmp_path / "style.png"
    style.write_bytes(b"\x89PNG-style")
    seq.write_text("episode: RK-001\npanel: E1\nsequence: s\nduration: 3\nstyle_only: true\ntweens: 1\n"
                   "keys:\n  - {at: 0, pose: a}\n  - {at: 1.5, pose: b}\n")

    class Res:
        def __init__(self, n):
            self.image, self.mime_type, self.model = b"\x89PNG-" + str(n).encode(), "image/png", "m"
            self.input_tokens = self.output_tokens = 1
            self.cost_usd = 0.01

    class G:
        def __init__(self):
            self.refs = []

        def generate_image(self, model, prompt, refs, **k):
            self.refs.append([r[0] for r in refs])
            return Res(len(self.refs))

    class Conn:
        def execute(self, *a, **k):
            class R:
                def fetchone(self):
                    return (0,)
            return R()

    g = G()
    from app.adapters.vertex import ImagePrices
    P.generate(Conn(), None, g, seq_path=seq, model="m", size="1K", prices=ImagePrices(0.3, 2.5, 30.0), spend_limit=100, base=style,
               out_root=tmp_path / "out", sleep=lambda s: None)
    k0 = b"\x89PNG-1"
    assert g.refs[0][0] == b"\x89PNG-style"
    assert all(r[0] == k0 for r in g.refs[1:])      # k1 and the in-between anchor on k0
    m = _json.loads((tmp_path / "out" / "RK-001" / "E1_s" / "manifest.json").read_text())
    assert [f["file"] for f in m["frames"]] == ["k0.png", "t0_1.png", "k1.png"]


def test_blocking_still_goes_after_the_drawn_frames_and_is_named(tmp_path):
    """blocking: each frame gets its 3D blocking still right after the anchor/previous frames, before the cast."""
    from app.adapters.vertex import ImagePrices
    from app.control import poses as P

    blk = tmp_path / "blk"
    blk.mkdir()
    for fid in ("k0", "k1", "t0_1"):
        (blk / f"{fid}.png").write_bytes(b"\x89PNG-blk-" + fid.encode())
    style = tmp_path / "style.png"
    style.write_bytes(b"\x89PNG-style")
    seq = tmp_path / "P2.yaml"
    seq.write_text(f"episode: CS-002\npanel: P2\nsequence: b\nduration: 3\ntweens: 1\nblocking: {blk}\n"
                   "blocking_note: Flash is on the left.\nkeys:\n  - {at: 0, pose: a}\n  - {at: 1.5, pose: b}\n")

    class Res:
        def __init__(self, n):
            self.image, self.mime_type, self.model = b"\x89PNG-" + str(n).encode(), "image/png", "m"
            self.input_tokens = self.output_tokens = 1
            self.cost_usd = 0.01

    class G:
        def __init__(self):
            self.calls = []

        def generate_image(self, model, prompt, refs, **k):
            self.calls.append((prompt, [r[0] for r in refs]))
            return Res(len(self.calls))

    class Conn:
        def execute(self, *a, **k):
            class R:
                def fetchone(self):
                    return (0,)
            return R()

    g = G()
    P.generate(Conn(), None, g, seq_path=seq, model="m", size="1K", prices=ImagePrices(0.3, 2.5, 30.0),
               spend_limit=100, base=style, out_root=tmp_path / "out", sleep=lambda s: None)
    (p0, r0), (p1, r1), (pt, rt) = g.calls
    assert r0[:2] == [b"\x89PNG-style", b"\x89PNG-blk-k0"] and "Image 2 is a rough 3D blocking render" in p0
    assert r1[2] == b"\x89PNG-blk-k1" and "Image 3 is a rough 3D blocking render" in p1
    assert rt[3] == b"\x89PNG-blk-t0_1" and "Image 4 is a rough 3D blocking render" in pt
    assert "Flash is on the left." in p0 and "Do NOT copy its look" in p0


def test_missing_blocking_still_stops_the_keys(tmp_path):
    from app.adapters.vertex import ImagePrices
    from app.control import poses as P

    style = tmp_path / "style.png"
    style.write_bytes(b"\x89PNG-style")
    seq = tmp_path / "P2.yaml"
    seq.write_text(f"episode: CS-002\npanel: P2\nsequence: b\nduration: 3\nblocking: {tmp_path / 'none'}\n"
                   "keys:\n  - {at: 0, pose: a}\n  - {at: 1.5, pose: b}\n")

    class Conn:
        def execute(self, *a, **k):
            class R:
                def fetchone(self):
                    return (0,)
            return R()

    class G:
        def generate_image(self, *a, **k):
            raise AssertionError("must not draw without a blocking still")

    outcomes, _ = P.generate(Conn(), None, G(), seq_path=seq, model="m", size="1K",
                             prices=ImagePrices(0.3, 2.5, 30.0), spend_limit=100, base=style,
                             out_root=tmp_path / "out", sleep=lambda s: None)
    assert "blocking still" in outcomes[0].error and "waits" in outcomes[1].skipped
