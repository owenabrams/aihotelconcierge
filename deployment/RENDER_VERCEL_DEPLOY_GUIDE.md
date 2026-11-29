# Production Deployment Runbook: Vercel Subpath (`/aihotelconcierge`) + Isolated Render + Isolated Neon Postgres

This guide deploys the Hospitality & Safari platform live at:
- Portal Hub: `https://microsavings.vercel.app/aihotelconcierge`
- Hotel Fleet Directory & Hotels: `https://microsavings.vercel.app/aihotelconcierge/hotel`, `/aihotelconcierge/hotel/khotels`, `/aihotelconcierge/hotel/josire`
- Safari Packages & Onboarding: `https://microsavings.vercel.app/aihotelconcierge/safari`
- Ops & Admin Portals: `https://microsavings.vercel.app/aihotelconcierge/hotel/khotels/ops`, `/aihotelconcierge/ops/`, `/aihotelconcierge/admin/`

All compute, database storage, GCS buckets, and service credentials remain **100% isolated** from your existing Savings ASIN application and Neon database.

---

## 1. Create a Brand-New Neon Postgres Project (Zero Mixing)

1. Open the Neon Console and create a **new project** named `aihotelconcierge-prod` (separate project, separate compute, separate database role).
2. Create database `aihotelconcierge` and copy its connection string:
   ```text
   postgresql://<role>:<password>@<endpoint>.aws.neon.tech/aihotelconcierge?sslmode=require
   ```
   (Both direct connections and `-pooler` endpoints are supported automatically by `app/db.py` and ADK `DatabaseSessionService`.)

---

## 2. Create Dedicated GCS Buckets & Service Account in GCP

1. Create two GCS buckets in your Google Cloud project (replace `<PROJECT_ID>`):
   ```bash
   gcloud storage buckets create gs://aihotelconcierge-artifacts-prod --project=<PROJECT_ID> --location=us-central1
   gcloud storage buckets create gs://aihotelconcierge-media-prod --project=<PROJECT_ID> --location=us-central1
   ```
2. Create a dedicated IAM Service Account for Render with minimum permissions (Vertex AI + GCS objects):
   ```bash
   gcloud iam service-accounts create aihotelconcierge-render --project=<PROJECT_ID> --display-name="AI Hotel Concierge Render Service"

   gcloud projects add-iam-policy-binding <PROJECT_ID> \
     --member="serviceAccount:aihotelconcierge-render@<PROJECT_ID>.iam.gserviceaccount.com" \
     --role="roles/aiplatform.user"

   gcloud storage buckets add-iam-policy-binding gs://aihotelconcierge-artifacts-prod \
     --member="serviceAccount:aihotelconcierge-render@<PROJECT_ID>.iam.gserviceaccount.com" \
     --role="roles/storage.objectAdmin"

   gcloud storage buckets add-iam-policy-binding gs://aihotelconcierge-media-prod \
     --member="serviceAccount:aihotelconcierge-render@<PROJECT_ID>.iam.gserviceaccount.com" \
     --role="roles/storage.objectAdmin"

   gcloud iam service-accounts keys create ./gcp-sa-render.json \
     --iam-account="aihotelconcierge-render@<PROJECT_ID>.iam.gserviceaccount.com"
   ```
   Keep `gcp-sa-render.json` outside git and delete the local copy after uploading it to Render's Secret Files.

---

## 3. Deploy the New Render Web Service (`render.yaml`)

1. Push this repository to GitHub/GitLab and click **New -> Blueprint** (or **New -> Web Service -> Docker**) in Render.
2. Confirm these settings:
   - **Plan:** Standard (always-on, no cold-start sleep timeouts behind Vercel).
   - **Docker Build Arg:** `VITE_BASE_PATH=/aihotelconcierge`
   - **Secret File:** Upload `gcp-sa-render.json` to mount path `/etc/secrets/gcp-sa.json`.
   - **Environment Variables:** Fill in the secrets from your `.env` (never copy Savings ASIN's `DATABASE_URL`):
     - `DATABASE_URL` = new Neon `aihotelconcierge-prod` URI
     - `ENVIRONMENT=production`
     - `APP_BASE_PATH=/aihotelconcierge`
     - `PUBLIC_BASE_URL=https://microsavings.vercel.app/aihotelconcierge`
     - `ALLOW_ORIGINS=https://microsavings.vercel.app,https://aihotelconcierge-api.onrender.com`
     - `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION=us-central1`, `GOOGLE_GENAI_USE_VERTEXAI=true`, `GOOGLE_APPLICATION_CREDENTIALS=/etc/secrets/gcp-sa.json`, `DISABLE_CLOUD_LOGGING=true`
     - `AGENT_MODEL_FAST`, `AGENT_MODEL_REASONING`
     - `ARTIFACTS_BUCKET=aihotelconcierge-artifacts-prod`, `MEDIA_PROVIDER=gcs`, `MEDIA_BUCKET=aihotelconcierge-media-prod`
     - `JEV_API_KEY`, `LEVANTO_API_KEY`, `GOOGLE_MAPS_API_KEY`, `MAPBOX_ACCESS_TOKEN`, `CESIUM_ION_ACCESS_TOKEN`
     - `EMAIL_PROVIDER=resend`, `RESEND_API_KEY`, `RESEND_FROM_EMAIL`, `SALESPERSON_EMAIL`, and `OTA_IMAP_*` if IMAP polling is enabled.
   - Generate VAPID keys once if using Web Push and pin `VAPID_PRIVATE_KEY_PEM` + `VAPID_PUBLIC_KEY`.
3. Verify Render health directly before touching Vercel:
   ```bash
   curl -fsS https://aihotelconcierge-api.onrender.com/aihotelconcierge/healthz
   curl -fsS https://aihotelconcierge-api.onrender.com/aihotelconcierge/readyz
   ```

---

## 4. Add the Rewrite Rules in the Savings ASIN Vercel Project

In the **Savings ASIN** Vercel repository's `vercel.json`, add these rewrite entries **before** any existing SPA catch-all (`/(.*)` -> `/index.html`):

```json
{
  "rewrites": [
    {
      "source": "/aihotelconcierge",
      "destination": "https://aihotelconcierge-api.onrender.com/aihotelconcierge"
    },
    {
      "source": "/aihotelconcierge/:path*",
      "destination": "https://aihotelconcierge-api.onrender.com/aihotelconcierge/:path*"
    }
  ]
}
```

Optional standalone short link for Safari if desired:
```json
{
  "redirects": [
    {
      "source": "/aisafari",
      "destination": "/aihotelconcierge/safari",
      "permanent": false
    }
  ]
}
```

---

## 5. Production Smoke Verification

Run after both Render and Vercel finish deploying:

```bash
# Portal Hub, Hotels, Safari Packages
curl -fsSI https://microsavings.vercel.app/aihotelconcierge
curl -fsSI https://microsavings.vercel.app/aihotelconcierge/hotel/khotels
curl -fsSI https://microsavings.vercel.app/aihotelconcierge/hotel/josire
curl -fsSIL https://microsavings.vercel.app/aihotelconcierge/safari

# API & Catalog Verification
curl -fsS https://microsavings.vercel.app/aihotelconcierge/api/health
curl -fsS https://microsavings.vercel.app/aihotelconcierge/api/properties/prop_khotels_entebbe/landing | head -c 300
```
