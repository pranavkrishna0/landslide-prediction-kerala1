# Kerala LandSlideAI
## MSc Computer Science Dissertation — Landslide Susceptibility Prediction

A professional web GIS application that predicts landslide susceptibility
using Random Forest and XGBoost machine learning models.

---

## Model Performance

| Model         | Accuracy | Precision | Recall | F1    | ROC-AUC |
|---------------|----------|-----------|--------|-------|---------|
| Random Forest | 83.86%   | 51.04%    | 76.89% | 61.35%| 0.9030  |
| XGBoost       | 79.77%   | —         | 85.28% | —     | 0.8870  |

---

## Installation (Step by Step)

### Step 1 — Install Python dependencies
```cmd
cd landslide_app
pip install -r requirements.txt
```

### Step 2 — Copy trained models
```cmd
python setup_models.py
```
This copies your .pkl files from:
  C:\Users\acer\Desktop\new_data\models\saved\
Into:
  landslide_app\model\

### Step 3 — Run the app
```cmd
python app.py
```

### Step 4 — Open browser
```
http://localhost:5000
```

---

## Folder Structure

```
landslide_app/
│
├── app.py                    ← Flask backend (main server)
├── setup_models.py           ← Copy models & rasters into app
├── requirements.txt          ← Python dependencies
│
├── model/
│   ├── random_forest_model.pkl
│   ├── xgboost_model.pkl
│   ├── scaler.pkl
│   └── feature_names.txt
│
├── data/
│   ├── elevation.tif         ← SRTM DEM 30m
│   ├── slope.tif
│   ├── aspect.tif
│   ├── curvature.tif
│   ├── twi.tif
│   ├── hillshade.tif
│   ├── ndvi.tif              ← Sentinel-2 NDVI
│   ├── rainfall.tif
│   ├── lulc.tif              ← Copernicus 100m
│   └── soil.tif
│
├── utils/
│   ├── feature_extractor.py  ← Raster sampling + simulation fallback
│   └── pdf_report.py         ← PDF download generator
│
├── templates/
│   └── index.html            ← Full dashboard UI
│
└── static/
    ├── style.css             ← Dark GIS theme
    └── script.js             ← Map, charts, API calls
```

---

## API Endpoints

| Method | Endpoint            | Description                        |
|--------|---------------------|------------------------------------|
| POST   | /predict            | Run landslide prediction           |
| GET    | /history            | Prediction history (last 50)       |
| GET    | /historical_slides  | Known Kerala landslide locations   |
| GET    | /feature_importance | Model feature importance values    |
| GET    | /geocode?q=Wayanad  | Geocode a place name               |
| GET    | /report?lat=&lon=   | Download PDF report                |
| GET    | /health             | Server health check                |

### POST /predict — Example

Request:
```json
{
  "latitude": 11.2588,
  "longitude": 75.7804,
  "model": "random_forest"
}
```

Response:
```json
{
  "risk_score": 84,
  "probability": 0.84,
  "risk_level": "High",
  "risk_color": "#ea580c",
  "model_used": "random_forest",
  "timestamp": "2024-01-15 14:32:11",
  "features": {
    "elevation_m": 145.0,
    "slope_deg": 32.4,
    "aspect_deg": 218.0,
    "ndvi": 0.6200,
    "rainfall_7d_mm": 88.5,
    "clay_pct": 42.1,
    "soil_class": "Clay Loam",
    "lulc_class": "Closed Forest"
  }
}
```

---

## Features

- Interactive Leaflet.js map centered on Kerala
- Click map / search place / enter coordinates
- Satellite, Street, and Terrain basemaps
- Real-time terrain feature extraction from GeoTIFF rasters
- Live rainfall data from Open-Meteo API (free)
- Random Forest + XGBoost model toggle
- Risk gauge with color coding (Green/Yellow/Orange/Red)
- Historical landslide markers (2018-2023 events)
- Prediction history table
- Feature importance bar chart (Chart.js)
- Download PDF report (ReportLab)
- Responsive mobile-friendly layout

---

## Note on Raster Files

If GeoTIFF files are missing from data/, the app automatically
uses a terrain-rule simulation based on Kerala geography.
This is suitable for demonstration purposes.

For full accuracy in your dissertation, copy real raster files
using: python setup_models.py

