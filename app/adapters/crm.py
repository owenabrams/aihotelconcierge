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
"""CRM adapter — `CrmAdapter` protocol, `SandboxCrm` (JSON-file backed).

Selected by `settings.CRM_PROVIDER` (currently only "sandbox") via
`get_crm_adapter()`.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from app.settings import Settings, get_settings
from app.state_schema import ClientProfile

_CRM_DIR = Path("local_artifacts/crm")


class CrmAdapter(Protocol):
    """External CRM boundary: contact upsert + activity log."""

    async def upsert_contact(self, profile: ClientProfile) -> str:
        """Create or update a CRM contact for `profile`, returning its contact id."""
        ...

    async def log_activity(self, case_id: str, kind: str, detail: str) -> None:
        """Append an activity log entry for `case_id`."""
        ...


def _atomic_write_json(path: Path, data: object) -> None:
    """Write `data` as JSON to `path` atomically (tmp file + `os.replace`)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
            json.dump(data, tmp_file, indent=2, default=str)
        os.replace(tmp_path, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_path)
        raise


class SandboxCrm:
    """Local dev/demo CRM: persists to `local_artifacts/crm/{contacts,activities}.json`.

    Writes are serialised with an `asyncio.Lock` (single-process dev use) and
    written atomically so a crash mid-write never corrupts the JSON file.
    """

    def __init__(self, crm_dir: Path | None = None) -> None:
        self._crm_dir = crm_dir or _CRM_DIR
        self._contacts_path = self._crm_dir / "contacts.json"
        self._activities_path = self._crm_dir / "activities.json"
        self._lock = asyncio.Lock()

    def _read_json(self, path: Path) -> list[dict]:
        if not path.exists():
            return []
        return json.loads(path.read_text(encoding="utf-8"))

    async def upsert_contact(self, profile: ClientProfile) -> str:
        """Upsert a contact keyed by email (falling back to a fresh id if no email)."""
        async with self._lock:
            contacts = self._read_json(self._contacts_path)
            key = profile.email or profile.name
            contact_id = None
            for contact in contacts:
                if key and contact.get("_key") == key:
                    contact_id = contact["contact_id"]
                    contact.update(profile.model_dump())
                    contact["_key"] = key
                    contact["updated_at"] = datetime.now(timezone.utc).isoformat()
                    break
            if contact_id is None:
                contact_id = f"crm_contact_{uuid.uuid4().hex[:16]}"
                contacts.append(
                    {
                        "contact_id": contact_id,
                        "_key": key,
                        **profile.model_dump(),
                        "created_at": datetime.now(timezone.utc).isoformat(),
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                    }
                )
            _atomic_write_json(self._contacts_path, contacts)
            return contact_id

    async def log_activity(self, case_id: str, kind: str, detail: str) -> None:
        """Append one activity entry for `case_id`."""
        async with self._lock:
            activities = self._read_json(self._activities_path)
            activities.append(
                {
                    "id": f"crm_activity_{uuid.uuid4().hex[:16]}",
                    "case_id": case_id,
                    "kind": kind,
                    "detail": detail,
                    "ts": datetime.now(timezone.utc).isoformat(),
                }
            )
            _atomic_write_json(self._activities_path, activities)


def get_crm_adapter(settings: Settings | None = None) -> CrmAdapter:
    """Return the configured `CrmAdapter` (`settings.CRM_PROVIDER`)."""
    settings = settings or get_settings()
    if settings.CRM_PROVIDER == "sandbox":
        return SandboxCrm()
    raise ValueError(f"unknown CRM_PROVIDER: {settings.CRM_PROVIDER!r}")
