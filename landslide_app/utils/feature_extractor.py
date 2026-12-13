"""
Feature Extractor — Raster Sampling Utility
============================================
Reads GeoTIFF rasters at a given lat/lon.
Falls back to simulated values if TIFs are missing.
"""
import numpy as np
import requests
from pathlib import Path

try:
    import rasterio
    from rasterio.transform import rowcol
    HAS_RASTERIO = True
except ImportError:
    HAS_RASTERIO = False


class FeatureExtractor:
    RASTER_MAP = {
        "elevation":"elevation.tif","slope":"slope.tif","aspect":"aspect.tif",
        "curvature":"curvature.tif","twi":"twi.tif","hillshade":"hillshade.tif",
        "ndvi":"ndvi.tif","lulc_score":"lulc.tif","soil_score":"soil.tif",
        "clay_pct":"soil_clay.tif","sand_pct":"soil_sand.tif","silt_pct":"soil_silt.tif",
    }
    LULC_NAMES = {20:"Shrubs",30:"Herbaceous",40:"Agriculture",50:"Urban",
                  60:"Bare/Sparse",80:"Water",111:"Closed Forest",121:"Open Forest",200:"Ocean"}
    SOIL_NAMES = {1:"Sandy",2:"Sandy Loam",3:"Loam",4:"Clay Loam",5:"Clay"}

    def __init__(self, data_dir):
        self.data_dir = Path(data_dir)

    def _sample_raster(self, filename, lat, lon):
        if not HAS_RASTERIO: return None
        path = self.data_dir / filename
        if not path.exists(): return None
        try:
            with rasterio.open(path) as src:
                row, col = rowcol(src.transform, lon, lat)
                if not (0 <= row < src.height and 0 <= col < src.width): return None
                v = float(src.read(1)[row, col])
                return None if (src.nodata is not None and v == src.nodata) else v
        except: return None

    def _fetch_rainfall(self, lat, lon):
        try:
            url = (f"https://api.open-meteo.com/v1/forecast"
                    f"?latitude={lat}&longitude={lon}"
                    f"&daily=precipitation_sum"
                    f"&past_days=15"          # last 15 days actual rainfall
                    f"&forecast_days=1"       # today's forecast
                    f"&timezone=Asia%2FKolkata")
            # url = (f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
            #        "&daily=precipitation_sum&past_days=15&forecast_days=0&timezone=Asia%2FKolkata")
            data = requests.get(url, timeout=8).json()["daily"]["precipitation_sum"]
            data = [v or 0 for v in data]
            return {"rainfall_7d":round(sum(data[-7:]),1),"rainfall_15d":round(sum(data[-15:]),1)}
        except:
            return {"rainfall_7d":65.0,"rainfall_15d":130.0}

    def _simulate(self, lat, lon):
        seed = int(abs(lat*1000+lon*1000)) % 100000
        rng  = np.random.default_rng(seed)
        dist = max(0, lon-76.0)
        base = 50 + dist*600 + (lat-8.5)*80
        if base>1500:
            elev=rng.uniform(1200,2500); slope=rng.uniform(20,45); ndvi=rng.uniform(0.55,0.85); clay=rng.uniform(28,40); sand=rng.uniform(15,25)
        elif base>500:
            elev=rng.uniform(400,1200);  slope=rng.uniform(10,35); ndvi=rng.uniform(0.40,0.70); clay=rng.uniform(36,48); sand=rng.uniform(14,24)
        elif base>100:
            elev=rng.uniform(50,400);    slope=rng.uniform(3,20);  ndvi=rng.uniform(0.25,0.55); clay=rng.uniform(30,45); sand=rng.uniform(16,28)
        else:
            elev=rng.uniform(1,50);      slope=rng.uniform(0,8);   ndvi=rng.uniform(0.15,0.40); clay=rng.uniform(8,28);  sand=rng.uniform(30,65)
        silt = max(5, 100-clay-sand)
        twi  = max(4, 20-slope*0.4+rng.normal(0,1))
        ls   = 1 if ndvi>0.6 else 2 if ndvi>0.4 else 3 if ndvi>0.2 else 4
        ss   = 5 if clay>50 else 4 if clay>38 else 3 if clay>25 else 2 if clay>12 else 1
        ln   = {1:"Water/Forest",2:"Open Forest",3:"Agriculture",4:"Bare/Sparse"}.get(ls,"Unknown")
        sn   = {5:"Clay",4:"Clay Loam",3:"Loam",2:"Sandy Loam",1:"Sandy"}.get(ss,"Loam")
        return {"elevation":round(elev,1),"slope":round(slope,2),"aspect":round(float(rng.uniform(0,360)),1),
                "curvature":round(float(rng.uniform(-0.003,0.003)),6),"twi":round(twi,3),
                "hillshade":round(float(rng.uniform(140,230)),1),"ndvi":round(float(ndvi),4),
                "clay_pct":round(float(clay),2),"sand_pct":round(float(sand),2),"silt_pct":round(float(silt),2),
                "lulc_score":ls,"soil_score":ss,"lulc_class":ln,"soil_class":sn}

    def extract(self, lat, lon):
        features, missing = {}, []
        for name, tif in self.RASTER_MAP.items():
            v = self._sample_raster(tif, lat, lon)
            if v is not None: features[name] = v
            else: missing.append(name)
        if len(missing) > len(self.RASTER_MAP)*0.5:
            sim = self._simulate(lat, lon)
            for f in missing:
                if f in sim: features[f] = sim[f]
            features.setdefault("lulc_class", sim.get("lulc_class","Unknown"))
            features.setdefault("soil_class", sim.get("soil_class","Unknown"))
        if "lulc_score" in features and "lulc_class" not in features:
            features["lulc_class"] = self.LULC_NAMES.get(int(features["lulc_score"]),f"Class {int(features['lulc_score'])}")
        if "soil_score" in features and "soil_class" not in features:
            features["soil_class"] = self.SOIL_NAMES.get(int(round(features["soil_score"])),"Unknown")
        features.update(self._fetch_rainfall(lat, lon))
        features.setdefault("rainfall_15d", features.get("rainfall_7d",0)*2.1)
        return features
