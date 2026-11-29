#!/usr/bin/env python3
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
"""Grant (or revoke) the `role=staff` Identity Platform custom claim.

`app/auth.py::require_staff` checks for this claim on the verified ID token
to gate ops-portal-only routes. Run this once per staff member after they
have signed up (email+password or Google sign-in) via the ops portal.

Usage:
    uv run python deployment/set_staff_claim.py \
        --email ops@yourcompany.com --project my-gcp-project
    uv run python deployment/set_staff_claim.py \
        --email ops@yourcompany.com --project my-gcp-project --revoke

Requires Application Default Credentials with permission to administer the
Identity Platform / Firebase Auth project (e.g. `roles/firebaseauth.admin`),
e.g. via `gcloud auth application-default login`.
"""

from __future__ import annotations

import argparse
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", required=True, help="Email address of the user to update.")
    parser.add_argument(
        "--project", required=True, help="GCP project ID hosting the Identity Platform tenant."
    )
    parser.add_argument(
        "--revoke",
        action="store_true",
        help="Remove the staff claim instead of granting it.",
    )
    parser.add_argument(
        "--website-role",
        choices=["administrator", "editor", "contributor", "viewer"],
        help="Grant a fixed website permission bundle (folded into `permissions`).",
    )
    args = parser.parse_args()

    from app.tenant_permissions import website_role_permissions

    import firebase_admin
    from firebase_admin import auth as firebase_auth
    from firebase_admin import credentials

    try:
        firebase_admin.get_app()
    except ValueError:
        firebase_admin.initialize_app(
            credentials.ApplicationDefault(),
            options={"projectId": args.project},
        )

    try:
        user = firebase_auth.get_user_by_email(args.email)
    except firebase_auth.UserNotFoundError:
        print(f"ERROR: no Identity Platform user found for {args.email}", file=sys.stderr)
        return 1

    existing_claims = dict(user.custom_claims or {})
    if args.revoke:
        existing_claims.pop("role", None)
        permissions = existing_claims.get("permissions")
        if isinstance(permissions, list):
            existing_claims["permissions"] = [
                permission for permission in permissions if not permission.startswith("website:")
            ]
            if not existing_claims["permissions"]:
                existing_claims.pop("permissions", None)
        firebase_auth.set_custom_user_claims(user.uid, existing_claims or None)
        print(f"Revoked staff role from {args.email} (uid={user.uid}).")
    else:
        existing_claims["role"] = "staff"
        if args.website_role:
            bundle = website_role_permissions(args.website_role)
            existing = {p for p in existing_claims.get("permissions", []) if isinstance(p, str)}
            existing_claims["permissions"] = sorted(existing | set(bundle))
        firebase_auth.set_custom_user_claims(user.uid, existing_claims)
        granted = f" (website_role={args.website_role})" if args.website_role else ""
        print(f"Granted staff role to {args.email} (uid={user.uid}){granted}.")

    print("Note: the user must sign out/in (or force-refresh their ID token) for the")
    print("updated custom claim to take effect — Identity Platform caches claims in")
    print("existing ID tokens until they expire (default: 1 hour).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
