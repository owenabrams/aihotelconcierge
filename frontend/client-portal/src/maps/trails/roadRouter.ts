/**
 * Authentic GIS Road, Track & Trail Network Router for Safaris & Expeditions.
 *
 * Provides client-side network-snapped routing along national highways,
 * safari tracks, mountain passes, river gorge centerlines, and bridge crossings.
 * Replaces pure mathematical Catmull-Rom splines that cut across lakes and mountains.
 *
 * Supports tourist edits: when a traveler adds or drags a stop, the route connects
 * from the stop to the nearest road entry node, follows the road network, and connects
 * to the next stop.
 */

const EARTH_RADIUS_KM = 6371.0;

function haversineKm(lat1: number, lng1: number, lat2: number, lng2: number): number {
  const dlat = ((lat2 - lat1) * Math.PI) / 180.0;
  const dlng = ((lng2 - lng1) * Math.PI) / 180.0;
  const a =
    Math.sin(dlat / 2.0) ** 2 +
    Math.cos((lat1 * Math.PI) / 180.0) *
      Math.cos((lat2 * Math.PI) / 180.0) *
      Math.sin(dlng / 2.0) ** 2;
  return 2.0 * EARTH_RADIUS_KM * Math.asin(Math.min(1.0, Math.sqrt(a)));
}

function interpolateSegment(
  p1: [number, number],
  p2: [number, number],
  maxStepKm: number = 1.5,
): [number, number][] {
  const dist = haversineKm(p1[0], p1[1], p2[0], p2[1]);
  if (dist <= maxStepKm) return [p1, p2];
  const steps = Math.max(2, Math.ceil(dist / maxStepKm));
  const res: [number, number][] = [];
  for (let i = 0; i < steps; i++) {
    const frac = i / steps;
    const lat = p1[0] + (p2[0] - p1[0]) * frac;
    const lng = p1[1] + (p2[1] - p1[1]) * frac;
    res.push([Number(lat.toFixed(6)), Number(lng.toFixed(6))]);
  }
  res.push(p2);
  return res;
}

// ---------------------------------------------------------------------------
// Road Corridors & Safari Tracks (lat, lng)
// ---------------------------------------------------------------------------

const UGANDA_CORRIDORS: [number, number][][] = [
  // 1. Entebbe Expressway: Airport to Nakawuka to Mpigi
  [
    [0.0442, 32.4435],
    [0.055, 32.46],
    [0.075, 32.478],
    [0.098, 32.505],
    [0.125, 32.531], // Kisubi
    [0.165, 32.485], // Nakawuka-Mpigi Link Road
    [0.205, 32.4],   // Mpigi Approach
    [0.228, 32.325], // Mpigi Transit Town
  ],
  // 2. Masaka Road (A109): Mpigi to Equator to Masaka Gateway
  [
    [0.228, 32.325], // Mpigi
    [0.19, 32.27],
    [0.138, 32.2],
    [0.1, 32.14],
    [0.065, 32.083],
    [0.035, 32.05],
    [0.0, 32.015], // Equator Monument
    [-0.02, 31.98],
    [-0.05, 31.94], // Katonga River Bridge
    [-0.09, 31.91],
    [-0.152, 31.875], // Lukaya
    [-0.21, 31.83],
    [-0.315, 31.755], // Nyendo
    [-0.341, 31.738], // Masaka Historical Gateway
  ],
  // 3. Masaka-Mbarara Highway (A109): Masaka to Lyantonde to Sanga Junction
  [
    [-0.341, 31.738],
    [-0.37, 31.71],
    [-0.4, 31.65],
    [-0.428, 31.58],
    [-0.445, 31.52],
    [-0.46, 31.425],
    [-0.485, 31.22], // Lyantonde
    [-0.505, 31.05],
    [-0.515, 30.93], // Sanga Junction
  ],
  // 4. Lake Mburo National Park Track: Sanga to Mihingo Lodge & Mbarara loop
  [
    [-0.515, 30.93],
    [-0.585, 30.94], // Sanga Gate
    [-0.61, 30.95],
    [-0.62, 30.945], // Mihingo Lodge Salt Lick Point
    [-0.6333, 30.95], // Lake Mburo Entrance / Rwonyo Track
    [-0.625, 30.88],
    [-0.615, 30.8], // Lake Mburo West Gate
    [-0.607, 30.654], // Mbarara Crossroads
  ],
  // 5. Sanga to Mbarara Crossroads (Direct Highway A109)
  [
    [-0.515, 30.93],
    [-0.56, 30.77], // Biharwe Monument
    [-0.607, 30.654], // Mbarara Crossroads
  ],
  // 6. Mbarara to Bushenyi to Ishaka
  [
    [-0.607, 30.654],
    [-0.605, 30.635],
    [-0.59, 30.58],
    [-0.56, 30.35],
    [-0.54, 30.18], // Bushenyi Tea Hills
    [-0.535, 30.14], // Ishaka Junction
  ],
  // 7. Ishaka to Kalinzu to Kyambura Gorge & Katunguru Bridge
  [
    [-0.535, 30.14],
    [-0.46, 30.13], // Lutoto Crater Lake Rim
    [-0.39, 30.1], // Kalinzu Forest
    [-0.23, 30.11], // Bunyaruguru Escarpment
    [-0.16, 30.08], // Kyambura Escarpment Overlook
    [-0.145, 30.065], // Katunguru Bridge (Kazinga Channel)
  ],
  // 8. Katunguru Bridge to Kazinga Boat Launch to Mweya Peninsula & Edward Flats
  [
    [-0.145, 30.065],
    [-0.17, 30.01],
    [-0.198, 29.988], // Kazinga Boat Launch
    [-0.218, 29.905],
    [-0.25, 29.92], // Mweya Peninsula
    [-0.31, 29.89], // Lake Edward Shoreline Game Track
    [-0.38, 29.85], // Edward Flats
  ],
  // 9. Katunguru Bridge to Edward Flats & Ishasha River Fig Trees (Tree Lions)
  [
    [-0.145, 30.065],
    [-0.28, 29.95],
    [-0.38, 29.85], // Edward Flats
    [-0.48, 29.79],
    [-0.55, 29.75],
    [-0.584, 29.742], // Ishasha River Fig Trees
    [-0.68, 29.71], // Ntungwe River
  ],
  // 10. Ishasha to Kihihi to Kayonza to Bwindi Buhoma
  [
    [-0.68, 29.71],
    [-0.75, 29.7], // Kihihi
    [-0.89, 29.66], // Butogota
    [-0.92, 29.65], // Kayonza
    [-0.985, 29.615], // Bwindi Buhoma
  ],
  // 11. Bwindi Mountain Ridge Pass: Buhoma to The Neck to Rushaga
  [
    [-0.985, 29.615],
    [-0.99, 29.66], // Mukono Ridge
    [-1.01, 29.67], // The Neck
    [-1.033, 29.68], // Bwindi Montane Ridge
    [-1.054, 29.702], // Rushaga Trailhead
  ],
  // 12. Rushaga to Lake Bunyonyi Scenic Rim
  [
    [-1.054, 29.702],
    [-1.1, 29.68],
    [-1.22, 29.82],
    [-1.27, 29.92],
    [-1.285, 29.985], // Lake Bunyonyi Terraced Sanctuary
  ],
];

const TANZANIA_CORRIDORS: [number, number][][] = [
  // 1. Arusha to Makuyuni Crossroads (A104)
  [
    [-3.367, 36.683],
    [-3.385, 36.58],
    [-3.45, 36.35],
    [-3.55, 35.95],
  ],
  // 2. Makuyuni to Tarangire
  [
    [-3.55, 35.95],
    [-3.75, 36.05],
    [-3.85, 36.0],
  ],
  // 3. Makuyuni to Lake Manyara & Karatu (B144)
  [
    [-3.55, 35.95],
    [-3.35, 35.85],
    [-3.6, 35.8],
    [-3.4, 35.75],
    [-3.34, 35.66],
    [-3.25, 35.5],
  ],
  // 4. Karatu to Ngorongoro Loduare Gate to Crater Rim
  [
    [-3.25, 35.5],
    [-3.2, 35.48],
    [-3.18, 35.52],
  ],
  // 5. Crater Rim down Seneto Descent to Crater Floor
  [
    [-3.18, 35.52],
    [-3.15, 35.49],
    [-3.216, 35.534],
    [-3.23, 35.51],
  ],
  // 6. Crater Rim to Olduvai Gorge to Naabi Hill Gate
  [
    [-3.18, 35.52],
    [-3.12, 35.32],
    [-2.99, 35.35],
    [-2.835, 34.995],
  ],
  // 7. Naabi Hill Gate to Seronera Valley
  [
    [-2.835, 34.995],
    [-2.68, 34.92],
    [-2.55, 34.78],
    [-2.44, 34.825],
  ],
  // 8. Seronera to Retima Hippo Pool to Lobo Kopjes
  [
    [-2.44, 34.825],
    [-2.25, 34.85],
    [-2.05, 34.95],
    [-1.85, 35.05],
  ],
  // 9. Lobo Kopjes to Kogatende Mara River Crossing & Lamai Wedge
  [
    [-1.85, 35.05],
    [-1.68, 35.08],
    [-1.6, 34.92],
    [-1.55, 35.05],
    [-1.48, 35.02],
  ],
];

const NEPAL_CORRIDORS: [number, number][][] = [
  [
    [28.3325, 85.4848],
    [28.3263, 85.4694],
    [28.3204, 85.4517],
    [28.3132, 85.4375],
    [28.3087, 85.4241],
    [28.3029, 85.4119],
    [28.2943, 85.3999],
    [28.2856, 85.3883],
    [28.2793, 85.3802],
    [28.2784, 85.3792],
    [28.2781, 85.3788],
    [28.2747, 85.3779],
    [28.258, 85.374],
    [28.225, 85.362],
    [28.162, 85.334],
    [28.085, 85.245],
    [27.985, 85.185],
  ],
];

const RWENZORI_CORRIDORS: [number, number][][] = [
  // Nyakalengija Base to Margherita Peak Summit (Mount Stanley Central Circuit Ascent)
  [
    [0.3486, 30.025], // Nyakalengija RMS Basecamp & Park Gate (1,615m)
    [0.3502, 30.012], // Mubuku River Valley Trailhead
    [0.352, 29.998], // Montane Forest Lower Reach
    [0.354, 29.988], // Kurt Shafer Bridge & Mahoma Confluence (2,050m)
    [0.3562, 29.976], // Mahoma Ridge Bamboo Switchbacks
    [0.3595, 29.965], // Nyabitaba Hut Perch (2,651m)
    [0.362, 29.955], // Mubuku River Suspension Bridge #2
    [0.3645, 29.947], // Heather & Moss Forest Zone
    [0.366, 29.94], // Guy Yeoman Junction Trail
    [0.369, 29.932], // Nyamuleju Rock Shelter (3,300m)
    [0.372, 29.924], // Giant Heather Forest Descent
    [0.375, 29.915], // John Matte Hut (3,505m)
    [0.377, 29.907], // Lower Bigo Bog Boardwalks (Lobelia Zone)
    [0.3785, 29.901], // Upper Bigo Bog & Stream Crossing
    [0.3792, 29.897], // Bujuku Valley Glacial Moraine
    [0.38, 29.892], // Lake Bujuku Shoreline (3,920m)
    [0.3812, 29.888], // Lake Bujuku North Shore
    [0.382, 29.885], // Bujuku Hut (3,962m)
    [0.3828, 29.882], // Scott Elliot Pass Junction
    [0.3835, 29.88], // Elena Glacier Moraine Ramp
    [0.384, 29.878], // Elena Glacier Hut & Rocky Ridge (4,541m)
    [0.3846, 29.876], // Stanley Plateau Ice Field Entry (4,750m)
    [0.385, 29.8745], // Margherita Glacier Fixed Ropes (4,850m)
    [0.3855, 29.8719], // Margherita Peak Summit (5,109m)
  ],
];

const JINJA_NILE_CORRIDORS: [number, number][][] = [
  // Victoria Nile River Water Channel (Jinja Source of the Nile to Itanda Falls & Wildwaters Island)
  [
    [0.4185, 33.1935], // Source of the Nile / Lake Victoria outflow
    [0.428, 33.187], // Speke Monument / Nile River Park
    [0.435, 33.184], // Historic Rippon Falls Pool
    [0.4435, 33.181], // Owen Falls / Nalubaale Hydro Station
    [0.452, 33.178], // Kiira Channel Confluence
    [0.468, 33.172], // Upper Nile Broad Channel
    [0.4841, 33.1636], // Nile River Explorers Campsite & Launch
    [0.492, 33.151], // Bujagali Reservoir Upper Reach
    [0.4983, 33.1375], // Bujagali Dam / Former Falls Pool
    [0.506, 33.125], // Kyabirwa Channel
    [0.514, 33.116], // Jaws Rapid (Class 3+)
    [0.521, 33.109], // Pyramid Wave Train (Class 3)
    [0.528, 33.102], // Tubala & Super Hole (Class 4)
    [0.536, 33.096], // The Haven Approach Reach
    [0.542, 33.0905], // The Haven Eco River Lodge Shoreline
    [0.545, 33.088], // Overtime Rapid (Class 5 Waterfall Drop)
    [0.551, 33.083], // Retrospect Wave & Camp
    [0.559, 33.076], // Namatala Mid-River Island Channel
    [0.567, 33.07], // Bubugo Rapid (Class 3-4)
    [0.575, 33.0645], // The Bad Place (Class 5 Monster Hole)
    [0.584, 33.059], // Busowoko Falls Rocky Narrows
    [0.592, 33.055], // Kalagala Falls Cataract Channel
    [0.595, 33.053], // Lemala Wildwaters Private Island Lodge
    [0.6002, 33.0577], // Itanda Falls ('The Butcher' Class 5+ Roaring Cataracts)
    [0.609, 33.054], // Vengeance Rapid (Class 4/5)
    [0.617, 33.0505], // Hair of the Dog & Nile Special Play Wave
    [0.625, 33.048], // Take-out Eddy & Lower River Camp
  ],
];

interface GraphEdge {
  to: number;
  weight: number;
  geometry: [number, number][];
}

class RoadGraph {
  nodes: [number, number][] = [];
  adj: Map<number, GraphEdge[]> = new Map();

  constructor(corridors: [number, number][][]) {
    this.build(corridors);
  }

  private getOrAddNode(pt: [number, number], toleranceKm: number = 0.5): number {
    for (let i = 0; i < this.nodes.length; i++) {
      if (haversineKm(this.nodes[i][0], this.nodes[i][1], pt[0], pt[1]) <= toleranceKm) {
        return i;
      }
    }
    const idx = this.nodes.length;
    this.nodes.push(pt);
    this.adj.set(idx, []);
    return idx;
  }

  private build(corridors: [number, number][][]) {
    for (const corridor of corridors) {
      for (let i = 0; i < corridor.length - 1; i++) {
        const p1 = corridor[i];
        const p2 = corridor[i + 1];
        const u = this.getOrAddNode(p1);
        const v = this.getOrAddNode(p2);
        if (u === v) continue;

        const polyline = interpolateSegment(p1, p2, 0.4);
        let dist = 0;
        for (let k = 0; k < polyline.length - 1; k++) {
          dist += haversineKm(polyline[k][0], polyline[k][1], polyline[k + 1][0], polyline[k + 1][1]);
        }
        this.adj.get(u)!.push({ to: v, weight: dist, geometry: polyline });
        this.adj.get(v)!.push({ to: u, weight: dist, geometry: [...polyline].reverse() });
      }
    }
  }

  findNearestNode(lat: number, lng: number): { index: number; distKm: number } {
    let bestIdx = 0;
    let bestDist = Infinity;
    for (let i = 0; i < this.nodes.length; i++) {
      const d = haversineKm(lat, lng, this.nodes[i][0], this.nodes[i][1]);
      if (d < bestDist) {
        bestDist = d;
        bestIdx = i;
      }
    }
    return { index: bestIdx, distKm: bestDist };
  }

  shortestPath(startIdx: number, endIdx: number): [number, number][] {
    if (startIdx === endIdx) return [this.nodes[startIdx]];

    const distances = new Map<number, number>();
    const prevNode = new Map<number, number>();
    const prevGeom = new Map<number, [number, number][]>();
    distances.set(startIdx, 0);

    const pq: Array<{ node: number; dist: number }> = [{ node: startIdx, dist: 0 }];

    while (pq.length > 0) {
      pq.sort((a, b) => a.dist - b.dist);
      const { node: u, dist: currDist } = pq.shift()!;
      if (currDist > (distances.get(u) ?? Infinity)) continue;
      if (u === endIdx) break;

      const edges = this.adj.get(u) ?? [];
      for (const edge of edges) {
        const nextDist = currDist + edge.weight;
        if (nextDist < (distances.get(edge.to) ?? Infinity)) {
          distances.set(edge.to, nextDist);
          prevNode.set(edge.to, u);
          prevGeom.set(edge.to, edge.geometry);
          pq.push({ node: edge.to, dist: nextDist });
        }
      }
    }

    if (!prevNode.has(endIdx)) {
      return interpolateSegment(this.nodes[startIdx], this.nodes[endIdx], 1.5);
    }

    const segments: [number, number][][] = [];
    let curr = endIdx;
    while (prevNode.has(curr)) {
      const p = prevNode.get(curr)!;
      segments.push(prevGeom.get(curr)!);
      curr = p;
    }
    segments.reverse();

    const fullCoords: [number, number][] = [];
    for (let i = 0; i < segments.length; i++) {
      const seg = segments[i];
      if (i === 0) {
        fullCoords.push(...seg);
      } else {
        fullCoords.push(...seg.slice(1));
      }
    }
    return fullCoords;
  }
}

const GRAPHS = {
  uganda: new RoadGraph(UGANDA_CORRIDORS),
  tanzania: new RoadGraph(TANZANIA_CORRIDORS),
  nepal: new RoadGraph(NEPAL_CORRIDORS),
  rwenzori: new RoadGraph(RWENZORI_CORRIDORS),
  jinja_nile: new RoadGraph(JINJA_NILE_CORRIDORS),
};

function detectRegion(
  waypoints: Array<[number, number]>,
): "uganda" | "tanzania" | "nepal" | "rwenzori" | "jinja_nile" {
  if (waypoints.length === 0) return "uganda";
  const avgLat = waypoints.reduce((acc, p) => acc + p[0], 0) / waypoints.length;
  const avgLng = waypoints.reduce((acc, p) => acc + p[1], 0) / waypoints.length;

  if (avgLat >= 25.0 && avgLat <= 32.0 && avgLng >= 80.0 && avgLng <= 90.0) return "nepal";
  if (avgLat >= -5.0 && avgLat <= 0.0 && avgLng >= 34.0 && avgLng <= 39.0) return "tanzania";
  if (avgLat >= 0.30 && avgLat <= 0.45 && avgLng >= 29.80 && avgLng <= 30.10) return "rwenzori";
  if (avgLat >= 0.40 && avgLat <= 0.70 && avgLng >= 33.00 && avgLng <= 33.25) return "jinja_nile";
  return "uganda";
}

function removeReversals(
  coords: [number, number][],
  thresholdDeg: number = 100.0,
): [number, number][] {
  if (coords.length < 3) return coords;
  let cleaned: [number, number][] = [coords[0]];
  for (let i = 1; i < coords.length; i++) {
    const pt = coords[i];
    if (
      Math.abs(pt[0] - cleaned[cleaned.length - 1][0]) < 1e-6 &&
      Math.abs(pt[1] - cleaned[cleaned.length - 1][1]) < 1e-6
    ) {
      continue;
    }
    cleaned.push(pt);
  }

  let changed = true;
  let iterations = 0;
  while (changed && cleaned.length >= 3 && iterations < 10) {
    iterations++;
    changed = false;
    const newPts: [number, number][] = [cleaned[0]];
    let i = 1;
    while (i < cleaned.length - 1) {
      const p0 = newPts[newPts.length - 1];
      const p1 = cleaned[i];
      const p2 = cleaned[i + 1];

      const v1x = (p1[1] - p0[1]) * Math.cos((p0[0] * Math.PI) / 180.0);
      const v1y = p1[0] - p0[0];
      const d1 = Math.hypot(v1x, v1y);

      const v2x = (p2[1] - p1[1]) * Math.cos((p1[0] * Math.PI) / 180.0);
      const v2y = p2[0] - p1[0];
      const d2 = Math.hypot(v2x, v2y);

      if (d1 < 1e-6 || d2 < 1e-6) {
        i++;
        changed = true;
        continue;
      }

      const dot = Math.max(-1.0, Math.min(1.0, (v1x * v2x + v1y * v2y) / (d1 * d2)));
      const ang = (Math.acos(dot) * 180.0) / Math.PI;

      if (ang > thresholdDeg) {
        changed = true;
        i++;
      } else {
        newPts.push(p1);
        i++;
      }
    }
    newPts.push(cleaned[cleaned.length - 1]);
    cleaned = newPts;
  }
  return cleaned;
}

/**
 * Snap a sequence of waypoints to actual roads and return [lng, lat] coordinates.
 * Accepts either:
 *  - points in [lng, lat] format (GeoJSON order)
 *  - points in { lat, lng } object format
 */
export function snapToRoadNetwork(
  points: Array<[number, number] | { lat: number; lng: number }>,
  regionOverride?: "uganda" | "tanzania" | "nepal" | "rwenzori" | "jinja_nile",
): [number, number][] {
  if (points.length < 2) {
    return points.map((p) => (Array.isArray(p) ? [p[0], p[1]] : [p.lng, p.lat]));
  }

  // If already a dense polyline (e.g. from GPS or backend), preserve directly without re-routing
  if (points.length >= 40) {
    const latLng = points.map((p) => (Array.isArray(p) ? ([p[1], p[0]] as [number, number]) : ([p.lat, p.lng] as [number, number])));
    const cleaned = removeReversals(latLng);
    return cleaned.map(([lat, lng]) => [Number(lng.toFixed(6)), Number(lat.toFixed(6))]);
  }

  // Normalize input to [lat, lng]
  const latLngPoints: [number, number][] = points.map((p) => {
    if (Array.isArray(p)) {
      // Heuristic: if p[0] > 15 and p[1] < 15, then p is [lng, lat]
      if (Math.abs(p[0]) > 15 && Math.abs(p[1]) <= 15) {
        return [p[1], p[0]]; // convert [lng, lat] to [lat, lng]
      }
      return [p[0], p[1]];
    }
    return [p.lat, p.lng];
  });

  const region = regionOverride ?? detectRegion(latLngPoints);
  const graph = GRAPHS[region] ?? GRAPHS.uganda;

  const snappedLatLng: [number, number][] = [];

  for (let i = 0; i < latLngPoints.length - 1; i++) {
    const w1 = latLngPoints[i];
    const w2 = latLngPoints[i + 1];

    const { index: n1, distKm: d1 } = graph.findNearestNode(w1[0], w1[1]);
    const { index: n2, distKm: d2 } = graph.findNearestNode(w2[0], w2[1]);

    let legCoords: [number, number][];

    if (d1 < 120.0 && d2 < 120.0) {
      if (n1 === n2) {
        // Same local road corridor vicinity: direct smooth forward interpolation
        legCoords = interpolateSegment(w1, w2, 1.0);
      } else {
        const roadLeg = graph.shortestPath(n1, n2);

        // Connect w1 to nearest road entry if off-road
        if (d1 > 0.3) {
          const approach = interpolateSegment(w1, graph.nodes[n1], 1.0);
          legCoords = [...approach, ...roadLeg.slice(1)];
        } else {
          legCoords = [w1, ...roadLeg.slice(1)];
        }

        // Connect road exit to w2 if off-road without doubling back
        if (d2 > 0.3) {
          const departure = interpolateSegment(graph.nodes[n2], w2, 1.0);
          legCoords = [...legCoords.slice(0, -1), ...departure];
        } else {
          legCoords[legCoords.length - 1] = w2;
        }
      }
    } else {
      legCoords = interpolateSegment(w1, w2, 2.0);
    }

    if (snappedLatLng.length === 0) {
      snappedLatLng.push(...legCoords);
    } else {
      snappedLatLng.push(...legCoords.slice(1));
    }
  }

  // Clean out any back-and-forth spikes or reversals
  const cleanedCoords = removeReversals(snappedLatLng);

  // Return as [lng, lat] (standard GeoJSON / Mapbox / Cesium order)
  return cleanedCoords.map(([lat, lng]) => [Number(lng.toFixed(6)), Number(lat.toFixed(6))]);
}
