"""
Real-Time Risk Monitor
======================
Runs in background — checks high-risk Kerala zones every hour.
Uses live Open-Meteo rainfall data.
"""

import requests
import logging
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

# ── Zones to monitor automatically ───────────────────────────
MONITORING_ZONES = [
    {"name": "Puthumala, Wayanad",    "lat": 11.602, "lon": 76.082, "district": "Wayanad"},
    {"name": "Rajamala, Idukki",      "lat": 10.092, "lon": 77.062, "district": "Idukki"},
    {"name": "Meppadi, Wayanad",      "lat": 11.650, "lon": 76.100, "district": "Wayanad"},
    {"name": "Nilambur, Malappuram",  "lat": 11.210, "lon": 75.980, "district": "Malappuram"},
    {"name": "Koottickal, Ernakulam", "lat": 10.120, "lon": 76.400, "district": "Ernakulam"},
    {"name": "Munnar, Idukki",        "lat": 9.870,  "lon": 77.010, "district": "Idukki"},
    {"name": "Kalpetta, Wayanad",     "lat": 11.530, "lon": 76.050, "district": "Wayanad"},
    {"name": "Athirappilly, Thrissur","lat": 10.520, "lon": 76.210, "district": "Thrissur"},
]

ALERT_THRESHOLD  = 0.65   # alert above 65% probability
ALERTS           = []     # active alerts list
ZONE_STATUS      = {}     # current risk per zone
LAST_CHECK_TIME  = None   # when last check ran


def fetch_live_rainfall(lat, lon):
    """Fetch actual last 15 days rainfall from Open-Meteo."""
    try:
        url = (
            f"https://api.open-meteo.com/v1/forecast"
            f"?latitude={lat}&longitude={lon}"
            f"&daily=precipitation_sum"
            f"&past_days=15"
            f"&forecast_days=1"
            f"&timezone=Asia%2FKolkata"
        )
        resp = requests.get(url, timeout=10)
        data = resp.json()["daily"]["precipitation_sum"]
        data = [v if v else 0 for v in data]
        return {
            "rainfall_1d"  : round(data[-1], 1),
            "rainfall_3d"  : round(sum(data[-3:]), 1),
            "rainfall_7d"  : round(sum(data[-7:]), 1),
            "rainfall_15d" : round(sum(data[-15:]), 1),
            "source"       : "open-meteo-live",
        }
    except Exception as e:
        log.warning(f"Rainfall fetch failed: {e}")
        return {
            "rainfall_1d": 0, "rainfall_3d": 0,
            "rainfall_7d": 65.0, "rainfall_15d": 130.0,
            "source": "fallback",
        }


def run_zone_check(data_dir, models, feat_names, run_prediction_fn):
    """
    Check all monitoring zones.
    Called every hour by APScheduler.
    """
    global LAST_CHECK_TIME
    LAST_CHECK_TIME = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log.info(f"[Monitor] Checking {len(MONITORING_ZONES)} zones at {LAST_CHECK_TIME}")

    from utils.feature_extractor import FeatureExtractor

    for zone in MONITORING_ZONES:
        try:
            # Get live rainfall
            rain = fetch_live_rainfall(zone["lat"], zone["lon"])

            # Extract terrain features
            extractor = FeatureExtractor(data_dir)
            features  = extractor.extract(zone["lat"], zone["lon"])

            # Override with live rainfall
            features["rainfall_7d"]  = rain["rainfall_7d"]
            features["rainfall_15d"] = rain["rainfall_15d"]
            features["rainfall_1d"]  = rain["rainfall_1d"]
            features["rainfall_3d"]  = rain["rainfall_3d"]

            # Run prediction
            prob = run_prediction_fn(features, "random_forest")

            # Determine risk level
            if prob >= 0.70:   level, color = "Very High", "#dc2626"
            elif prob >= 0.50: level, color = "High",      "#ea580c"
            elif prob >= 0.30: level, color = "Moderate",  "#ca8a04"
            else:              level, color = "Low",        "#16a34a"

            # Update zone status
            ZONE_STATUS[zone["name"]] = {
                "name"        : zone["name"],
                "lat"         : zone["lat"],
                "lon"         : zone["lon"],
                "district"    : zone["district"],
                "probability" : round(prob, 4),
                "risk_level"  : level,
                "risk_color"  : color,
                "rainfall_7d" : rain["rainfall_7d"],
                "rainfall_1d" : rain["rainfall_1d"],
                "timestamp"   : LAST_CHECK_TIME,
                "source"      : rain["source"],
            }

            log.info(f"  {zone['name']}: {prob*100:.1f}% {level} "
                     f"| Rain 7d: {rain['rainfall_7d']}mm")

            # Create alert if threshold exceeded
            if prob >= ALERT_THRESHOLD:
                alert = {
                    "id"          : f"{zone['name']}_{LAST_CHECK_TIME}",
                    "zone"        : zone["name"],
                    "district"    : zone["district"],
                    "lat"         : zone["lat"],
                    "lon"         : zone["lon"],
                    "probability" : round(prob, 4),
                    "risk_level"  : level,
                    "risk_color"  : color,
                    "rainfall_7d" : rain["rainfall_7d"],
                    "rainfall_1d" : rain["rainfall_1d"],
                    "timestamp"   : LAST_CHECK_TIME,
                    "active"      : True,
                }
                # Avoid duplicate alerts for same zone
                existing = [a for a in ALERTS if a["zone"] == zone["name"]]
                if not existing:
                    ALERTS.insert(0, alert)
                    log.warning(f"  ⚠ ALERT: {zone['name']} — {prob*100:.1f}%!")

        except Exception as e:
            log.error(f"  Zone check failed for {zone['name']}: {e}")

    log.info(f"[Monitor] Check complete. Active alerts: {len(ALERTS)}")