"""Kristen's voice against the database: every request is recorded, editors pick, the guard holds."""
import pytest

psycopg = pytest.importorskip("psycopg")


def test_voice_samples_and_pick(migrated, logins, tmp_path):
    from app.adapters.http import ProviderError
    from app.adapters.storage import LocalStore
    from app.adapters.vertex import SpeechPrices, SpeechResult, pcm_to_wav
    from app.control import voice as v

    store = LocalStore(tmp_path / "objects", 10_000_000)
    wav = pcm_to_wav(b"\x00\x00" * 24000)

    class Gem:
        def __init__(self, fail=()):
            self.calls, self.fail = [], set(fail)

        def speak(self, model, text, voice, style, *, prices):
            self.calls.append((voice, style))
            if voice in self.fail:
                raise ProviderError("vertex", "request", "Gemini returned no audio (OTHER)", cost=0.0001)
            return SpeechResult(wav, 1.0, 40, 25, 0.00054, model, True)

    kw = dict(env="test", text="Hi, I'm Kristen.", style=v.KRISTEN_STYLE, model="gemini-3.8-flash-tts",
              prices=SpeechPrices(1.0, 20.0), actor="render_t")
    with psycopg.connect(logins["render_t"], autocommit=True) as conn:
        spent0 = v.total_spend(conn)   # other tests may have spent already
        gem = Gem(fail={"Kore"})
        out = v.samples(conn, store, gem, voices=["Sulafat", "Kore", "Leda"], spend_limit=20, **kw)
        assert [(o.voice, bool(o.seconds), bool(o.error)) for o in out] == [
            ("Sulafat", True, False), ("Kore", False, True), ("Leda", True, False)]
        assert v.total_spend(conn) - spent0 == pytest.approx(2 * 0.00054 + 0.0001)
        again = v.samples(conn, store, Gem(), voices=["Sulafat", "Kore"], spend_limit=20, **kw)
        assert again[0].skipped == "already has this sample" and again[1].seconds == 1.0
        assert "spend guard" in v.samples(conn, store, Gem(), voices=["Zephyr"], spend_limit=spent0 + 0.002, **kw)[0].skipped
        with pytest.raises(v.VoiceError, match="unknown voice"):
            v.samples(conn, store, Gem(), voices=["Nobody"], spend_limit=20, **kw)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):   # workers can't pick the voice
            v.decide(conn, "Sulafat", "approved", None)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):   # requests are permanent
            conn.execute("UPDATE tts_requests SET est_cost_usd = 0")
        before = v.current_voice(conn)   # another test may have chosen a voice already

    with psycopg.connect(logins["editor_t"], autocommit=True) as conn:
        with pytest.raises(v.VoiceError, match="needs --note"):
            v.decide(conn, "Leda", "rejected", None)
        v.decide(conn, "Leda", "rejected", "too young for Kristen")
        v.decide(conn, "Sulafat", "approved", None)
        chosen = v.current_voice(conn)
        assert chosen["voice"] == "Sulafat" and chosen["decided_by"] == "editor_t"
        v.decide(conn, "Sulafat", "rejected", "changed my mind")
        assert v.current_voice(conn) == before
        v.decide(conn, "Kore", "approved", None)
        assert v.current_voice(conn)["voice"] == "Kore"
        failed = conn.execute("SELECT id FROM tts_requests WHERE outcome = 'failed'").fetchone()[0]
        with pytest.raises(psycopg.errors.IntegrityConstraintViolation):
            v.decide(conn, "Kore", "approved", None, sample_id=failed)
        index = v.write_sheet(conn, store, tmp_path / "voices")
        page = index.read_text()
        assert "Kristen&#x27;s voice" in page and "too young" in page and "<audio" in page
        assert len(list((tmp_path / "voices").glob("*.wav"))) >= 3
