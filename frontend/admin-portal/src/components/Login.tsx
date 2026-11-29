/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Admin sign-in screen. Copies the ops-portal Login component pattern (form +
 * error/busy state + `onLoggedIn` callback + session exchange) but authenticates
 * with a Firebase Identity Platform email + password instead of a pasted dev/
 * ID token.
 *
 * When `VITE_FIREBASE_API_KEY` is configured, the email/password is exchanged
 * against `accounts:signInWithPassword` for a real ID token, which is then
 * confirmed via `POST /api/auth/session` and stored under `firebase_token`. In
 * dev mode (`AUTH_DISABLED=true`, no API key) the same `POST /api/auth/session`
 * is called with the email as a `dev_token` so the full flow works without a
 * live Identity Platform project — mirroring the ops-portal dev path.
 */

import { useState } from "react";

import {
  createAuthSession,
  isFirebaseConfigured,
  setToken,
  signInWithPassword,
} from "../api";

interface LoginProps {
  onLoggedIn: () => void;
}

export function Login({ onLoggedIn }: LoginProps) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Dev fallback: no API key means AUTH_DISABLED local dev — the password is
  // not sent anywhere and the email is used as the dev token.
  const devMode = !isFirebaseConfigured();

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      let token: string;
      if (devMode) {
        await createAuthSession({ dev_token: email });
        token = `dev-token-${email}`;
      } else {
        token = await signInWithPassword(email, password);
        await createAuthSession({ id_token: token });
      }
      setToken(token);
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
        <div className="login-brand">
          <div className="login-mark" aria-hidden="true">W</div>
          <div>
            <h2>Wanderlust</h2>
            <div className="sub">Admin Console — sign in to manage your catalogue</div>
          </div>
        </div>

        <form onSubmit={handleLogin} data-component-id="form-admin-login">
          <label htmlFor="admin-email">Email</label>
          <input
            id="admin-email"
            type="email"
            value={email}
            placeholder="you@outfitter.com"
            onChange={(e) => setEmail(e.target.value)}
            autoComplete="username"
            required
            data-component-id="input-admin-email"
          />

          <label htmlFor="admin-password">Password</label>
          <input
            id="admin-password"
            type="password"
            value={password}
            placeholder={devMode ? "any password (dev mode)" : "••••••••"}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password"
            required
            data-component-id="input-admin-password"
          />

          <button
            className="btn primary"
            type="submit"
            disabled={busy || !email}
            data-component-id="btn-admin-login"
          >
            {busy ? "Signing in…" : "Sign in"}
          </button>
        </form>

        {devMode && (
          <div className="login-hint">
            Dev mode — no Firebase API key configured. Any password is accepted;
            the email is used as the dev token.
          </div>
        )}

        {error && <div className="login-error">{error}</div>}
      </div>
    </div>
  );
}
