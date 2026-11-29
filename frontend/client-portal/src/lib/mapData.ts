/** Small defensive helpers for catalogue/map projections supplied by the API. */

export type CoordinateRecord = {
  lat?: number | null;
  lng?: number | null;
};

/** Keep only finite, valid WGS84 coordinates before handing data to a map SDK. */
export type MappableRecord<T extends CoordinateRecord> = T & { lat: number; lng: number };

export function filterMappableRecords<T extends CoordinateRecord>(records: readonly T[]): MappableRecord<T>[] {
  return records.filter((record): record is MappableRecord<T> =>
    typeof record.lat === "number"
    && Number.isFinite(record.lat)
    && record.lat >= -90
    && record.lat <= 90
    && typeof record.lng === "number"
    && Number.isFinite(record.lng)
    && record.lng >= -180
    && record.lng <= 180,
  );
}

/** UI-safe fallback for nullable catalogue labels. */
export function mapLabel(value: string | null | undefined, fallback = "Map location"): string {
  const label = value?.trim();
  return label ? label : fallback;
}
