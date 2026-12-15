/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * SSR-safe per-case photo favorite storage for TripPhotosGallery +
 * InstagramExport. Persists purely in localStorage so favorites work offline
 * across Bwindi / Serengeti / Zanzibar field sessions with zero network latency.
 */

const KEY_PREFIX = "safari_photo_favorites_";

export function readPhotoFavorites(caseId: string): string[] {
  if (typeof window === "undefined" || !caseId) return [];
  try {
    const raw = window.localStorage.getItem(`${KEY_PREFIX}${caseId}`);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((item): item is string => typeof item === "string" && item.length > 0);
  } catch {
    return [];
  }
}

export function writePhotoFavorites(caseId: string, favorites: readonly string[]): string[] {
  const unique = Array.from(new Set(favorites.filter((id) => typeof id === "string" && id.length > 0)));
  if (typeof window !== "undefined" && caseId) {
    try {
      window.localStorage.setItem(`${KEY_PREFIX}${caseId}`, JSON.stringify(unique));
    } catch {
      // Best-effort offline cache only.
    }
  }
  return unique;
}

export function togglePhotoFavorite(caseId: string, photoId: string): string[] {
  const current = readPhotoFavorites(caseId);
  const exists = current.includes(photoId);
  const next = exists ? current.filter((id) => id !== photoId) : [...current, photoId];
  return writePhotoFavorites(caseId, next);
}

export function isPhotoFavorited(favorites: readonly string[], photoId: string): boolean {
  return favorites.includes(photoId);
}

export function sortSightingsWithFavorites<T extends { id: string }>(
  items: readonly T[],
  favorites: readonly string[],
): T[] {
  if (favorites.length === 0) return [...items];
  const favSet = new Set(favorites);
  const starred: T[] = [];
  const rest: T[] = [];
  for (const item of items) {
    if (favSet.has(item.id)) starred.push(item);
    else rest.push(item);
  }
  return [...starred, ...rest];
}
