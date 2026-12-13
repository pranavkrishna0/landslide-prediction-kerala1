"""
fetch_kerala_boundary.py
Fetches Kerala's administrative boundary from OSM via Overpass API,
simplifies it, and outputs a Python list ready to paste into app.py
as KERALA_BORDER.
"""

import requests
import json

OVERPASS_URL = "https://overpass-api.de/api/interpreter"

# Query by ISO 3166-2 code instead of a hardcoded relation ID (more robust)
QUERY = """
[out:json][timeout:90];
relation["ISO3166-2"="IN-KL"]["admin_level"="4"];
out body;
>;
out geom;
"""
def fetch_kerala_relation():
    headers = {"User-Agent": "KeralaBoundaryFetch/1.0 (research project)"}
    resp = requests.post(
        OVERPASS_URL,
        data={"data": QUERY},
        headers=headers,
        timeout=90,
    )
    resp.raise_for_status()
    return resp.json()

def extract_outer_ring(osm_json):
    """
    Stitch together all 'outer' ways of the relation into ordered rings.
    Returns the largest ring (the main Kerala landmass) as a list of (lat, lon).
    """
    ways = {}
    for el in osm_json["elements"]:
        if el["type"] == "way":
            ways[el["id"]] = [(pt["lat"], pt["lon"]) for pt in el["geometry"]]

    relations = [el for el in osm_json["elements"] if el["type"] == "relation"]
    if not relations:
        raise RuntimeError(
            "No relation found in Overpass response. "
            "Dumping raw response for debugging:\n"
            + json.dumps(osm_json, indent=2)[:2000]
        )
    rel = relations[0]

    outer_ids = [m["ref"] for m in rel["members"]
                 if m["type"] == "way" and m.get("role") == "outer"]

    if not outer_ids:
        raise RuntimeError("Relation found but has no 'outer' way members.")

    # Stitch ways end-to-end into closed rings
    segments = [ways[i] for i in outer_ids if i in ways]
    if not segments:
        raise RuntimeError(
            f"Relation references {len(outer_ids)} outer ways, "
            "but none of their geometries were returned. "
            "Check that 'out geom;' is producing way geometries."
        )

    rings = []
    used = [False] * len(segments)

    while not all(used):
        start = next(i for i, u in enumerate(used) if not u)
        ring = list(segments[start])
        used[start] = True
        changed = True
        while changed:
            changed = False
            for i, seg in enumerate(segments):
                if used[i]:
                    continue
                if seg[0] == ring[-1]:
                    ring.extend(seg[1:]); used[i] = True; changed = True
                elif seg[-1] == ring[-1]:
                    ring.extend(reversed(seg[:-1])); used[i] = True; changed = True
                elif seg[-1] == ring[0]:
                    ring = list(seg[:-1]) + ring; used[i] = True; changed = True
                elif seg[0] == ring[0]:
                    ring = list(reversed(seg[1:])) + ring; used[i] = True; changed = True
        rings.append(ring)

    # Return largest ring by point count (main landmass, ignoring islands/enclaves)
    rings.sort(key=len, reverse=True)
    return rings[0]

def rdp_simplify(points, epsilon):
    """Ramer-Douglas-Peucker simplification on (lat, lon) points."""
    if len(points) < 3:
        return points

    def perpendicular_distance(pt, line_start, line_end):
        x, y = pt
        x1, y1 = line_start
        x2, y2 = line_end
        if (x1, y1) == (x2, y2):
            return ((x - x1) ** 2 + (y - y1) ** 2) ** 0.5
        num = abs((x2 - x1) * (y - y1) - (x - x1) * (y2 - y1))
        den = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
        return num / den

    dmax, index = 0, 0
    for i in range(1, len(points) - 1):
        d = perpendicular_distance(points[i], points[0], points[-1])
        if d > dmax:
            index, dmax = i, d

    if dmax > epsilon:
        left = rdp_simplify(points[:index + 1], epsilon)
        right = rdp_simplify(points[index:], epsilon)
        return left[:-1] + right
    else:
        return [points[0], points[-1]]

def main():
    print("Fetching Kerala boundary from OSM Overpass API...")
    osm_json = fetch_kerala_relation()

    print(f"Response contains {len(osm_json.get('elements', []))} elements")
    types_seen = {}
    for el in osm_json.get("elements", []):
        types_seen[el["type"]] = types_seen.get(el["type"], 0) + 1
    print(f"Element types: {types_seen}")

    print("Stitching ways into ring...")
    ring = extract_outer_ring(osm_json)
    print(f"Raw ring has {len(ring)} points")

    # Simplify — tune epsilon to control point count
    for eps in (0.005, 0.01, 0.02):
        simplified = rdp_simplify(ring, eps)
        print(f"epsilon={eps}: {len(simplified)} points")

    final = rdp_simplify(ring, 0.01)

    if final[0] != final[-1]:
        final.append(final[0])

    with open("kerala_border.py", "w") as f:
        f.write("KERALA_BORDER = [\n")
        for i in range(0, len(final), 5):
            row = final[i:i+5]
            f.write("    " + ", ".join(f"({lat:.4f},{lon:.4f})" for lat, lon in row) + ",\n")
        f.write("]\n")

    print(f"\nWrote {len(final)} points to kerala_border.py")
    print("Copy KERALA_BORDER into app.py, replacing the existing definition.")

if __name__ == "__main__":
    main()