/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Industry-standard YouTube video extraction and thumbnail helpers.
 */

const YOUTUBE_REGEX =
  /(?:https?:\/\/)?(?:(?:www|m)\.)?(?:youtube\.com\/(?:watch\?(?:.*&)?v=|embed\/|v\/|shorts\/|live\/)|youtu\.be\/)([\w-]{11})/i;

/**
 * Extract an 11-character YouTube video ID from arbitrary text or a URL.
 */
export function extractYouTubeId(text: string | null | undefined): string | null {
  if (!text) return null;
  const match = text.match(YOUTUBE_REGEX);
  return match ? match[1] : null;
}

/**
 * Return high-quality YouTube thumbnail preview URL for a video ID.
 */
export function getYouTubeThumbnail(
  videoId: string,
  quality: "default" | "hq" | "maxres" = "hq"
): string {
  const file = quality === "maxres" ? "maxresdefault.jpg" : quality === "default" ? "default.jpg" : "hqdefault.jpg";
  return `https://img.youtube.com/vi/${videoId}/${file}`;
}

/**
 * Clean user-written notes by stripping out the raw YouTube link,
 * returning the descriptive text and the extracted video ID.
 */
export function parseNoteMedia(note: string | null | undefined): {
  cleanNote: string;
  youtubeId: string | null;
  hasYouTube: boolean;
} {
  if (!note) {
    return { cleanNote: "", youtubeId: null, hasYouTube: false };
  }
  const youtubeId = extractYouTubeId(note);
  const cleanNote = note
    .replace(/(?:https?:\/\/)?(?:(?:www|m)\.)?(?:youtube\.com\/(?:watch\?(?:.*&)?v=|embed\/|v\/|shorts\/|live\/)|youtu\.be\/)[\w-]+[^\s]*/gi, "")
    .trim();

  return {
    cleanNote: cleanNote || (youtubeId ? "Video recorded on expedition" : note),
    youtubeId,
    hasYouTube: youtubeId !== null,
  };
}
