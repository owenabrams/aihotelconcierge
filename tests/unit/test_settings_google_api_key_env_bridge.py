# Copyright 2026 Safari Client Onboarding
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Unit tests for `Settings`'s `GOOGLE_API_KEY` -> `os.environ` bridging.

Covers a production-only gap in the same family as the local-`.env` /
`load_dotenv()` fix documented in `app/settings.py`'s module docstring:
`google-genai` (used by `google.adk.models.Gemini`) reads `GOOGLE_API_KEY`
directly from `os.environ`, never from this `Settings` object. That's fine
when `GOOGLE_API_KEY` is already a real Cloud Run env var / `--set-secrets`
value (already in `os.environ` before the process even starts), but it was
never fine for a value sourced purely from Secret Manager via
`_load_secret_manager_overrides()` -- that overlay only mutates the
`Settings` instance, so the SDK would never see it. `Settings.model_post_init`
now re-exports the final resolved `GOOGLE_API_KEY` back into `os.environ` to
close that gap, regardless of whether the value came from `.env`, a real env
var, or Secret Manager.
"""

from __future__ import annotations

import os

import pytest

from app.settings import Settings


@pytest.fixture(autouse=True)
def _clean_google_api_key_env(monkeypatch: pytest.MonkeyPatch):
    """Isolate os.environ["GOOGLE_API_KEY"] across tests."""
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    yield
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)


def test_google_api_key_field_exists_and_is_settable():
    """`GOOGLE_API_KEY` must be a declared `Settings` field so
    `_load_secret_manager_overrides()`'s `setattr(settings, field_name, value)`
    does not raise `ValueError: "Settings" object has no field "GOOGLE_API_KEY"`
    for a field listed in `_SECRET_MANAGER_FIELDS`.
    """
    settings = Settings(GOOGLE_API_KEY="test-key-from-constructor")
    assert settings.GOOGLE_API_KEY == "test-key-from-constructor"


def test_google_api_key_is_re_exported_to_os_environ_after_init():
    """The core regression guard: constructing `Settings` with a
    `GOOGLE_API_KEY` (however it was resolved -- env var, `.env`, or a
    Secret-Manager overlay applied during `model_post_init`) must leave that
    value readable via `os.environ`, since that's the only place the
    `google-genai` SDK looks.
    """
    assert "GOOGLE_API_KEY" not in os.environ
    Settings(GOOGLE_API_KEY="test-key-for-env-bridge")
    assert os.environ["GOOGLE_API_KEY"] == "test-key-for-env-bridge"


def test_no_google_api_key_does_not_touch_os_environ():
    """A `Settings` instance with no `GOOGLE_API_KEY` at all must not write
    an empty/`None` value into `os.environ` (would incorrectly shadow a real
    key set some other way, e.g. directly exported in the shell before this
    process started, for a code path that constructs a second `Settings()`)."""
    assert "GOOGLE_API_KEY" not in os.environ
    Settings(GOOGLE_API_KEY=None)
    assert "GOOGLE_API_KEY" not in os.environ
