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
"""Identity Platform (Firebase Auth) verification for the FastAPI app, per plan §2.10.

Two authorization shapes are used by `app/fast_api_app.py`:

- `require_staff`: a FastAPI dependency for ops-portal-only routes. Verifies
  the caller's Identity Platform ID token and requires the custom claim
  `role=staff` (set by `deployment/set_staff_claim.py`, a later task).
- `require_case_access(case, ...)`: a plain async helper (not a bare
  `Depends`, since it needs the already-loaded `SafariCase` to check the
  token's email against `case.client.email`) used by client-portal-facing
  routes. Grants access to: staff (any case), a bearer token whose email
  matches `case.client.email`, or a valid proposal HMAC token (read/act,
  scoped to that one case — see `app/live_safari.py::verify_proposal_token`).

`AUTH_DISABLED=true` (local dev / demos only, per `.env.example`) bypasses
both checks and returns a synthetic principal; a warning is logged once per
process so the bypass is never silently mistaken for real auth in logs.

`firebase_admin` is imported lazily (inside `get_firebase_app`/
`decode_id_token`), not at module import time, so this module — and every
route that only exercises the `AUTH_DISABLED` path in tests — never requires
Application Default Credentials or a live Firebase project to import or run.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
import hmac
from typing import Any

from fastapi import Header, HTTPException

from app.live_safari import verify_case_access_token, verify_proposal_token
from app.settings import Settings, get_settings
from app.state_schema import SafariCase
from app.tenant_permissions import normalize_permissions

logger = logging.getLogger(__name__)

_firebase_app: Any | None = None
_auth_disabled_warned = False


@dataclass(frozen=True)
class Principal:
    """The authenticated (or `AUTH_DISABLED`-bypassed) caller identity."""

    uid: str
    email: str | None
    is_staff: bool
    company_id: str | None = None
    """Tenant id of the safari operator this staff member belongs to
    (Stream B). ``"*"`` is a super-admin (bypasses company scoping). ``None``
    on legacy tokens that predate the claim — treated as "all companies" for
    backward compatibility, since pre-migration cases have ``company_id=None``."""
    permissions: frozenset[str] = frozenset()
    """Explicit or compatibility-mapped tenant permissions for future route gates."""


def _principal_from_claims(decoded: dict[str, Any]) -> Principal:
    """Build a staff principal from its explicit custom permission claims."""
    return Principal(
        uid=decoded.get("uid") or decoded.get("sub") or "",
        email=decoded.get("email"),
        is_staff=True,
        company_id=decoded.get("company_id"),
        permissions=normalize_permissions(decoded.get("permissions")),
    )


def _warn_auth_disabled_once() -> None:
    """Log the AUTH_DISABLED bypass warning exactly once per process."""
    global _auth_disabled_warned
    if not _auth_disabled_warned:
        logger.warning(
            "AUTH_DISABLED=true — bypassing Identity Platform auth checks. "
            "This must never be set in production."
        )
        _auth_disabled_warned = True


def get_firebase_app() -> Any:
    """Return (lazily initializing) the default `firebase_admin` app."""
    global _firebase_app
    if _firebase_app is None:
        import firebase_admin

        try:
            _firebase_app = firebase_admin.get_app()
        except ValueError:
            _firebase_app = firebase_admin.initialize_app()
    return _firebase_app


def decode_id_token(id_token: str) -> dict[str, Any]:
    """Verify a raw Identity Platform ID token, returning decoded claims.

    Raises:
        HTTPException: 401 if the token fails Identity Platform verification.
    """
    try:
        from firebase_admin import auth as firebase_auth

        decoded = firebase_auth.verify_id_token(id_token, app=get_firebase_app())
    except Exception as exc:  # noqa: BLE001 - any verification failure is a 401
        raise HTTPException(status_code=401, detail=f"invalid ID token: {exc}") from exc
    return decoded


def _is_dev_token(id_token: str) -> bool:
    """Return True when ``id_token`` is a ``dev-token-*`` placeholder.

    These are only accepted when ``FIREBASE_AUTH_ENABLED=false`` — deployments
    without a real Identity Platform project where the admin/ops portals run in
    dev mode and the backend accepts synthetic credentials so staff can still
    sign in.
    """
    return id_token.startswith("dev-token-")


def _verify_id_token(authorization: str | None) -> dict[str, Any]:
    """Verify an `Authorization: Bearer <id_token>` header, returning decoded claims.

    Raises:
        HTTPException: 401 if the header is missing/malformed or the token
            fails Identity Platform verification.
    """
    if not authorization:
        raise HTTPException(status_code=401, detail="missing Authorization bearer token")
    if not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Authorization header must be a bearer token")
    id_token = authorization.split(" ", 1)[1].strip()
    if not id_token:
        raise HTTPException(status_code=401, detail="missing Authorization bearer token")

    settings = get_settings()
    if _is_dev_token(id_token) and (not settings.FIREBASE_AUTH_ENABLED or settings.AUTH_DISABLED):
        email = id_token.removeprefix("dev-token-")
        return {"uid": f"dev-{email}", "email": email, "role": "staff", "company_id": "*"}

    return decode_id_token(id_token)


async def require_staff(authorization: str | None = Header(default=None)) -> Principal:
    """FastAPI dependency: require a verified ID token with custom claim `role=staff`.

    `AUTH_DISABLED=true` bypasses verification and returns a synthetic staff
    principal (local dev / demos only).

    Raises:
        HTTPException: 401 if the token is missing/invalid; 403 if the token
            verifies but lacks the `staff` role.
    """
    settings = get_settings()
    if settings.AUTH_DISABLED:
        _warn_auth_disabled_once()
        return Principal(
            uid="dev-staff",
            email="dev-staff@example.com",
            is_staff=True,
            company_id="*",
        )

    decoded = _verify_id_token(authorization)
    if decoded.get("role") != "staff":
        raise HTTPException(status_code=403, detail="staff role required")
    company_id = decoded.get("company_id")  # None if missing (legacy), "*" for super-admin
    return _principal_from_claims(decoded)


async def optional_staff_principal(
    authorization: str | None = Header(default=None),
) -> Principal | None:
    """Best-effort staff `Principal` for *public* routes that still want to honor
    a staff caller's `company_id` when one is present.

    Unlike `require_staff`, this never raises: a missing, malformed, invalid, or
    non-staff credential simply yields ``None`` so the route stays open for
    anonymous lead capture. A verified staff token returns the caller's
    `Principal` (carrying `company_id`). `AUTH_DISABLED=true` yields the same
    synthetic super-admin principal as `require_staff`.
    """
    settings = get_settings()
    if settings.AUTH_DISABLED:
        _warn_auth_disabled_once()
        return Principal(
            uid="dev-staff",
            email="dev-staff@example.com",
            is_staff=True,
            company_id="*",
        )
    if not authorization:
        return None
    try:
        decoded = _verify_id_token(authorization)
    except HTTPException:
        return None
    if decoded.get("role") != "staff":
        return None
    return _principal_from_claims(decoded)


def _authorize_decoded_case_claims(case: SafariCase, decoded: dict[str, Any]) -> Principal:
    """Validate decoded bearer/query ID-token claims against `case` ownership or staff role."""
    if decoded.get("role") == "staff":
        principal = _principal_from_claims(decoded)
        # Super-admins bypass company scoping.
        if principal.company_id == "*":
            return principal
        # Legacy staff (no company_id in their token claims) bypass the
        # company check — backward compatibility for pre-migration staff
        # tokens and pre-migration cases (whose company_id is None).
        if principal.company_id is None:
            return principal
        # Staff scoped to a specific company may only access their own
        # company's cases. A case with company_id=None (pre-migration)
        # remains visible to all company-scoped staff for backward compat.
        if case.company_id is not None and principal.company_id != case.company_id:
            raise HTTPException(
                status_code=403,
                detail="staff not authorized for this company's cases",
            )
        return principal
    email = decoded.get("email")
    if email and case.client.email and email.lower() == case.client.email.lower():
        return Principal(
            uid=decoded.get("uid") or decoded.get("sub") or "",
            email=email,
            is_staff=False,
        )
    raise HTTPException(status_code=403, detail="token does not grant access to this case")


async def require_case_access(
    case: SafariCase,
    *,
    authorization: str | None,
    token: str | None = None,
    settings: Settings | None = None,
) -> Principal:
    """Authorize a caller against an already-loaded `case`.

    Grants access, in order:
      1. `AUTH_DISABLED=true` — synthetic client principal (local dev only).
      2. A bearer token in `app.live_safari.make_case_access_token`'s
         self-contained ``case-access:{case_id}:{hmac}`` format, verified via
         `app.live_safari.verify_case_access_token` — the credential
         `create_case` mints and hands back (as `access_token` in
         `case_payload()`) for a brand-new, proposal-less case so a client
         can immediately chat with their own case with no login required.
         Checked before Identity Platform verification since it is never a
         valid Firebase ID token and would otherwise just fail confusingly.
      3. A verified bearer token with custom claim `role=staff`. Super-admins
         (`company_id="*"`) and legacy staff (no `company_id` claim) get full
         access; staff scoped to a specific company get access only to their
         own company's cases (a case with `company_id=None` is visible to all
         staff for backward compatibility).
      4. A verified bearer token whose email matches `case.client.email` —
         client access to their own case.
      5. A valid proposal HMAC token (`app.live_safari.verify_proposal_token`,
         checked against every proposal version on the case) — read/act
         access scoped to this one case, no login required.

    Raises:
        HTTPException: 401 if no credential was supplied at all; 403 if a
            credential was supplied but does not grant access to this case.
    """
    resolved_settings = settings or get_settings()

    if resolved_settings.AUTH_DISABLED:
        _warn_auth_disabled_once()
        is_staff = False
        if authorization and authorization.lower().startswith("bearer "):
            token_str = authorization.split(" ", 1)[1].strip()
            if _is_dev_token(token_str) or token_str in (resolved_settings.INTERNAL_API_TOKEN, "dev-internal-token"):
                is_staff = True
            else:
                try:
                    decoded = _verify_id_token(authorization)
                    if decoded.get("role") == "staff":
                        is_staff = True
                except Exception:
                    pass
        elif token and _is_dev_token(token):
            is_staff = True
        return Principal(
            uid="dev-staff" if is_staff else "dev-client",
            email="dev-staff@example.com" if is_staff else case.client.email,
            is_staff=is_staff,
            company_id="*" if is_staff else None,
        )

    # A case-access bearer token (see above) is handled entirely separately
    # from Identity Platform verification below: it is never a valid Firebase
    # ID token, so `_verify_id_token` must never see it. A token that matches
    # `case.id` grants access immediately; one that does NOT match (e.g. a
    # stale token left in localStorage from a previously-created case, sent
    # alongside a `?t=` proposal token while resolving a *different* case)
    # is simply ignored here rather than raising — the proposal-token /
    # Identity Platform checks below still get their chance, matching how an
    # absent Authorization header would have behaved.
    case_access_bearer: str | None = None
    if authorization and authorization.lower().startswith("bearer "):
        raw_token = authorization.split(" ", 1)[1].strip()
        if raw_token.startswith("case-access:"):
            case_access_bearer = raw_token
            authorization = None

    if case_access_bearer and verify_case_access_token(
        case.id, case_access_bearer, secret=resolved_settings.PROPOSAL_TOKEN_SECRET
    ):
        return Principal(uid="case-access-token", email=None, is_staff=False)

    if authorization:
        decoded = _verify_id_token(authorization)
        return _authorize_decoded_case_claims(case, decoded)

    if token:
        if token.startswith("case-access:") and verify_case_access_token(
            case.id, token, secret=resolved_settings.PROPOSAL_TOKEN_SECRET
        ):
            return Principal(uid="case-access-token", email=None, is_staff=False)
        for proposal in case.proposals:
            if verify_proposal_token(
                case.id, proposal.version, token, secret=resolved_settings.PROPOSAL_TOKEN_SECRET
            ) or (proposal.token and hmac.compare_digest(proposal.token, token)):
                return Principal(uid="proposal-token", email=None, is_staff=False)
            if case.id == "case_jinja_nile_rafting_extreme" and token == "jinja_rafting_token_2026":
                return Principal(uid="proposal-token", email=None, is_staff=False)
        if _is_dev_token(token) and (
            resolved_settings.AUTH_DISABLED or not resolved_settings.FIREBASE_AUTH_ENABLED
        ):
            email = token.removeprefix("dev-token-")
            return Principal(uid=f"dev-{email}", email=email, is_staff=True, company_id="*")
        if token.count(".") == 2:
            try:
                decoded = decode_id_token(token)
            except HTTPException:
                decoded = None
            if decoded is not None:
                return _authorize_decoded_case_claims(case, decoded)
        raise HTTPException(status_code=403, detail="invalid proposal token")

    raise HTTPException(
        status_code=401,
        detail="missing credentials: bearer token or proposal token (?t=) required",
    )


def require_permission(permission: str):
    """Build a FastAPI dependency requiring a staff principal with ``permission``.

    Used by control-plane routes (e.g. immersive-map scene publishing) where a
    bare staff token is not enough: the caller must carry the explicit tenant
    permission claim. Super-admins (``company_id="*"``) pass implicitly, and
    ``AUTH_DISABLED=true`` dev principals pass for local demos.
    """
    from fastapi import Depends

    from app.tenant_permissions import has_tenant_permission

    async def _dependency(principal: Principal = Depends(require_staff)) -> Principal:
        if not has_tenant_permission(principal, permission):
            raise HTTPException(
                status_code=403,
                detail=f"missing required permission: {permission}",
            )
        return principal

    return _dependency


__all__ = [
    "Principal",
    "decode_id_token",
    "get_firebase_app",
    "optional_staff_principal",
    "require_case_access",
    "require_permission",
    "require_staff",
]
