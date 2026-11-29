/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Ops-portal sign-in screen. One-click, industry-standard Identity Platform
 * email + password sign-in (mirrors the admin-portal's Login component)
 * instead of the old two-form "paste a dev token / paste an ID token"
 * screen — pasting a manually-curled ID token was a real UX gap once the
 * backend runs with AUTH_DISABLED=false (production).
 *
 * When `VITE_FIREBASE_API_KEY` is configured, email + password is exchanged
 * against `accounts:signInWithPassword` for a real ID token, then confirmed
 * via `POST /api/auth/session` and stored. In local dev (`AUTH_DISABLED=true`,
 * no API key baked in) the same form falls back to the dev-token exchange so
 * the portal is still exercisable without a live Identity Platform project.
 */

import { useState } from "react";

import {
  devAuthSession,
  idTokenAuthSession,
  isFirebaseConfigured,
  setSession,
  signInWithPassword,
} from "../api";

interface LoginProps {
  authDisabledHint: boolean;
  onLoggedIn: () => void;
}

export function Login({ authDisabledHint, onLoggedIn }: LoginProps) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Dev fallback: no Firebase API key baked into this build means local dev
  // with AUTH_DISABLED=true — the password is not sent anywhere and the
  // email is used as the dev token, same as before.
  const devMode = !isFirebaseConfigured();

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      let token: string;
      let resolvedEmail: string | null;
      if (devMode) {
        const result = await devAuthSession(email);
        token = `dev-token-${email}`;
        resolvedEmail = result.email ?? email;
      } else {
        const idToken = await signInWithPassword(email, password);
        const result = await idTokenAuthSession(idToken);
        token = idToken;
        resolvedEmail = result.email ?? email;
      }
      setSession(token, resolvedEmail);
      onLoggedIn();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login-screen">
      <div className="login-card">
        <h2>Sales &amp; Ops Portal</h2>
        <div className="sub">Staff sign-in required for pipeline, escalations and overrides.</div>

        <form onSubmit={handleLogin} data-component-id="form-ops-login">
          <label htmlFor="ops-email">Email</label>
          <input
            id="ops-email"
            type="email"
            value={email}
            placeholder="you@outfitter.com"
            onChange={(e) => setEmail(e.target.value)}
            autoComplete="username"
            required
            data-component-id="input-ops-email"
          />

          <label htmlFor="ops-password">Password</label>
          <input
            id="ops-password"
            type="password"
            value={password}
            placeholder={devMode ? "any password (dev mode)" : "••••••••"}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password"
            required
            data-component-id="input-ops-password"
          />

          <button
            className="btn primary"
            type="submit"
            disabled={busy || !email}
            data-component-id="btn-ops-login"
          >
            {busy ? "Signing in…" : "Sign in"}
          </button>
        </form>

        {devMode && authDisabledHint && (
          <div className="login-hint">
            Dev mode — no Firebase API key configured. Any password is accepted; the email is
            used as the dev token.
          </div>
        )}

        {error && <div className="login-error">{error}</div>}
      </div>
    </div>
  );
}
