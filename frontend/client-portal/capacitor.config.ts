import type { CapacitorConfig } from "@capacitor/cli";

const config: CapacitorConfig = {
  appId: "com.wanderlust.safari",
  appName: "Wanderlust",
  webDir: "../../app/static/client-portal",
  server: {
    // In dev, allow the native app to load from the local Vite dev server.
    // In production builds (Capacitor copies the built output), this is unused.
    cleartext: true,
  },
  plugins: {
    Geolocation: {
      // Android requires this for background location; iOS uses NSLocationWhenInUseUsageDescription.
      // permissions: ["location", "locationWhenInUse"],
    },
  },
  android: {
    allowMixedContent: true,
  },
  ios: {
    contentInset: "automatic",
  },
};

export default config;
