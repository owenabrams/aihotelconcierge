"""Authentic GIS Road, Track & Trail Network Router for Safaris & Expeditions.

Provides true network-snapped routing along national highways, safari tracks,
mountain passes, river gorge centerlines, and bridge crossings. Replaces raw
Catmull-Rom splines that cut across lakes and mountains with authentic road
geometry. Supports tourist-customized stops, dynamic waypoint insertions,
and off-road tracking approaches.
"""

from __future__ import annotations

import heapq
import math
from typing import Any

EARTH_RADIUS_KM = 6371.0


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in kilometers."""
    dlat = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = (
        math.sin(dlat / 2.0) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlng / 2.0) ** 2
    )
    return 2.0 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))


def interpolate_segment(
    p1: tuple[float, float], p2: tuple[float, float], max_step_km: float = 1.5
) -> list[tuple[float, float]]:
    """Densify a leg between two coordinates so terrain clamping hugs elevation."""
    dist = haversine_km(p1[0], p1[1], p2[0], p2[1])
    if dist <= max_step_km:
        return [p1, p2]
    steps = max(2, int(math.ceil(dist / max_step_km)))
    res: list[tuple[float, float]] = []
    for i in range(steps):
        frac = i / float(steps)
        lat = p1[0] + (p2[0] - p1[0]) * frac
        lng = p1[1] + (p2[1] - p1[1]) * frac
        res.append((round(lat, 6), round(lng, 6)))
    res.append(p2)
    return res


# ---------------------------------------------------------------------------
# Authentic Road Corridors & Track Segments
# (lat, lng) format for each node along the real highway / track
# ---------------------------------------------------------------------------

UGANDA_CORRIDORS: list[list[tuple[float, float]]] = [
    # 1. Entebbe Expressway: Airport to Nakawuka to Mpigi
    [
        (0.0442, 32.4435),  # Entebbe Airport
        (0.0550, 32.4600),
        (0.0750, 32.4780),
        (0.0980, 32.5050),
        (0.1250, 32.5310),  # Kisubi
        (0.1650, 32.4850),  # Nakawuka-Mpigi Link Road
        (0.2050, 32.4000),  # Mpigi Approach
        (0.2280, 32.3250),  # Mpigi Transit Town
    ],
    # 2. Masaka Road (A109): Mpigi to Equator to Masaka Gateway
    [
        (0.2280, 32.3250),  # Mpigi
        (0.1900, 32.2700),  # Muduuma
        (0.1380, 32.2000),  # Kamengo
        (0.1000, 32.1400),  # Kammengo Swamp Causeway
        (0.0650, 32.0830),  # Buwama
        (0.0350, 32.0500),  # Jalamba
        (0.0000, 32.0150),  # Kayabwe Equator Crossing Monument
        (-0.0200, 31.9800), # Nkozi Turnoff
        (-0.0500, 31.9400), # Katonga River Bridge
        (-0.0900, 31.9100), # Buganga
        (-0.1520, 31.8750), # Lukaya Trading Centre
        (-0.2100, 31.8300), # Mukoko
        (-0.3150, 31.7550), # Nyendo Entrance
        (-0.3410, 31.7380), # Masaka Historical Gateway
    ],
    # 3. Masaka-Mbarara Highway (A109): Masaka to Lyantonde to Sanga Junction
    [
        (-0.3410, 31.7380), # Masaka
        (-0.3700, 31.7100), # Kyabakuza
        (-0.4000, 31.6500), # Kingo
        (-0.4280, 31.5800), # Kinoni
        (-0.4450, 31.5200), # Mbiriizi
        (-0.4600, 31.4250), # Kyazanga
        (-0.4850, 31.2200), # Lyantonde Acacia Plains
        (-0.5050, 31.0500), # Kanyaryeru
        (-0.5150, 30.9300), # Sanga Junction
    ],
    # 4. Lake Mburo National Park Track: Sanga Junction to Mihingo Lodge & Mbarara loop
    [
        (-0.5150, 30.9300), # Sanga Junction
        (-0.5850, 30.9400), # Sanga Park Gate
        (-0.6100, 30.9500), # Kigambira Savanna Loop
        (-0.6200, 30.9450), # Mihingo Lodge Salt Lick Point
        (-0.6333, 30.9500), # Lake Mburo Park Entrance / Rwonyo Track
        (-0.6250, 30.8800), # Lake Mburo West Savanna Track
        (-0.6150, 30.8000), # Lake Mburo West Gate
        (-0.6070, 30.6540), # Mbarara Transit Crossroads
    ],
    # 5. Sanga Junction to Mbarara Transit Crossroads (Direct Highway A109)
    [
        (-0.5150, 30.9300), # Sanga Junction
        (-0.5600, 30.7700), # Biharwe Cultural Monument
        (-0.6070, 30.6540), # Mbarara Transit Crossroads
    ],
    # 6. Mbarara to Bushenyi to Ishaka
    [
        (-0.6070, 30.6540), # Mbarara
        (-0.6050, 30.6350), # Rwebikona
        (-0.5900, 30.5800), # Nyamitanga
        (-0.5600, 30.3500), # Nyakabirizi
        (-0.5400, 30.1800), # Bushenyi Terraced Tea Plantations
        (-0.5350, 30.1400), # Ishaka Rift Crossroads
    ],
    # 7. Ishaka to Kalinzu Forest to Kyambura Gorge & Katunguru Bridge
    [
        (-0.5350, 30.1400), # Ishaka
        (-0.4600, 30.1300), # Lutoto Twin Crater Lakes Rim
        (-0.3900, 30.1000), # Kalinzu Central Forest Reserve
        (-0.2300, 30.1100), # Bunyaruguru Escarpment Descent
        (-0.1600, 30.0800), # Kyambura Escarpment Overlook
        (-0.1450, 30.0650), # Katunguru Bridge (crossing Kazinga Channel)
    ],
    # 8. Katunguru Bridge to Kazinga Channel Launch to Mweya Peninsula & Edward Flats
    [
        (-0.1450, 30.0650), # Katunguru Bridge
        (-0.1700, 30.0100), # Channel North Track
        (-0.1980, 29.9880), # Kazinga Channel Boat Launch
        (-0.2180, 29.9050), # Channel Shoreline
        (-0.2500, 29.9200), # Mweya Peninsula Viewpoint
        (-0.3100, 29.8900), # Lake Edward Shoreline Game Track
        (-0.3800, 29.8500), # Edward Flats Wildlife Corridor
    ],
    # 9. Katunguru Bridge to Edward Flats & Ishasha River Fig Trees (Tree Lions)
    [
        (-0.1450, 30.0650), # Katunguru Bridge
        (-0.2800, 29.9500), # Kasese-Ishasha Wildlife Spine
        (-0.3800, 29.8500), # Edward Flats Wildlife Corridor
        (-0.4800, 29.7900), # Kigezi Savanna Boundary
        (-0.5500, 29.7500), # Ishasha Sector North Gate
        (-0.5840, 29.7420), # Ishasha River Fig Trees (Tree Lions)
        (-0.6800, 29.7100), # Ntungwe River Escarpment Track
    ],
    # 10. Ishasha to Kihihi to Kayonza to Bwindi Buhoma
    [
        (-0.6800, 29.7100), # Ntungwe River
        (-0.7500, 29.7000), # Kihihi Savanna Road
        (-0.8900, 29.6600), # Butogota Trading Centre
        (-0.9200, 29.6500), # Kayonza Valley Approach
        (-0.9850, 29.6150), # Bwindi Buhoma Gorilla Sanctuary Hub
    ],
    # 11. Bwindi Mountain Ridge Pass: Buhoma to The Neck to Rushaga
    [
        (-0.9850, 29.6150), # Bwindi Buhoma
        (-0.9900, 29.6600), # Mukono Ridge Road
        (-1.0100, 29.6700), # The Neck Valley Pass
        (-1.0330, 29.6800), # Bwindi Montane Ridge
        (-1.0540, 29.7020), # Rushaga Gorilla Trekking Trailhead
    ],
    # 12. Rushaga to Lake Bunyonyi Scenic Rim
    [
        (-1.0540, 29.7020), # Rushaga
        (-1.1000, 29.6800), # Rubuguri Mountain Road
        (-1.2200, 29.8200), # Muko Junction
        (-1.2700, 29.9200), # Lake Bunyonyi Western Shores
        (-1.2850, 29.9850), # Lake Bunyonyi Terraced Islands & Crater Rim
    ],
]

TANZANIA_CORRIDORS: list[list[tuple[float, float]]] = [
    # 1. Arusha to Makuyuni Crossroads (A104)
    [
        (-3.3670, 36.6830), # Arusha Coffee Lodge Gateway
        (-3.3850, 36.5800), # Kisongo
        (-3.4500, 36.3500), # Monduli Plains Transit
        (-3.5500, 35.9500), # Makuyuni Crossroads
    ],
    # 2. Makuyuni to Tarangire National Park
    [
        (-3.5500, 35.9500), # Makuyuni Crossroads
        (-3.7500, 36.0500), # Tarangire River North Gate
        (-3.8500, 36.0000), # Tarangire Treetops & Baobabs
    ],
    # 3. Makuyuni to Lake Manyara & Karatu (B144)
    [
        (-3.5500, 35.9500), # Makuyuni Crossroads
        (-3.3500, 35.8500), # Mto wa Mbu Cultural Village
        (-3.6000, 35.8000), # Lake Manyara Alkaline Flamingos
        (-3.4000, 35.7500), # Great Rift Valley Wall Switchbacks
        (-3.3400, 35.6600), # Karatu Red Soil Approach
        (-3.2500, 35.5000), # Karatu Highlands
    ],
    # 4. Karatu to Ngorongoro Loduare Gate to Crater Rim Road
    [
        (-3.2500, 35.5000), # Karatu Highlands
        (-3.2000, 35.4800), # Ngorongoro Loduare Conservation Gate
        (-3.1800, 35.5200), # Crater Rim Road
    ],
    # 5. Ngorongoro Crater Rim down Seneto Descent to Crater Floor
    [
        (-3.1800, 35.5200), # Crater Rim Road
        (-3.1500, 35.4900), # Seneto Descent Pass
        (-3.2160, 35.5340), # Ngorongoro Crater Floor (Black Rhinos)
        (-3.2300, 35.5100), # Lerai Forest
    ],
    # 6. Crater Rim to Olduvai Gorge to Naabi Hill Gate
    [
        (-3.1800, 35.5200), # Crater Rim
        (-3.1200, 35.3200), # Seneto Ascent & Malanja Depression
        (-2.9900, 35.3500), # Olduvai Gorge Paleontological Site
        (-2.8350, 34.9950), # Naabi Hill Gate (Serengeti Plains Entrance)
    ],
    # 7. Naabi Hill Gate through Central Serengeti to Seronera Valley
    [
        (-2.8350, 34.9950), # Naabi Hill Gate
        (-2.6800, 34.9200), # Simba Kopjes Granite Outcrops
        (-2.5500, 34.7800), # Moru Kopjes Lion Sanctuary
        (-2.4400, 34.8250), # Seronera River Valley Hippo Pools
    ],
    # 8. Seronera to Retima Hippo Pool to Lobo Kopjes
    [
        (-2.4400, 34.8250), # Seronera Valley
        (-2.2500, 34.8500), # Retima Hippo Pool & Balloon Launchpad
        (-2.0500, 34.9500), # Togoro Plains Migration Trail
        (-1.8500, 35.0500), # Lobo Kopjes Northern Ridge
    ],
    # 9. Lobo Kopjes to Kogatende Mara River Crossing & Lamai Wedge
    [
        (-1.8500, 35.0500), # Lobo Kopjes
        (-1.6800, 35.0800), # Mara Savanna Approach
        (-1.6000, 34.9200), # Kogatende Airstrip & Mara Crossing
        (-1.5500, 35.0500), # Sayari Camp & Mara River Ford #4
        (-1.4800, 35.0200), # Lamai Wedge Northern Wilderness
    ],
]

NEPAL_CORRIDORS: list[list[tuple[float, float]]] = [
    # Bhote Koshi / Trishuli River Gorge Centerline & Pasang Lhamu Highway Corridor
    [
        (28.3325, 85.4848), # Upper Lende Khola Glacial Gorge Source
        (28.3263, 85.4694), # Upper Lende Bend #1
        (28.3204, 85.4517), # Upper Lende Canyon Reach
        (28.3132, 85.4375), # Tibet Gorge Approach
        (28.3087, 85.4241), # Kerung Gorge Upper Narrow
        (28.3029, 85.4119), # Kerung Valley Steep Drop
        (28.2943, 85.3999), # Lende–Kerung Confluence
        (28.2856, 85.3883), # Friendship Bridge Upstream Approach
        (28.2793, 85.3802), # Immediate Post-Collapse Viewpoint
        (28.2784, 85.3792), # Kerung–Rasuwagadhi Friendship Bridge
        (28.2781, 85.3788), # Rasuwagadhi Customs & EV Yard
        (28.2747, 85.3779), # Rasuwagadhi Hydropower Headworks
        (28.2580, 85.3740), # Timure Canyon Reach
        (28.2250, 85.3620), # Tatopani Hot Springs
        (28.1620, 85.3340), # Syaphrubesi Suspension Bridge Hub
        (28.0850, 85.2450), # Mailung River Gorge
        (27.9850, 85.1850), # Trishuli Valley Highway
    ]
]

RWENZORI_CORRIDORS: list[list[tuple[float, float]]] = [
    # Nyakalengija Base to Margherita Peak Summit (Mount Stanley Central Circuit Ascent)
    [
        (0.3486, 30.0250), # Nyakalengija RMS Basecamp & Park Gate (1,615m)
        (0.3502, 30.0120), # Mubuku River Valley Trailhead
        (0.3520, 29.9980), # Montane Forest Lower Reach
        (0.3540, 29.9880), # Kurt Shafer Bridge & Mahoma Confluence (2,050m)
        (0.3562, 29.9760), # Mahoma Ridge Bamboo Switchbacks
        (0.3595, 29.9650), # Nyabitaba Hut Perch (2,651m)
        (0.3620, 29.9550), # Mubuku River Suspension Bridge #2
        (0.3645, 29.9470), # Heather & Moss Forest Zone
        (0.3660, 29.9400), # Guy Yeoman Junction Trail
        (0.3690, 29.9320), # Nyamuleju Rock Shelter (3,300m)
        (0.3720, 29.9240), # Giant Heather Forest Descent
        (0.3750, 29.9150), # John Matte Hut (3,505m)
        (0.3770, 29.9070), # Lower Bigo Bog Boardwalks (Lobelia Zone)
        (0.3785, 29.9010), # Upper Bigo Bog & Stream Crossing
        (0.3792, 29.8970), # Bujuku Valley Glacial Moraine
        (0.3800, 29.8920), # Lake Bujuku Shoreline (3,920m)
        (0.3812, 29.8880), # Lake Bujuku North Shore
        (0.3820, 29.8850), # Bujuku Hut (3,962m)
        (0.3828, 29.8820), # Scott Elliot Pass Junction
        (0.3835, 29.8800), # Elena Glacier Moraine Ramp
        (0.3840, 29.8780), # Elena Glacier Hut & Rocky Ridge (4,541m)
        (0.3846, 29.8760), # Stanley Plateau Ice Field Entry (4,750m)
        (0.3850, 29.8745), # Margherita Glacier Fixed Ropes (4,850m)
        (0.3855, 29.8719), # Margherita Peak Summit (5,109m)
    ]
]


class RoadGraph:
    """Topological graph of drivable roads, tracks, passes, and river corridors."""

    def __init__(self, corridors: list[list[tuple[float, float]]]):
        self.nodes: list[tuple[float, float]] = []
        self.adj: dict[int, list[tuple[int, float, list[tuple[float, float]]]]] = {}
        self._build(corridors)

    def _get_or_add_node(self, pt: tuple[float, float], tolerance_km: float = 0.5) -> int:
        for idx, node in enumerate(self.nodes):
            if haversine_km(node[0], node[1], pt[0], pt[1]) <= tolerance_km:
                return idx
        idx = len(self.nodes)
        self.nodes.append(pt)
        self.adj[idx] = []
        return idx

    def _build(self, corridors: list[list[tuple[float, float]]]) -> None:
        for corridor in corridors:
            for i in range(len(corridor) - 1):
                p1 = corridor[i]
                p2 = corridor[i + 1]
                u = self._get_or_add_node(p1)
                v = self._get_or_add_node(p2)
                if u == v:
                    continue
                # Densify polyline between points
                polyline = interpolate_segment(p1, p2, max_step_km=0.4)
                dist = sum(
                    haversine_km(polyline[k][0], polyline[k][1], polyline[k + 1][0], polyline[k + 1][1])
                    for k in range(len(polyline) - 1)
                )
                self.adj[u].append((v, dist, polyline))
                self.adj[v].append((u, dist, list(reversed(polyline))))

    def find_nearest_node(self, lat: float, lng: float) -> tuple[int, float]:
        """Find the index of the nearest node in the graph and the distance in km."""
        best_idx = 0
        best_dist = float("inf")
        for idx, node in enumerate(self.nodes):
            d = haversine_km(lat, lng, node[0], node[1])
            if d < best_dist:
                best_dist = d
                best_idx = idx
        return best_idx, best_dist

    def shortest_path(self, start_idx: int, end_idx: int) -> list[tuple[float, float]]:
        """Dijkstra shortest path along road network returning full polyline."""
        if start_idx == end_idx:
            return [self.nodes[start_idx]]

        distances = {start_idx: 0.0}
        prev_node: dict[int, int] = {}
        prev_geom: dict[int, list[tuple[float, float]]] = {}
        pq = [(0.0, start_idx)]

        while pq:
            curr_dist, u = heapq.heappop(pq)
            if curr_dist > distances.get(u, float("inf")):
                continue
            if u == end_idx:
                break

            for v, weight, geom in self.adj.get(u, []):
                new_dist = curr_dist + weight
                if new_dist < distances.get(v, float("inf")):
                    distances[v] = new_dist
                    prev_node[v] = u
                    prev_geom[v] = geom
                    heapq.heappush(pq, (new_dist, v))

        if end_idx not in prev_node:
            # Graph disconnected between start and end; direct interpolation fallback
            return interpolate_segment(self.nodes[start_idx], self.nodes[end_idx], max_step_km=1.5)

        # Reconstruct path
        path_segments: list[list[tuple[float, float]]] = []
        curr = end_idx
        while curr in prev_node:
            p = prev_node[curr]
            geom = prev_geom[curr]
            path_segments.append(geom)
            curr = p

        path_segments.reverse()
        full_coords: list[tuple[float, float]] = []
        for i, seg in enumerate(path_segments):
            if i == 0:
                full_coords.extend(seg)
            else:
                full_coords.extend(seg[1:])
        return full_coords


JINJA_NILE_CORRIDORS: list[list[tuple[float, float]]] = [
    # Victoria Nile River Water Channel (Jinja Source of the Nile to Itanda Falls & Wildwaters Island)
    [
        (0.4185, 33.1935),  # Source of the Nile / Lake Victoria outflow
        (0.4280, 33.1870),  # Speke Monument / Nile River Park
        (0.4350, 33.1840),  # Historic Rippon Falls Pool
        (0.4435, 33.1810),  # Owen Falls / Nalubaale Hydro Station
        (0.4520, 33.1780),  # Kiira Channel Confluence
        (0.4680, 33.1720),  # Upper Nile Broad Channel
        (0.4841, 33.1636),  # Nile River Explorers Campsite & Launch
        (0.4920, 33.1510),  # Bujagali Reservoir Upper Reach
        (0.4983, 33.1375),  # Bujagali Dam / Former Falls Pool
        (0.5060, 33.1250),  # Kyabirwa Channel
        (0.5140, 33.1160),  # Jaws Rapid (Class 3+)
        (0.5210, 33.1090),  # Pyramid Wave Train (Class 3)
        (0.5280, 33.1020),  # Tubala & Super Hole (Class 4)
        (0.5360, 33.0960),  # The Haven Approach Reach
        (0.5420, 33.0905),  # The Haven Eco River Lodge Shoreline
        (0.5450, 33.0880),  # Overtime Rapid (Class 5 Waterfall Drop)
        (0.5510, 33.0830),  # Retrospect Wave & Camp
        (0.5590, 33.0760),  # Namatala Mid-River Island Channel
        (0.5670, 33.0700),  # Bubugo Rapid (Class 3-4)
        (0.5750, 33.0645),  # The Bad Place (Class 5 Monster Hole)
        (0.5840, 33.0590),  # Busowoko Falls Rocky Narrows
        (0.5920, 33.0550),  # Kalagala Falls Cataract Channel
        (0.5950, 33.0530),  # Lemala Wildwaters Private Island Lodge
        (0.6002, 33.0577),  # Itanda Falls ('The Butcher' Class 5+ Roaring Cataracts)
        (0.6090, 33.0540),  # Vengeance Rapid (Class 4/5)
        (0.6170, 33.0505),  # Hair of the Dog & Nile Special Play Wave
        (0.6250, 33.0480),  # Take-out Eddy & Lower River Camp
    ]
]


# Pre-built regional road graphs
_GRAPHS = {
    "uganda": RoadGraph(UGANDA_CORRIDORS),
    "tanzania": RoadGraph(TANZANIA_CORRIDORS),
    "nepal": RoadGraph(NEPAL_CORRIDORS),
    "rwenzori": RoadGraph(RWENZORI_CORRIDORS),
    "jinja_nile": RoadGraph(JINJA_NILE_CORRIDORS),
}


def detect_region(waypoints: list[tuple[float, float]]) -> str:
    """Detect whether waypoints belong to Uganda, Tanzania, Nepal, Rwenzori, Jinja Nile, or other."""
    if not waypoints:
        return "uganda"
    avg_lat = sum(p[0] for p in waypoints) / len(waypoints)
    avg_lng = sum(p[1] for p in waypoints) / len(waypoints)

    if 25.0 <= avg_lat <= 32.0 and 80.0 <= avg_lng <= 90.0:
        return "nepal"
    if -5.0 <= avg_lat <= 0.0 and 34.0 <= avg_lng <= 39.0:
        return "tanzania"
    if 0.30 <= avg_lat <= 0.45 and 29.80 <= avg_lng <= 30.10:
        return "rwenzori"
    if 0.40 <= avg_lat <= 0.70 and 33.00 <= avg_lng <= 33.25:
        return "jinja_nile"
    if -2.5 <= avg_lat <= 4.0 and 29.0 <= avg_lng <= 35.0:
        return "uganda"
    return "other"


def remove_reversals(
    coords: list[tuple[float, float]],
    threshold_deg: float = 100.0,
) -> list[tuple[float, float]]:
    """Eliminate sharp out-and-back reversals, loops, and spikes from a trajectory."""
    if len(coords) < 3:
        return coords
    cleaned = [coords[0]]
    for pt in coords[1:]:
        if abs(pt[0] - cleaned[-1][0]) < 1e-6 and abs(pt[1] - cleaned[-1][1]) < 1e-6:
            continue
        cleaned.append(pt)

    changed = True
    iterations = 0
    while changed and len(cleaned) >= 3 and iterations < 10:
        iterations += 1
        changed = False
        new_pts = [cleaned[0]]
        i = 1
        while i < len(cleaned) - 1:
            p0 = new_pts[-1]
            p1 = cleaned[i]
            p2 = cleaned[i + 1]
            v1_x = (p1[1] - p0[1]) * math.cos(math.radians(p0[0]))
            v1_y = p1[0] - p0[0]
            d1 = math.hypot(v1_x, v1_y)
            v2_x = (p2[1] - p1[1]) * math.cos(math.radians(p1[0]))
            v2_y = p2[0] - p1[0]
            d2 = math.hypot(v2_x, v2_y)
            if d1 < 1e-6 or d2 < 1e-6:
                i += 1
                changed = True
                continue
            dot = max(-1.0, min(1.0, (v1_x * v2_x + v1_y * v2_y) / (d1 * d2)))
            ang = math.degrees(math.acos(dot))
            if ang > threshold_deg:
                changed = True
                i += 1
            else:
                new_pts.append(p1)
                i += 1
        new_pts.append(cleaned[-1])
        cleaned = new_pts
    return cleaned


def snap_to_road_network(
    waypoints: list[tuple[float, float]],
    region: str = "auto",
) -> list[tuple[float, float]]:
    """Snap a sequence of waypoints (lat, lng) to actual roads and return [lng, lat] coordinates.

    Supports tourist edits: when a tourist inserts or moves a stop, the route
    connects from the stop to the nearest road entry node, follows the road
    network, and connects to the next stop.

    Returns: list of [longitude, latitude] pairs suitable for GeoJSON LineString
    and Cesium polyline positions.
    """
    if len(waypoints) < 2:
        return [[p[1], p[0]] for p in waypoints]

    # If already a dense polyline (e.g. from GPS or already snapped), preserve it directly without re-routing
    if len(waypoints) >= 40:
        cleaned_dense = remove_reversals([(p[0], p[1]) for p in waypoints])
        return [[round(p[1], 6), round(p[0], 6)] for p in cleaned_dense]

    reg = detect_region(waypoints) if region == "auto" else region
    if reg not in _GRAPHS:
        cleaned_dense = remove_reversals([(p[0], p[1]) for p in waypoints])
        return [[round(p[1], 6), round(p[0], 6)] for p in cleaned_dense]
    graph = _GRAPHS[reg]

    snapped_latlng: list[tuple[float, float]] = []

    for i in range(len(waypoints) - 1):
        w1 = waypoints[i]
        w2 = waypoints[i + 1]

        n1, d1 = graph.find_nearest_node(w1[0], w1[1])
        n2, d2 = graph.find_nearest_node(w2[0], w2[1])

        # If waypoints are within reasonable distance of the road corridor (< 120 km)
        if d1 < 120.0 and d2 < 120.0:
            if n1 == n2:
                # Same local road corridor vicinity: direct smooth forward interpolation
                leg_coords = interpolate_segment(w1, w2, max_step_km=1.0)
            else:
                road_leg = graph.shortest_path(n1, n2)

                # Connect w1 to nearest road entry if off-road
                if d1 > 0.3:
                    approach = interpolate_segment(w1, graph.nodes[n1], max_step_km=1.0)
                    leg_coords = approach + road_leg[1:]
                else:
                    leg_coords = [w1] + road_leg[1:]

                # Connect road exit to w2 if off-road without doubling back
                if d2 > 0.3:
                    departure = interpolate_segment(graph.nodes[n2], w2, max_step_km=1.0)
                    leg_coords = leg_coords[:-1] + departure
                else:
                    leg_coords[-1] = w2
        else:
            # Fallback for arbitrary points far outside road network
            leg_coords = interpolate_segment(w1, w2, max_step_km=2.0)

        if not snapped_latlng:
            snapped_latlng.extend(leg_coords)
        else:
            snapped_latlng.extend(leg_coords[1:])

    # Clean out any back-and-forth spikes or reversals
    cleaned_coords = remove_reversals(snapped_latlng)

    # Return as [lng, lat] (standard GeoJSON / Mapbox / Cesium order)
    return [(round(lng, 6), round(lat, 6)) for lat, lng in cleaned_coords]
