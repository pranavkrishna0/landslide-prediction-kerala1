"""
Kerala Landslide Susceptibility Prediction — Flask Backend
==========================================================
MSc Computer Science Dissertation Project

Run:
    pip install -r requirements.txt
    python app.py
Then open: http://localhost:5000
"""

import io
import logging
import os
import pickle
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from flask import Flask, request, jsonify, render_template, send_file
from flask_cors import CORS
from utils.feature_extractor import FeatureExtractor
# Add after existing imports
from apscheduler.schedulers.background import BackgroundScheduler
from utils.realtime_monitor import (
    run_zone_check, ALERTS, ZONE_STATUS,
    MONITORING_ZONES, LAST_CHECK_TIME
)

try:
    from utils.proximity_features import get_proximity_features
    HAS_PROXIMITY = True
except ImportError:
    HAS_PROXIMITY = False

# ── Logging ───────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger(__name__)

# ── App Setup ─────────────────────────────────────────────────
app = Flask(__name__)
CORS(app)

BASE_DIR = Path(__file__).parent
MODEL_DIR = BASE_DIR / "model"
DATA_DIR  = BASE_DIR / "data"

_THREAD_POOL = ThreadPoolExecutor(max_workers=4)

# ── Global State ──────────────────────────────────────────────
MODELS     = {}
SCALERS    = {}
FEAT_NAMES = []
HISTORY    = []
_PROX_CACHE: dict = {}

FEATURE_IMPORTANCE = {
    "slope":      0.2341,
    "elevation":  0.1823,
    "twi":        0.1245,
    "rainfall_7d":0.1102,
    "ndvi":       0.0934,
    "curvature":  0.0812,
    "clay_pct":   0.0654,
    "aspect":     0.0421,
    "lulc_score": 0.0389,
    "soil_score": 0.0279,
}
HISTORICAL_SLIDES = [
    {"lat": 11.602, "lon": 76.082, "year": 2019, "location": "Puthumala, Wayanad",      "severity": "Very High"},  # ✅ Correct
    {"lat": 11.406, "lon": 76.235, "year": 2019, "location": "Kavalappara, Malappuram", "severity": "Very High"},  # 🔧 Fixed district + coords
    {"lat": 10.162, "lon": 77.013, "year": 2020, "location": "Rajamala, Idukki",        "severity": "High"},       # 🔧 Fixed year (2018→2020)
    {"lat":  9.950, "lon": 77.100, "year": 2020, "location": "Kokkayar, Idukki",        "severity": "High"},       # 🔧 Fixed district + coords
    {"lat": 11.280, "lon": 76.220, "year": 2023, "location": "Nilambur, Malappuram",    "severity": "High"},       # 🔧 Fixed longitude
    {"lat": 11.650, "lon": 76.100, "year": 2023, "location": "Meppadi, Wayanad",        "severity": "Very High"},  # ✅ Correct (verify year)
    {"lat":  9.870, "lon": 77.010, "year": 2018, "location": "Munnar, Idukki",          "severity": "High"},       # ✅ Acceptable
    {"lat":  9.750, "lon": 76.850, "year": 2021, "location": "Koottickal, Kottayam",    "severity": "High"},       # 🔧 Fixed district + coords
    {"lat": 10.290, "lon": 76.570, "year": 2018, "location": "Athirappilly, Thrissur",  "severity": "Moderate"},   # 🔧 Fixed coords
    {"lat": 11.530, "lon": 76.050, "year": 2021, "location": "Kalpetta, Wayanad",       "severity": "Moderate"},   # ✅ Correct
]
# Derived from OSM (ISO 3166-2: IN-KL), RDP-simplified to 42 major checkpoints.
KERALA_BORDER = [
    (11.7026, 76.4086), (11.7261, 76.4274), (11.7587, 76.4134), (11.7382, 76.3403), (11.8115, 76.2805),
    (11.8101, 76.2219), (11.8710, 76.1919), (11.8506, 76.1201), (11.9787, 76.1126), (11.9312, 76.0036),
    (11.9534, 75.8692), (11.9862, 75.8294), (12.0371, 75.8015), (12.0783, 75.8031), (12.0703, 75.7156),
    (12.1094, 75.7015), (12.0995, 75.6609), (12.1471, 75.6381), (12.1479, 75.5916), (12.2015, 75.5323),
    (12.2165, 75.5393), (12.2900, 75.4849), (12.2882, 75.4155), (12.3096, 75.4323), (12.3475, 75.4100),
    (12.3716, 75.4218), (12.4001, 75.3716), (12.4578, 75.3654), (12.4519, 75.3947), (12.4673, 75.4237),
    (12.5000, 75.4161), (12.5008, 75.3821), (12.4646, 75.3596), (12.4638, 75.3368), (12.4987, 75.3320),
    (12.5014, 75.3059), (12.5215, 75.3024), (12.5358, 75.2733), (12.5715, 75.2742), (12.5825, 75.2896),
    (12.5739, 75.3143), (12.5921, 75.3271), (12.6189, 75.2739), (12.5690, 75.2369), (12.5693, 75.2201),
    (12.5895, 75.2005), (12.6289, 75.2006), (12.6215, 75.1617), (12.6425, 75.1408), (12.6715, 75.1614),
    (12.6828, 75.1517), (12.6790, 75.1215), (12.7036, 75.0858), (12.6745, 75.0865), (12.6688, 75.0471),
    (12.7204, 75.0527), (12.7160, 75.0021), (12.7286, 75.0135), (12.7357, 74.9841), (12.7685, 75.0109),
    (12.7926, 75.0058), (12.7601, 74.8641), (12.4729, 74.9806), (12.3587, 75.0543), (12.0059, 75.2013),
    (12.0213, 75.2293), (12.0121, 75.2451), (11.8599, 75.3551), (11.8552, 75.3858), (11.7713, 75.4536),
    (11.7045, 75.5447), (11.6924, 75.5359), (11.4773, 75.6172), (11.4492, 75.6821), (11.3506, 75.7350),
    (11.1560, 75.7962), (11.1477, 75.8150), (11.0959, 75.8368), (10.7866, 75.9085), (10.4222, 76.0811),
    ( 9.9739, 76.2246), ( 9.9726, 76.2439), ( 9.4382, 76.3304), ( 9.0189, 76.5185), ( 8.9033, 76.5467),
    ( 8.8348, 76.6332), ( 8.4259, 76.9574), ( 8.3636, 76.9896), ( 8.2935, 77.0963), ( 8.3298, 77.1397),
    ( 8.3239, 77.1801), ( 8.3587, 77.1744), ( 8.3551, 77.1529), ( 8.3850, 77.1512), ( 8.3841, 77.1686),
    ( 8.4448, 77.2067), ( 8.4472, 77.2280), ( 8.5014, 77.2026), ( 8.5128, 77.2143), ( 8.4969, 77.2400),
    ( 8.5062, 77.2618), ( 8.5466, 77.2838), ( 8.6691, 77.2007), ( 8.6842, 77.2067), ( 8.7418, 77.1701),
    ( 8.7443, 77.1922), ( 8.7690, 77.1975), ( 8.7845, 77.2298), ( 8.8422, 77.2629), ( 8.8788, 77.2564),
    ( 8.9257, 77.1932), ( 8.9536, 77.1967), ( 9.0218, 77.1465), ( 9.0454, 77.1675), ( 9.0469, 77.1974),
    ( 9.1005, 77.2125), ( 9.1521, 77.2665), ( 9.1818, 77.2651), ( 9.1884, 77.2515), ( 9.2170, 77.2818),
    ( 9.3013, 77.2830), ( 9.3109, 77.2996), ( 9.3367, 77.3001), ( 9.3371, 77.3252), ( 9.4411, 77.3493),
    ( 9.4601, 77.3659), ( 9.4595, 77.3925), ( 9.5090, 77.4124), ( 9.5275, 77.4004), ( 9.5192, 77.3852),
    ( 9.5352, 77.3654), ( 9.5669, 77.3503), ( 9.6022, 77.3612), ( 9.5734, 77.3395), ( 9.6026, 77.3178),
    ( 9.5728, 77.2699), ( 9.5816, 77.2342), ( 9.6135, 77.2088), ( 9.6128, 77.1659), ( 9.6949, 77.2067),
    ( 9.7233, 77.2044), ( 9.7299, 77.2235), ( 9.7879, 77.2227), ( 9.7979, 77.2467), ( 9.8225, 77.2220),
    ( 9.8514, 77.2370), ( 9.8776, 77.2122), ( 9.9043, 77.2183), ( 9.9513, 77.2465), ( 9.9647, 77.2729),
    (10.0127, 77.2531), (10.0302, 77.2618), (10.1058, 77.2013), (10.1299, 77.2379), (10.1297, 77.2742),
    (10.1842, 77.2753), (10.2200, 77.2953), (10.2366, 77.2810), (10.2303, 77.2590), (10.2633, 77.2631),
    (10.3142, 77.2291), (10.3522, 77.2368), (10.3575, 77.1750), (10.2838, 77.0435), (10.2560, 77.0453),
    (10.2204, 76.9825), (10.2359, 76.9106), (10.2766, 76.8734), (10.2986, 76.8732), (10.2851, 76.8482),
    (10.3039, 76.8302), (10.3688, 76.8486), (10.4232, 76.8162), (10.5373, 76.8431), (10.5973, 76.8382),
    (10.6028, 76.8177), (10.6233, 76.8109), (10.6358, 76.8145), (10.6394, 76.8826), (10.6854, 76.8663),
    (10.7795, 76.9077), (10.8085, 76.8994), (10.8192, 76.8481), (10.8389, 76.8537), (10.8730, 76.8280),
    (10.8911, 76.7408), (10.9305, 76.6593), (11.0390, 76.7110), (11.0290, 76.7665), (11.0543, 76.8010),
    (11.0424, 76.7774), (11.0552, 76.7461), (11.1362, 76.7481), (11.1300, 76.7282), (11.1595, 76.6897),
    (11.1813, 76.6999), (11.1909, 76.7288), (11.2156, 76.7316), (11.2397, 76.6983), (11.1941, 76.6297),
    (11.2065, 76.6009), (11.1967, 76.5338), (11.2115, 76.5003), (11.2088, 76.4724), (11.1877, 76.4584),
    (11.1989, 76.4386), (11.2394, 76.4532), (11.2706, 76.5221), (11.2996, 76.5455), (11.3582, 76.5477),
    (11.3535, 76.5083), (11.3708, 76.5176), (11.3891, 76.4599), (11.4227, 76.4152), (11.4418, 76.4188),
    (11.4347, 76.3978), (11.4675, 76.3421), (11.4534, 76.3254), (11.4830, 76.2844), (11.4685, 76.2476),
    (11.5248, 76.2384), (11.5378, 76.2519), (11.5704, 76.2331), (11.6009, 76.2789), (11.5713, 76.3023),
    (11.6017, 76.3775), (11.6298, 76.3882), (11.6315, 76.4327), (11.6447, 76.4435), (11.7026, 76.4086),
]

def run_prediction(features, model_name="random_forest"):
    if model_name in MODELS:
        try:
            if FEAT_NAMES:
                vec = np.array([[
                    features.get(f, 0) if not isinstance(features.get(f, 0), str)
                    else 0.0
                    for f in FEAT_NAMES
                ]])
            else:
                vec = np.array([[
                    v if not isinstance(v, str) else 0.0
                    for v in features.values()
                ]])
            return float(MODELS[model_name].predict_proba(vec)[0][1])
        except Exception as e:
            log.error(f"Model inference failed ({model_name}): {e}")
    return rule_based(features)
# ── Helper Functions ──────────────────────────────────────────

def point_in_kerala(lat: float, lon: float) -> bool:
    """Return True if (lat, lon) lies within the Kerala state border polygon (ray-casting)."""
    n = len(KERALA_BORDER)
    inside = False
    px, py = KERALA_BORDER[0][1], KERALA_BORDER[0][0]  # lon, lat

    for i in range(1, n + 1):
        qy, qx = KERALA_BORDER[i % n]
        if (py > lat) != (qy > lat):
            xinters = (qx - px) * (lat - py) / (qy - py + 1e-12) + px
            if lon < xinters:
                inside = not inside
        px, py = qx, qy
    return inside


def load_models() -> None:
    """Load serialised scikit-learn / XGBoost models, scaler, and feature names from disk."""
    global FEAT_NAMES
    for model_key, filename in [
        ("random_forest", "random_forest_model.pkl"),
        ("xgboost",       "xgboost_model.pkl"),
    ]:
        path = MODEL_DIR / filename
        if path.exists():
            with open(path, "rb") as f:
                MODELS[model_key] = pickle.load(f)
            log.info(f"Loaded model: {filename}")

    scaler_path = MODEL_DIR / "scaler.pkl"
    if scaler_path.exists():
        with open(scaler_path, "rb") as f:
            SCALERS["standard"] = pickle.load(f)

    feat_path = MODEL_DIR / "feature_names.txt"
    if feat_path.exists():
        FEAT_NAMES = feat_path.read_text().splitlines()

    log.info(f"Active models: {list(MODELS.keys()) or ['rule-based fallback']}")


def start_realtime_monitor():
    """Start background hourly risk monitoring."""
    scheduler = BackgroundScheduler()
    scheduler.add_job(
        func     = lambda: run_zone_check(
                       DATA_DIR, MODELS, FEAT_NAMES, run_prediction),
        trigger  = "interval",
        hours    = 1,
        id       = "risk_monitor",
        max_instances = 1,
        next_run_time = datetime.now(),  # run immediately on startup
    )
    scheduler.start()
    log.info("[Monitor] Real-time hourly monitoring started")
    return scheduler


def get_risk_metadata(prob: float) -> dict:
    """Map a susceptibility probability to display metadata (level, colour, score)."""
    p = round(prob * 100, 1)
    if prob >= 0.70:
        return {"level": "Very High", "color": "#dc2626", "bg": "#fef2f2", "score": round(p), "probability": p}
    if prob >= 0.50:
        return {"level": "High",      "color": "#ea580c", "bg": "#fff7ed", "score": round(p), "probability": p}
    if prob >= 0.30:
        return {"level": "Moderate",  "color": "#ca8a04", "bg": "#fefce8", "score": round(p), "probability": p}
    return     {"level": "Low",       "color": "#16a34a", "bg": "#f0fdf4", "score": round(p), "probability": p}


def rule_based_fallback(features: dict) -> float:
    """Estimate susceptibility probability via weighted rules when no ML model is available."""
    score  = min(0.40, features.get("slope",      10) /  45 * 0.40)
    score += min(0.20, features.get("elevation", 100) / 2700 * 0.20)
    score += min(0.25, features.get("rainfall_7d", 50) / 200 * 0.25)
    score += min(0.10, features.get("clay_pct",   30) /  60 * 0.10)
    score += max(0,   (0.7 - features.get("ndvi", 0.4)) * 0.05)
    return min(0.95, max(0.04, score))


def run_prediction(features: dict, model_name: str = "random_forest") -> float:
    """Run susceptibility inference; falls back to rule-based scoring if the model is unavailable."""
    if model_name in MODELS:
        try:
            if FEAT_NAMES:
                vec = np.array([[features.get(f, 0) for f in FEAT_NAMES]])
            else:
                default_keys = [
                    "elevation", "slope", "aspect", "curvature", "twi", "hillshade",
                    "ndvi", "rainfall_7d", "rainfall_15d", "clay_pct", "sand_pct",
                    "silt_pct", "soil_score", "lulc_score",
                ]
                vec = np.array([[features.get(k, 0) for k in default_keys]])
            return float(MODELS[model_name].predict_proba(vec)[0][1])
        except Exception as e:
            log.error(f"Model inference failed ({model_name}): {e}")
    return rule_based_fallback(features)


def _estimate_proximity_from_terrain(lat: float, lon: float, features: dict) -> dict:
    """
    Estimate road and river proximity from terrain heuristics.

    Used when real OSM data is unavailable. Distance estimates are based on
    distance from the Western Ghats (lon 76.0) and a hash-derived noise term.
    """
    elev          = features.get("elevation", 100)
    dist_from_ghats = max(0, lon - 76.0)

    road_dist = round(min(4000, max(20,
        80 + dist_from_ghats * 600 + abs(hash(f"{lat:.3f}{lon:.3f}road")) % 300
    )), 0)

    river_dist = round(min(3000, max(15,
        40 + elev * 0.8 + abs(hash(f"{lat:.3f}{lon:.3f}river")) % 200
    )), 0)

    road_density  = round(max(0.1, 4.5 - dist_from_ghats * 1.8), 2)
    river_type    = "river" if elev < 100 else "stream"

    def score_distance(dist, thresholds):
        for limit, s in thresholds:
            if dist < limit:
                return s
        return 1

    road_score  = score_distance(road_dist,  [(50,10),(100,9),(200,8),(300,7),(500,6),(1000,4),(2000,2)])
    river_score = score_distance(river_dist, [(50,10),(100,9),(200,8),(400,6),(700,4),(1500,2)])

    return {
        "distance_to_road_m":   road_dist,
        "distance_to_river_m":  river_dist,
        "road_risk_score":      float(road_score),
        "river_risk_score":     float(river_score),
        "proximity_risk_score": round(road_score * 0.55 + river_score * 0.45, 2),
        "road_density":         road_density,
        "nearest_river_type":   river_type,
    }


def _get_proximity(lat: float, lon: float, features: dict) -> dict:
    """
    Return proximity features for (lat, lon).

    Returns immediately from the in-memory cache or from a terrain estimate,
    then triggers a background OSM fetch to populate the cache for future calls.
    """
    grid_key = (round(lat, 2), round(lon, 2))

    if grid_key in _PROX_CACHE:
        log.info(f"Proximity cache hit: {grid_key}")
        return _PROX_CACHE[grid_key]

    result = _estimate_proximity_from_terrain(lat, lon, features)
    result["source"] = "estimated"

    if HAS_PROXIMITY:
        def _background_osm_fetch():
            try:
                prox = get_proximity_features(lat, lon, radius_m=2000, timeout=15)
                if prox.get("distance_to_road_m", 9999) < 9000:
                    _PROX_CACHE[grid_key] = {
                        "distance_to_road_m":   round(float(prox.get("distance_to_road_m",  500)), 0),
                        "distance_to_river_m":  round(float(prox.get("distance_to_river_m", 300)), 0),
                        "road_risk_score":       float(prox.get("road_risk_score",  5)),
                        "river_risk_score":      float(prox.get("river_risk_score", 5)),
                        "proximity_risk_score":  float(prox.get("proximity_risk_score", 5)),
                        "road_density":          round(float(prox.get("road_density_km_km2", 1.5)), 3),
                        "nearest_river_type":    prox.get("nearest_river_type", "stream"),
                        "source": "osm",
                    }
                    log.info(f"OSM proximity cached for {grid_key}")
            except Exception as e:
                log.debug(f"Background OSM fetch failed for {grid_key}: {e}")

        _THREAD_POOL.submit(_background_osm_fetch)

    return result


def get_prediction_payload(lat: float, lon: float, model_name: str = "random_forest") -> dict:
    """Extract features, run the model, and return the full prediction payload."""
    features = FeatureExtractor(DATA_DIR).extract(lat, lon)
    prob     = run_prediction(features, model_name)
    risk     = get_risk_metadata(prob)

    return {
        "latitude":   lat,
        "longitude":  lon,
        "risk_score": risk["score"],
        "probability": round(prob, 4),
        "risk_level": risk["level"],
        "risk_color": risk["color"],
        "risk_bg":    risk["bg"],
        "model_used": model_name,
        "timestamp":  datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "features": {
            "elevation_m":    round(features.get("elevation",    0), 1),
            "slope_deg":      round(features.get("slope",        0), 2),
            "aspect_deg":     round(features.get("aspect",       0), 1),
            "curvature":      round(features.get("curvature",    0), 6),
            "twi":            round(features.get("twi",          0), 3),
            "hillshade":      round(features.get("hillshade",  180), 1),
            "ndvi":           round(features.get("ndvi",         0), 4),
            "rainfall_7d_mm": round(features.get("rainfall_7d",  0), 1),
            "rainfall_15d_mm":round(features.get("rainfall_15d", 0), 1),
            "clay_pct":       round(features.get("clay_pct",     0), 1),
            "sand_pct":       round(features.get("sand_pct",     0), 1),
            "silt_pct":       round(features.get("silt_pct",     0), 1),
            "soil_class":     features.get("soil_class",  "Unknown"),
            "lulc_class":     features.get("lulc_class",  "Unknown"),
            "soil_organic":   round(features.get("soil_organic",  0), 1),
            "bulk_density":   round(features.get("bulk_density",  0), 1),
        },
        "feature_importance": FEATURE_IMPORTANCE,
        "proximity": _get_proximity(lat, lon, features),
    }


# ── Routes ────────────────────────────────────────────────────

@app.route("/")
def index():
    # Build a simple GeoJSON Polygon from the KERALA_BORDER coords
    try:
        poly_coords = [[lon, lat] for (lat, lon) in KERALA_BORDER]
        kerala_geojson = {
            "type": "Feature",
            "geometry": {"type": "Polygon", "coordinates": [poly_coords]},
            "properties": {}
        }
    except Exception:
        kerala_geojson = None
    return render_template("index.html", KERALA_GEOJSON=kerala_geojson)


@app.route("/predict", methods=["POST"])
def predict():
    """Accept a JSON body with latitude/longitude and return a susceptibility prediction."""
    data = request.get_json()
    if not data:
        return jsonify({"error": "No JSON body provided"}), 400

    lat        = data.get("latitude")
    lon        = data.get("longitude")
    model_name = data.get("model", "random_forest")

    if lat is None or lon is None:
        return jsonify({"error": "latitude and longitude are required"}), 400

    lat, lon = float(lat), float(lon)
    if not (8.0 <= lat <= 13.0 and 74.5 <= lon <= 77.8):
        return jsonify({"error": "Coordinates outside the Kerala bounding box"}), 400

    result = get_prediction_payload(lat, lon, model_name)

    HISTORY.insert(0, {
        "id":          len(HISTORY) + 1,
        "timestamp":   result["timestamp"],
        "location":    f"{lat:.4f}N, {lon:.4f}E",
        "risk_level":  result["risk_level"],
        "risk_score":  result["risk_score"],
        "probability": result["probability"],
        "model":       model_name,
    })

    return jsonify(result)


@app.route("/report")
def download_report():
    """Generate and return a PDF susceptibility report for the given coordinates."""
    lat = request.args.get("lat", type=float)
    lon = request.args.get("lon", type=float)

    if lat is None or lon is None:
        return jsonify({"error": "lat and lon query parameters are required"}), 400
    if not (8.0 <= lat <= 13.0 and 74.5 <= lon <= 77.8):
        return jsonify({"error": "Coordinates outside the Kerala bounding box"}), 400

    try:
        from utils.pdf_report import generate_pdf
    except ImportError:
        return (
            "<h2>PDF generation unavailable</h2>"
            "<p>Install the required dependency: <code>pip install reportlab</code></p>",
            500,
        )

    try:
        model_name = request.args.get("model", "random_forest")
        data       = get_prediction_payload(lat, lon, model_name)
        pdf_bytes  = generate_pdf(data)
        filename   = f"landslide_report_{lat:.4f}_{lon:.4f}.pdf"
        return send_file(
            io.BytesIO(pdf_bytes),
            mimetype="application/pdf",
            as_attachment=True,
            download_name=filename,
        )
    except Exception as e:
        log.error(f"PDF generation failed: {e}")
        return jsonify({"error": f"PDF generation failed: {e}"}), 500

def _metric_val(row: pd.Series, col: str) -> float:
    """Safely extract a float metric from a DataFrame row."""
    return float(row[col]) if col in row and pd.notna(row[col]) else 0.0



@app.route("/model_metrics")
def model_metrics():
    """Read real evaluation metrics from dissertation_metrics_table.csv."""
    
    # ── Hardcoded absolute paths to your actual reports folder ──
    search_paths = [
        Path(r"C:\Users\USER\Desktop\new_data\reports\dissertation_metrics_table.csv"),
        Path(r"C:\Users\USER\Desktop\new_data\reports\final_dissertation_metrics.csv"),
        Path(r"C:\Users\USER\Desktop\new_data\reports\model_comparison.csv"),
        Path(r"C:\Users\USER\Desktop\new_data\dissertation_metrics_table.csv"),
    ]
    for csv_path in search_paths:
        if not csv_path.exists():
            continue
        try:
            df = pd.read_csv(csv_path)
            df.columns = [c.strip() for c in df.columns]
            df.rename(columns={
                "ROC_AUC":  "ROC-AUC",  "roc_auc":  "ROC-AUC", "AUC":    "ROC-AUC",
                "F1_Score": "F1-Score",  "f1_score": "F1-Score", "f1":     "F1-Score",
                "accuracy": "Accuracy",  "precision": "Precision", "recall": "Recall",
            }, inplace=True)

            def normalize_model_key(name: str) -> str:
                n = str(name).lower()
                if "xgb" in n or "xgboost" in n:
                    return "xgboost"
                if "rf" in n or "forest" in n:
                    return "random_forest"
                return n.replace(" ", "_")

            df["model_key"] = df["Model"].map(normalize_model_key)
            models_out, seen = [], set()

            for _, row in df.iterrows():
                key = row["model_key"]
                if key in seen:
                    continue
                seen.add(key)
                models_out.append({
                    "model_key":   key,
                    "model_name":  str(row["Model"]),
                    "roc_auc":     _metric_val(row, "ROC-AUC"),
                    "accuracy":    _metric_val(row, "Accuracy"),
                    "precision":   _metric_val(row, "Precision"),
                    "recall":      _metric_val(row, "Recall"),
                    "f1_score":    _metric_val(row, "F1-Score"),
                    "source_file": csv_path.name,
                })

            return jsonify({"status": "ok", "source": csv_path.name, "models": models_out})

        except Exception as e:
            log.warning(f"Failed to read metrics file {csv_path.name}: {e}")

    # Hard-coded fallback values from dissertation report
    return jsonify({
        "status": "fallback",
        "source": "hardcoded",
        "models": [
            {
                "model_key":   "random_forest",
                "model_name":  "Random Forest",
                "roc_auc":     0.9030,
                "accuracy":    0.8386,
                "precision":   0.5104,
                "recall":      0.7689,
                "f1_score":    0.6135,
                "source_file": "hardcoded",
            },
            {
                "model_key":   "xgboost",
                "model_name":  "XGBoost",
                "roc_auc":     0.8870,
                "accuracy":    0.7977,
                "precision":   0.4105,
                "recall":      0.8528,
                "f1_score":    0.5550,
                "source_file": "hardcoded",
            },
        ],
    })
@app.route("/heatmap")
def heatmap():
    res = float(request.args.get("resolution", 0.2))  # changed from 0.05
    try:
        lat_min, lon_min, lat_max, lon_max = map(
            float, request.args.get("bounds", "8.2,74.8,12.8,77.4").split(",")
        )
    except ValueError:
        lat_min, lon_min, lat_max, lon_max = 8.2, 74.8, 12.8, 77.4

    lat_min, lat_max = max(lat_min, 8.2),  min(lat_max, 12.8)
    lon_min, lon_max = max(lon_min, 74.8), min(lon_max, 77.4)

    model_name = next(iter(MODELS), None)
    points = []

    for lat in np.arange(lat_min, lat_max, res):
        for lon in np.arange(lon_min, lon_max, res):
            if len(points) >= 300:  # safety limit
                break
            if not point_in_kerala(lat, lon):
                continue

            dist_from_ghats = max(0, lon - 76.0)
            slope = 5 + dist_from_ghats * 25 + (abs(hash(f"{lat:.2f}{lon:.2f}")) % 15)

            mock_features = {
                "elevation":   50 + dist_from_ghats * 800,
                "slope":       slope,
                "rainfall_7d": 60 + dist_from_ghats * 80 + (abs(hash(f"{lat:.2f}{lon:.2f}r")) % 40),
                "ndvi":        max(0.1, 0.6 - dist_from_ghats * 0.1),
                "clay_pct":    35 + dist_from_ghats * 10,
                "twi":         max(4, 18 - slope * 0.3),
            }

            prob = run_prediction(mock_features, model_name)
            risk = get_risk_metadata(prob)

            points.append({
                "lat":        round(float(lat), 4),
                "lon":        round(float(lon), 4),
                "risk_score": round(prob, 4),
                "risk_level": risk["level"],
                "color":      risk["color"],
            })

    return jsonify({"count": len(points), "resolution": res, "points": points})

@app.route("/history")
def history():
    """Return the 50 most recent predictions."""
    return jsonify(HISTORY[:50])


@app.route("/historical_slides")
def historical_slides():
    """Return recorded historical landslide events in Kerala."""
    return jsonify(HISTORICAL_SLIDES)


@app.route("/proximity")
def get_proximity():
    """Return proximity-to-road and proximity-to-river estimates for a coordinate."""
    lat = request.args.get("lat", type=float)
    lon = request.args.get("lon", type=float)
    if lat is None or lon is None:
        return jsonify({"error": "lat and lon are required"}), 400

    grid_key = (round(lat, 2), round(lon, 2))
    if grid_key in _PROX_CACHE:
        return jsonify({**_PROX_CACHE[grid_key], "cached": True})

    return jsonify({
        **_estimate_proximity_from_terrain(lat, lon, {"elevation": 200, "slope": 15}),
        "source": "estimated",
        "cached": False,
    })


@app.route("/feature_importance")
def feature_importance():
    """Return feature importance scores from the Random Forest model, or hardcoded defaults."""
    if "random_forest" in MODELS:
        try:
            names = FEAT_NAMES or list(FEATURE_IMPORTANCE.keys())
            fi = dict(sorted(
                zip(names, MODELS["random_forest"].feature_importances_.tolist()),
                key=lambda x: x[1],
                reverse=True,
            ))
            return jsonify(fi)
        except Exception:
            pass
    return jsonify(FEATURE_IMPORTANCE)


@app.route("/geocode")
def geocode():
    """Geocode a place name within Kerala using the Nominatim API."""
    place = request.args.get("q", "").strip()
    if not place:
        return jsonify({"error": "Query parameter 'q' is required"}), 400
    try:
        resp = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": f"{place}, Kerala, India", "format": "json", "limit": 1},
            headers={"User-Agent": "KeralaLandslideSusceptibilityMSc/1.0"},
            timeout=8,
        )
        results = resp.json()
        if results:
            return jsonify({
                "found":     True,
                "latitude":  float(results[0]["lat"]),
                "longitude": float(results[0]["lon"]),
                "display":   results[0]["display_name"].split(",")[0],
            })
        return jsonify({"found": False})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/health")
def health():
    """Return service health status including loaded models and available raster files."""
    return jsonify({
        "status":  "ok",
        "models":  list(MODELS.keys()),
        "rasters": [f.name for f in DATA_DIR.glob("*.tif")] if DATA_DIR.exists() else [],
        "history": len(HISTORY),
    })



@app.route("/alerts")
def get_alerts():
    """Returns active high-risk alerts from monitoring."""
    return jsonify({
        "active_alerts" : ALERTS[:20],
        "count"         : len(ALERTS),
        "last_checked"  : LAST_CHECK_TIME or "Not yet checked",
        "threshold_pct" : 65,
        "zones_monitored": len(MONITORING_ZONES),
    })


@app.route("/realtime_risk")
def realtime_risk():
    """Returns current risk for all monitored zones."""
    return jsonify({
        "zones"       : list(ZONE_STATUS.values()),
        "last_checked": LAST_CHECK_TIME or "Not yet checked",
        "count"       : len(ZONE_STATUS),
    })


# ── Entry Point ───────────────────────────────────────────────
if __name__ == "__main__":
    load_models()
    log.info("=" * 60)
    scheduler = start_realtime_monitor()
    log.info("  Kerala Landslide Susceptibility Service")
    log.info("  Running at: http://localhost:5000")
    log.info("=" * 60)
    app.run(debug=True, host="0.0.0.0", port=5000)