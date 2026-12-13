"""
Proximity Feature Generator
============================
Computes:
  - distance_to_road_m   : distance in metres to nearest road
  - distance_to_river_m  : distance in metres to nearest river/stream
  - road_density         : road length within 1km radius (km/km²)
  - river_order          : Strahler stream order of nearest river

Data sources (free, no login):
  Roads  → OpenStreetMap via Overpass API
  Rivers → OpenStreetMap via Overpass API
  Both   → optionally from local GeoTIFF raster if pre-computed

Kerala context:
  - Road cuts through Western Ghats = #1 anthropogenic trigger
  - NH 66, NH 183, NH 766 cut through high-risk zones
  - Rivers: Periyar, Chaliyar, Kabani, Kunthi all undercut slopes
"""

import math
import time
import json
import requests
import numpy as np
from pathlib import Path

# Overpass API endpoint (free, no key needed)
OVERPASS_URL = "https://overpass-api.de/api/interpreter"

# Cache file to avoid repeated API calls for same area
CACHE_DIR = Path(__file__).parent.parent / "data" / "proximity_cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)


# ── Haversine distance ────────────────────────────────────────
def haversine_m(lat1, lon1, lat2, lon2):
    """Distance in metres between two lat/lon points."""
    R = 6371000.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2
         + math.cos(math.radians(lat1))
         * math.cos(math.radians(lat2))
         * math.sin(dlon / 2) ** 2)
    return R * 2 * math.asin(math.sqrt(a))


def min_distance_to_ways(lat, lon, ways):
    """
    Find minimum distance from (lat,lon) to any node in a list of OSM ways.
    Each way is a list of (lat, lon) node tuples.
    """
    min_d = float("inf")
    for way in ways:
        for node_lat, node_lon in way:
            d = haversine_m(lat, lon, node_lat, node_lon)
            if d < min_d:
                min_d = d
    return min_d


# ── Cache helpers ─────────────────────────────────────────────
def _cache_key(lat, lon, feature_type, radius):
    """Round to 0.05° grid for cache hits (~5km cells)."""
    grid_lat = round(lat / 0.05) * 0.05
    grid_lon = round(lon / 0.05) * 0.05
    return CACHE_DIR / f"{feature_type}_{grid_lat:.2f}_{grid_lon:.2f}_{radius}.json"


def _load_cache(cache_path):
    try:
        if cache_path.exists():
            age_hours = (time.time() - cache_path.stat().st_mtime) / 3600
            if age_hours < 72:  # cache valid for 72 hours
                return json.loads(cache_path.read_text())
    except Exception:
        pass
    return None


def _save_cache(cache_path, data):
    try:
        cache_path.write_text(json.dumps(data))
    except Exception:
        pass


# ── Overpass API queries ──────────────────────────────────────
def fetch_roads_osm(lat, lon, radius_m=2000):
    """
    Fetch road geometries from OpenStreetMap within radius_m metres.

    Road types included (all cause slope destabilisation):
      - motorway, trunk, primary, secondary  (major cuts)
      - tertiary, unclassified, residential  (minor cuts)
      - track                                (forest roads)
    """
    cache_path = _cache_key(lat, lon, "roads", radius_m)
    cached     = _load_cache(cache_path)
    if cached is not None:
        return cached

    query = f"""
    [out:json][timeout:30];
    (
      way["highway"~"motorway|trunk|primary|secondary|tertiary|
                     unclassified|residential|track|service"]
         (around:{radius_m},{lat},{lon});
    );
    out geom;
    """
    try:
        resp = requests.post(
            OVERPASS_URL,
            data={"data": query},
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()

        ways = []
        for element in data.get("elements", []):
            if element.get("type") == "way" and "geometry" in element:
                nodes = [(n["lat"], n["lon"]) for n in element["geometry"]]
                if nodes:
                    ways.append(nodes)

        _save_cache(cache_path, ways)
        return ways

    except Exception as e:
        print(f"[OSM Roads] API error: {e}")
        return []


def fetch_rivers_osm(lat, lon, radius_m=2000):
    """
    Fetch river/stream geometries from OpenStreetMap.

    Waterway types included:
      - river      (major rivers — high undercutting risk)
      - stream     (seasonal streams — very common in Kerala)
      - canal      (irrigation canals)
      - drain      (drainage channels)
    """
    cache_path = _cache_key(lat, lon, "rivers", radius_m)
    cached     = _load_cache(cache_path)
    if cached is not None:
        return cached

    query = f"""
    [out:json][timeout:30];
    (
      way["waterway"~"river|stream|canal|drain|ditch"]
         (around:{radius_m},{lat},{lon});
    );
    out geom;
    """
    try:
        resp = requests.post(
            OVERPASS_URL,
            data={"data": query},
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()

        ways = []
        for element in data.get("elements", []):
            if element.get("type") == "way" and "geometry" in element:
                nodes    = [(n["lat"], n["lon"]) for n in element["geometry"]]
                way_type = element.get("tags", {}).get("waterway", "stream")
                if nodes:
                    ways.append({"nodes": nodes, "type": way_type})

        _save_cache(cache_path, ways)
        return ways

    except Exception as e:
        print(f"[OSM Rivers] API error: {e}")
        return []


# ── Road density ──────────────────────────────────────────────
def compute_road_density(ways, radius_m=1000):
    """
    Compute total road length (km) within radius / area (km²).
    Returns road density in km/km².
    High density → more slope cuts → higher landslide risk.
    """
    if not ways:
        return 0.0

    total_km = 0.0
    for way in ways:
        for i in range(len(way) - 1):
            segment_m = haversine_m(
                way[i][0], way[i][1],
                way[i+1][0], way[i+1][1],
            )
            total_km += segment_m / 1000.0

    area_km2 = math.pi * (radius_m / 1000.0) ** 2
    return round(total_km / area_km2, 4)


# ── River order classification ────────────────────────────────
def classify_river_order(river_type):
    """
    Approximate Strahler stream order from OSM waterway tag.
    Higher order = larger river = more undercutting potential.
    """
    order_map = {
        "river" : 5,
        "canal" : 4,
        "stream": 3,
        "drain" : 2,
        "ditch" : 1,
    }
    return order_map.get(river_type, 2)


# ── Susceptibility score from distance ───────────────────────
def road_susceptibility_score(distance_m):
    """
    Convert distance-to-road to a 0–10 risk score.
    Based on research: most road-triggered landslides within 500m of cut.
    """
    if distance_m <   50: return 10   # on the road cut itself
    if distance_m <  100: return 9
    if distance_m <  200: return 8
    if distance_m <  300: return 7
    if distance_m <  500: return 6
    if distance_m < 1000: return 4
    if distance_m < 2000: return 2
    return 1


def river_susceptibility_score(distance_m, river_order=3):
    """
    Convert distance-to-river + river order to a 0–10 risk score.
    Larger rivers = more undercutting = higher risk at same distance.
    """
    base_score = 0
    if distance_m <   50: base_score = 10
    elif distance_m < 100: base_score = 8
    elif distance_m < 200: base_score = 7
    elif distance_m < 400: base_score = 6
    elif distance_m < 700: base_score = 4
    elif distance_m < 1500: base_score = 2
    else: base_score = 1

    # Scale by stream order (order 5 river → +2 points)
    order_bonus = (river_order - 3) * 0.5
    return round(min(10, max(1, base_score + order_bonus)), 1)


# ── Main extraction function ──────────────────────────────────
def get_proximity_features(lat, lon, radius_m=2000, timeout=25):
    """
    Main function — returns all proximity features for a location.

    Args:
        lat, lon   : coordinates
        radius_m   : search radius in metres (default 2km)
        timeout    : max seconds to wait for OSM API

    Returns dict with:
        distance_to_road_m     : float
        distance_to_river_m    : float
        road_density_km_km2    : float
        nearest_river_type     : str
        nearest_river_order    : int
        road_risk_score        : float (0–10)
        river_risk_score       : float (0–10)
        proximity_risk_score   : float (0–10, combined)
    """
    result = {
        "distance_to_road_m"   : 9999.0,
        "distance_to_river_m"  : 9999.0,
        "road_density_km_km2"  : 0.0,
        "nearest_river_type"   : "unknown",
        "nearest_river_order"  : 2,
        "road_risk_score"      : 1.0,
        "river_risk_score"     : 1.0,
        "proximity_risk_score" : 1.0,
    }

    # ── Roads ─────────────────────────────────────────────────
    roads = fetch_roads_osm(lat, lon, radius_m)
    if roads:
        d_road = min_distance_to_ways(lat, lon, roads)
        result["distance_to_road_m"]  = round(d_road, 1)
        result["road_density_km_km2"] = compute_road_density(roads, radius_m)
        result["road_risk_score"]     = road_susceptibility_score(d_road)

    # ── Rivers ────────────────────────────────────────────────
    rivers = fetch_rivers_osm(lat, lon, radius_m)
    if rivers:
        min_d        = float("inf")
        nearest_type = "stream"
        for river in rivers:
            nodes = river["nodes"] if isinstance(river, dict) else river
            rtype = river["type"]  if isinstance(river, dict) else "stream"
            d = min_distance_to_ways(lat, lon, [nodes])
            if d < min_d:
                min_d        = d
                nearest_type = rtype

        order = classify_river_order(nearest_type)
        result["distance_to_river_m"]  = round(min_d, 1)
        result["nearest_river_type"]   = nearest_type
        result["nearest_river_order"]  = order
        result["river_risk_score"]     = river_susceptibility_score(min_d, order)

    # ── Combined proximity risk ────────────────────────────────
    # Weighted: roads 55%, rivers 45% (roads more impactful in Kerala)
    result["proximity_risk_score"] = round(
        result["road_risk_score"] * 0.55 + result["river_risk_score"] * 0.45, 2
    )

    return result


# ── Fallback: estimate from terrain features ──────────────────
def estimate_proximity_from_terrain(elevation, slope):
    """
    If OSM API is unavailable, estimate proximity risk from terrain.
    - Low elevation + low slope → likely near roads/rivers in plains
    - High elevation + high slope → likely near Ghats roads
    """
    # Road proximity estimate: lower elevation = more roads
    road_dist_est = max(50, min(3000, elevation * 2 + slope * 10))

    # River proximity estimate: higher TWI = closer to water
    river_dist_est = max(30, min(2000, elevation * 1.5))

    return {
        "distance_to_road_m"   : round(road_dist_est,  1),
        "distance_to_river_m"  : round(river_dist_est, 1),
        "road_density_km_km2"  : round(2.5 - elevation / 2000, 2),
        "nearest_river_type"   : "stream",
        "nearest_river_order"  : 3,
        "road_risk_score"      : road_susceptibility_score(road_dist_est),
        "river_risk_score"     : river_susceptibility_score(river_dist_est, 3),
        "proximity_risk_score" : round(
            road_susceptibility_score(road_dist_est) * 0.55 +
            river_susceptibility_score(river_dist_est, 3) * 0.45, 2
        ),
        "_estimated": True,
    }
