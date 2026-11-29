/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Staff Accounts view. Self-serve replacement for the CLI-only
 * `deployment/set_staff_claim.py` workflow: lists every staff account
 * visible to the caller from `/api/admin/staff`, with an inline invite
 * form (email + temporary password + optional display name). The
 * super-admin toggle only renders for a caller who is already a
 * super-admin (mirrors the sidebar's `isSuperAdmin`-gated "Outfitters" nav
 * item) — a company-scoped caller cannot self-escalate, and the backend
 * 403s the attempt anyway if the toggle were somehow submitted. There is
 * no edit/remove route on the backend yet — accounts are created, not
 * renamed or disabled, from this screen.
 */

import { useCallback, useEffect, useState } from "react";

import { createStaff, fetchStaff, type StaffMember } from "../api";

interface DraftState {
  email: string;
  password: string;
  display_name: string;
  is_super_admin: boolean;
  company_id: string;
}

function emptyDraft(): DraftState {
  return { email: "", password: "", display_name: "", is_super_admin: false, company_id: "" };
}

interface StaffListProps {
  /** Whether the signed-in caller is a super-admin — gates the
   *  super-admin toggle and the explicit outfitter-id override field. */
  isSuperAdmin: boolean;
}

function tierLabel(member: StaffMember): string {
  if (member.is_super_admin) return "Super admin";
  if (!member.company_id) return "Legacy (full access)";
  return "Outfitter staff";
}

export function StaffList({ isSuperAdmin }: StaffListProps) {
  const [staff, setStaff] = useState<StaffMember[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState<DraftState>(emptyDraft());
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setStaff(await fetchStaff());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load staff accounts");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  function update<K extends keyof DraftState>(key: K, value: DraftState[K]) {
    setDraft((d) => ({ ...d, [key]: value }));
  }

  async function handleInvite() {
    if (!draft.email.trim() || !draft.password.trim()) {
      setError("Email and a temporary password are both required.");
      return;
    }
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const created = await createStaff({
        email: draft.email.trim(),
        password: draft.password,
        display_name: draft.display_name.trim() || undefined,
        is_super_admin: isSuperAdmin ? draft.is_super_admin : false,
        company_id:
          isSuperAdmin && draft.company_id.trim() ? draft.company_id.trim() : undefined,
      });
      setNotice(
        `${created.email} was created${
          created.is_super_admin ? " as a super admin" : ""
        }. Share the temporary password with them directly — it is not emailed automatically.`,
      );
      setDraft(emptyDraft());
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create staff account");
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <div className="section-header">
        <div className="section-header-meta">
          <span className="section-count">
            {staff.length} {staff.length === 1 ? "staff account" : "staff accounts"}
          </span>
        </div>
      </div>

      <p className="admin-form-hint" style={{ marginBottom: 16 }}>
        Staff accounts sign into this admin portal (and the ops portal). Outfitter staff can only
        see their own company's cases and settings; a super admin can see and manage every
        outfitter. This replaces the old command-line invite script.
      </p>

      {error && <div className="error-banner">{error}</div>}
      {notice && <div className="admin-empty wanderlust-card">{notice}</div>}

      {loading ? (
        <div className="loading">Loading staff accounts…</div>
      ) : staff.length === 0 ? (
        <div className="admin-empty wanderlust-card">
          <p>No staff accounts found yet. Invite one below.</p>
        </div>
      ) : (
        <div className="discounts-table-wrap" data-component-id="staff-list">
          <table className="discounts-table">
            <thead>
              <tr>
                <th>Email</th>
                <th>Name</th>
                <th>Access</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {staff.map((member) => (
                <tr key={member.uid} data-component-id={`staff-row-${member.uid}`}>
                  <td>{member.email}</td>
                  <td>{member.display_name || "—"}</td>
                  <td>{tierLabel(member)}</td>
                  <td>
                    <span
                      className={`status-dot ${member.disabled ? "archived" : "active"}`}
                      title={member.disabled ? "Disabled" : "Active"}
                    />{" "}
                    {member.disabled ? "Disabled" : "Active"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <section className="admin-form-card" style={{ marginTop: 16 }}>
        <h3 className="admin-form-card-title">Invite staff account</h3>
        <div className="admin-form-row">
          <div className="admin-form-group">
            <label>Email</label>
            <input
              className="admin-form-input"
              type="email"
              value={draft.email}
              onChange={(e) => update("email", e.target.value)}
              placeholder="staffer@example.com"
              data-component-id="inp-staff-email"
            />
          </div>
          <div className="admin-form-group">
            <label>Temporary password</label>
            <input
              className="admin-form-input"
              type="password"
              value={draft.password}
              onChange={(e) => update("password", e.target.value)}
              placeholder="At least 8 characters"
              data-component-id="inp-staff-password"
            />
          </div>
        </div>
        <div className="admin-form-row">
          <div className="admin-form-group">
            <label>Display name (optional)</label>
            <input
              className="admin-form-input"
              type="text"
              value={draft.display_name}
              onChange={(e) => update("display_name", e.target.value)}
              data-component-id="inp-staff-display-name"
            />
          </div>
          {isSuperAdmin && (
            <div className="admin-form-group">
              <label>Outfitter id (optional — super admin only)</label>
              <input
                className="admin-form-input"
                type="text"
                value={draft.company_id}
                onChange={(e) => update("company_id", e.target.value)}
                placeholder="Leave blank for the platform default outfitter"
                data-component-id="inp-staff-company-id"
              />
            </div>
          )}
        </div>
        {isSuperAdmin && (
          <div className="admin-form-row">
            <label className="extra-required">
              <input
                type="checkbox"
                checked={draft.is_super_admin}
                onChange={(e) => update("is_super_admin", e.target.checked)}
                data-component-id="chk-staff-super-admin"
              />
              Grant super admin access (full access to every outfitter)
            </label>
          </div>
        )}
        <div className="modal-actions" style={{ marginTop: 8 }}>
          <button
            className="admin-btn-primary"
            onClick={handleInvite}
            disabled={saving || !draft.email.trim() || !draft.password.trim()}
            data-component-id="btn-staff-invite"
          >
            {saving ? "Creating…" : "+ Invite staff account"}
          </button>
        </div>
      </section>
    </>
  );
}
