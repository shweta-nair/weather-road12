import time
import requests

# WMO weather code -> (description, icon, severity)
WMO_CODES = {
    0:  {"description": "Clear Sky",           "icon": "☀️",  "severity": "clear"},
    1:  {"description": "Mainly Clear",        "icon": "🌤️",  "severity": "clear"},
    2:  {"description": "Partly Cloudy",       "icon": "⛅",  "severity": "cloudy"},
    3:  {"description": "Overcast",            "icon": "☁️",  "severity": "cloudy"},
    45: {"description": "Foggy",               "icon": "🌫️",  "severity": "fog"},
    48: {"description": "Icy Fog",             "icon": "🌫️",  "severity": "fog"},
    51: {"description": "Light Drizzle",       "icon": "🌦️",  "severity": "drizzle"},
    53: {"description": "Moderate Drizzle",    "icon": "🌦️",  "severity": "drizzle"},
    55: {"description": "Dense Drizzle",       "icon": "🌧️",  "severity": "rain"},
    61: {"description": "Slight Rain",         "icon": "🌧️",  "severity": "rain"},
    63: {"description": "Moderate Rain",       "icon": "🌧️",  "severity": "rain"},
    65: {"description": "Heavy Rain",          "icon": "🌧️",  "severity": "heavy_rain"},
    71: {"description": "Slight Snow",         "icon": "❄️",  "severity": "rain"},
    73: {"description": "Moderate Snow",       "icon": "❄️",  "severity": "heavy_rain"},
    75: {"description": "Heavy Snow",          "icon": "❄️",  "severity": "heavy_rain"},
    77: {"description": "Snow Grains",         "icon": "🌨️",  "severity": "rain"},
    80: {"description": "Slight Showers",      "icon": "🌦️",  "severity": "drizzle"},
    81: {"description": "Moderate Showers",    "icon": "🌧️",  "severity": "rain"},
    82: {"description": "Violent Showers",     "icon": "⛈️",  "severity": "heavy_rain"},
    95: {"description": "Thunderstorm",        "icon": "⛈️",  "severity": "storm"},
    96: {"description": "Thunderstorm + Hail", "icon": "⛈️",  "severity": "storm"},
    99: {"description": "Severe Thunderstorm", "icon": "🌩️",  "severity": "storm"},
}

# Continuous severity scalar mapping
SEVERITY_SCALAR = {
    "clear": 0.00,
    "cloudy": 0.10,
    "drizzle": 0.35,
    "rain": 0.60,
    "fog": 0.70,
    "heavy_rain": 0.85,
    "storm": 1.00
}

# Maximum allowable penalty per road type in km/h
MAX_PENALTY_KMH = {
    "National Highway": 20,
    "State Highway": 15,
    "Urban Road": 10
}

# Baseline operating speed stats populated from dataset at startup
SPEED_BASELINES = {}

# In-memory weather cache: {(rounded_lat, rounded_lon): (timestamp, weather_dict)}
_weather_cache = {}

def get_current_weather(lat: float, lon: float) -> dict:
    """
    Fetch current weather from Open-Meteo for Bangalore or any given coordinates.
    Returns a dict with keys: temp_c, feels_like_c, humidity, wind_kph,
    precip_mm, wmo_code, description, icon, severity, vis_km, fetched_ok,
    weather_scalar, risk_multiplier.
    Falls back to a safe 'clear' default if the API is unreachable.
    """
    current_time = time.time()
    cache_key = (round(lat, 4), round(lon, 4))
    
    if cache_key in _weather_cache:
        timestamp, cached_val = _weather_cache[cache_key]
        if current_time - timestamp < 900:  # 15 minutes TTL
            return cached_val

    default = {
        "temp_c": None, "feels_like_c": None, "humidity": None,
        "wind_kph": None, "precip_mm": 0.0,
        "wmo_code": 0, "description": "Unknown (offline)", "icon": "❓",
        "severity": "clear", "vis_km": None, "fetched_ok": False,
        "weather_scalar": 0.0, "risk_multiplier": 1.0
    }

    try:
        url = (
            "https://api.open-meteo.com/v1/forecast"
            f"?latitude={lat}&longitude={lon}"
            "&current=temperature_2m,apparent_temperature,relative_humidity_2m,"
            "precipitation,weather_code,wind_speed_10m,visibility"
            "&wind_speed_unit=kmh&timezone=auto&forecast_days=1"
        )
        resp = requests.get(url, timeout=6)
        resp.raise_for_status()
        c = resp.json()["current"]
        code = int(c.get("weather_code", 0))
        
        mapped = WMO_CODES.get(code, {"description": "Unknown", "icon": "❓", "severity": "clear"})
        desc = mapped["description"]
        icon = mapped["icon"]
        sev = mapped["severity"]
        
        # Open-Meteo returns visibility in meters
        vis_raw = c.get("visibility")
        vis_km = round(vis_raw / 1000, 1) if vis_raw is not None else None
        
        # Upgrade severity to fog if visibility < 1 km
        if vis_km is not None and vis_km < 1.0 and sev == "clear":
            sev = "fog"
            desc = "Dense Fog"
            icon = "🌫️"

        scalar = SEVERITY_SCALAR.get(sev, 0.0)
        wx_data = {
            "temp_c":       round(c.get("temperature_2m", 28), 1),
            "feels_like_c": round(c.get("apparent_temperature", 28), 1),
            "humidity":     int(c.get("relative_humidity_2m", 60)),
            "wind_kph":     round(c.get("wind_speed_10m", 0), 1),
            "precip_mm":    round(c.get("precipitation", 0.0), 1),
            "wmo_code":     code,
            "description":  desc,
            "icon":         icon,
            "severity":     sev,
            "vis_km":       vis_km,
            "fetched_ok":   True,
            "weather_scalar": scalar,
            "risk_multiplier": get_weather_exposure_multiplier(scalar)
        }
        _weather_cache[cache_key] = (current_time, wx_data)
        return wx_data
    except Exception:
        return default

def get_weather_severity(wmo_code: int, vis_km: float = None) -> str:
    """Return weather severity string from WMO weather code."""
    if vis_km is not None and vis_km < 1.0:
        return "fog"
    mapped = WMO_CODES.get(wmo_code, {"description": "Unknown", "icon": "❓", "severity": "clear"})
    return mapped["severity"]

def get_weather_penalty(road_type: str, severity_or_scalar) -> int:
    """Return weather speed penalty (km/h) dynamically based on continuous weather scalar."""
    if isinstance(severity_or_scalar, (int, float)):
        scalar = float(severity_or_scalar)
    else:
        scalar = SEVERITY_SCALAR.get(str(severity_or_scalar).lower(), 0.0)

    rt = road_type
    if rt not in MAX_PENALTY_KMH:
        if rt == "National Highway" or rt == "Highway":
            max_pen = 20
        elif rt == "State Highway" or rt == "Arterial":
            max_pen = 15
        elif rt == "Urban Road" or rt == "Local" or rt == "Collector":
            max_pen = 10
        else:
            max_pen = 10
    else:
        max_pen = MAX_PENALTY_KMH[rt]

    return int(round(scalar * max_pen))

def get_weather_exposure_multiplier(severity_or_scalar) -> float:
    """Return weather exposure multiplier dynamically based on continuous weather scalar."""
    if isinstance(severity_or_scalar, (int, float)):
        scalar = float(severity_or_scalar)
    else:
        scalar = SEVERITY_SCALAR.get(str(severity_or_scalar).lower(), 0.0)
    return round(1.0 + scalar * 0.5, 3)

def compute_speed_baselines(df_full):
    """
    Compute per-road-type baseline operating speeds from the loaded dataset.
    Called once at startup. Stores results into SPEED_BASELINES.
    """
    global SPEED_BASELINES
    for rt, grp in df_full.groupby("road_type"):
        SPEED_BASELINES[rt] = {
            "mean": float(grp["operating_speed_mean"].median()),
            "p85":  float(grp["speed_p85"].median()),
            "var":  float((grp["speed_p85"] - grp["operating_speed_mean"]).median()),
        }

def speed_depression_index(row) -> float:
    """
    How much slower is this segment running compared to its road-type baseline?
    Returns 0.0–1.0, where 1.0 = completely stopped, 0.0 = at or above baseline.
    """
    rt = str(row.get("road_type", "Local"))
    base = SPEED_BASELINES.get(rt, {}).get("mean", 35.0)
    curr = float(row.get("operating_speed_mean", 30))
    if base <= 0: return 0.0
    return max(0.0, min(1.0, (base - curr) / base))

def speed_variance_signal(row) -> float:
    """
    Standardized speed variance compared to historical baseline variance.
    Returns ratio (e.g. 1.5 = 50% more variance than baseline).
    """
    rt = str(row.get("road_type", "Local"))
    base_var = SPEED_BASELINES.get(rt, {}).get("var", 9.7)
    curr_var = float(row.get("speed_p85", 40)) - float(row.get("operating_speed_mean", 30))
    return min(2.0, curr_var / max(base_var, 1.0))

def fused_weather_scalar(row, api_severity: str) -> tuple[float, str, float, str]:
    """
    Fuse the API weather forecast with real-world probe speed signals to produce
    a ground-truth-anchored road condition severity estimate as a continuous scalar.
    
    Returns:
        (weather_scalar, fused_wx_category, wx_confidence, explanation)
    """
    api_scalar = SEVERITY_SCALAR.get(api_severity, 0.0)
    dep = speed_depression_index(row)
    
    # Piecewise linear mapping for probe scalar from speed depression index
    if dep >= 0.30:
        probe_scalar = 0.85 + (dep - 0.30) * (1.0 - 0.85) / 0.10
        probe_scalar = min(1.0, probe_scalar)
    elif dep >= 0.20:
        probe_scalar = 0.60 + (dep - 0.20) * (0.85 - 0.60) / 0.10
    elif dep >= 0.12:
        probe_scalar = 0.35 + (dep - 0.12) * (0.60 - 0.35) / 0.08
    else:
        probe_scalar = 0.0 + dep * 0.35 / 0.12

    # Variance bonus: high variance can push severity up
    var = speed_variance_signal(row)
    if var >= 1.4 and probe_scalar < 0.60:
        probe_scalar = min(0.60, probe_scalar + 0.15)

    diff = abs(api_scalar - probe_scalar)

    if diff <= 0.15:
        # Agreement -> high confidence; take maximum of the two (conservative approach)
        weather_scalar = max(api_scalar, probe_scalar)
        confidence = 0.90
        explanation = f"API ({api_severity}: {api_scalar:.2f}) and probe ({probe_scalar:.2f}) agree -> high confidence"
    elif diff <= 0.35:
        # Minor divergence -> medium confidence; blend them, leaning towards probe
        weather_scalar = 0.70 * probe_scalar + 0.30 * api_scalar
        confidence = 0.70
        explanation = (f"Minor divergence: API={api_severity} ({api_scalar:.2f}), "
                       f"probe={probe_scalar:.2f} (dep={dep:.1%}) -> blending leaning to probe")
    else:
        # Significant divergence -> low confidence; probe overrides API
        weather_scalar = probe_scalar
        confidence = 0.50
        explanation = (f"Significant divergence: API={api_severity} ({api_scalar:.2f}) vs "
                       f"probe={probe_scalar:.2f} (dep={dep:.1%}) -> probe signal overrides API")

    # Map back fused weather category label
    if weather_scalar >= 0.925:
        fused_cat = "storm"
    elif weather_scalar >= 0.775:
        fused_cat = "heavy_rain"
    elif weather_scalar >= 0.65:
        fused_cat = "fog"
    elif weather_scalar >= 0.475:
        fused_cat = "rain"
    elif weather_scalar >= 0.225:
        fused_cat = "drizzle"
    elif weather_scalar >= 0.05:
        fused_cat = "cloudy"
    else:
        fused_cat = "clear"

    return weather_scalar, fused_cat, confidence, explanation
