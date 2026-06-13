# ⛽ Fuel Route Optimizer API

A professional Django REST API that computes an optimal driving route between two US locations, identifies the most cost-effective fuel stops along the way (vehicle max range: 500 miles, 10 MPG), and returns total fuel cost — all with **minimal external API calls**.

---

## 🏗️ Architecture Overview

```
POST /api/route/
    │
    ├── 1. Validate request (DRF serializer)
    ├── 2. Geocode start + end → OpenRouteService (cached, max 2 calls)
    ├── 3. Get driving route → OpenRouteService /v2/directions (1 call, cached)
    ├── 4. Load fuel stations → Local SQLite DB (0 external calls)
    ├── 5. Find stations near route → Haversine spatial filter (pure Python)
    ├── 6. Run greedy cost optimizer → choose optimal stops
    └── 7. Return JSON response (route + stops + cost summary)

Total external API calls: 1–3 (cached after first use → 0 on repeat)
```

---

## 🚀 Quick Start

### Prerequisites
- Python 3.11+
- pip

### 1. Clone / Download the project
```bash
cd Assignment
```

### 2. Create a virtual environment
```bash
python -m venv venv

# Windows
venv\Scripts\activate

# macOS/Linux
source venv/bin/activate
```

### 3. Install dependencies
```bash
pip install -r requirements.txt
```

### 4. Set up your API key

Get a **free** OpenRouteService API key at: https://openrouteservice.org/dev/#/login (takes ~2 minutes)

```bash
# Windows
copy .env.example .env

# macOS/Linux
cp .env.example .env

# Edit .env and paste your ORS API key
ORS_API_KEY=your_actual_key_here
```

### 5. Run database migrations
```bash
python manage.py migrate
```

### 6. Load fuel station data
```bash
python manage.py load_fuel_stations
```

Expected output:
```
Loading fuel stations from: fuel_stations.csv
SUCCESS: Loaded 530 fuel stations (0 rows skipped).
```

### 7. Start the development server
```bash
python manage.py runserver
```

The API is now running at `http://127.0.0.1:8000/`

---

## 📡 API Endpoints

### `POST /api/route/`

Compute an optimal fuel stop route between two US locations.

**Request body:**
```json
{
    "start": "New York, NY",
    "finish": "Los Angeles, CA"
}
```

**Response:**
```json
{
    "success": true,
    "route": {
        "start": "New York, NY",
        "finish": "Los Angeles, CA",
        "total_distance_miles": 2789.4,
        "total_duration_hours": 40.2,
        "start_latitude": 40.712784,
        "start_longitude": -74.005941,
        "end_latitude": 34.052234,
        "end_longitude": -118.243685
    },
    "geometry": {
        "type": "LineString",
        "coordinates": [[-74.005941, 40.712784], "..."]
    },
    "fuel_stops": [
        {
            "stop_number": 1,
            "station_name": "Love's Travel Stop",
            "address": "100 S Grand Ave",
            "city": "Columbus",
            "state": "OH",
            "latitude": 39.9612,
            "longitude": -82.9988,
            "fuel_type": "Regular",
            "price_per_gallon": 3.299,
            "gallons_added": 47.8,
            "cost_at_stop": 157.69,
            "distance_from_start_miles": 468.2,
            "fuel_remaining_miles_after": 500.0
        }
    ],
    "summary": {
        "total_fuel_stops": 6,
        "total_gallons": 278.94,
        "total_fuel_cost_usd": 923.45,
        "avg_price_per_gallon": 3.311,
        "cost_per_mile": 0.3311
    },
    "meta": {
        "vehicle_max_range_miles": 500,
        "vehicle_mpg": 10,
        "processing_time_ms": 342.7
    }
}
```

---

### `GET /api/health/`

Health check endpoint. Useful for verifying the API is ready before running a demo.

**Response:**
```json
{
    "status": "healthy",
    "database": "ok",
    "ors_api_key_configured": true,
    "fuel_stations_loaded": 530
}
```

---

## 🧪 Running Tests

```bash
python manage.py test route -v 2
```

**30 tests** covering:
- ✅ Haversine distance calculations
- ✅ Spatial station filtering (bounding box + haversine two-pass)
- ✅ Cumulative route distances
- ✅ Greedy fuel optimizer algorithm
- ✅ Cost calculation correctness
- ✅ Serializer validation (required fields, blank, same start/finish)
- ✅ API view responses (with mocked ORS)
- ✅ Error handling (ORS failures, missing fields)
- ✅ Health endpoint

---

## 🗺️ Testing with Postman

1. Open Postman
2. **Check the API is ready** — send `GET http://127.0.0.1:8000/api/health/`
3. Create a new **POST** request to `http://127.0.0.1:8000/api/route/`
4. Set **Body** → **raw** → **JSON**
5. Paste one of the example payloads below and click **Send**

### Example Routes to Try

| Start | Finish | ~Distance | Expected Stops |
|---|---|---|---|
| New York, NY | Los Angeles, CA | ~2,800 mi | 5–6 |
| Chicago, IL | Houston, TX | ~1,090 mi | 2–3 |
| Seattle, WA | Miami, FL | ~3,300 mi | 6–7 |
| Boston, MA | Atlanta, GA | ~1,100 mi | 2–3 |
| Dallas, TX | Denver, CO | ~960 mi | 1–2 |

---

## ⚙️ Configuration

### `.env` (required)

| Variable | Default | Description |
|---|---|---|
| `ORS_API_KEY` | *(required)* | OpenRouteService API key |
| `DEBUG` | `True` | Django debug mode |
| `SECRET_KEY` | *(required in prod)* | Django secret key |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | Allowed hosts (comma-separated) |

### `settings.py` (application-level)

| Setting | Default | Description |
|---|---|---|
| `VEHICLE_MAX_RANGE_MILES` | `500` | Maximum range on a full tank |
| `VEHICLE_MPG` | `10` | Fuel efficiency in miles per gallon |
| `STATION_SEARCH_RADIUS_MILES` | `30` | Max off-route distance to search for stations |

---

## 🧠 Algorithm Details

### Fuel Stop Optimization (Greedy with Look-Ahead)

The algorithm solves the classic "optimal gas station" problem:

1. Start at position 0 with a **full tank** (500 miles of range)
2. At each position, identify all **reachable** stations within current fuel range
3. Find the **cheapest** reachable station
4. **Look ahead** from that station — if a cheaper station exists within the next 500 miles:
   - Buy **just enough** fuel to reach that cheaper station
5. **Otherwise** → fill up **completely** at the cheapest reachable station
6. Repeat until destination is within remaining fuel range

This produces **near-optimal** solutions in O(n²) time — fast enough for real-time responses (~50–200 ms).

### Spatial Filtering (No Extra API Calls)

Stations are filtered locally using a **two-pass approach**:
1. **Bounding box pre-filter** — eliminates stations obviously outside the route corridor
2. **Haversine distance check** — precise great-circle distance against sampled route points

Runs in milliseconds on hundreds of stations with no external API calls.

### Caching Strategy (Minimises API Calls)

- **Geocoding results** are cached individually (per city/address string) for 1 hour
- **Full route data** is cached per (start, finish) pair for 1 hour
- On a **warm cache**: 0 external API calls — the entire response is computed locally
- On a **cold cache**: 1–3 external API calls maximum (geocode start + geocode end + directions)

---

## 📁 Project Structure

```
Assignment/
├── manage.py
├── requirements.txt
├── .env.example
├── fuel_stations.csv           ← Fuel station data (loaded via management command)
├── fuel_route_api/
│   ├── settings.py             ← Django + application configuration
│   ├── urls.py                 ← Root URL routing
│   └── wsgi.py
└── route/
    ├── models.py               ← FuelStation model
    ├── views.py                ← RouteView (POST /api/route/), HealthView (GET /api/health/)
    ├── serializers.py          ← Request validation + response shape documentation
    ├── urls.py                 ← App URL patterns
    ├── admin.py                ← Django admin registration
    ├── tests.py                ← 30-test suite (unit + integration)
    ├── services/
    │   ├── geo.py              ← Haversine distance, bounding-box + spatial filtering
    │   ├── routing.py          ← OpenRouteService integration + response caching
    │   └── fuel.py             ← Greedy cost-optimizing fuel stop algorithm
    └── management/
        └── commands/
            └── load_fuel_stations.py  ← CSV → SQLite loader
```

---

## 🔑 Getting an ORS API Key

1. Go to https://openrouteservice.org/dev/#/login
2. Sign up (free, no credit card needed)
3. Click **"Request a token"**
4. Copy the token and paste it as `ORS_API_KEY` in your `.env` file

**Free tier limits:** 2,000 direction requests/day, 40/minute — more than sufficient for this project.

---

## 📈 Performance

| Metric | Value |
|---|---|
| External API calls (cold cache) | 1–3 (geocoding + directions) |
| External API calls (warm cache) | 0 |
| Cache TTL | 1 hour |
| Typical response time (cold) | ~500 ms – 2 s |
| Typical response time (warm) | ~30 – 80 ms |
| Fuel station DB query | < 10 ms |
| Optimizer runtime (500 stations) | < 100 ms |
