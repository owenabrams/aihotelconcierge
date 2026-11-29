/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 */

export function Forbidden({ onSignOut }: { onSignOut: () => void }) {
  return (
    <div className="forbidden">
      <h2>403 — Staff access required</h2>
      <p>
        Your credentials do not grant staff access to the ops portal. Sign in with a staff
        account, or ask an admin to grant the <code>role=staff</code> custom claim.
      </p>
      <button className="btn" onClick={onSignOut} data-component-id="btn-forbidden-signout">
        Sign out and try again
      </button>
    </div>
  );
}
