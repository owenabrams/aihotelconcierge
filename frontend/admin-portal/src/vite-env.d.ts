/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Firebase Identity Platform Web API key. When unset, the admin portal
   *  falls back to dev-token auth (AUTH_DISABLED mode). */
  readonly VITE_FIREBASE_API_KEY?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
