"""
Setup Models — Copy trained models and rasters into the app
===========================================================
Run:  python setup_models.py
"""

import shutil
from pathlib import Path

# ── Base paths ────────────────────────────────────────────────
TRAINING_DIR = Path(r"C:\Users\USER\Desktop\new_data")
APP_DIR      = Path(__file__).parent
MODEL_SRC    = TRAINING_DIR / "models" / "saved"
PROC_DIR     = TRAINING_DIR / "data"   / "processed"
RAW_DIR      = TRAINING_DIR / "data"   / "raw"
# ─────────────────────────────────────────────────────────────

def find_first(candidates):
    """Return the first path that exists, or None."""
    for p in candidates:
        p = Path(p)
        if p.exists():
            return p
    return None

def copy_file(src, dst, label):
    src, dst = Path(src), Path(dst)
    if src.exists():
        shutil.copy2(src, dst)
        mb = dst.stat().st_size / 1e6
        print(f"  ✓  {label:<30} ({mb:.1f} MB)")
        return True
    print(f"  ✗  {label:<30} not found")
    return False

# ════════════════════════════════════════════════════════════
# STEP 1 — Models
# ════════════════════════════════════════════════════════════
def copy_models():
    dst = APP_DIR / "model"
    dst.mkdir(exist_ok=True)
    print("\n[Models]")

    rf = find_first([
        MODEL_SRC / "rf_tuned.pkl",
        MODEL_SRC / "random_forest.pkl",
        MODEL_SRC / "random_forest_model.pkl",
    ])
    if rf:
        copy_file(rf, dst / "random_forest_model.pkl", "random_forest_model.pkl")
    else:
        print("  ✗  Random Forest model not found")

    xgb = find_first([
        MODEL_SRC / "xgb_tuned.pkl",
        MODEL_SRC / "xgboost.pkl",
        MODEL_SRC / "xgboost_model.pkl",
    ])
    if xgb:
        copy_file(xgb, dst / "xgboost_model.pkl", "xgboost_model.pkl")
    else:
        print("  ✗  XGBoost model not found")

    copy_file(MODEL_SRC / "scaler.pkl",        dst / "scaler.pkl",        "scaler.pkl")
    copy_file(MODEL_SRC / "feature_names.txt", dst / "feature_names.txt", "feature_names.txt")

# ════════════════════════════════════════════════════════════
# STEP 2 — Rasters
# ════════════════════════════════════════════════════════════
def get_ndvi_candidates():
    """Build NDVI candidate list without unpacking inside list literal."""
    candidates = [
        TRAINING_DIR / "data" / "processed" / "ndvi" / "kerala_ndvi_annual.tif",
        TRAINING_DIR / "data" / "processed" / "ndvi" / "kerala_ndvi_monsoon.tif",
        TRAINING_DIR / "data" / "processed" / "ndvi" / "kerala_ndvi_dry.tif",
        TRAINING_DIR / "Landslide_Model_NDVI_Export-0000000000-0000000000.tif",
        TRAINING_DIR / "kerala_ndvi_annual.tif",
        Path(r"C:\Users\acer\Desktop") / "Landslide_Model_NDVI_Export-0000000000-0000000000.tif",
    ]
    # Scan ndvi folder for any .tif
    ndvi_dir = TRAINING_DIR / "data" / "processed" / "ndvi"
    if ndvi_dir.exists():
        for f in ndvi_dir.glob("*.tif"):
            candidates.append(f)
    # Scan Downloads
    downloads = Path(r"C:\Users\acer\Downloads")
    if downloads.exists():
        for f in downloads.glob("*NDVI*.tif"):
            candidates.append(f)
        for f in downloads.glob("*ndvi*.tif"):
            candidates.append(f)
    return candidates

def get_lulc_candidates():
    candidates = [
        RAW_DIR  / "lulc" / "kerala_lulc_100m_2019.tif",
        PROC_DIR / "lulc" / "kerala_lulc_100m_2019.tif",
        TRAINING_DIR / "kerala_lulc_100m_2019.tif",
    ]
    lulc_dir = RAW_DIR / "lulc"
    if lulc_dir.exists():
        for f in lulc_dir.glob("*.tif"):
            candidates.append(f)
    return candidates

def copy_rasters():
    dst = APP_DIR / "data"
    dst.mkdir(exist_ok=True)
    print("\n[Rasters]")

    dem_dir = PROC_DIR / "dem"

    raster_map = [
        ("elevation.tif", [
            dem_dir / "kerala_dem.tif",
            dem_dir / "kerala_elevation.tif",
            dem_dir / "kerala_srtm_dem_30m.tif",
            RAW_DIR / "dem" / "kerala_srtm_dem_30m.tif",
            TRAINING_DIR / "kerala_srtm_dem_30m.tif",
        ]),
        ("slope.tif",     [dem_dir / "kerala_slope.tif",     dem_dir / "slope.tif"]),
        ("aspect.tif",    [dem_dir / "kerala_aspect.tif",    dem_dir / "aspect.tif"]),
        ("curvature.tif", [dem_dir / "kerala_curvature.tif", dem_dir / "curvature.tif"]),
        ("twi.tif",       [dem_dir / "kerala_twi.tif",       dem_dir / "twi.tif"]),
        ("hillshade.tif", [dem_dir / "kerala_hillshade.tif", dem_dir / "hillshade.tif"]),
        ("ndvi.tif",      get_ndvi_candidates()),
        ("lulc.tif",      get_lulc_candidates()),
    ]

    found, missing = 0, []
    for app_name, candidates in raster_map:
        dest = dst / app_name
        if dest.exists():
            mb = dest.stat().st_size / 1e6
            print(f"  ✓  {app_name:<20} already exists ({mb:.1f} MB)")
            found += 1
            continue
        src = find_first(candidates)
        if src:
            shutil.copy2(src, dest)
            mb = dest.stat().st_size / 1e6
            print(f"  ✓  {app_name:<20} ← {src.name}  ({mb:.1f} MB)")
            found += 1
        else:
            print(f"  ✗  {app_name:<20} not found — will use simulated values")
            missing.append(app_name)

    return found, missing

# ════════════════════════════════════════════════════════════
# STEP 3 — Generate missing terrain TIFs from CSV
# ════════════════════════════════════════════════════════════
def generate_tifs_from_csv():
    """Rebuild GeoTIFFs from your terrain features CSV."""
    terrain_csv = PROC_DIR / "dem" / "kerala_terrain_features.csv"
    elev_tif    = APP_DIR / "data" / "elevation.tif"

    if elev_tif.exists() or not terrain_csv.exists():
        return

    print("\n[Generate] Rebuilding terrain TIFs from kerala_terrain_features.csv ...")
    try:
        import numpy as np
        import pandas as pd
        import rasterio
        from rasterio.transform import from_bounds
        from rasterio.crs import CRS

        chunks = []
        for chunk in pd.read_csv(terrain_csv, chunksize=500_000):
            chunk = chunk[chunk["elevation"] >= 1.0]
            chunk = chunk.sample(frac=0.10, random_state=42)
            chunks.append(chunk)
        df = pd.concat(chunks, ignore_index=True)
        print(f"         Loaded {len(df):,} pixels")

        lats = sorted(df["latitude"].unique())
        lons = sorted(df["longitude"].unique())
        nrows, ncols = len(lats), len(lons)

        transform = from_bounds(
            min(lons), min(lats), max(lons), max(lats), ncols, nrows
        )
        crs = CRS.from_epsg(4326)

        cols_to_write = {
            "elevation" : APP_DIR / "data" / "elevation.tif",
            "slope"     : APP_DIR / "data" / "slope.tif",
            "aspect"    : APP_DIR / "data" / "aspect.tif",
            "curvature" : APP_DIR / "data" / "curvature.tif",
            "twi"       : APP_DIR / "data" / "twi.tif",
            "hillshade" : APP_DIR / "data" / "hillshade.tif",
        }

        for col, out_path in cols_to_write.items():
            if out_path.exists() or col not in df.columns:
                continue
            pivot = df.pivot_table(
                index="latitude", columns="longitude",
                values=col, aggfunc="mean"
            )
            arr = pivot.values[::-1].astype("float32")
            out = np.full((nrows, ncols), float("nan"), dtype="float32")
            h   = min(arr.shape[0], nrows)
            w   = min(arr.shape[1], ncols)
            out[:h, :w] = arr[:h, :w]
            with rasterio.open(
                out_path, "w", driver="GTiff",
                height=nrows, width=ncols, count=1,
                dtype="float32", crs=crs, transform=transform, nodata=float("nan")
            ) as dst:
                dst.write(out, 1)
            mb = out_path.stat().st_size / 1e6
            print(f"  ✓  {out_path.name:<20} generated ({mb:.1f} MB)")

    except ImportError as e:
        print(f"  ✗  Cannot generate TIFs: {e}")
        print("     Install rasterio: pip install rasterio")
    except Exception as e:
        print(f"  ✗  Error generating TIFs: {e}")

# ════════════════════════════════════════════════════════════
# Main
# ════════════════════════════════════════════════════════════
def main():
    print("=" * 55)
    print("  LandSlideAI — Setup Models & Rasters")
    print("=" * 55)

    copy_models()
    found, missing = copy_rasters()
    generate_tifs_from_csv()

    print("\n" + "=" * 55)
    data_tifs   = list((APP_DIR / "data").glob("*.tif"))
    model_pkls  = list((APP_DIR / "model").glob("*.pkl"))
    print(f"  Rasters ready : {len(data_tifs)} TIF files")
    print(f"  Models ready  : {len(model_pkls)} PKL files")
    if missing:
        print(f"\n  Still missing : {missing}")
        print("  → App uses simulated values for these")
        print("  → Predictions still fully work for demo")
    print("\n  Next step:")
    print("    python app.py")
    print("    Open: http://localhost:5000")
    print("=" * 55)

if __name__ == "__main__":
    main()
