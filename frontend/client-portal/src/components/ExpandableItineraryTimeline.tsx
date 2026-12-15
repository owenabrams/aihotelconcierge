/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Expandable Day-by-Day Safari Itinerary Spine (Phase 1):
 * Renders color-coded date pills linked by a vertical timeline spine with
 * lodge thumbnails and smooth CSS grid-row sub-schedule expansion. Works
 * cleanly offline using booked lodges / proposal metadata whenever story
 * network fetches aren't yet synced.
 */

import { useMemo, useState } from "react";
import type { ReactElement } from "react";

import type { LodgePOI } from "../api";
import { resolveCardImageUrl } from "../lib/safariGraphics";
import type { JourneyStoryPage, SafariCase } from "../types";

export type ItineraryTone = "sage" | "ochre" | "sky" | "terracotta";

export type ItineraryScheduleSlot = {
  timeLabel: string;
  text: string;
};

export type ItineraryDayEntry = {
  dayNumber: number;
  dateLabel: string;
  title: string;
  subtitle: string;
  locationLabel: string;
  thumbnailUrl: string;
  tone: ItineraryTone;
  scheduleItems: ItineraryScheduleSlot[];
  sightingCount: number;
  stopId: string | null;
};

const TONES: ItineraryTone[] = ["sage", "ochre", "sky", "terracotta"];

function utcDayLabel(travelDateIso: string | null | undefined, dayNumber: number): string {
  if (!travelDateIso) return `Day ${dayNumber}`;
  try {
    const [year, month, day] = travelDateIso.split("-").map(Number);
    if (!year || !month || !day) return `Day ${dayNumber}`;
    const dt = new Date(Date.UTC(year, month - 1, day + (dayNumber - 1)));
    return dt.toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" });
  } catch {
    return `Day ${dayNumber}`;
  }
}

export function buildItineraryDays(
  safariCase: SafariCase,
  story: JourneyStoryPage | null,
  lodges: LodgePOI[],
): ItineraryDayEntry[] {
  const items = story?.items ?? [];
  const sightingsByDay = new Map<number, number>();
  const itineraryDays: Map<number, ItineraryDayEntry> = new Map();

  for (const item of items) {
    if (item.kind === "sighting" && typeof item.day_number === "number") {
      sightingsByDay.set(item.day_number, (sightingsByDay.get(item.day_number) ?? 0) + 1);
    }
  }

  // 1. Prefer server-authored story day & lodge stops when available
  const dayOrLodgeItems = items.filter((it) => it.kind === "day" || it.kind === "lodge");
  dayOrLodgeItems.forEach((item, idx) => {
    const dayNum = item.day_number ?? idx + 1;
    const tone = TONES[(dayNum - 1) % TONES.length];
    const locLabel = item.location_label?.trim() || "Safari Circuit";
    const firstMediaImg = item.media?.find((m) => m.kind === "image")?.url;
    const thumb = resolveCardImageUrl(firstMediaImg, {
      package_id: safariCase.booking?.package_id ?? safariCase.latest_proposal?.package_id,
      name: `${item.title} ${locLabel}`,
    });
    const schedule: ItineraryScheduleSlot[] = [];
    if (item.description && item.description.trim()) {
      schedule.push({ timeLabel: "Plan", text: item.description.trim() });
    } else {
      schedule.push({ timeLabel: "07:00", text: `Depart & explore ${locLabel}` });
    }
    schedule.push({
      timeLabel: "Evening",
      text: item.kind === "lodge" ? `Check-in & dinner at ${item.title}` : `Campfire dinner · ${locLabel}`,
    });

    if (!itineraryDays.has(dayNum)) {
      itineraryDays.set(dayNum, {
        dayNumber: dayNum,
        dateLabel: utcDayLabel(safariCase.travel_date, dayNum),
        title: item.title,
        subtitle: locLabel,
        locationLabel: locLabel,
        thumbnailUrl: thumb,
        tone,
        scheduleItems: schedule,
        sightingCount: sightingsByDay.get(dayNum) ?? 0,
        stopId: item.id,
      });
    } else {
      const existing = itineraryDays.get(dayNum)!;
      existing.scheduleItems.push({ timeLabel: "Stay", text: `${item.title} (${locLabel})` });
    }
  });

  // 2. Fallback/fill from booked lodges so offline pre-departure/in-trip views always stay rich
  if (itineraryDays.size === 0 && lodges.length > 0) {
    let cursorDay = 1;
    for (const lodge of lodges) {
      const nights = Math.max(1, lodge.nights || 1);
      for (let n = 0; n < nights; n++) {
        const dayNum = cursorDay++;
        const tone = TONES[(dayNum - 1) % TONES.length];
        const loc = lodge.park?.trim() || lodge.name;
        const schedule: ItineraryScheduleSlot[] =
          dayNum === 1
            ? [
                { timeLabel: "Arrival", text: "Meet your safari specialist & briefing" },
                { timeLabel: "Check-in", text: `Settle in at ${lodge.name} (${loc})` },
              ]
            : [
                { timeLabel: "06:30", text: `Morning wildlife excursion in ${loc}` },
                { timeLabel: "16:00", text: `Afternoon drive & sunset return to ${lodge.name}` },
              ];
        itineraryDays.set(dayNum, {
          dayNumber: dayNum,
          dateLabel: utcDayLabel(safariCase.travel_date, dayNum),
          title: dayNum === 1 ? `Arrival · ${lodge.name}` : lodge.name,
          subtitle: loc,
          locationLabel: loc,
          thumbnailUrl: resolveCardImageUrl(undefined, {
            package_id: safariCase.booking?.package_id ?? safariCase.latest_proposal?.package_id,
            name: `${lodge.name} ${loc}`,
          }),
          tone,
          scheduleItems: schedule,
          sightingCount: sightingsByDay.get(dayNum) ?? 0,
          stopId: `lodge:${lodge.id}`,
        });
      }
    }
  }

  // 3. Final guarantee: render booked package overview when neither story nor lodges loaded yet
  if (itineraryDays.size === 0) {
    const duration = Math.max(1, Math.min(safariCase.preferences?.duration_days ?? 3, 7));
    const pkgTitle =
      safariCase.booking?.package_name ||
      safariCase.latest_proposal?.booking_snapshot?.package_name ||
      "Custom East Africa Safari";
    const heroThumb = resolveCardImageUrl(safariCase.latest_proposal?.hero_image_url, {
      package_id: safariCase.booking?.package_id ?? safariCase.latest_proposal?.package_id,
      name: pkgTitle,
    });
    for (let dayNum = 1; dayNum <= duration; dayNum++) {
      itineraryDays.set(dayNum, {
        dayNumber: dayNum,
        dateLabel: utcDayLabel(safariCase.travel_date, dayNum),
        title: dayNum === 1 ? `Welcome · ${pkgTitle}` : `Day ${dayNum} · Safari Circuit`,
        subtitle: dayNum === duration ? "Farewell & departure transfer" : "Morning drive & lodge hospitality",
        locationLabel: safariCase.preferences?.interests?.[0] || pkgTitle,
        thumbnailUrl: heroThumb,
        tone: TONES[(dayNum - 1) % TONES.length],
        scheduleItems: [
          { timeLabel: "07:00", text: dayNum === 1 ? "Welcome briefing & route check" : "Guided wildlife track & photography" },
          { timeLabel: "18:30", text: "Fireside dinner & next-day plan with your guide" },
        ],
        sightingCount: sightingsByDay.get(dayNum) ?? 0,
        stopId: null,
      });
    }
  }

  return Array.from(itineraryDays.values()).sort((a, b) => a.dayNumber - b.dayNumber);
}

type ExpandableItineraryTimelineProps = {
  safariCase: SafariCase;
  story: JourneyStoryPage | null;
  lodges: LodgePOI[];
  currentDay?: number;
  onAddMemoryForDay?: (locationLabel: string) => void;
  onSelectStopId?: (stopId: string) => void;
};

export function ExpandableItineraryTimeline({
  safariCase,
  story,
  lodges,
  currentDay,
  onAddMemoryForDay,
  onSelectStopId,
}: ExpandableItineraryTimelineProps): ReactElement {
  const days = useMemo(() => buildItineraryDays(safariCase, story, lodges), [safariCase, story, lodges]);
  const initialDay = currentDay ?? days[0]?.dayNumber ?? 1;
  const [expandedDays, setExpandedDays] = useState<number[]>(() => [initialDay]);

  const allExpanded = days.length > 0 && expandedDays.length >= days.length;

  function toggleDay(dayNumber: number): void {
    setExpandedDays((prev) =>
      prev.includes(dayNumber) ? prev.filter((d) => d !== dayNumber) : [...prev, dayNumber],
    );
  }

  function toggleAll(): void {
    setExpandedDays(allExpanded ? [] : days.map((d) => d.dayNumber));
  }

  return (
    <section className="itin-section" aria-label="Trip Plan Itinerary" data-component-id="expandable-itinerary">
      <div className="itin-header">
        <div>
          <h2 className="serif">Trip Plan</h2>
          <p>{days.length} {days.length === 1 ? "day" : "days"} planned · tap any stop for schedule details</p>
        </div>
        <button
          type="button"
          className="itin-collapse-btn"
          data-component-id="btn-itinerary-toggle-all"
          onClick={toggleAll}
        >
          {allExpanded ? "Collapse All" : "View All"}
        </button>
      </div>

      <div className="itin-timeline" role="list">
        {days.map((day, idx) => {
          const isExpanded = expandedDays.includes(day.dayNumber);
          const isToday = currentDay === day.dayNumber;
          const isLast = idx === days.length - 1;
          return (
            <div key={day.dayNumber} className="itin-row" role="listitem">
              <div className="itin-rail" aria-hidden="true">
                <div className={`itin-date-pill tone-${day.tone}`}>
                  <span>{day.dateLabel}</span>
                </div>
                {!isLast && <div className="itin-spine-line" />}
              </div>

              <div className={`itin-day-card ${isExpanded ? "expanded" : ""} ${isToday ? "is-today" : ""}`}>
                <button
                  type="button"
                  className="itin-day-trigger"
                  aria-expanded={isExpanded}
                  data-component-id={`btn-itin-day-${day.dayNumber}`}
                  onClick={() => toggleDay(day.dayNumber)}
                >
                  <div className="itin-day-meta">
                    <div className="itin-day-kicker">
                      <span>Day {day.dayNumber}</span>
                      {isToday && <span className="itin-today-badge">Today</span>}
                      {day.sightingCount > 0 && (
                        <span>
                          &middot; {day.sightingCount} {day.sightingCount === 1 ? "memory" : "memories"}
                        </span>
                      )}
                    </div>
                    <h3 className="itin-day-title">{day.title}</h3>
                    <p className="itin-day-sub">{day.subtitle}</p>
                  </div>

                  <img
                    src={day.thumbnailUrl}
                    alt={day.locationLabel}
                    className="itin-thumb"
                    loading="lazy"
                    decoding="async"
                  />

                  <svg
                    className="itin-chevron"
                    width="16"
                    height="16"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2.3"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    <polyline points="6 9 12 15 18 9" />
                  </svg>
                </button>

                <div className="itin-accordion-body">
                  <div className="itin-accordion-inner">
                    <div className="itin-schedule-list">
                      {day.scheduleItems.map((slot, sIdx) => (
                        <div key={`${day.dayNumber}-${sIdx}`} className="itin-schedule-item">
                          <span className="itin-schedule-time">{slot.timeLabel}</span>
                          <span>{slot.text}</span>
                        </div>
                      ))}

                      {(onAddMemoryForDay || (onSelectStopId && day.stopId)) && (
                        <div className="itin-schedule-actions">
                          {onAddMemoryForDay && (
                            <button
                              type="button"
                              className="itin-mini-btn primary"
                              onClick={() => onAddMemoryForDay(day.locationLabel)}
                            >
                              + Add Memory
                            </button>
                          )}
                          {onSelectStopId && day.stopId && (
                            <button
                              type="button"
                              className="itin-mini-btn"
                              onClick={() => onSelectStopId(day.stopId!)}
                            >
                              Show on Map
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
