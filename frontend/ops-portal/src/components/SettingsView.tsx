/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 */

import { useEffect, useState } from "react";
import {
  fetchAdminIntegrations,
  updateAdminIntegrations,
  type AdminIntegrationsResponse,
  type IntegrationsUpdatePayload,
} from "../api";

interface SettingsViewProps {
  onBack?: () => void;
}

export function SettingsView({ onBack }: SettingsViewProps) {
  const [data, setData] = useState<AdminIntegrationsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saveMessage, setSaveMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // Form inputs
  const [googleMapsKey, setGoogleMapsKey] = useState("");
  const [mapboxToken, setMapboxToken] = useState("");
  const [cesiumIonToken, setCesiumIonToken] = useState("");
  const [stripeKey, setStripeKey] = useState("");
  const [stripeWebhookSecret, setStripeWebhookSecret] = useState("");
  const [emailProvider, setEmailProvider] = useState("resend");
  const [resendApiKey, setResendApiKey] = useState("");
  const [resendFromEmail, setResendFromEmail] = useState("");
  const [salespersonEmail, setSalespersonEmail] = useState("");
  const [sendgridKey, setSendgridKey] = useState("");
  const [jevApiKey, setJevApiKey] = useState("");
  const [sage2ApiKey, setSage2ApiKey] = useState("");
  const [otaImapHost, setOtaImapHost] = useState("");
  const [otaImapPort, setOtaImapPort] = useState("993");
  const [otaImapUser, setOtaImapUser] = useState("");
  const [otaImapPassword, setOtaImapPassword] = useState("");
  const [otaImapFolder, setOtaImapFolder] = useState("INBOX");
  const [otaWebhookSecret, setOtaWebhookSecret] = useState("");
  const [modelFast, setModelFast] = useState("gemini-2.5-flash");
  const [modelReasoning, setModelReasoning] = useState("gemini-2.5-pro");

  useEffect(() => {
    loadSettings();
  }, []);

  async function loadSettings() {
    try {
      setLoading(true);
      const res = await fetchAdminIntegrations();
      setData(res);
      setGoogleMapsKey(res.google_maps.key || "");
      setMapboxToken(res.mapbox.token || "");
      setCesiumIonToken(res.cesium_ion.token || "");
      setStripeKey(res.stripe.api_key || "");
      setStripeWebhookSecret(res.stripe.webhook_configured ? "••••••••••••••••" : "");
      setEmailProvider(res.email_delivery?.provider || "resend");
      setResendApiKey(res.resend?.api_key || "");
      setResendFromEmail(res.resend?.from_email || "Big Ten Safaris <concierge@bigtensafaris.com>");
      setSalespersonEmail(res.resend?.salesperson_email || res.email_delivery?.salesperson_email || "safaris@bigten.co");
      setSendgridKey(res.sendgrid?.api_key || "");
      setJevApiKey(res.jev_classifier?.api_key || "");
      setSage2ApiKey(res.sage2_classifier?.api_key || "");
      setOtaImapHost(res.ota_email_ingestion?.imap_host || "");
      setOtaImapPort(String(res.ota_email_ingestion?.imap_port ?? 993));
      setOtaImapUser(res.ota_email_ingestion?.imap_user || "");
      setOtaImapPassword(res.ota_email_ingestion?.imap_password || "");
      setOtaImapFolder(res.ota_email_ingestion?.imap_folder || "INBOX");
      setOtaWebhookSecret(res.ota_email_ingestion?.webhook_secret || "");
      setModelFast(res.ai_models.agent_model_fast || "gemini-2.5-flash");
      setModelReasoning(res.ai_models.agent_model_reasoning || "gemini-2.5-pro");
      setErrorMessage(null);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Failed to load integrations");
    } finally {
      setLoading(false);
    }
  }

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setSaveMessage(null);
    setErrorMessage(null);

    const payload: IntegrationsUpdatePayload = {
      google_maps_api_key: googleMapsKey,
      mapbox_access_token: mapboxToken,
      cesium_ion_access_token: cesiumIonToken,
      stripe_api_key: stripeKey,
      stripe_webhook_secret: stripeWebhookSecret,
      email_provider: emailProvider,
      resend_api_key: resendApiKey,
      resend_from_email: resendFromEmail,
      salesperson_email: salespersonEmail,
      sendgrid_api_key: sendgridKey,
      jev_api_key: jevApiKey,
      sage2_api_key: sage2ApiKey,
      ota_imap_host: otaImapHost,
      ota_imap_port: otaImapPort,
      ota_imap_user: otaImapUser,
      ota_imap_password: otaImapPassword,
      ota_imap_folder: otaImapFolder,
      ota_inbound_webhook_secret: otaWebhookSecret,
      agent_model_fast: modelFast,
      agent_model_reasoning: modelReasoning,
    };

    try {
      const res = await updateAdminIntegrations(payload);
      setSaveMessage(res.message);
      await loadSettings();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Failed to save integrations");
    } finally {
      setSaving(false);
    }
  }

  if (loading) {
    return (
      <div style={{ padding: "3rem", color: "#666" }}>
        <p>Loading system settings and active credentials...</p>
      </div>
    );
  }

  return (
    <div style={{ padding: "2rem 2.5rem", maxWidth: "980px", margin: "0 auto", color: "#1c1917" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "2rem" }}>
        <div>
          <h2 style={{ fontSize: "1.75rem", fontWeight: 600, margin: "0 0 0.4rem 0", color: "#1c1917" }}>
            Platform Settings & Integrations
          </h2>
          <p style={{ margin: 0, color: "#78716c", fontSize: "0.95rem" }}>
            Centralized credential management for maps, satellite imagery, payment processors, and AI models.
          </p>
        </div>
        {onBack && (
          <button
            type="button"
            onClick={onBack}
            style={{
              padding: "0.5rem 1rem",
              background: "#f5f5f4",
              border: "1px solid #e7e5e4",
              borderRadius: "8px",
              cursor: "pointer",
              fontWeight: 500,
            }}
          >
            ← Back to Pipeline
          </button>
        )}
      </div>

      {saveMessage && (
        <div
          style={{
            padding: "1rem 1.25rem",
            background: "#f0fdf4",
            border: "1px solid #bbf7d0",
            color: "#166534",
            borderRadius: "10px",
            marginBottom: "1.5rem",
            fontSize: "0.95rem",
            display: "flex",
            alignItems: "center",
            gap: "0.5rem",
          }}
        >
          <span>✓</span>
          <span>{saveMessage}</span>
        </div>
      )}

      {errorMessage && (
        <div
          style={{
            padding: "1rem 1.25rem",
            background: "#fef2f2",
            border: "1px solid #fecaca",
            color: "#991b1b",
            borderRadius: "10px",
            marginBottom: "1.5rem",
            fontSize: "0.95rem",
          }}
        >
          <span>⚠ {errorMessage}</span>
        </div>
      )}

      <form onSubmit={handleSave}>
        {/* SECTION 1: MAPS & 3D TERRAIN */}
        <div
          style={{
            background: "#ffffff",
            border: "1px solid #e7e5e4",
            borderRadius: "12px",
            padding: "1.5rem 1.75rem",
            marginBottom: "1.75rem",
            boxShadow: "0 1px 3px rgba(0,0,0,0.04)",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: "1.25rem" }}>
            <div>
              <h3 style={{ margin: "0 0 0.25rem 0", fontSize: "1.15rem", fontWeight: 600 }}>
                🌍 3D Globe & Map Services
              </h3>
              <span style={{ fontSize: "0.85rem", color: "#78716c" }}>
                Powers the 3D Safari Globe, terrain flyovers, and 2D mobile field maps.
              </span>
            </div>
          </div>

          <div style={{ display: "grid", gap: "1.25rem" }}>
            {/* Google Maps API Key */}
            <div>
              <div style={{ display: "flex", justifyContent: "space-between", marginBottom: "0.35rem" }}>
                <label style={{ fontSize: "0.9rem", fontWeight: 600, color: "#292524" }}>
                  Google Maps API Key (Maps Grounding Lite & 3D)
                </label>
                <span
                  style={{
                    fontSize: "0.75rem",
                    fontWeight: 600,
                    padding: "2px 8px",
                    borderRadius: "12px",
                    background: data?.google_maps.configured ? "#dcfce7" : "#fef3c7",
                    color: data?.google_maps.configured ? "#166534" : "#92400e",
                  }}
                >
                  {data?.google_maps.configured ? "● Active" : "○ Unconfigured"}
                </span>
              </div>
              <input
                type="text"
                value={googleMapsKey}
                onChange={(e) => setGoogleMapsKey(e.target.value)}
                placeholder="AIzaSy..."
                style={{
                  width: "100%",
                  padding: "0.65rem 0.85rem",
                  border: "1px solid #d6d3d1",
                  borderRadius: "8px",
                  fontSize: "0.9rem",
                  fontFamily: "monospace",
                  background: "#fafaf9",
                }}
              />
              <div style={{ fontSize: "0.78rem", color: "#a8a29e", marginTop: "0.25rem" }}>
                Restricted to Maps Grounding Lite and Google Photorealistic 3D Tiles.
              </div>
            </div>

            {/* Cesium Ion Access Token */}
            <div>
              <div style={{ display: "flex", justifyContent: "space-between", marginBottom: "0.35rem" }}>
                <label style={{ fontSize: "0.9rem", fontWeight: 600, color: "#292524" }}>
                  Cesium ion Access Token (3D World Terrain & Bing Aerial)
                </label>
                <span
                  style={{
                    fontSize: "0.75rem",
                    fontWeight: 600,
                    padding: "2px 8px",
                    borderRadius: "12px",
                    background: data?.cesium_ion.configured ? "#dcfce7" : "#fef3c7",
                    color: data?.cesium_ion.configured ? "#166534" : "#92400e",
                  }}
                >
                  {data?.cesium_ion.configured ? "● Active" : "○ Unconfigured"}
                </span>
              </div>
              <input
                type="text"
                value={cesiumIonToken}
                onChange={(e) => setCesiumIonToken(e.target.value)}
                placeholder="eyJhbGciOiJIUz..."
                style={{
                  width: "100%",
                  padding: "0.65rem 0.85rem",
                  border: "1px solid #d6d3d1",
                  borderRadius: "8px",
                  fontSize: "0.9rem",
                  fontFamily: "monospace",
                  background: "#fafaf9",
                }}
              />
              <div style={{ fontSize: "0.78rem", color: "#a8a29e", marginTop: "0.25rem" }}>
                Provides global high-res 3D terrain elevation and Bing Aerial imagery without missing tiles.
              </div>
            </div>

            {/* Mapbox Token */}
            <div>
              <div style={{ display: "flex", justifyContent: "space-between", marginBottom: "0.35rem" }}>
                <label style={{ fontSize: "0.9rem", fontWeight: 600, color: "#292524" }}>
                  Mapbox Access Token (2D Vector, Outdoors & Satellite)
                </label>
                <span
                  style={{
                    fontSize: "0.75rem",
                    fontWeight: 600,
                    padding: "2px 8px",
                    borderRadius: "12px",
                    background: data?.mapbox.configured ? "#dcfce7" : "#fef3c7",
                    color: data?.mapbox.configured ? "#166534" : "#92400e",
                  }}
                >
                  {data?.mapbox.configured ? "● Active" : "○ Unconfigured"}
                </span>
              </div>
              <input
                type="text"
                value={mapboxToken}
                onChange={(e) => setMapboxToken(e.target.value)}
                placeholder="pk.eyJ1..."
                style={{
                  width: "100%",
                  padding: "0.65rem 0.85rem",
                  border: "1px solid #d6d3d1",
                  borderRadius: "8px",
                  fontSize: "0.9rem",
                  fontFamily: "monospace",
                  background: "#fafaf9",
                }}
              />
              <div style={{ fontSize: "0.78rem", color: "#a8a29e", marginTop: "0.25rem" }}>
                Used for offline caching, mobile track replay, and high-contrast savanna topo maps.
              </div>
            </div>
          </div>
        </div>

        {/* SECTION 2: PAYMENTS */}
        <div
          style={{
            background: "#ffffff",
            border: "1px solid #e7e5e4",
            borderRadius: "12px",
            padding: "1.5rem 1.75rem",
            marginBottom: "1.75rem",
            boxShadow: "0 1px 3px rgba(0,0,0,0.04)",
          }}
        >
          <div style={{ marginBottom: "1.25rem" }}>
            <h3 style={{ margin: "0 0 0.25rem 0", fontSize: "1.15rem", fontWeight: 600 }}>
              💳 Payment Processing (Stripe)
            </h3>
            <span style={{ fontSize: "0.85rem", color: "#78716c" }}>
              Enables client deposit checkouts and instant booking gate clearance.
            </span>
          </div>

          <div style={{ display: "grid", gap: "1.25rem" }}>
            <div>
              <label style={{ display: "block", fontSize: "0.9rem", fontWeight: 600, color: "#292524", marginBottom: "0.35rem" }}>
                Stripe Secret Key
              </label>
              <input
                type="password"
                value={stripeKey}
                onChange={(e) => setStripeKey(e.target.value)}
                placeholder="sk_live_... or sk_test_..."
                style={{
                  width: "100%",
                  padding: "0.65rem 0.85rem",
                  border: "1px solid #d6d3d1",
                  borderRadius: "8px",
                  fontSize: "0.9rem",
                  fontFamily: "monospace",
                  background: "#fafaf9",
                }}
              />
            </div>
            <div>
              <label style={{ display: "block", fontSize: "0.9rem", fontWeight: 600, color: "#292524", marginBottom: "0.35rem" }}>
                Stripe Webhook Signing Secret
              </label>
              <input
                type="password"
                value={stripeWebhookSecret}
                onChange={(e) => setStripeWebhookSecret(e.target.value)}
                placeholder="whsec_..."
                style={{
                  width: "100%",
                  padding: "0.65rem 0.85rem",
                  border: "1px solid #d6d3d1",
                  borderRadius: "8px",
                  fontSize: "0.9rem",
                  fontFamily: "monospace",
                  background: "#fafaf9",
                }}
              />
            </div>
          </div>
        </div>

        {/* SECTION 3: RESEND TRANSACTIONAL EMAIL & NOTIFICATIONS */}
        <div
          style={{
            background: "#ffffff",
            border: "1px solid #e7e5e4",
            borderRadius: "12px",
            padding: "1.5rem 1.75rem",
            marginBottom: "1.75rem",
            boxShadow: "0 1px 3px rgba(0,0,0,0.04)",
          }}
        >
          <div style={{ marginBottom: "1.25rem" }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <h3 style={{ margin: "0 0 0.25rem 0", fontSize: "1.15rem", fontWeight: 600 }}>
                ✉️ Resend Transactional Email & Messaging
              </h3>
              <span
                style={{
                  fontSize: "0.75rem",
                  fontWeight: 600,
                  padding: "2px 8px",
                  borderRadius: "12px",
                  background: data?.resend?.configured ? "#dcfce7" : "#fef3c7",
                  color: data?.resend?.configured ? "#166534" : "#92400e",
                }}
              >
                {data?.resend?.configured ? "● Resend Ready" : "○ Unconfigured"}
              </span>
            </div>
            <span style={{ fontSize: "0.85rem", color: "#78716c" }}>
              Powers automated safari proposals, payment receipts, concierge magic links, and salesperson alerts.
            </span>
          </div>

          <div style={{ display: "grid", gap: "1.25rem" }}>
            {/* Active Provider Selector */}
            <div>
              <label style={{ display: "block", fontSize: "0.9rem", fontWeight: 600, color: "#292524", marginBottom: "0.35rem" }}>
                Active Email Dispatch Provider
              </label>
              <select
                value={emailProvider}
                onChange={(e) => setEmailProvider(e.target.value)}
                style={{
                  width: "100%",
                  padding: "0.65rem 0.85rem",
                  border: "1px solid #d6d3d1",
                  borderRadius: "8px",
                  fontSize: "0.9rem",
                  background: "#fafaf9",
                }}
              >
                <option value="resend">Resend (Primary Modern Email API — Recommended)</option>
                <option value="sendgrid">SendGrid (Legacy API)</option>
                <option value="console">Console Mock / Sandbox (Logs to server stdout)</option>
              </select>
              <div style={{ fontSize: "0.78rem", color: "#a8a29e", marginTop: "0.25rem" }}>
                Current live provider: <strong>{data?.email_delivery?.provider || "resend"}</strong>
              </div>
            </div>

            {/* Resend API Key */}
            <div>
              <label style={{ display: "block", fontSize: "0.9rem", fontWeight: 600, color: "#292524", marginBottom: "0.35rem" }}>
                Resend API Key
              </label>
              <input
                type="password"
                value={resendApiKey}
                onChange={(e) => setResendApiKey(e.target.value)}
                placeholder="re_..."
                style={{
                  width: "100%",
                  padding: "0.65rem 0.85rem",
                  border: "1px solid #d6d3d1",
                  borderRadius: "8px",
                  fontSize: "0.9rem",
                  fontFamily: "monospace",
                  background: "#fafaf9",
                }}
              />
              <div style={{ fontSize: "0.78rem", color: "#a8a29e", marginTop: "0.25rem" }}>
                Generated from your Resend Dashboard (resend.com/api-keys).
              </div>
            </div>

            {/* Resend Sender & Salesperson Email in 2 columns */}
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "1rem" }}>
              <div>
                <label style={{ display: "block", fontSize: "0.9rem", fontWeight: 600, color: "#292524", marginBottom: "0.35rem" }}>
                  Verified Sender Address (From)
                </label>
                <input
                  type="text"
                  value={resendFromEmail}
                  onChange={(e) => setResendFromEmail(e.target.value)}
                  placeholder="Big Ten Safaris <concierge@yourdomain.com>"
                  style={{
                    width: "100%",
                    padding: "0.65rem 0.85rem",
                    border: "1px solid #d6d3d1",
                    borderRadius: "8px",
                    fontSize: "0.9rem",
                    background: "#fafaf9",
                  }}
                />
                <div style={{ fontSize: "0.78rem", color: "#a8a29e", marginTop: "0.25rem" }}>
                  Must match a verified domain in Resend.
                </div>
              </div>

              <div>
                <label style={{ display: "block", fontSize: "0.9rem", fontWeight: 600, color: "#292524", marginBottom: "0.35rem" }}>
                  Sales & Operations Escalation Email
                </label>
                <input
                  type="email"
                  value={salespersonEmail}
                  onChange={(e) => setSalespersonEmail(e.target.value)}
                  placeholder="safaris@bigten.co"
                  style={{
                    width: "100%",
                    padding: "0.65rem 0.85rem",
                    border: "1px solid #d6d3d1",
                    borderRadius: "8px",
                    fontSize: "0.9rem",
                    background: "#fafaf9",
                  }}
                />
                <div style={{ fontSize: "0.78rem", color: "#a8a29e", marginTop: "0.25rem" }}>
                  Receives notification alerts when clients request custom proposals or need sales intervention.
                </div>
              </div>
            </div>

            {/* SendGrid backup */}
            <div>
              <label style={{ display: "block", fontSize: "0.9rem", fontWeight: 600, color: "#292524", marginBottom: "0.35rem" }}>
                SendGrid API Key (Optional Backup)
              </label>
              <input
                type="password"
                value={sendgridKey}
                onChange={(e) => setSendgridKey(e.target.value)}
                placeholder="SG...."
                style={{
                  width: "100%",
                  padding: "0.65rem 0.85rem",
                  border: "1px solid #d6d3d1",
                  borderRadius: "8px",
                  fontSize: "0.9rem",
                  fontFamily: "monospace",
                  background: "#fafaf9",
                }}
              />
            </div>
          </div>
        </div>

        {/* SECTION 3B: OTA EMAIL HOST & CPANEL INGESTION BRIDGE (IMAP + WEBHOOK) */}
        <div
          style={{
            background: "#ffffff",
            border: "1px solid #e7e5e4",
            borderRadius: "12px",
            padding: "1.5rem 1.75rem",
            marginBottom: "1.75rem",
            boxShadow: "0 1px 3px rgba(0,0,0,0.04)",
          }}
        >
          <div style={{ marginBottom: "1.25rem" }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <h3 style={{ margin: "0 0 0.25rem 0", fontSize: "1.15rem", fontWeight: 600 }}>
                🏨 OTA Email Host &amp; cPanel Ingestion Bridge (IMAP + Webhook)
              </h3>
              <span
                style={{
                  fontSize: "0.75rem",
                  fontWeight: 600,
                  padding: "2px 8px",
                  borderRadius: "12px",
                  background: data?.ota_email_ingestion?.configured ? "#dcfce7" : "#fef3c7",
                  color: data?.ota_email_ingestion?.configured ? "#166534" : "#92400e",
                }}
              >
                {data?.ota_email_ingestion?.configured ? "● Mailbox Connected" : "○ Awaiting Host Credentials"}
              </span>
            </div>
            <span style={{ fontSize: "0.85rem", color: "#78716c" }}>
              Intercepts Booking.com, Expedia, Agoda, and SafariBookings emails (Confirmed, Modified, Cancelled, Card Declined/Failed, and Guest Inquiries) via cPanel/Dovecot IMAP or Inbound Webhook.
            </span>
          </div>

          <div style={{ display: "grid", gap: "1.25rem" }}>
            <div style={{ display: "grid", gridTemplateColumns: "2fr 1fr 1fr", gap: "1rem" }}>
              <div>
                <label style={{ display: "block", fontSize: "0.9rem", fontWeight: 600, color: "#292524", marginBottom: "0.35rem" }}>
                  IMAP Server Host (`OTA_IMAP_HOST`)
                </label>
                <input
                  type="text"
                  value={otaImapHost}
                  onChange={(e) => setOtaImapHost(e.target.value)}
                  placeholder="mail.khotels.ug or imap.gmail.com"
                  style={{
                    width: "100%",
                    padding: "0.65rem 0.85rem",
                    border: "1px solid #d6d3d1",
                    borderRadius: "8px",
                    fontSize: "0.9rem",
                    fontFamily: "monospace",
                    background: "#fafaf9",
                  }}
                />
              </div>
              <div>
                <label style={{ display: "block", fontSize: "0.9rem", fontWeight: 600, color: "#292524", marginBottom: "0.35rem" }}>
                  SSL Port (`OTA_IMAP_PORT`)
                </label>
                <input
                  type="number"
                  value={otaImapPort}
                  onChange={(e) => setOtaImapPort(e.target.value)}
                  placeholder="993"
                  style={{
                    width: "100%",
                    padding: "0.65rem 0.85rem",
                    border: "1px solid #d6d3d1",
                    borderRadius: "8px",
                    fontSize: "0.9rem",
                    fontFamily: "monospace",
                    background: "#fafaf9",
                  }}
                />
              </div>
              <div>
                <label style={{ display: "block", fontSize: "0.9rem", fontWeight: 600, color: "#292524", marginBottom: "0.35rem" }}>
                  Mailbox Folder (`OTA_IMAP_FOLDER`)
                </label>
                <input
                  type="text"
                  value={otaImapFolder}
                  onChange={(e) => setOtaImapFolder(e.target.value)}
                  placeholder="INBOX"
                  style={{
                    width: "100%",
                    padding: "0.65rem 0.85rem",
                    border: "1px solid #d6d3d1",
                    borderRadius: "8px",
                    fontSize: "0.9rem",
                    fontFamily: "monospace",
                    background: "#fafaf9",
                  }}
                />
              </div>
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "1rem" }}>
              <div>
                <label style={{ display: "block", fontSize: "0.9rem", fontWeight: 600, color: "#292524", marginBottom: "0.35rem" }}>
                  Reservations Mailbox Address (`OTA_IMAP_USER`)
                </label>
                <input
                  type="text"
                  value={otaImapUser}
                  onChange={(e) => setOtaImapUser(e.target.value)}
                  placeholder="reservations@khotels.ug"
                  style={{
                    width: "100%",
                    padding: "0.65rem 0.85rem",
                    border: "1px solid #d6d3d1",
                    borderRadius: "8px",
                    fontSize: "0.9rem",
                    background: "#fafaf9",
                  }}
                />
              </div>
              <div>
                <label style={{ display: "block", fontSize: "0.9rem", fontWeight: 600, color: "#292524", marginBottom: "0.35rem" }}>
                  Mailbox / App Password (`OTA_IMAP_PASSWORD`)
                </label>
                <input
                  type="password"
                  value={otaImapPassword}
                  onChange={(e) => setOtaImapPassword(e.target.value)}
                  placeholder="cPanel Webmail or Workspace App Password"
                  style={{
                    width: "100%",
                    padding: "0.65rem 0.85rem",
                    border: "1px solid #d6d3d1",
                    borderRadius: "8px",
                    fontSize: "0.9rem",
                    fontFamily: "monospace",
                    background: "#fafaf9",
                  }}
                />
              </div>
            </div>

            <div>
              <label style={{ display: "block", fontSize: "0.9rem", fontWeight: 600, color: "#292524", marginBottom: "0.35rem" }}>
                Inbound Webhook Secret (`OTA_INBOUND_WEBHOOK_SECRET` — Optional for Resend / cPanel Forwarder Pipe)
              </label>
              <input
                type="password"
                value={otaWebhookSecret}
                onChange={(e) => setOtaWebhookSecret(e.target.value)}
                placeholder="whsec_ota_..."
                style={{
                  width: "100%",
                  padding: "0.65rem 0.85rem",
                  border: "1px solid #d6d3d1",
                  borderRadius: "8px",
                  fontSize: "0.9rem",
                  fontFamily: "monospace",
                  background: "#fafaf9",
                }}
              />
              <div style={{ fontSize: "0.78rem", color: "#a8a29e", marginTop: "0.25rem" }}>
                Verifies `X-OTA-Webhook-Secret` header on `POST /api/webhooks/resend/inbound`.
              </div>
            </div>
          </div>
        </div>

        {/* SECTION 4: AI REASONING & DECISION MODELS */}
        <div
          style={{
            background: "#ffffff",
            border: "1px solid #e7e5e4",
            borderRadius: "12px",
            padding: "1.5rem 1.75rem",
            marginBottom: "2rem",
            boxShadow: "0 1px 3px rgba(0,0,0,0.04)",
          }}
        >
          <div style={{ marginBottom: "1.25rem" }}>
            <h3 style={{ margin: "0 0 0.25rem 0", fontSize: "1.15rem", fontWeight: 600 }}>
              🧠 AI Agent Intelligence & Decision Models
            </h3>
            <span style={{ fontSize: "0.85rem", color: "#78716c" }}>
              Configure assigned Google Gemini models, Levanto AI Sage2 streaming decision model, and TypeSafe AI Jev System One classifier.
            </span>
          </div>

          <div style={{ display: "grid", gap: "1.25rem" }}>
            <div>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.35rem" }}>
                <label style={{ fontSize: "0.9rem", fontWeight: 600, color: "#292524" }}>
                  Levanto AI Sage2 API Key (Streaming Decision & Fast Extraction)
                </label>
                <span style={{
                  fontSize: "0.75rem",
                  fontWeight: 600,
                  padding: "0.15rem 0.5rem",
                  borderRadius: "999px",
                  background: data?.sage2_classifier?.configured ? "#ecfdf5" : "#fef3c7",
                  color: data?.sage2_classifier?.configured ? "#047857" : "#b45309",
                  border: data?.sage2_classifier?.configured ? "1px solid #a7f3d0" : "1px solid #fde68a"
                }}>
                  {data?.sage2_classifier?.configured ? "READY • ACTIVE" : "OPTIONAL • GEMINI/MOCK FALLBACK"}
                </span>
              </div>
              <input
                type="password"
                value={sage2ApiKey}
                onChange={(e) => setSage2ApiKey(e.target.value)}
                placeholder="sage2_... or lev_..."
                style={{
                  width: "100%",
                  padding: "0.65rem 0.85rem",
                  border: "1px solid #d6d3d1",
                  borderRadius: "8px",
                  fontSize: "0.9rem",
                  fontFamily: "monospace",
                  background: "#fafaf9",
                }}
              />
              <div style={{ fontSize: "0.78rem", color: "#78716c", marginTop: "0.25rem" }}>
                Real-time streaming question evaluation & structured data extraction (~150ms) for guest intent triage.
              </div>
            </div>

            <div>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.35rem" }}>
                <label style={{ fontSize: "0.9rem", fontWeight: 600, color: "#292524" }}>
                  TypeSafe AI Jev API Key (System One Triage)
                </label>
                <span style={{
                  fontSize: "0.75rem",
                  fontWeight: 600,
                  padding: "0.15rem 0.5rem",
                  borderRadius: "999px",
                  background: data?.jev_classifier?.configured ? "#ecfdf5" : "#fef3c7",
                  color: data?.jev_classifier?.configured ? "#047857" : "#b45309",
                  border: data?.jev_classifier?.configured ? "1px solid #a7f3d0" : "1px solid #fde68a"
                }}>
                  {data?.jev_classifier?.configured ? "READY • ACTIVE" : "OPTIONAL • FALLBACK"}
                </span>
              </div>
              <input
                type="password"
                value={jevApiKey}
                onChange={(e) => setJevApiKey(e.target.value)}
                placeholder="jev_..."
                style={{
                  width: "100%",
                  padding: "0.65rem 0.85rem",
                  border: "1px solid #d6d3d1",
                  borderRadius: "8px",
                  fontSize: "0.9rem",
                  fontFamily: "monospace",
                  background: "#fafaf9",
                }}
              />
              <div style={{ fontSize: "0.78rem", color: "#78716c", marginTop: "0.25rem" }}>
                Sub-millisecond intent categorization before calling heavy LLMs.
              </div>
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "1rem" }}>
              <div>
                <label style={{ display: "block", fontSize: "0.9rem", fontWeight: 600, color: "#292524", marginBottom: "0.35rem" }}>
                  Fast Agent Model (Coordinator / Booking)
                </label>
                <input
                  type="text"
                  value={modelFast}
                  onChange={(e) => setModelFast(e.target.value)}
                  placeholder="gemini-2.5-flash"
                  style={{
                    width: "100%",
                    padding: "0.65rem 0.85rem",
                    border: "1px solid #d6d3d1",
                    borderRadius: "8px",
                    fontSize: "0.9rem",
                    background: "#fafaf9",
                  }}
                />
              </div>
              <div>
                <label style={{ display: "block", fontSize: "0.9rem", fontWeight: 600, color: "#292524", marginBottom: "0.35rem" }}>
                  Reasoning Model (Inspiration & Itinerary)
                </label>
                <input
                  type="text"
                  value={modelReasoning}
                  onChange={(e) => setModelReasoning(e.target.value)}
                  placeholder="gemini-2.5-pro"
                  style={{
                    width: "100%",
                    padding: "0.65rem 0.85rem",
                    border: "1px solid #d6d3d1",
                    borderRadius: "8px",
                    fontSize: "0.9rem",
                    background: "#fafaf9",
                  }}
                />
              </div>
            </div>
          </div>
        </div>

        {/* SAVE BUTTON */}
        <div style={{ display: "flex", justifyContent: "flex-end", gap: "1rem" }}>
          <button
            type="submit"
            disabled={saving}
            style={{
              padding: "0.85rem 2rem",
              background: "#b45309",
              color: "#ffffff",
              border: "none",
              borderRadius: "8px",
              fontWeight: 600,
              fontSize: "0.95rem",
              cursor: saving ? "not-allowed" : "pointer",
              boxShadow: "0 2px 4px rgba(180,83,9,0.25)",
              opacity: saving ? 0.7 : 1,
            }}
          >
            {saving ? "Saving & Activating..." : "Save Platform Settings"}
          </button>
        </div>
      </form>
    </div>
  );
}
