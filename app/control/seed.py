"""Initialize pilot data (Implementation Guide §2.3).

`seed` is idempotent and run by the operator after migrations:
  1. imports the slate (episodes and source holds);
  2. uploads Kristen's approved reference poses and records their clearance (rights records);
  3. loads the synthetic test narration used by fixture renders, with its clearance;
  4. loads the mock provider responses, each registered with its checksum.
Every object goes to private storage under {env}/shared/... and every asset is registered
with provenance. Re-running changes nothing that already exists.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from app.adapters.storage import ObjectExists, ObjectStore, sha256_file, shared_key
from app.config import REPO_ROOT, Settings
from app.control.slate_import import import_slate

FIXTURES = REPO_ROOT / "tests" / "fixtures"
KRISTEN_CLEARANCE = "content-guide:approved-kristen-reference"
FIXTURE_CLEARANCE = "fixture:synthetic-test-asset"
NARRATION_ASSET = "FIXTURE-TEST-NARRATION"


def kristen_asset_key(stem: str) -> str:
    return f"KRISTEN-{stem.upper().replace('_', '-')}"


@dataclass
class SeedReport:
    slate: dict | None = None
    assets: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"slate": self.slate, "assets": self.assets}


def _register(conn, store: ObjectStore, settings: Settings, path: Path, collection: str, asset_key: str,
              kind: str, content_type: str, provenance: dict, clearance: str | None, actor: str) -> dict:
    key = shared_key(settings.app_env.value, collection, path.name)
    sha, size = sha256_file(path), path.stat().st_size
    try:
        store.put_immutable(key, path, content_type)
        uploaded = True
    except ObjectExists:
        uploaded = False
    row = conn.execute(
        """INSERT INTO assets (asset_key, kind, object_key, sha256, content_type, byte_size, provenance, created_by)
           VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s) ON CONFLICT (asset_key) DO NOTHING RETURNING id""",
        (asset_key, kind, key, sha, content_type, size, json.dumps(provenance), actor)).fetchone()
    if row is None:
        asset_id, existing = conn.execute("SELECT id, sha256 FROM assets WHERE asset_key = %s", (asset_key,)).fetchone()
        if existing != sha:
            raise RuntimeError(f"{asset_key} is already registered with different bytes; add a new asset key instead")
    else:
        asset_id = row[0]
    cleared = None
    if clearance:
        # Record the initial clearance only once: never override a later decision (e.g. a withdrawal).
        exists = conn.execute(
            "SELECT 1 FROM asset_clearances WHERE asset_id = %s AND intended_use = 'production'",
            (asset_id,)).fetchone()
        if not exists:
            conn.execute("""INSERT INTO asset_clearances (asset_id, intended_use, status, reference, decided_by)
                            VALUES (%s, 'production', 'cleared', %s, %s)""", (asset_id, clearance, actor))
        cleared = conn.execute(
            "SELECT status FROM current_asset_clearances WHERE asset_id = %s AND intended_use = 'production'",
            (asset_id,)).fetchone()[0]
    return {"asset_key": asset_key, "object_key": key, "sha256": sha[:12], "uploaded": uploaded,
            "registered": row is not None, "clearance": cleared}


def seed(conn, store: ObjectStore, settings: Settings, actor: str, slate_path: Path | None = None) -> SeedReport:
    report = SeedReport()
    report.slate = import_slate(conn, slate_path or settings.slate_path, actor)
    store.ensure_bucket(wait_seconds=10)

    with conn.transaction():
        for image in sorted((FIXTURES / "kristen").glob("*.png")):
            report.assets.append(_register(
                conn, store, settings, image, "kristen", kristen_asset_key(image.stem), "kristen_reference",
                "image/png", {"origin": "kristen_reference", "created_by": "content_formatting_guide"},
                KRISTEN_CLEARANCE, actor))

        report.assets.append(_register(
            conn, store, settings, FIXTURES / "narration" / "fixture_test_narration.wav", "fixtures", NARRATION_ASSET,
            "temp_narration", "audio/wav",
            {"origin": "fixture", "created_by": "repository", "tool": "ffmpeg sine tones (not a voice)"},
            FIXTURE_CLEARANCE, actor))

        for mock in sorted((FIXTURES / "providers").glob("*.json")):
            report.assets.append(_register(
                conn, store, settings, mock, "provider-mocks", f"FIXTURE-MOCK-{mock.stem.upper().replace('_', '-')}",
                "other", "application/json", {"origin": "fixture", "created_by": "repository"}, None, actor))

        conn.execute("INSERT INTO audit_log (actor, action, entity, detail) VALUES (%s, 'seed', 'pilot_data', %s::jsonb)",
                     (actor, json.dumps({"assets": len(report.assets),
                                         "episodes_inserted": report.slate["episodes_inserted"]})))
    return report
