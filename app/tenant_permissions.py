"""Plan-aligned tenant permission vocabulary and explicit-claim helpers."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, Literal

if TYPE_CHECKING:
    from app.auth import Principal


TenantPermission = Literal[
    "proposal:view", "proposal:edit_content", "proposal:edit_pricing", "proposal:request-approval",
    "proposal:approve", "proposal:publish", "proposal:send", "proposal:resend",
    "catalogue:curate", "catalogue:moderate", "catalogue:publish", "catalogue:curate_notices",
    "website:view", "website:edit", "website:edit_people", "website:publish",
    "website:manage_media", "website:upload_video", "staff:manage",
]

PROPOSAL_VIEW: Final = "proposal:view"
PROPOSAL_EDIT_CONTENT: Final = "proposal:edit_content"
PROPOSAL_EDIT_PRICING: Final = "proposal:edit_pricing"
PROPOSAL_REQUEST_APPROVAL: Final = "proposal:request-approval"
PROPOSAL_APPROVE: Final = "proposal:approve"
PROPOSAL_PUBLISH: Final = "proposal:publish"
PROPOSAL_SEND: Final = "proposal:send"
PROPOSAL_RESEND: Final = "proposal:resend"
CATALOGUE_CURATE: Final = "catalogue:curate"
CATALOGUE_MODERATE: Final = "catalogue:moderate"
CATALOGUE_PUBLISH: Final = "catalogue:publish"
CATALOGUE_CURATE_NOTICES: Final = "catalogue:curate_notices"
WEBSITE_VIEW: Final = "website:view"
WEBSITE_EDIT: Final = "website:edit"
WEBSITE_EDIT_PEOPLE: Final = "website:edit_people"
WEBSITE_PUBLISH: Final = "website:publish"
WEBSITE_MANAGE_MEDIA: Final = "website:manage_media"
WEBSITE_UPLOAD_VIDEO: Final = "website:upload_video"
STAFF_MANAGE: Final = "staff:manage"

TENANT_PERMISSIONS: Final[frozenset[str]] = frozenset({
    PROPOSAL_VIEW, PROPOSAL_EDIT_CONTENT, PROPOSAL_EDIT_PRICING, PROPOSAL_REQUEST_APPROVAL,
    PROPOSAL_APPROVE, PROPOSAL_PUBLISH, PROPOSAL_SEND, PROPOSAL_RESEND,
    CATALOGUE_CURATE, CATALOGUE_MODERATE, CATALOGUE_PUBLISH, CATALOGUE_CURATE_NOTICES,
    WEBSITE_VIEW, WEBSITE_EDIT, WEBSITE_EDIT_PEOPLE, WEBSITE_PUBLISH,
    WEBSITE_MANAGE_MEDIA, WEBSITE_UPLOAD_VIDEO, STAFF_MANAGE,
})


def normalize_permissions(permissions: object) -> frozenset[str]:
    """Retain only known colon-form permission claims; dot names are retired."""
    if not isinstance(permissions, (tuple, list, set, frozenset)):
        return frozenset()
    return frozenset(permission for permission in permissions if permission in TENANT_PERMISSIONS)


def require_permissions(permissions: object) -> frozenset[str]:
    """Validate a grant request rather than silently broadening or dropping it."""
    if not isinstance(permissions, (tuple, list, set, frozenset)):
        raise ValueError("permissions must be an array of plan permission IDs")
    if len(set(permissions)) != len(permissions):
        raise ValueError("permissions must not contain duplicate permission IDs")
    normalized = normalize_permissions(permissions)
    if len(normalized) != len(permissions):
        raise ValueError("permissions contains an unknown or retired permission ID")
    return normalized


def has_tenant_permission(principal: "Principal", permission: TenantPermission) -> bool:
    return principal.is_staff and (
        principal.company_id == "*" or permission in principal.permissions
    )


_WEBSITE_ADMINISTRATOR_PERMISSIONS: Final[frozenset[str]] = frozenset({
    WEBSITE_VIEW, WEBSITE_EDIT, WEBSITE_EDIT_PEOPLE, WEBSITE_PUBLISH,
    WEBSITE_MANAGE_MEDIA, WEBSITE_UPLOAD_VIDEO, STAFF_MANAGE,
    PROPOSAL_VIEW, PROPOSAL_EDIT_CONTENT, PROPOSAL_EDIT_PRICING, PROPOSAL_REQUEST_APPROVAL,
    PROPOSAL_APPROVE, PROPOSAL_PUBLISH, PROPOSAL_SEND, PROPOSAL_RESEND,
    CATALOGUE_CURATE, CATALOGUE_MODERATE, CATALOGUE_PUBLISH, CATALOGUE_CURATE_NOTICES,
})

WEBSITE_ROLE_BUNDLES: Final[dict[str, frozenset[str]]] = {
    "administrator": _WEBSITE_ADMINISTRATOR_PERMISSIONS,
    "editor": frozenset({
        WEBSITE_VIEW, WEBSITE_EDIT, WEBSITE_EDIT_PEOPLE, WEBSITE_MANAGE_MEDIA, WEBSITE_UPLOAD_VIDEO,
    }),
    "contributor": frozenset({WEBSITE_VIEW, WEBSITE_EDIT_PEOPLE}),
    "viewer": frozenset({WEBSITE_VIEW}),
}


def website_role_permissions(role: str) -> frozenset[str]:
    """Expand a fixed website role name to its full permission bundle."""
    if not isinstance(role, str):
        raise ValueError("website role must be one of administrator, editor, contributor, viewer")
    bundle = WEBSITE_ROLE_BUNDLES.get(role.strip().lower())
    if bundle is None:
        raise ValueError(f"unknown website role: {role!r}")
    return bundle


__all__ = [
    "CATALOGUE_CURATE", "CATALOGUE_CURATE_NOTICES", "CATALOGUE_MODERATE", "CATALOGUE_PUBLISH", "PROPOSAL_APPROVE",
    "PROPOSAL_EDIT_CONTENT", "PROPOSAL_EDIT_PRICING", "PROPOSAL_PUBLISH",
    "PROPOSAL_REQUEST_APPROVAL",
    "PROPOSAL_RESEND", "PROPOSAL_SEND", "PROPOSAL_VIEW", "STAFF_MANAGE",
    "TENANT_PERMISSIONS", "TenantPermission",
    "WEBSITE_EDIT", "WEBSITE_EDIT_PEOPLE", "WEBSITE_MANAGE_MEDIA", "WEBSITE_PUBLISH",
    "WEBSITE_ROLE_BUNDLES", "WEBSITE_UPLOAD_VIDEO", "WEBSITE_VIEW",
    "has_tenant_permission", "normalize_permissions", "require_permissions",
    "website_role_permissions",
]
