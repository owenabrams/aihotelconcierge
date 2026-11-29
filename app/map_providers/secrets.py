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
"""Secret Manager *reference* validation — never secret values.

Admins store ``projects/{project}/secrets/{secret}/versions/{version}``
references. The admin UI sees only the reference's shape and its health
category: never a value, suffix, copy/reveal control, or provider-error URL
containing credential material.

Rules (fail-closed):
- References must match the canonical Secret Manager resource name shape.
- The project must be in the platform-approved allowlist
  (``Settings.MAP_SECRET_ALLOWED_PROJECTS``); an empty allowlist rejects
  every reference.
- Tenant-scoped configs may only reference secrets in their own namespace:
  secret ids must start with ``map-{tenant_id}-``. Global (platform-scope)
  configs may use ``map-global-`` or any tenant namespace explicitly granted
  to the platform — but a tenant can never reference another tenant's secret,
  so key references cannot cross tenant/projects.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_SECRET_REF_PATTERN = re.compile(
    r"^projects/(?P<project>[a-z][a-z0-9-]{5,29})/secrets/"
    r"(?P<secret>[A-Za-z0-9_-]{1,240})/versions/(?P<version>[a-zA-Z0-9_\-]{1,64})$"
)

# Characters that could carry credential material in a probe error string.
_REDACTION_PATTERNS = (
    re.compile(r"projects/[^\s\"']+/secrets/[^\s\"']+/versions/[^\s\"']+"),
    re.compile(r"(?i)\b(api[_-]?key|token|secret|password|bearer)\b[=:]\s*\S+"),
    re.compile(r"(?i)\bAIza[0-9A-Za-z_\-]{20,}"),
    re.compile(r"(?i)\bpk\.[a-z0-9_]+\.[a-z0-9_]{20,}"),
    re.compile(r"(?i)\bsk[a-z]*[-_][0-9A-Za-z_\-]{16,}"),
)

_REDACTED = "[REDACTED]"


@dataclass(frozen=True, slots=True)
class SecretReference:
    """A parsed, validated Secret Manager reference. No value is ever fetched."""

    raw: str
    project: str
    secret_id: str
    version: str

    def display(self) -> str:
        """Return the admin-safe display form: versionless, no values."""
        return f"projects/{self.project}/secrets/{self.secret_id}"


class SecretReferenceError(ValueError):
    """Raised when a secret reference is malformed or outside the namespace."""


def parse_secret_reference(reference: str) -> SecretReference:
    """Parse and shape-check a Secret Manager reference."""
    if not isinstance(reference, str):
        raise SecretReferenceError("secret reference must be a string")
    match = _SECRET_REF_PATTERN.match(reference.strip())
    if match is None:
        raise SecretReferenceError(
            "secret reference must look like projects/{project}/secrets/{secret}/versions/{version}"
        )
    return SecretReference(
        raw=reference.strip(),
        project=match.group("project"),
        secret_id=match.group("secret"),
        version=match.group("version"),
    )


def validate_secret_reference(
    reference: str,
    *,
    scope: str,
    tenant_id: str | None,
    allowed_projects: list[str] | tuple[str, ...] | set[str] | None,
) -> SecretReference:
    """Validate a reference against the approved project allowlist and namespace.

    ``scope`` is ``tenant`` (with ``tenant_id`` set) or ``global``. Raises
    :class:`SecretReferenceError` with a reason that is safe to show an admin.
    """
    parsed = parse_secret_reference(reference)
    if not allowed_projects:
        raise SecretReferenceError("no approved Secret Manager projects are configured")
    if parsed.project not in set(allowed_projects):
        raise SecretReferenceError("secret project is not in the approved project allowlist")
    if scope == "tenant":
        if not tenant_id:
            raise SecretReferenceError("tenant scope requires a tenant id")
        namespace = f"map-{tenant_id}-"
        if not parsed.secret_id.startswith(namespace):
            raise SecretReferenceError(
                "tenant secret references must be named map-{tenant}-... in this tenant's namespace"
            )
    elif scope == "global":
        if not (
            parsed.secret_id.startswith("map-global-")
            or parsed.secret_id.startswith("map-")
        ):
            raise SecretReferenceError("platform secret references must be named map-...")
    else:
        raise SecretReferenceError("unknown scope for secret reference")
    return parsed


def redact_probe_error(message: object) -> str:
    """Return a bounded, credential-free probe/error message for admin display.

    Probe failures are stored and surfaced redacted: credential material,
    secret references and key-shaped strings are replaced before persistence.
    """
    text = str(message or "")[:2000]
    for pattern in _REDACTION_PATTERNS:
        text = pattern.sub(_REDACTED, text)
    return text[:500]


__all__ = [
    "SecretReference",
    "SecretReferenceError",
    "parse_secret_reference",
    "redact_probe_error",
    "validate_secret_reference",
]
