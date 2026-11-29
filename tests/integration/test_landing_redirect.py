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
"""Root route (`app/fast_api_app.py::root`) + `LANDING_DEFAULT_OUTFITTER_SLUG`.

Unset (default) behavior is exercised end-to-end here and also, incidentally,
in `test_case_flow.py`, so only one assertion is kept for that case. The
`LANDING_DEFAULT_OUTFITTER_SLUG`-set redirect and the rejection of a
non-canonical slug (review P2: a raw-interpolated slug could otherwise carry
reserved querystring characters and divert routing) are the cases specific to
this file.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.settings import Settings, get_settings


async def test_root_redirects_to_plain_client_portal_when_unset(api_client) -> None:
    """Default behavior (no `LANDING_DEFAULT_OUTFITTER_SLUG`) is unchanged."""
    resp = await api_client.get("/")
    assert resp.status_code in (302, 307)
    assert resp.headers["location"] == "/client/"


async def test_root_redirects_to_outfitter_landing_when_set(api_client, monkeypatch) -> None:
    """Setting the slug lands a bare visit on that outfitter's URL-encoded landing link."""
    monkeypatch.setattr(get_settings(), "LANDING_DEFAULT_OUTFITTER_SLUG", "bigtensafaris")
    resp = await api_client.get("/")
    assert resp.status_code in (302, 307)
    assert resp.headers["location"] == "/client/?outfitter=bigtensafaris"


@pytest.mark.parametrize(
    "invalid_slug",
    ["Not-Valid", "has space", "case_id=x&t=y", "../escape", "a" * 65, "slug/with/slash"],
)
def test_landing_default_outfitter_slug_rejects_non_canonical_values(invalid_slug: str) -> None:
    """A non-canonical slug must never reach the redirect querystring unvalidated."""
    with pytest.raises(ValidationError):
        Settings(LANDING_DEFAULT_OUTFITTER_SLUG=invalid_slug)


def test_landing_default_outfitter_slug_accepts_canonical_values() -> None:
    """Empty (default) and a canonical lowercase/digit/hyphen slug both construct cleanly."""
    assert Settings(LANDING_DEFAULT_OUTFITTER_SLUG="").LANDING_DEFAULT_OUTFITTER_SLUG == ""
    assert (
        Settings(LANDING_DEFAULT_OUTFITTER_SLUG="bigtensafaris-2").LANDING_DEFAULT_OUTFITTER_SLUG
        == "bigtensafaris-2"
    )
