/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Geolocation abstraction layer. Uses
 * `@capacitor-community/background-geolocation` when running inside a
 * Capacitor-built native app (Android/iOS), falling back to the browser's
 * `navigator.geolocation` API when running as a PWA.
 *
 * The native path supports TRUE background location tracking: when
 * `backgroundMessage` is set, the plugin registers an Android foreground
 * service that survives app backgrounding. The browser fallback is
 * foreground-only by construction — a PWA cannot sample location in the
 * background.
 */

/* ------------------------------------------------------------------ */
/*  Capacitor detection                                                 */
/* ------------------------------------------------------------------ */

let _capAvailable: boolean | null = null;

async function isCapacitorAvailable(): Promise<boolean> {
  if (_capAvailable !== null) return _capAvailable;
  try {
    const cap = (window as any).Capacitor;
    _capAvailable = Boolean(cap?.isNativePlatform?.());
  } catch {
    _capAvailable = false;
  }
  return _capAvailable;
}

/* ------------------------------------------------------------------ */
/*  Shared types                                                       */
/* ------------------------------------------------------------------ */

export interface GeoPosition {
  latitude: number;
  longitude: number;
  accuracy: number;
  altitude: number | null;
  altitudeAccuracy: number | null;
  heading: number | null;
  speed: number | null;
  timestamp: number;
}

export type GeoErrorCode =
  | "permission_denied"
  | "position_unavailable"
  | "timeout"
  | "unknown";

export interface GeoError {
  code: GeoErrorCode;
  message: string;
}

export interface GeoOptions {
  enableHighAccuracy?: boolean;
  timeout?: number;
  maximumAge?: number;
}

export interface GeoWatchOptions {
  /** If set, notifications appear on Android and the watcher delivers
   *  location in the background via a foreground service.  Without this,
   *  updates stop when the app backgrounds. */
  backgroundMessage?: string;
  /** Notification title shown during background tracking (Android). */
  backgroundTitle?: string;
  /** Minimum distance (meters) the device must move for a new update.
   *  Defaults to 0 (every update). */
  distanceFilter?: number;
  /** Accept stale locations while waiting for a GPS fix. */
  stale?: boolean;
  /** Auto-request permissions if not granted. @default true */
  requestPermissions?: boolean;
}

/* ------------------------------------------------------------------ */
/*  Background-geolocation native path                                  */
/* ------------------------------------------------------------------ */

function bgErrorToGeoError(err: any): GeoError {
  const msg: string = err?.message ?? "Unknown location error";
  if (/permission|denied/i.test(msg))
    return { code: "permission_denied", message: msg };
  if (/timeout/i.test(msg)) return { code: "timeout", message: msg };
  if (/unavailable/i.test(msg))
    return { code: "position_unavailable", message: msg };
  return { code: "unknown", message: msg };
}

function bgLocationToGeoPosition(loc: {
  latitude: number;
  longitude: number;
  accuracy: number;
  altitude?: number | null;
  altitudeAccuracy?: number | null;
  bearing?: number | null;
  speed?: number | null;
  time: number;
}): GeoPosition {
  return {
    latitude: loc.latitude,
    longitude: loc.longitude,
    accuracy: loc.accuracy,
    altitude: loc.altitude ?? null,
    altitudeAccuracy: loc.altitudeAccuracy ?? null,
    heading: loc.bearing ?? null,
    speed: loc.speed ?? null,
    timestamp: loc.time,
  };
}

/* ------------------------------------------------------------------ */
/*  Browser fallback path                                              */
/* ------------------------------------------------------------------ */

function browserErrorToGeoError(err: GeolocationPositionError): GeoError {
  switch (err.code) {
    case err.PERMISSION_DENIED:
      return { code: "permission_denied", message: err.message };
    case err.POSITION_UNAVAILABLE:
      return { code: "position_unavailable", message: err.message };
    case err.TIMEOUT:
      return { code: "timeout", message: err.message };
    default:
      return { code: "unknown", message: err.message };
  }
}

function getCurrentPositionBrowser(options?: GeoOptions): Promise<GeoPosition> {
  return new Promise((resolve, reject) => {
    if (!navigator.geolocation) {
      reject({
        code: "position_unavailable",
        message: "Geolocation not supported",
      } as GeoError);
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) =>
        resolve({
          latitude: pos.coords.latitude,
          longitude: pos.coords.longitude,
          accuracy: pos.coords.accuracy,
          altitude: pos.coords.altitude ?? null,
          altitudeAccuracy: pos.coords.altitudeAccuracy ?? null,
          heading: pos.coords.heading ?? null,
          speed: pos.coords.speed ?? null,
          timestamp: pos.timestamp,
        }),
      (err) => reject(browserErrorToGeoError(err)),
      {
        enableHighAccuracy: options?.enableHighAccuracy ?? true,
        timeout: options?.timeout ?? 10_000,
        maximumAge: options?.maximumAge ?? 0,
      },
    );
  });
}

/* ------------------------------------------------------------------ */
/*  Public API                                                         */
/* ------------------------------------------------------------------ */

/**
 * Get the device's current position. Uses Capacitor's background-geolocation
 * plugin when available (higher accuracy, background-safe), falling back to
 * `navigator.geolocation.getCurrentPosition` in a browser PWA.
 */
export async function getCurrentPosition(
  options?: GeoOptions,
): Promise<GeoPosition> {
  const cap = await isCapacitorAvailable();
  if (cap) {
    // Capacitor plugins are native-side only; register the plugin bridge.
    const { registerPlugin } = await import("@capacitor/core");
    const BackgroundGeolocation = registerPlugin<any>("BackgroundGeolocation");

    return new Promise((resolve, reject) => {
      let resolved = false;
      let timer: ReturnType<typeof setTimeout> | undefined;
      BackgroundGeolocation.addWatcher(
        {
          requestPermissions: true,
          stale: false,
        },
        (loc: any, err: any) => {
          if (resolved) return;
          resolved = true;
          if (timer) clearTimeout(timer);
          if (err) {
            reject(bgErrorToGeoError(err));
          } else if (loc) {
            resolve(bgLocationToGeoPosition(loc));
          }
        },
      ).then((watcherId: string) => {
        timer = setTimeout(() => {
          BackgroundGeolocation.removeWatcher({ id: watcherId });
          if (!resolved) {
            resolved = true;
            reject({
              code: "timeout",
              message: "Location request timed out",
            } as GeoError);
          }
        }, options?.timeout ?? 10_000);
      });
    });
  }

  return getCurrentPositionBrowser(options);
}

/**
 * Watch the device's position continuously. When running in a Capacitor
 * native app, uses `BackgroundGeolocation.addWatcher` with
 * `backgroundMessage` so the native foreground service keeps the watcher
 * alive even when the app is backgrounded. In a browser PWA, falls back
 * to `navigator.geolocation.watchPosition` which stops on background.
 *
 * Returns a watcher ID string. Pass it to `clearWatch` to stop.
 */
export async function watchPosition(
  callback: (pos: GeoPosition | null, err?: GeoError) => void,
  watchOptions?: GeoWatchOptions,
): Promise<string> {
  const cap = await isCapacitorAvailable();

  if (cap) {
    const { registerPlugin } = await import("@capacitor/core");
    const BackgroundGeolocation = registerPlugin<any>("BackgroundGeolocation");
    const id: string = await BackgroundGeolocation.addWatcher(
      {
        backgroundMessage: watchOptions?.backgroundMessage,
        backgroundTitle: watchOptions?.backgroundTitle ?? "Tracking your safari",
        requestPermissions: watchOptions?.requestPermissions ?? true,
        distanceFilter: watchOptions?.distanceFilter ?? 0,
        stale: watchOptions?.stale ?? false,
      },
      (loc: any, err: any) => {
        if (err) {
          callback(null, bgErrorToGeoError(err));
        } else if (loc) {
          callback(bgLocationToGeoPosition(loc));
        }
      },
    );
    return id;
  }

  // Browser fallback
  if (!navigator.geolocation) {
    return "browser-unavailable";
  }

  let watchId: number;
  return new Promise<string>((resolve) => {
    watchId = navigator.geolocation.watchPosition(
      (pos) =>
        callback({
          latitude: pos.coords.latitude,
          longitude: pos.coords.longitude,
          accuracy: pos.coords.accuracy,
          altitude: pos.coords.altitude ?? null,
          altitudeAccuracy: pos.coords.altitudeAccuracy ?? null,
          heading: pos.coords.heading ?? null,
          speed: pos.coords.speed ?? null,
          timestamp: pos.timestamp,
        }),
      (err) => callback(null, browserErrorToGeoError(err)),
      {
        enableHighAccuracy: true,
        timeout: 30_000,
        maximumAge: 0,
      },
    );
    resolve(`browser-${watchId}`);
  });
}

/**
 * Stop watching the device position. Pass the ID returned by `watchPosition`.
 */
export async function clearWatch(watchId: string): Promise<void> {
  if (!watchId || watchId === "browser-unavailable") return;

  if (watchId.startsWith("browser-")) {
    const numId = parseInt(watchId.replace("browser-", ""), 10);
    if (!isNaN(numId)) navigator.geolocation.clearWatch(numId);
    return;
  }

  const cap = await isCapacitorAvailable();
  if (cap) {
    const { registerPlugin } = await import("@capacitor/core");
    const BackgroundGeolocation = registerPlugin<any>("BackgroundGeolocation");
    await BackgroundGeolocation.removeWatcher({ id: watchId });
  }
}
