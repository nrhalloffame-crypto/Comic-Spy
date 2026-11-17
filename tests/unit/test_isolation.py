"""Publisher isolation and fixture-provider guard (Implementation Guide §1.2)."""
import pytest

def test_publisher_credentials_are_isolated():
    """Only the publisher reads YouTube credentials; app settings have no field for them."""
    import inspect

    from app.config import Settings
    from app.workers import publish

    assert not any("youtube" in f and f != "youtube_channel_id" for f in Settings.model_fields)
    assert not any("credential" in f or "oauth" in f for f in Settings.model_fields)
    assert "PUBLISHER_CREDENTIALS_FILE" in inspect.getsource(publish)


def test_production_workers_cannot_run_the_publisher():
    from app.workers.registry import PRODUCTION_HANDLERS, PUBLISHER_HANDLERS

    assert "publish" not in PRODUCTION_HANDLERS and set(PUBLISHER_HANDLERS) == {"publish"}


def test_fixture_providers_refused_outside_local_and_test():
    from app.config import load_settings

    with pytest.raises(RuntimeError, match="fixture providers"):
        load_settings({"DATABASE_URL": "postgresql://h/db", "APP_ENV": "production",
                       "S3_BUCKET": "comic-spy-production", "PROVIDERS": "fixture"})
    assert load_settings({"DATABASE_URL": "postgresql://h/db", "APP_ENV": "production",
                          "S3_BUCKET": "comic-spy-production"}).providers.value == "live"
