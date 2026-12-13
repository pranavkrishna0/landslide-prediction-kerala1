/**
 * Kerala Landslide Susceptibility Prediction
 * script.js — Map + Feature Chart Popup + Prediction + Charts
 */

// ── State ─────────────────────────────────────────────────────
let map, selectedLat = null, selectedLon = null;
let predictionMarker = null, importanceChart = null;
let radarChart = null, featureBarChart = null, soilDonutChart = null, proxBarChart = null;
let bottomCollapsed = false;
let lastFeatureData  = null;   // store last extracted features
let lastPlaceName    = "";
let lastDistrict     = "";

// ── District lookup table (lat/lon → district) ────────────────
const DISTRICTS = [
  { name:"Wayanad",           lat:11.60, lon:76.08 },
  { name:"Idukki",            lat:9.85,  lon:77.00 },
  { name:"Malappuram",        lat:11.07, lon:76.07 },
  { name:"Kozhikode",         lat:11.25, lon:75.78 },
  { name:"Thrissur",          lat:10.52, lon:76.21 },
  { name:"Palakkad",          lat:10.77, lon:76.65 },
  { name:"Kannur",            lat:11.87, lon:75.36 },
  { name:"Kasaragod",         lat:12.50, lon:74.99 },
  { name:"Pathanamthitta",    lat:9.27,  lon:76.78 },
  { name:"Ernakulam",         lat:10.00, lon:76.33 },
  { name:"Kottayam",          lat:9.59,  lon:76.52 },
  { name:"Alappuzha",         lat:9.49,  lon:76.32 },
  { name:"Kollam",            lat:8.88,  lon:76.59 },
  { name:"Thiruvananthapuram",lat:8.52,  lon:76.94 },
];

function nearestDistrict(lat, lon) {
  let best = DISTRICTS[0], bestD = 1e9;
  for (const d of DISTRICTS) {
    const dist = Math.pow(lat - d.lat, 2) + Math.pow(lon - d.lon, 2);
    if (dist < bestD) { bestD = dist; best = d; }
  }
  return best.name;
}

// ── Basemaps ──────────────────────────────────────────────────
const BASEMAPS = {
  street:    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',
              { attribution:'© OpenStreetMap', maxZoom:19 }),
  satellite: L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
              { attribution:'© Esri', maxZoom:19 }),
  terrain:   L.tileLayer('https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png',
              { attribution:'© OpenTopoMap', maxZoom:17 }),
};

// ── Init map ──────────────────────────────────────────────────
function initMap() {
  map = L.map('map', {
    center: [10.5, 76.5],
    zoom: 8,
    layers: [BASEMAPS.street],
    zoomControl: true,
  });
  map.on('click', onMapClick);
  drawKeralaOutline();
  loadHistoricalSlides();
  setInterval(loadHistory, 30000);
}

function drawKeralaOutline() {
  // Draw Kerala state border as a white/dark outline on the map
  // If `KERALA_GEOJSON` isn't provided by the server, fall back
  // to a simplified polygon to avoid a reference error that
  // would stop script execution (and prevent historical markers)
  try {
    if (typeof KERALA_GEOJSON !== 'undefined' && KERALA_GEOJSON) {
      keralaOutlineLayer = L.geoJSON(KERALA_GEOJSON, {
        style: {
          color        : 'rgba(255,255,255,0.6)',
          weight       : 2,
          fillColor    : 'transparent',
          fillOpacity  : 0,
          dashArray    : '4 3',
        }
      }).addTo(map);
    } else {
      drawSimplifiedBorder();
    }
  } catch (err) {
    console.warn('Kerala outline draw failed, using fallback.', err);
    drawSimplifiedBorder();
  }
}

// ── Clip heatmap to Kerala using SVG mask ─────────────────────
function addKeralaOutsideMask() {
  // Adds a semi-transparent dark overlay OUTSIDE Kerala
  // so the heatmap colours stand out clearly within the state boundary

  if (keralaMaskLayer) { map.removeLayer(keralaMaskLayer); }

  // World bounding box with a hole cut out for Kerala
  // This dims everything outside Kerala when heatmap is active
  const world = [
    [-90, -180], [-90, 180], [90, 180], [90, -180], [-90, -180]
  ];
  const kerala = KERALA_GEOJSON.geometry.coordinates[0].map(([lon, lat]) => [lat, lon]);

  keralaMaskLayer = L.polygon(
    [
      world.map(([lat, lon]) => [lat, lon]),
      kerala,
    ],
    {
      fillColor  : '#0f1117',
      fillOpacity: 0.55,
      stroke     : false,
      interactive: false,
    }
  ).addTo(map);
}


function applyKeralaClipMask() {
  // Convert Kerala polygon to projected pixel coords and apply as SVG clipPath
  // This gives a smooth clipped edge instead of cut-off circles at the border

  if (!map || !KERALA_GEOJSON) return;

  // Remove old mask
  const oldMask = document.getElementById('kerala-clip-mask');
  if (oldMask) oldMask.remove();

  // Get the Leaflet map SVG pane
  const mapPane = map.getPanes().overlayPane;
  let svg = mapPane.querySelector('svg');
  if (!svg) return;

  // Build SVG clipPath from Kerala polygon coordinates
  const coords  = KERALA_GEOJSON.geometry.coordinates[0];
  const points  = coords.map(([lon, lat]) => {
    const pt = map.latLngToLayerPoint(L.latLng(lat, lon));
    return `${pt.x},${pt.y}`;
  }).join(' ');

  const defs = svg.querySelector('defs') || document.createElementNS('http://www.w3.org/2000/svg','defs');
  defs.innerHTML = `
    <clipPath id="kerala-clip-mask">
      <polygon points="${points}"/>
    </clipPath>`;
  svg.insertBefore(defs, svg.firstChild);

  // Apply clip to heatmap layer group if active
  if (heatmapLayer) {
    const layerEl = mapPane.querySelector('.leaflet-zoom-animated');
    if (layerEl) layerEl.style.clipPath = 'url(#kerala-clip-mask)';
  }
}


function setBasemap(name, btn) {
  Object.values(BASEMAPS).forEach(b => map.removeLayer(b));
  BASEMAPS[name].addTo(map);
  document.querySelectorAll('.bm-btn').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
}

// ── Simulate proximity from terrain ──────────────────────────
function _simulateProximity(lat, lon) {
  // Kerala road density: higher near coast/plains, lower in deep Ghats
  const distFromGhats  = Math.max(0, 77.2 - lon);   // higher lon = deeper Ghats
  const roadDistEst    = Math.round(80  + distFromGhats * 800  + Math.random() * 200);
  const riverDistEst   = Math.round(50  + distFromGhats * 400  + Math.random() * 150);
  const roadDensityEst = Math.max(0.1, (4.0 - distFromGhats * 2)).toFixed(2);

  function score(d, thresholds) {
    const t = [50,100,200,300,500,1000,2000];
    const s = [10, 9,  8,  7,  6,  4,   2, 1];
    for (let i=0; i<t.length; i++) { if (d < t[i]) return s[i]; }
    return 1;
  }

  const roadScore  = score(roadDistEst);
  const riverScore = score(riverDistEst);
  return {
    distance_to_road_m   : roadDistEst,
    distance_to_river_m  : riverDistEst,
    road_risk_score      : roadScore,
    river_risk_score     : riverScore,
    proximity_risk_score : +(roadScore * 0.55 + riverScore * 0.45).toFixed(1),
    road_density         : parseFloat(roadDensityEst),
    nearest_river_type   : lat > 10.5 ? "stream" : "river",
    source               : "estimated",
  };
}


// ── Map click → show feature popup ───────────────────────────
function onMapClick(e) {
  const { lat, lng } = e.latlng;
  setSelectedLocation(lat, lng);
  openFeatureModal(lat, lng);      // ← NEW: open chart popup on every click
}

function setSelectedLocation(lat, lon) {
  selectedLat = +lat.toFixed(6);
  selectedLon = +lon.toFixed(6);
  document.getElementById('latInput').value  = selectedLat;
  document.getElementById('lonInput').value  = selectedLon;
  document.getElementById('predictBtn').disabled = false;
  document.getElementById('mapStatus').textContent =
    `Selected: ${selectedLat.toFixed(4)}°N, ${selectedLon.toFixed(4)}°E`;

  if (predictionMarker) map.removeLayer(predictionMarker);
  predictionMarker = L.circleMarker([selectedLat, selectedLon], {
    radius:8, fillColor:'#e05c2f', color:'#fff',
    weight:2, opacity:1, fillOpacity:0.9,
  }).addTo(map);
}

// ═══════════════════════════════════════════════════════════════
//  FEATURE CHART MODAL
// ═══════════════════════════════════════════════════════════════

function openFeatureModal(lat, lon) {
  const modal    = document.getElementById('featureModal');
  const loading  = document.getElementById('fmodal-loading');
  const content  = document.getElementById('fmodal-content');

  // Reset state
  modal.classList.add('visible');
  loading.style.display  = 'flex';
  content.style.display  = 'none';

  // Destroy old charts
  [radarChart, featureBarChart, soilDonutChart, proxBarChart].forEach(c => { if (c) c.destroy(); });
  radarChart = featureBarChart = soilDonutChart = null;

  // Fill coords immediately
  document.getElementById('fmodal-coords').textContent =
    `${lat.toFixed(5)}°N,  ${lon.toFixed(5)}°E`;
  document.getElementById('fmodal-place').textContent    = 'Loading place name...';
  document.getElementById('fmodal-district').textContent = '';

  // Lookup place name + district in parallel with feature fetch
  const district = nearestDistrict(lat, lon);

  // Fetch reverse geocode for human-readable place name
  fetch(`https://nominatim.openstreetmap.org/reverse?lat=${lat}&lon=${lon}&format=json`,
    { headers: { 'User-Agent':'KeralaSlidePred/1.0' } })
  .then(r => r.json())
  .then(geo => {
    const addr  = geo.address || {};
    const place = addr.village || addr.town || addr.city ||
                  addr.county  || addr.state_district || 'Kerala';
    lastPlaceName = place;
    lastDistrict  = district;
    document.getElementById('fmodal-place').textContent    = place;
    document.getElementById('fmodal-district').textContent = district + ' District, Kerala';
  })
  .catch(() => {
    lastPlaceName = `${lat.toFixed(3)}°N ${lon.toFixed(3)}°E`;
    lastDistrict  = district;
    document.getElementById('fmodal-place').textContent    = lastPlaceName;
    document.getElementById('fmodal-district').textContent = district + ' District, Kerala';
  });

  // Fetch features from backend
  fetch('/predict', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ latitude: lat, longitude: lon, model: 'random_forest' }),
  })
  .then(r => r.json())
  .then(data => {
    if (data.error) { closeFeatureModal(); return; }
    lastFeatureData = data;
    loading.style.display = 'none';
    content.style.display = 'block';
    renderFeatureModal(data);
  })
  .catch(() => {
    loading.style.display = 'none';
    content.style.display = 'block';
    renderFeatureModalSimulated(lat, lon);
  });
}

// ── Render modal content from API data ────────────────────────
function renderFeatureModal(data) {
  const f = data.features;

  // ── Summary pills ─────────────────────────────────────────
  const pills = [
    { label:'Elevation', val: f.elevation_m + 'm',      color:'#60a5fa' },
    { label:'Slope',     val: f.slope_deg + '°',         color:'#f87171' },
    { label:'NDVI',      val: f.ndvi,                    color:'#4ade80' },
    { label:'Rain 7d',   val: f.rainfall_7d_mm + 'mm',  color:'#38bdf8' },
    { label:'Clay',      val: f.clay_pct + '%',          color:'#fbbf24' },
    { label:'TWI',       val: f.twi,                     color:'#a78bfa' },
    { label:'Soil',      val: f.soil_class,              color:'#fb923c' },
    { label:'LULC',      val: f.lulc_class,              color:'#f472b6' },
  ];
  document.getElementById('fmodal-pills').innerHTML = pills.map(p => `
    <div class="fpill">
      <span class="fpill-dot" style="background:${p.color}"></span>
      <span class="fpill-label">${p.label}:</span>
      <span class="fpill-val">${p.val}</span>
    </div>`).join('');

  // ── Radar chart ───────────────────────────────────────────
  const radarLabels = ['Slope','Elevation','NDVI','Rainfall','Clay','TWI','Hillshade','Curvature'];
  const normalize = (val, min, max) => Math.max(0, Math.min(100, (val - min) / (max - min) * 100));
  const radarData = [
    normalize(f.slope_deg,      0,  60),
    normalize(f.elevation_m,    0,  2700),
    normalize(f.ndvi * 100,     0,  100),
    normalize(f.rainfall_7d_mm, 0,  250),
    normalize(f.clay_pct,       0,  70),
    normalize(f.twi,            0,  25),
    normalize(f.hillshade || 180, 80, 255),
    normalize(Math.abs(f.curvature || 0) * 10000, 0, 30),
  ];

  const rCtx = document.getElementById('radarChart').getContext('2d');
  radarChart = new Chart(rCtx, {
    type: 'radar',
    data: {
      labels: radarLabels,
      datasets: [{
        label: 'Feature Profile',
        data: radarData,
        backgroundColor: 'rgba(224,92,47,0.15)',
        borderColor: '#e05c2f',
        borderWidth: 2,
        pointBackgroundColor: '#e05c2f',
        pointRadius: 4,
        pointHoverRadius: 6,
      }]
    },
    options: {
      responsive: true,
      plugins: { legend: { display: false } },
      scales: {
        r: {
          min: 0, max: 100,
          ticks: { display: false, stepSize: 25 },
          grid:  { color: 'rgba(255,255,255,0.08)' },
          angleLines: { color: 'rgba(255,255,255,0.08)' },
          pointLabels: {
            color: '#8b90a8', font: { size: 11, family: 'DM Sans' },
          },
        }
      }
    }
  });

  // ── Bar chart ─────────────────────────────────────────────
  const barLabels = ['Slope (°)','Elevation (m÷27)','NDVI×100','Rain 7d (mm÷2.5)','Clay %','TWI×4'];
  const barData   = [
    f.slope_deg,
    +(f.elevation_m / 27).toFixed(1),
    +(f.ndvi * 100).toFixed(1),
    +(f.rainfall_7d_mm / 2.5).toFixed(1),
    f.clay_pct,
    +(f.twi * 4).toFixed(1),
  ];
  const barColors = ['#f87171','#60a5fa','#4ade80','#38bdf8','#fbbf24','#a78bfa'];

  const bCtx = document.getElementById('featureBarChart').getContext('2d');
  featureBarChart = new Chart(bCtx, {
    type: 'bar',
    data: {
      labels: barLabels,
      datasets: [{
        data: barData,
        backgroundColor: barColors,
        borderRadius: 6,
        borderSkipped: false,
      }]
    },
    options: {
      responsive: true,
      plugins: { legend: { display: false },
        tooltip: { callbacks: { label: c => ` ${c.raw}` } }
      },
      scales: {
        x: { ticks: { color:'#8b90a8', font:{size:10} }, grid: { display:false } },
        y: { ticks: { color:'#8b90a8', font:{size:10} }, grid: { color:'rgba(255,255,255,0.05)' } },
      }
    }
  });

  // ── Soil donut chart ──────────────────────────────────────
  renderSoilPanel(f);

  // ── Proximity panel ────────────────────────────────────────
  if (data.proximity) {
    renderProximityPanel(data.proximity);
  }
}

function renderSoilPanel(f) {
  const clay = f.clay_pct   || 35;
  const sand = f.sand_pct   || 25;
  const silt = f.silt_pct   || 40;

  const sCtx = document.getElementById('soilDonutChart').getContext('2d');
  soilDonutChart = new Chart(sCtx, {
    type: 'doughnut',
    data: {
      labels: ['Clay', 'Sand', 'Silt'],
      datasets: [{
        data: [clay, sand, silt],
        backgroundColor: ['#fbbf24', '#f87171', '#60a5fa'],
        borderColor: '#1a1d27',
        borderWidth: 3,
        hoverOffset: 6,
      }]
    },
    options: {
      responsive: false,
      cutout: '62%',
      plugins: { legend: { display: false },
        tooltip: { callbacks: { label: c => ` ${c.label}: ${c.raw.toFixed(1)}%` } }
      },
    }
  });

  // Legend
  const legendItems = [
    { label:'Clay', val: clay.toFixed(1)+'%', color:'#fbbf24' },
    { label:'Sand', val: sand.toFixed(1)+'%', color:'#f87171' },
    { label:'Silt', val: silt.toFixed(1)+'%', color:'#60a5fa' },
  ];
  document.getElementById('soil-legend').innerHTML = legendItems.map(i => `
    <div class="soil-legend-item">
      <div class="soil-legend-dot" style="background:${i.color}"></div>
      <span class="soil-legend-label">${i.label}</span>
      <span class="soil-legend-val">${i.val}</span>
    </div>`).join('');

  // Soil detail cards
  document.getElementById('soil-detail-grid').innerHTML = `
    <div class="soil-detail-card">
      <div class="soil-detail-label">Texture class</div>
      <div class="soil-detail-val" style="font-size:12px">${f.soil_class || 'Clay Loam'}</div>
    </div>
    <div class="soil-detail-card">
      <div class="soil-detail-label">Organic carbon</div>
      <div class="soil-detail-val">${f.soil_organic || '—'} <small style="font-size:10px;color:var(--text-secondary)">g/kg</small></div>
    </div>
    <div class="soil-detail-card">
      <div class="soil-detail-label">Bulk density</div>
      <div class="soil-detail-val">${f.bulk_density || '—'} <small style="font-size:10px;color:var(--text-secondary)">kg/m³</small></div>
    </div>`;
}

// ── Proximity panel ──────────────────────────────────────────
function renderProximityPanel(prox) {
  const roadDist  = prox.distance_to_road_m;
  const riverDist = prox.distance_to_river_m;
  const roadScore = prox.road_risk_score;
  const riverScore= prox.river_risk_score;
  const source    = prox.source || "estimated";

  function distLabel(d) {
    if (d >= 999) return "N/A";
    if (d >= 1000) return (d/1000).toFixed(1) + " km";
    return Math.round(d) + " m";
  }

  function riskColor(score) {
    if (score >= 8) return "#dc2626";
    if (score >= 6) return "#ea580c";
    if (score >= 4) return "#ca8a04";
    return "#16a34a";
  }

  function riskLabel(score) {
    if (score >= 8) return "Very High";
    if (score >= 6) return "High";
    if (score >= 4) return "Moderate";
    return "Low";
  }

  const roadColor  = riskColor(roadScore);
  const riverColor = riskColor(riverScore);

  document.getElementById("prox-grid").innerHTML = `
    <div class="prox-card">
      <div class="prox-card-header">
        <div class="prox-card-icon" style="background:rgba(220,38,38,.12)">
          <i class="bi bi-sign-turn-right-fill" style="color:#dc2626"></i>
        </div>
        Distance to Road
      </div>
      <div>
        <span class="prox-card-val" style="color:${roadColor}">${distLabel(roadDist)}</span>
      </div>
      <div class="prox-card-sub">Risk: <b style="color:${roadColor}">${riskLabel(roadScore)}</b>
        &nbsp;·&nbsp; Score: ${roadScore}/10</div>
      <div class="prox-risk-bar">
        <div class="prox-risk-fill" style="width:${roadScore*10}%;background:${roadColor}"></div>
      </div>
    </div>

    <div class="prox-card">
      <div class="prox-card-header">
        <div class="prox-card-icon" style="background:rgba(37,99,235,.12)">
          <i class="bi bi-water" style="color:#2563eb"></i>
        </div>
        Distance to River
      </div>
      <div>
        <span class="prox-card-val" style="color:${riverColor}">${distLabel(riverDist)}</span>
      </div>
      <div class="prox-card-sub">
        ${prox.nearest_river_type !== 'unknown' ? 'Nearest: <b>' + prox.nearest_river_type + '</b> &nbsp;·&nbsp; ' : ''}
        Risk: <b style="color:${riverColor}">${riskLabel(riverScore)}</b>
      </div>
      <div class="prox-risk-bar">
        <div class="prox-risk-fill" style="width:${riverScore*10}%;background:${riverColor}"></div>
      </div>
    </div>

    <div class="prox-card" style="grid-column:1/-1">
      <div class="prox-card-header">
        <div class="prox-card-icon" style="background:rgba(202,138,4,.12)">
          <i class="bi bi-grid-3x3-gap-fill" style="color:#ca8a04"></i>
        </div>
        Road Density
      </div>
      <div>
        <span class="prox-card-val">${(prox.road_density||0).toFixed(2)}</span>
        <span class="prox-card-unit">km / km²</span>
      </div>
      <div class="prox-card-sub">Data source: <b>${source.toUpperCase()}</b>
        ${source==='estimated'
          ? ' &nbsp;<span style="color:#ca8a04">(terrain-rule estimate)</span>'
          : ' &nbsp;<span style="color:#16a34a">(live OpenStreetMap)</span>'}
      </div>
    </div>
  `;

  // Warning/safe message
  const combined = prox.proximity_risk_score || ((roadScore + riverScore) / 2);
  const msgEl = document.createElement("div");
  if (combined >= 6) {
    msgEl.className = "prox-warning";
    msgEl.innerHTML = `<i class="bi bi-exclamation-triangle-fill"></i>
      <span>High proximity risk — slope destabilisation likely from road cuts
      ${roadDist < 300 ? "(<b>" + Math.round(roadDist) + "m to road</b>)" : ""}
      ${riverDist < 300 ? " and river undercutting (<b>" + Math.round(riverDist) + "m to water</b>)" : ""}</span>`;
  } else {
    msgEl.className = "prox-safe";
    msgEl.innerHTML = `<i class="bi bi-check-circle-fill"></i>
      <span>Low proximity risk — sufficient distance from roads and rivers</span>`;
  }
  document.getElementById("prox-grid").appendChild(msgEl);

  // Proximity bar chart
  const ctx = document.getElementById("proxBarChart").getContext("2d");
  if (proxBarChart) proxBarChart.destroy();
  proxBarChart = new Chart(ctx, {
    type: "bar",
    data: {
      labels: ["Road Risk Score", "River Risk Score", "Combined Risk"],
      datasets: [{
        data: [roadScore, riverScore, +combined.toFixed(1)],
        backgroundColor: [roadColor, riverColor, riskColor(combined)],
        borderRadius: 8,
        borderSkipped: false,
      }]
    },
    options: {
      responsive: true,
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: c => ` Score: ${c.raw} / 10` } },
      },
      scales: {
        x: { ticks: { color:"#8b90a8", font:{size:11} }, grid:{display:false} },
        y: {
          min: 0, max: 10,
          ticks: { color:"#8b90a8", font:{size:10}, stepSize:2 },
          grid: { color:"rgba(255,255,255,0.05)" },
          title: { display:true, text:"Risk Score (0–10)", color:"#8b90a8", font:{size:10} },
        },
      },
    }
  });
}


// ── Fallback: render modal with simulated values ──────────────
function renderFeatureModalSimulated(lat, lon) {
  // Build a fake feature object from lat/lon rules
  const fake = {
    elevation_m:    Math.round(50 + (lon - 75.5) * 800 + Math.random() * 100),
    slope_deg:      +(5  + (lon - 75.5) * 20 + Math.random() * 10).toFixed(1),
    aspect_deg:     Math.round(Math.random() * 360),
    twi:            +(8  + Math.random() * 8).toFixed(2),
    ndvi:           +(.3 + (lon - 75.5) * 0.3 + Math.random() * 0.1).toFixed(3),
    rainfall_7d_mm: +(40 + Math.random() * 80).toFixed(1),
    clay_pct:       +(30 + Math.random() * 15).toFixed(1),
    sand_pct:       +(20 + Math.random() * 15).toFixed(1),
    silt_pct:       +(35 + Math.random() * 10).toFixed(1),
    hillshade:      Math.round(160 + Math.random() * 60),
    curvature:      +((Math.random() - 0.5) * 0.004).toFixed(6),
    soil_class:     'Clay Loam',
    lulc_class:     'Open Forest',
    soil_organic:   +(15 + Math.random() * 10).toFixed(1),
    bulk_density:   Math.round(120 + Math.random() * 20),
  };
  // Generate simulated proximity based on terrain
  const simProx = _simulateProximity(lat, lon);
  lastFeatureData = { features: fake, risk_level:'Unknown', risk_score:0, probability:0, proximity: simProx };
  renderFeatureModal({ features: fake, proximity: simProx });
}

// ── Modal tab switching ───────────────────────────────────────
function switchChartTab(name, btn) {
  document.querySelectorAll('.fmodal-chart-panel').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.fmodal-tab').forEach(b => b.classList.remove('active'));
  document.getElementById('chart-tab-' + name).classList.add('active');
  btn.classList.add('active');
}

// ── Close modal ───────────────────────────────────────────────
function closeFeatureModal(event) {
  if (event && event.target !== document.getElementById('featureModal')) return;
  document.getElementById('featureModal').classList.remove('visible');
}

// ── Close popup and trigger prediction ───────────────────────
function closeAndPredict() {
  document.getElementById('featureModal').classList.remove('visible');
  runPrediction();
}

// ═══════════════════════════════════════════════════════════════
//  PREDICTION
// ═══════════════════════════════════════════════════════════════

function runPrediction() {
  if (selectedLat === null) return;

  const model = document.querySelector('input[name="model"]:checked').value;
  const btn   = document.getElementById('predictBtn');
  btn.disabled = true;
  document.getElementById('btnText').style.display  = 'none';
  document.getElementById('btnLoader').style.display = 'flex';
  document.getElementById('mapStatus').textContent   = 'Running prediction...';

  fetch('/predict', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ latitude: selectedLat, longitude: selectedLon, model }),
  })
  .then(r => r.json())
  .then(data => {
    if (data.error) { alert('Error: ' + data.error); return; }
    displayResult(data);
    updateMapMarker(data);
    loadHistory();
  })
  .catch(err => alert('Connection error. Is Flask running?\n' + err))
  .finally(() => {
    btn.disabled = false;
    document.getElementById('btnText').style.display  = 'flex';
    document.getElementById('btnLoader').style.display = 'none';
  });
}

// ── Display result in sidebar ─────────────────────────────────
function displayResult(data) {
  document.getElementById('resultPanel').style.display = 'block';

  const iconMap = {
    'Very High':'bi-exclamation-triangle-fill',
    'High':     'bi-exclamation-circle-fill',
    'Moderate': 'bi-exclamation-diamond-fill',
    'Low':      'bi-check-circle-fill',
  };
  const colorMap = {
    'Very High':'#dc2626','High':'#ea580c','Moderate':'#ca8a04','Low':'#16a34a'
  };
  const bgMap = {
    'Very High':'rgba(220,38,38,.15)','High':'rgba(234,88,12,.15)',
    'Moderate':'rgba(202,138,4,.15)','Low':'rgba(22,163,74,.15)',
  };

  const lvl = data.risk_level;
  const c   = colorMap[lvl];
  const ico = document.getElementById('riskIcon');
  ico.innerHTML   = `<i class="bi ${iconMap[lvl]}" style="color:${c}"></i>`;
  ico.style.background = bgMap[lvl];
  document.getElementById('riskLevel').textContent  = lvl + ' Risk';
  document.getElementById('riskLevel').style.color  = c;
  document.getElementById('riskScore').textContent  = data.risk_score + '%';
  document.getElementById('riskScore').style.color  = c;

  drawGauge(data.probability, c);
  document.getElementById('gaugePct').textContent = data.risk_score + '%';

  const f = data.features;
  const cards = [
    { label:'Elevation',  val: f.elevation_m + ' m',      bar: Math.min(100,f.elevation_m/2700*100), color:'#60a5fa' },
    { label:'Slope',      val: f.slope_deg + '°',          bar: Math.min(100,f.slope_deg/45*100),    color:'#f87171' },
    { label:'NDVI',       val: f.ndvi,                     bar: f.ndvi*100,                           color:'#4ade80' },
    { label:'Rain 7d',    val: f.rainfall_7d_mm + ' mm',  bar: Math.min(100,f.rainfall_7d_mm/200*100),color:'#38bdf8' },
    { label:'TWI',        val: f.twi,                      bar: Math.min(100,f.twi/25*100),           color:'#a78bfa' },
    { label:'Clay %',     val: f.clay_pct + '%',           bar: f.clay_pct,                           color:'#fbbf24' },
    { label:'LULC',       val: f.lulc_class,               bar: null,                                 color:'#f472b6' },
    { label:'Soil Type',  val: f.soil_class,               bar: null,                                 color:'#fb923c' },
  ];
  document.getElementById('featureCards').innerHTML = cards.map(c => `
    <div class="feat-card">
      <div class="feat-label">${c.label}</div>
      <div class="feat-val" style="font-size:${c.bar===null?'11px':'14px'}">${c.val}</div>
      ${c.bar!==null?`<div class="feat-bar"><div class="feat-bar-fill" style="width:${c.bar.toFixed(1)}%;background:${c.color}"></div></div>`:''}
    </div>`).join('');

  switchTab('history', document.querySelector('.tab-btn'));
  document.getElementById('mapStatus').textContent = `Prediction: ${lvl} (${data.risk_score}%)`;

  // Show terrain estimate immediately, then poll for OSM update
  if (data.proximity && document.getElementById('prox-grid')) {
    renderProximityPanel(data.proximity);
    // If data is estimated, poll backend for OSM result after 8s
    if (data.proximity.source === 'estimated') {
      setTimeout(() => refreshProximityFromOSM(data.latitude, data.longitude), 8000);
    }
  }
}

// ── Gauge canvas ──────────────────────────────────────────────
function drawGauge(prob, color) {
  const canvas = document.getElementById('gaugeCanvas');
  const ctx = canvas.getContext('2d');
  const cx = 110, cy = 108, r = 88;
  ctx.clearRect(0, 0, 220, 120);
  ctx.beginPath(); ctx.arc(cx,cy,r,Math.PI,2*Math.PI);
  ctx.strokeStyle='rgba(255,255,255,0.07)'; ctx.lineWidth=14; ctx.lineCap='round'; ctx.stroke();
  [{from:0,to:.3,c:'#16a34a'},{from:.3,to:.5,c:'#ca8a04'},
   {from:.5,to:.7,c:'#ea580c'},{from:.7,to:1,c:'#dc2626'}].forEach(z=>{
    ctx.beginPath(); ctx.arc(cx,cy,r,Math.PI+z.from*Math.PI,Math.PI+z.to*Math.PI);
    ctx.strokeStyle=z.c+'40'; ctx.lineWidth=14; ctx.stroke();
  });
  ctx.beginPath(); ctx.arc(cx,cy,r,Math.PI,Math.PI+prob*Math.PI);
  ctx.strokeStyle=color; ctx.lineWidth=14; ctx.lineCap='round'; ctx.stroke();
}

// ── Map marker after prediction ───────────────────────────────
function updateMapMarker(data) {
  if (predictionMarker) map.removeLayer(predictionMarker);
  const colors = {'Very High':'#dc2626','High':'#ea580c','Moderate':'#ca8a04','Low':'#16a34a'};
  const c = colors[data.risk_level];
  const f = data.features;
  const place    = lastPlaceName || `${data.latitude.toFixed(4)}°N`;
  const district = lastDistrict  || nearestDistrict(data.latitude, data.longitude);

  predictionMarker = L.circleMarker([data.latitude, data.longitude], {
    radius:12, fillColor:c, color:'#fff', weight:3, fillOpacity:0.9,
  })
  .bindPopup(`
    <div class="popup-title">${place}</div>
    <div style="font-size:11px;color:#f59e0b;font-weight:600;margin-bottom:4px">${district} District, Kerala</div>
    <div class="popup-coord">${data.latitude.toFixed(5)}°N, ${data.longitude.toFixed(5)}°E</div>
    <div class="popup-risk" style="color:${c}">${data.risk_score}% — ${data.risk_level} Risk</div>
    <div class="popup-feat">
      Elevation: <span>${f.elevation_m} m</span>
      Slope: <span>${f.slope_deg}°</span>
      NDVI: <span>${f.ndvi}</span>
      Rain 7d: <span>${f.rainfall_7d_mm} mm</span>
      Soil: <span>${f.soil_class}</span>
      LULC: <span>${f.lulc_class}</span>
      ${data.proximity && data.proximity.distance_to_road_m < 9000
        ? `→ Road: <span>${Math.round(data.proximity.distance_to_road_m)}m</span>
           ～ River: <span>${Math.round(data.proximity.distance_to_river_m)}m</span>`
        : ''}
    </div>
    <div style="font-size:10px;color:#6b7280;margin-top:8px">
      Model: ${data.model_used} · ${data.timestamp}
    </div>`, { maxWidth:260 })
  .addTo(map).openPopup();
}

// ── Historical slides ─────────────────────────────────────────
function loadHistoricalSlides() {
  fetch('/historical_slides').then(r=>r.json()).then(slides=>{
    slides.forEach(s=>{
      const c = s.severity==='Very High'?'#dc2626':s.severity==='High'?'#ea580c':'#ca8a04';
      L.circleMarker([s.lat,s.lon],{
        radius:7,fillColor:'#7c3aed',color:'#fff',weight:2,opacity:.9,fillOpacity:.75,
      })
      .bindPopup(`<b style="color:#a78bfa">${s.location}</b><br>
        Year: ${s.year}<br>Severity: <b style="color:${c}">${s.severity}</b>`)
      .addTo(map);
    });
  });
}

// ── History table ─────────────────────────────────────────────
function loadHistory() {
  fetch('/history').then(r=>r.json()).then(rows=>{
    const wrap = document.getElementById('historyTableWrap');
    if (!rows.length) {
      wrap.innerHTML='<div class="empty-state"><i class="bi bi-inbox"></i><br/>No predictions yet</div>';
      return;
    }
    const pc = {
      'Very High':'background:#fef2f2;color:#dc2626',
      'High':     'background:#fff7ed;color:#ea580c',
      'Moderate': 'background:#fefce8;color:#ca8a04',
      'Low':      'background:#f0fdf4;color:#16a34a',
    };
    wrap.innerHTML=`<table>
      <thead><tr>
        <th>#</th><th>Time</th><th>Location</th>
        <th>Risk</th><th>Score</th><th>Prob.</th><th>Model</th>
      </tr></thead>
      <tbody>
      ${rows.map(r=>`<tr>
        <td style="color:var(--text-secondary)">${r.id}</td>
        <td style="font-family:monospace;font-size:11px">${r.timestamp.split(' ')[1]}</td>
        <td style="font-family:monospace;font-size:11px">${r.location}</td>
        <td><span class="risk-pill" style="${pc[r.risk_level]||''}">${r.risk_level}</span></td>
        <td style="font-family:monospace">${r.risk_score}%</td>
        <td style="font-family:monospace">${(r.probability*100).toFixed(1)}%</td>
        <td style="color:var(--text-secondary);font-size:11px">${r.model}</td>
      </tr>`).join('')}
      </tbody></table>`;
  });
}

// ── Feature importance chart ──────────────────────────────────
function loadImportanceChart() {
  fetch('/feature_importance').then(r=>r.json()).then(data=>{
    const labels = Object.keys(data).map(k=>k.replace(/_/g,' '));
    const values = Object.values(data).map(v=>+(v*100).toFixed(2));
    const ctx    = document.getElementById('importanceChart').getContext('2d');
    if (importanceChart) importanceChart.destroy();
    importanceChart = new Chart(ctx,{
      type:'bar',
      data:{
        labels,
        datasets:[{
          data:values,
          backgroundColor:['#e05c2f','#f59e0b','#16a34a','#38bdf8','#a78bfa',
                            '#f472b6','#4ade80','#fb923c','#60a5fa','#fbbf24'],
          borderRadius:6, borderSkipped:false,
        }]
      },
      options:{
        indexAxis:'y', responsive:true, maintainAspectRatio:false,
        plugins:{ legend:{display:false},
          tooltip:{callbacks:{label:c=>` ${c.raw.toFixed(2)}%`}} },
        scales:{
          x:{ ticks:{color:'#8b90a8',font:{size:11}}, grid:{color:'rgba(255,255,255,0.05)'},
              title:{display:true,text:'Importance (%)',color:'#8b90a8',font:{size:11}} },
          y:{ ticks:{color:'#f0f2f8',font:{size:12}}, grid:{display:false} },
        }
      }
    });
  });
}

// ── Misc controls ─────────────────────────────────────────────
function goToCoords() {
  const lat = parseFloat(document.getElementById('latInput').value);
  const lon = parseFloat(document.getElementById('lonInput').value);
  if (isNaN(lat)||isNaN(lon)) { alert('Enter valid coordinates.'); return; }
  if (lat<8||lat>13||lon<74.5||lon>77.8) {
    alert('Out of Kerala bounds.\nLat: 8–13, Lon: 74.5–77.8'); return;
  }
  setSelectedLocation(lat, lon);
  map.setView([lat, lon], 12);
  openFeatureModal(lat, lon);
}

function searchPlace() {
  const q = document.getElementById('searchInput').value.trim();
  if (!q) return;
  document.getElementById('mapStatus').textContent = 'Searching...';
  fetch(`/geocode?q=${encodeURIComponent(q)}`)
  .then(r=>r.json())
  .then(data=>{
    if (data.found) {
      setSelectedLocation(data.latitude, data.longitude);
      map.setView([data.latitude, data.longitude], 13);
      openFeatureModal(data.latitude, data.longitude);
    } else {
      document.getElementById('mapStatus').textContent = 'Location not found';
    }
  })
  .catch(()=>{ document.getElementById('mapStatus').textContent='Search failed'; });
}

function switchTab(name, btn) {
  document.querySelectorAll('.tab-content').forEach(t=>t.classList.remove('active'));
  document.querySelectorAll('.tab-btn').forEach(b=>b.classList.remove('active'));
  document.getElementById('tab-'+name).classList.add('active');
  if (btn) btn.classList.add('active');
  if (name==='history')    loadHistory();
  if (name==='importance') loadImportanceChart();
}

function toggleBottom() {
  const panel = document.getElementById('bottomPanel');
  const icon  = document.getElementById('collapseIcon');
  bottomCollapsed = !bottomCollapsed;
  panel.classList.toggle('collapsed', bottomCollapsed);
  icon.className = bottomCollapsed ? 'bi bi-chevron-up' : 'bi bi-chevron-down';
}

function updateModelBadge(radio) {
  // Works for both static and dynamically generated model options
  document.querySelectorAll('.model-opt').forEach(l => l.classList.remove('active'));
  const label = radio.closest('.model-opt');
  if (label) label.classList.add('active');
}

// Allow clicking anywhere on the model-opt label to select it
document.addEventListener('click', function(e) {
  const label = e.target.closest('.model-opt');
  if (!label) return;
  const radio = label.querySelector('input[type="radio"]');
  if (radio && !radio.checked) {
    radio.checked = true;
    document.querySelectorAll('.model-opt').forEach(l => l.classList.remove('active'));
    label.classList.add('active');
  }
});

function downloadReport() {
  if (!selectedLat) { alert('Select a location first.'); return; }
  window.open(`/report?lat=${selectedLat}&lon=${selectedLon}`, '_blank');
}

// ── Load dynamic model metrics from backend ──────────────────
function loadModelMetrics() {
  const MODEL_DISPLAY = {
    random_forest       : { label:'Random Forest', icon:'bi-tree-fill',      color:'#10B981' },
    rf_tuned            : { label:'RF Tuned',       icon:'bi-tree-fill',      color:'#10B981' },
    xgboost             : { label:'XGBoost',        icon:'bi-lightning-fill', color:'#F59E0B' },
    xgb_tuned           : { label:'XGB Tuned',      icon:'bi-lightning-fill', color:'#F59E0B' },
    logistic_regression : { label:'Logistic Reg.',  icon:'bi-graph-up',       color:'#3B82F6' },
  };

  fetch('/model_metrics')
    .then(r => r.json())
    .then(data => {
      const models = data.models || [];
      const toggle = document.getElementById('modelToggleContainer');
      if (!toggle || !models.length) return;

      // ── Build HTML ────────────────────────────────────────
      let html = '';
      models.forEach((m, i) => {
        const d   = MODEL_DISPLAY[m.model_key] || { label: m.model_name, icon:'bi-cpu', color:'#8B5CF6' };
        const auc = (+m.roc_auc).toFixed(4);
        const acc = ((+m.accuracy)  * 100).toFixed(1);
        const rec = ((+m.recall)    * 100).toFixed(1);
        const pre = ((+m.precision) * 100).toFixed(1);
        const f1  = ((+m.f1_score)  * 100).toFixed(1);

        html += `
        <label class="model-opt ${i===0?'active':''}" data-model="${m.model_key}">
          <input type="radio" name="model" value="${m.model_key}" ${i===0?'checked':''}/>
          <div class="model-opt-inner">
            <div class="model-opt-top">
              <i class="bi ${d.icon}" style="color:${d.color}"></i>
              <span class="model-name">${d.label}</span>
              <span class="model-auc" style="color:${d.color}">AUC ${auc}</span>
            </div>
            <div class="model-metrics-row">
              <span class="model-metric-pill" title="Accuracy">Acc <b>${acc}%</b></span>
              <span class="model-metric-pill" title="Recall">Rec <b>${rec}%</b></span>
              <span class="model-metric-pill" title="Precision">Pre <b>${pre}%</b></span>
              <span class="model-metric-pill" title="F1-Score">F1 <b>${f1}%</b></span>
            </div>
          </div>
        </label>`;
      });

      toggle.innerHTML = html;

      // ── Attach click handlers via event delegation ────────
      // (avoids inline onchange which breaks after innerHTML replace)
      toggle.addEventListener('change', e => {
        if (e.target.type === 'radio') {
          toggle.querySelectorAll('.model-opt').forEach(l => l.classList.remove('active'));
          e.target.closest('.model-opt').classList.add('active');
        }
      });

      // ── Source badge ──────────────────────────────────────
      const src = document.getElementById('metrics-source');
      if (src) {
        if (data.status === 'ok') {
          src.textContent = '● Live metrics';
          src.style.color = '#16a34a';
          src.title       = `Loaded from ${data.source}`;
        } else {
          src.textContent = '● Default values';
          src.style.color = '#ca8a04';
          src.title       = 'Run step5_evaluate.py to generate real metrics';
        }
      }
    })
    .catch(err => {
      console.warn('Model metrics fetch failed:', err);
      // Hardcoded fallback stays in place — no action needed
      const src = document.getElementById('metrics-source');
      if (src) { src.textContent = '● Offline'; src.style.color = '#6b7280'; }
    });
}



// ══════════════════════════════════════════════════════════════
//  RISK HEATMAP LAYER
// ══════════════════════════════════════════════════════════════

let heatmapLayer    = null;   // Leaflet LayerGroup holding all circles
let heatmapOpacity  = 0.70;   // user-controlled via slider
let heatmapAllData  = null;   // store latest data for opacity re-render
let heatmapActive   = false;
let heatmapLoading  = false;
let heatmapCache    = {};     // cache by zoom-level key

// ── Risk colour gradient ──────────────────────────────────────
function riskToColor(prob) {
  // Smooth gradient: green → yellow → orange → red
  if (prob < 0.15) return { color: "#16a34a", opacity: 0.35 };  // green
  if (prob < 0.30) return { color: "#4ade80", opacity: 0.40 };  // light green
  if (prob < 0.40) return { color: "#a3e635", opacity: 0.42 };  // lime
  if (prob < 0.50) return { color: "#ca8a04", opacity: 0.50 };  // yellow
  if (prob < 0.60) return { color: "#f97316", opacity: 0.55 };  // orange
  if (prob < 0.70) return { color: "#ea580c", opacity: 0.60 };  // dark orange
  if (prob < 0.85) return { color: "#dc2626", opacity: 0.65 };  // red
  return                    { color: "#7f1d1d", opacity: 0.75 }; // dark red
}

// ── Kerala state border overlay ──────────────────────────────
let keralaBorderLayer = null;

function loadKeralaBorder() {
  if (keralaBorderLayer) return;   // already loaded

  // Fetch Kerala boundary from Nominatim/OSM relation
  // Using GeoJSON of Kerala from a reliable public source
  fetch('https://nominatim.openstreetmap.org/lookup?osm_ids=R1272762&format=geojson&polygon_geojson=1',
    { headers: { 'User-Agent': 'KeralaSlidePred/1.0' } })
  .then(r => r.json())
  .then(data => {
    if (!data.features || !data.features.length) return;
    keralaBorderLayer = L.geoJSON(data, {
      style: {
        color      : '#1F3864',
        weight     : 2.5,
        opacity    : 0.9,
        fillColor  : 'transparent',
        fillOpacity: 0,
        dashArray  : '6 3',
      }
    }).addTo(map);
  })
  .catch(() => {
    // Fallback: draw border from our simplified polygon
    drawSimplifiedBorder();
  });
}

function drawSimplifiedBorder() {
  // Simplified Kerala border coordinates (lat/lon pairs)
  const borderCoords = [
    [8.25,76.90],[8.30,76.98],[8.38,77.08],[8.42,77.15],[8.50,77.20],
    [8.58,77.28],[8.65,77.28],[8.72,77.22],[8.80,77.18],[8.88,77.20],
    [8.95,77.22],[9.00,77.15],[9.10,77.05],[9.18,77.00],[9.30,77.00],
    [9.50,77.10],[9.65,77.20],[9.80,77.20],[10.00,77.05],[10.25,76.90],
    [10.50,76.78],[10.70,76.60],[10.90,76.40],[11.10,76.20],[11.30,76.00],
    [11.50,75.80],[11.70,75.60],[11.90,75.40],[12.10,75.24],[12.30,75.08],
    [12.50,75.00],[12.65,74.95],[12.80,74.92],
    [12.80,75.20],[12.75,75.80],[12.70,76.20],[12.60,76.55],[12.50,76.75],
    [12.40,76.88],[12.20,77.00],[12.00,77.10],[11.80,77.20],[11.60,77.30],
    [11.40,77.40],[11.20,77.42],[11.00,77.32],[10.80,77.22],[10.60,77.12],
    [10.40,77.02],[10.20,76.92],[10.00,76.82],[9.80,76.72],[9.60,76.62],
    [9.40,76.52],[9.20,76.42],[9.00,76.32],[8.80,76.22],[8.60,76.12],
    [8.40,76.02],[8.25,75.95],[8.25,76.90],
  ];
  keralaBorderLayer = L.polygon(borderCoords, {
    color      : '#1F3864',
    weight     : 2.5,
    opacity    : 0.9,
    fillColor  : 'transparent',
    fillOpacity: 0,
    dashArray  : '6 3',
  }).addTo(map);
}

function removeKeralaBorder() {
  if (keralaBorderLayer) {
    map.removeLayer(keralaBorderLayer);
    keralaBorderLayer = null;
  }
}


// ── Toggle heatmap on/off ─────────────────────────────────────
function toggleHeatmap(btn) {
  if (heatmapLoading) return;
  heatmapActive = !heatmapActive;

  const legend = document.getElementById('heatmapLegend');
  const loader = document.getElementById('hmLoader');

  if (!heatmapActive) {
    // Turn off
    btn.classList.remove('active');
    if (heatmapLayer) { map.removeLayer(heatmapLayer); heatmapLayer = null; }
    if (legend) legend.classList.remove('visible');
    removeKeralaBorder();
    const stats = document.getElementById('hmStats');
    if (stats) stats.classList.remove('visible');
    document.getElementById('mapStatus').textContent = 'Heatmap hidden';
    return;
  }

  // Turn on — show Kerala border + heatmap
  btn.classList.add('active');
  if (legend) legend.classList.add('visible');
  loadKeralaBorder();
  loadHeatmap();
}

// ── Load heatmap data from backend ───────────────────────────
function loadHeatmap(forceRefresh = false) {
  const zoom       = map.getZoom();
  const bounds     = map.getBounds();
  const resolution = zoom >= 11 ? 0.01 : zoom >= 9 ? 0.02 : 0.05;
  const cacheKey   = `${resolution}_${Math.round(bounds.getSouth()*10)}_${Math.round(bounds.getWest()*10)}`;

  const loader = document.getElementById('hmLoader');
  const btn    = document.getElementById('heatmapBtn');

  // Use cache if available and not forced refresh
  if (!forceRefresh && heatmapCache[cacheKey]) {
    renderHeatmap(heatmapCache[cacheKey], resolution);
    return;
  }

  heatmapLoading = true;
  if (loader) loader.style.display = 'flex';
  document.getElementById('mapStatus').textContent = 'Loading risk heatmap...';

  const b = bounds;
  const boundsStr = `${Math.max(8.2,  b.getSouth()).toFixed(2)},`
                  + `${Math.max(74.8, b.getWest()).toFixed(2)},`
                  + `${Math.min(12.8, b.getNorth()).toFixed(2)},`
                  + `${Math.min(77.4, b.getEast()).toFixed(2)}`;

  fetch(`/heatmap?resolution=${resolution}&bounds=${boundsStr}`)
    .then(r => r.json())
    .then(data => {
      heatmapCache[cacheKey] = data;
      renderHeatmap(data, resolution);
      document.getElementById('mapStatus').textContent =
        `Risk heatmap: ${data.count} grid points at ${resolution}° resolution`;
    })
    .catch(err => {
      console.error('Heatmap error:', err);
      document.getElementById('mapStatus').textContent = 'Heatmap load failed';
      btn.classList.remove('active');
      heatmapActive = false;
    })
    .finally(() => {
      heatmapLoading = false;
      if (loader) loader.style.display = 'none';
    });
}

// ── Render heatmap circles on map ─────────────────────────────
function renderHeatmap(data, resolution) {
  if (heatmapLayer) { map.removeLayer(heatmapLayer); }
  heatmapLayer = L.layerGroup();
  heatmapAllData = { data, resolution };

  const zoom     = map.getZoom();
  const radiusPx = Math.max(5, resolution * 111000 / Math.pow(2, 18 - zoom) * 0.75);

  // Compute risk stats for the badge
  let nLow=0, nMod=0, nHigh=0, nVHigh=0;

  data.points.forEach(pt => {
    const { color, opacity } = riskToColor(pt.risk_score);
    const scaledOpacity = opacity * heatmapOpacity;

    if      (pt.risk_score < 0.30) nLow++;
    else if (pt.risk_score < 0.50) nMod++;
    else if (pt.risk_score < 0.70) nHigh++;
    else                           nVHigh++;

    const circle = L.circleMarker([pt.lat, pt.lon], {
      radius      : radiusPx,
      fillColor   : color,
      fillOpacity : scaledOpacity,
      color       : pt.risk_score > 0.7 ? color : 'transparent',
      weight      : pt.risk_score > 0.7 ? 0.5   : 0,
      interactive : true,
    });

    circle.bindTooltip(
      `<div style="font-size:12px;font-family:'DM Sans',sans-serif;min-width:140px">
        <div style="font-size:13px;font-weight:600;color:${color};margin-bottom:4px">
          ${pt.risk_level} Risk
        </div>
        <div style="display:flex;justify-content:space-between;gap:12px">
          <span style="color:#8b90a8">Probability</span>
          <b style="color:${color};font-family:'JetBrains Mono',monospace">
            ${(pt.risk_score * 100).toFixed(1)}%
          </b>
        </div>
        <div style="margin-top:4px;height:4px;border-radius:2px;background:rgba(255,255,255,.1)">
          <div style="width:${pt.risk_score*100}%;height:100%;border-radius:2px;background:${color}"></div>
        </div>
        <div style="font-size:10px;color:#6b7280;margin-top:6px">
          ${pt.lat.toFixed(4)}°N, ${pt.lon.toFixed(4)}°E
        </div>
        <div style="font-size:10px;color:#6b7280">Click to inspect location</div>
      </div>`,
      { sticky: true, opacity: 1, className: 'heatmap-tooltip' }
    );

    circle.on('click', () => {
      setSelectedLocation(pt.lat, pt.lon);
      openFeatureModal(pt.lat, pt.lon);
    });

    heatmapLayer.addLayer(circle);
  });

  heatmapLayer.addTo(map);

  // Clip rendered heatmap to Kerala boundary
  setTimeout(applyKeralaClipMask, 50);

  // Update stats badge
  const stats = document.getElementById('hmStats');
  if (stats) {
    const total = data.points.length;
    stats.innerHTML =
      `<span style="color:#16a34a">●</span> Low: ${nLow} &nbsp;`+
      `<span style="color:#ca8a04">●</span> Mod: ${nMod} &nbsp;`+
      `<span style="color:#ea580c">●</span> High: ${nHigh} &nbsp;`+
      `<span style="color:#dc2626">●</span> VHigh: ${nVHigh}`;
    stats.classList.add('visible');
  }
}

// ── Opacity control ───────────────────────────────────────────
function updateHeatmapOpacity(val) {
  heatmapOpacity = val / 100;
  document.getElementById('opacityVal').textContent = val + '%';
  // Re-render with new opacity from cached data
  if (heatmapAllData && heatmapLayer) {
    renderHeatmap(heatmapAllData.data, heatmapAllData.resolution);
  }
}

// ── Reload heatmap when map moves (if active) ─────────────────
let _heatmapMoveTimer = null;
function onMapMoveForHeatmap() {
  if (!heatmapActive) return;
  clearTimeout(_heatmapMoveTimer);
  _heatmapMoveTimer = setTimeout(() => loadHeatmap(), 600);
}


// ── Boot ──────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  // Run each init step in isolation so a failure in one
  // (e.g. map/geojson issues) can't block the others
  // (e.g. loadModelMetrics) from running.
  const safeRun = (fn, label) => {
    try { fn(); } catch (e) { console.error(`Boot step failed: ${label}`, e); }
  };

  const searchInput = document.getElementById('searchInput');
  if (searchInput) {
    searchInput.addEventListener('keydown', e => {
      if (e.key === 'Enter') searchPlace();
    });
  }

  safeRun(initMap, 'initMap');
  safeRun(loadImportanceChart, 'loadImportanceChart');
  safeRun(loadModelMetrics, 'loadModelMetrics');

  // Reload heatmap on map pan/zoom
  if (map) {
    map.on('moveend zoomend', onMapMoveForHeatmap);
    map.on('moveend zoomend', () => {
      if (heatmapActive) setTimeout(applyKeralaClipMask, 200);
    });
  }
});


// ── Refresh proximity from OSM once background fetch completes ──
function refreshProximityFromOSM(lat, lon) {
  fetch(`/proximity?lat=${lat}&lon=${lon}`)
    .then(r => r.json())
    .then(data => {
      if (data.source === 'osm' && data.cached) {
        // OSM data is ready — update the panel silently
        const tab = document.getElementById('chart-tab-proximity');
        if (tab) {
          renderProximityPanel(data);
          // Show subtle update indicator
          const grid = document.getElementById('prox-grid');
          if (grid) {
            const badge = document.createElement('div');
            badge.style.cssText = 'font-size:10px;color:#16a34a;text-align:right;margin-top:4px;padding-right:4px';
            badge.innerHTML = '<i class="bi bi-check-circle-fill"></i> Updated with live OSM data';
            grid.appendChild(badge);
            setTimeout(() => badge.remove(), 4000);
          }
        }
      } else if (data.source === 'estimated') {
        // Still not cached — try again in 10s (max 3 attempts)
        if (!window._proxRetries) window._proxRetries = {};
        const key = `${lat},${lon}`;
        window._proxRetries[key] = (window._proxRetries[key] || 0) + 1;
        if (window._proxRetries[key] < 3) {
          setTimeout(() => refreshProximityFromOSM(lat, lon), 10000);
        }
      }
    })
    .catch(() => {}); // silent fail — proximity is non-critical
}


// ── Override downloadReport with robust version ───────────────
// (replaces the stub above)
window.downloadReport = function() {
  if (!selectedLat || !selectedLon) {
    alert('Please select a location and run a prediction first.');
    return;
  }

  const model = document.querySelector('input[name="model"]:checked').value;
  const url   = `/report?lat=${selectedLat}&lon=${selectedLon}&model=${model}`;

  // Show loading state on button
  const btn = event && event.target ? event.target.closest('button') : null;
  const origHTML = btn ? btn.innerHTML : '';
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner-border spinner-border-sm me-2"></span>Generating PDF...';
  }

  fetch(url)
    .then(response => {
      if (!response.ok) {
        return response.text().then(t => { throw new Error(t); });
      }
      return response.blob();
    })
    .then(blob => {
      // Create download link and click it
      const a    = document.createElement('a');
      a.href     = URL.createObjectURL(blob);
      a.download = `landslide_report_${selectedLat.toFixed(4)}_${selectedLon.toFixed(4)}.pdf`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(a.href);
    })
    .catch(err => {
      console.error('PDF download error:', err);
      alert(
        'PDF download failed.\n\n' +
        'Make sure reportlab is installed:\n' +
        '  pip install reportlab\n\n' +
        'Then restart the Flask server.'
      );
    })
    .finally(() => {
      if (btn) { btn.disabled = false; btn.innerHTML = origHTML; }
    });
};
// ── Live Alert Panel ──────────────────────────────────
function loadLiveAlerts() {
  fetch('/alerts')
    .then(r => r.json())
    .then(data => {
      const list    = document.getElementById('alertList');
      const badge   = document.getElementById('alertBadge');
      const checked = document.getElementById('lastChecked');

      // Update last checked time
      if (checked && data.last_checked !== 'Not yet checked') {
        checked.textContent = 'Last check: ' + data.last_checked;
      }

      if (!data.active_alerts || !data.active_alerts.length) {
        list.innerHTML = `
          <div class="empty-state" style="font-size:11px;padding:8px 0">
            <i class="bi bi-shield-check" style="color:#16a34a"></i>
            Monitoring active — no alerts
          </div>`;
        if (badge) badge.style.display = 'none';
        return;
      }

      // Show badge count
      if (badge) {
        badge.textContent   = data.count;
        badge.style.display = 'inline-block';
      }

      // Build alert cards
      list.innerHTML = data.active_alerts.map(a => `
        <div class="alert-card">
          <div class="alert-zone">
            <i class="bi bi-exclamation-triangle-fill"
               style="color:${a.risk_color}"></i>
            ${a.zone}
          </div>
          <div class="alert-prob" style="color:${a.risk_color}">
            ${(a.probability * 100).toFixed(1)}% — ${a.risk_level}
          </div>
          <div class="alert-rain">
            Rain 7d: <b>${a.rainfall_7d}mm</b>
            &nbsp;|&nbsp; Today: <b>${a.rainfall_1d}mm</b>
          </div>
          <div class="alert-time">${a.timestamp}</div>
          <button onclick="setSelectedLocation(${a.lat},${a.lon});
                           map.setView([${a.lat},${a.lon}],12)"
                  style="margin-top:5px;font-size:10px;
                         background:transparent;border:1px solid ${a.risk_color};
                         color:${a.risk_color};border-radius:5px;
                         padding:2px 8px;cursor:pointer">
            View on Map
          </button>
        </div>
      `).join('');
    })
    .catch(() => {});  // silent fail
}

// Poll alerts every 5 minutes
loadLiveAlerts();
setInterval(loadLiveAlerts, 5 * 60 * 1000);
