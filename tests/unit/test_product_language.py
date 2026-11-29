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
"""Tree-wide checks for authored, rendered product language.

The scanner covers every frontend source module, every client-facing Jinja
artifact, the surfaced chat error seam, and the product README. It removes
comments and explicitly excludes technical identifiers, API paths, enum values,
ADK routing/tool names, telemetry, deployment documentation, and generated
bundles because those names are compatibility contracts rather than product
copy.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FRONTEND_SOURCE_ROOTS = tuple(ROOT.glob("frontend/*/src"))
TEMPLATE_ROOT = ROOT / "app/templates"
PROMPT_PATHS = (
    ROOT / "app/safari_coordinator/prompt.py",
    *(ROOT / "app/sub_agents").glob("*/prompt.py"),
)


def _strip_comments(content: str) -> str:
    content = re.sub(r"/\*.*?\*/", "", content, flags=re.DOTALL)
    content = re.sub(r"^\s*//.*$", "", content, flags=re.MULTILINE)
    content = re.sub(r"\{#.*?#\}", "", content, flags=re.DOTALL)
    return content


def _read(path: Path) -> str:
    return _strip_comments(path.read_text(encoding="utf-8")).lower()


def _rendered_source_paths() -> tuple[Path, ...]:
    frontend_paths = tuple(
        path
        for source_root in FRONTEND_SOURCE_ROOTS
        for path in source_root.rglob("*")
        if path.suffix in {".ts", ".tsx"}
    )
    template_paths = tuple(TEMPLATE_ROOT.rglob("*.j2"))
    return (*frontend_paths, *template_paths, ROOT / "app/chat_service.py", ROOT / "README.md")


def test_rendered_product_source_uses_concierge_language() -> None:
    rendered_copy = "\n".join(_read(path) for path in _rendered_source_paths())

    for retired_phrase in (
        "ai safari concierge",
        "held by the ai",
        "agent turn failed",
        "agent thread",
        "escalation agent",
        'label: "agent"',
        "safari coordinator",
        "control how agents run",
        "which ai models",
    ):
        assert retired_phrase not in rendered_copy


def test_all_client_artifacts_name_the_safari_concierge() -> None:
    client_artifacts = {
        "welcome": ROOT / "app/templates/emails/welcome.html.j2",
        "deposit receipt": ROOT / "app/templates/emails/deposit_receipt.html.j2",
        "proposal ready": ROOT / "app/templates/emails/proposal_ready.html.j2",
        "standard proposal": ROOT / "app/templates/proposal.html.j2",
        "premium proposal": ROOT / "app/templates/proposal_premium.html.j2",
    }

    for name, path in client_artifacts.items():
        content = _read(path)
        assert "safari concierge" in content, name
        assert "safari coordinator" not in content, name

    # Assigned specialists remain allowed only where explicitly identified as
    # a real human escalation/review contact.
    proposal_ready = _read(client_artifacts["proposal ready"])
    assert "your safari specialist" in proposal_ready
    assert "assigned_specialist" in proposal_ready


def test_zuri_has_one_stage_independent_identity() -> None:
    zuri_prompts = tuple(
        path
        for path in PROMPT_PATHS
        if path.name == "prompt.py" and "post_trip" not in str(path)
    )
    assert len(zuri_prompts) == 6

    for path in zuri_prompts:
        content = _read(path)
        assert "you are zuri, the safari concierge. in this part of the journey" in content, path
        assert "you are zuri, the booking concierge" not in content, path
        assert "you are zuri, the planning concierge" not in content, path
        assert "you are zuri, the in-trip concierge" not in content, path
        assert "you are zuri, the inspiration concierge" not in content, path
        assert "you are zuri, the pre-departure concierge" not in content, path

    post_trip = _read(ROOT / "app/sub_agents/post_trip/prompt.py")
    assert "you are zaabu, the campfire concierge" in post_trip
