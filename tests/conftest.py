"""Shared test setup."""

import pytest

import app.metadata as metadata


@pytest.fixture(autouse=True, scope="session")
def _no_retry_pause():
    """R2.14 retries pause 0.5 s in production; tests retry at once.

    Session scoped and set directly (not monkeypatch), so Hypothesis tests do not see a
    function-scoped fixture. A test that needs the real pause patches it back itself."""
    saved = metadata.RETRY_PAUSE_SECONDS
    metadata.RETRY_PAUSE_SECONDS = 0
    yield
    metadata.RETRY_PAUSE_SECONDS = saved
