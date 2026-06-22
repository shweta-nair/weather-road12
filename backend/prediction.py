"""
prediction.py
Core business logic, 1:1 ported from the original Streamlit app
(road-main/unified_platform.py). This module owns:

  - loading the master segment dataset + model metrics + the two ML models
  - all score/derivation formulas (hotspot score, recommended speed,
    speed-safety score, temporal exposure, school-zone override, etc.)
  - crash/hazard sync against the segment dataset for a given
    assessment date + time
  - the Explainable-AI factor builder used by the map detail panel and
    the XAI tab

Nothing here is UI-specific; routes.py calls into this module and
serializes the results to JSON.
"""
import os
from datetime import datetime, date as date_cls

import numpy as np
import pandas as pd

from . import model_loader, db
from weather import weather_service

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATASETS_DIR = os.path.join(BASE_DIR, "datasets")

# ─── Constants (ported verbatim from unified_platform.py) ────────────────────
RISK_PALETTE = {
    'Aligned':               '#22c55e',
    'Moderate Misalignment': '#eab308',
    'High Misalignment':     '#f97316',
    'Critical Misalignment': '#ef4444',
}
HOTSPOT_PALETTE = {
    'Safe':           '#22c55e',
    'Moderate Risk':  '#eab308',
    'High Risk':      '#f97316',
    'Severe Hotspot': '#ef4444',
}
RISK_ORDER = ['Aligned', 'Moderate Misalignment', 'High Misalignment', 'Critical Misalignment']
HOTSPOT_ORDER = ['Safe', 'Moderate Risk', 'High Risk', 'Severe Hotspot']
BG = '#0d1b2e'

# crash_risk_score deliberately excluded — the classifier predicts whether the
# POSTED SPEED LIMIT is misaligned with road function/operating speed/VRU
# exposure (a leading indicator), not whether crashes have already happened
# (a lagging, behavior-confounded signal).
FEATURES = ['road_function_score', 'infrastructure_score', 'exposure_score',
            'human_tolerance_limit', 'operating_speed_score']

CRASH_EXPIRY_MINOR_DAYS = 60
CRASH_EXPIRY_OTHER_DAYS = 80

# ─── Module-level state (loaded once at app startup) ──────────────────────────
_SOURCE_DF = None
_METRICS_DF = None
_FEATURE_IMPORTANCE_DF = None
_RF_MODEL = None
_GB_MODEL = None


def init():
    """Load the master dataset, model metrics, and the two trained models.
    Call once at app startup."""
    global _SOURCE_DF, _METRICS_DF, _FEATURE_IMPORTANCE_DF, _RF_MODEL, _GB_MODEL
    _SOURCE_DF = pd.read_csv(os.path.join(DATASETS_DIR, "unified_platform_data.csv"))
    _METRICS_DF = pd.read_csv(os.path.join(DATASETS_DIR, "model_metrics.csv"))
    fi_path = os.path.join(DATASETS_DIR, "feature_importance.csv")
    _FEATURE_IMPORTANCE_DF = pd.read_csv(fi_path) if os.path.exists(fi_path) else None
    _RF_MODEL, _GB_MODEL = model_loader.load_models()
    db.init_db()
    db.purge_expired_hazards()
    weather_service.compute_speed_baselines(_SOURCE_DF)


def get_metrics_df():
    return _METRICS_DF.copy()


def get_feature_importance_df():
    return _FEATURE_IMPORTANCE_DF.copy() if _FEATURE_IMPORTANCE_DF is not None else None


def get_best_model_row():
    return _METRICS_DF.sort_values('f1', ascending=False).iloc[0]


def get_active_model():
    return _GB_MODEL if _GB_MODEL is not None else _RF_MODEL


def get_active_model_name():
    if _GB_MODEL is not None:
        return "Gradient Boosting"
    if _RF_MODEL is not None:
        return "Random Forest"
    return "None"


# ─── Generic scoring helpers (ported) ─────────────────────────────────────────
def score_color(v, invert=False):
    v = float(v)
    if invert:
        if v >= 75: return '#ef4444'
        if v >= 45: return '#f97316'
        if v >= 25: return '#eab308'
        return '#22c55e'
    else:
        if v >= 75: return '#22c55e'
        if v >= 50: return '#eab308'
        if v >= 25: return '#f97316'
        return '#ef4444'


def temporal_exposure(row, hour):
    base = float(row.get('exposure_score', 50))
    schools = int(row.get('schools_count', 0) or 0)
    school_m = 1.5 if (8 <= hour <= 16 and schools > 0) else 0.8
    peak_m = 1.4 if (7 <= hour <= 9 or 17 <= hour <= 20) else 1.0
    night_m = 0.4 if (hour >= 23 or hour <= 5) else 1.0
    urb = str(row.get('urban_rural_flag', ''))
    market_m = 1.3 if (urb == 'Urban' and (9 <= hour <= 20)) else 1.0
    
    # Apply weather exposure multiplier from weather_scalar
    wx_scalar = float(row.get('weather_scalar', 0.0))
    wx_m = weather_service.get_weather_exposure_multiplier(wx_scalar)
    
    return min(100, base * school_m * peak_m * night_m * market_m * wx_m)


def build_factors(row, hour=None):
    factors = []
    exp = float(row.get('exposure_score', 0) or 0)
    crash = float(row.get('crash_risk_score', 0) or 0)
    inf = float(row.get('infrastructure_score', 100) or 100)
    func = float(row.get('road_function_score', 0) or 0)
    ped = float(row.get('pedestrian_exposure_score', 0) or 0)
    sc = int(row.get('schools_count', 0) or 0)
    blk = str(row.get('blackspot_flag', ''))
    fc = int(row.get('fatal_crashes', 0) or 0)

    if ped > 40 or exp > 60: factors.append(('High Pedestrian Exposure', 'high'))
    if sc > 0: factors.append(('School Zone Active', 'high'))
    if crash > 70: factors.append(('High Crash History', 'high'))
    if fc > 0: factors.append(('Fatal Crashes Recorded', 'high'))
    if blk == 'Yes': factors.append(('Accident Blackspot', 'high'))
    if inf < 40: factors.append(('Poor Infrastructure Safety', 'high'))
    if inf < 30: factors.append(('Missing Sidewalks / Crosswalks', 'high'))
    if func > 70: factors.append(('High Road Function Complexity', 'med'))
    if exp > 40: factors.append(('High Activity Zone Nearby', 'med'))
    if hour is not None and (7 <= hour <= 9 or 17 <= hour <= 20):
        factors.append(('Peak Hour Traffic', 'med'))
    if hour is not None and (8 <= hour <= 16 and sc > 0):
        factors.append(('School Hours — Children Present', 'high'))
    
    wp = float(row.get('weather_penalty', 0) or 0)
    if wp > 0:
        factors.append((f"Weather Speed Penalty Active (-{int(wp)} km/h)", "high"))
        
    return factors if factors else [('Meets General Safety Standards', 'low')]


def apply_school_zone_speed(row, base_speed, hour, weekday):
    schools_count = int(row.get('schools_count', 0) or 0)
    is_sunday = (weekday == 6)
    if schools_count > 0 and not is_sunday:
        if 8 <= hour <= 16:
            final_speed = base_speed * 0.6
            return int(round(max(20.0, final_speed)))
    return int(base_speed)


def is_time_in_range(start, end, now_t):
    if start <= end:
        return start <= now_t <= end
    return now_t >= start or now_t <= end  # overnight range


# ─── Crash sync ────────────────────────────────────────────────────────────
def get_active_crashes(crash_records, assessment_date):
    """Filter crash records to only those still 'active' (not yet expired)
    as of assessment_date. Minor crashes expire after 60 days, Major/Fatal
    after 80 days."""
    active = []
    for c in crash_records:
        try:
            crash_date = datetime.strptime(str(c['date']), "%Y-%m-%d").date()
        except Exception:
            continue
        days_since = (assessment_date - crash_date).days
        if days_since < 0:
            continue
        limit = CRASH_EXPIRY_MINOR_DAYS if c['severity'] == 'Minor' else CRASH_EXPIRY_OTHER_DAYS
        if days_since <= limit:
            active.append(c)
    return active


def sync_segment_crashes(df, active_crashes, model, weather=None):
    """Recompute crash_count/fatal_crashes/crash_risk_score/blackspot_flag
    from the active crash list, then re-run the ML classifier (misalignment
    label + probabilities), road_risk_score, hotspot_score/category, and
    the AI-recommended / final recommended safe speed. Mirrors
    sync_segment_crashes() in the original app."""
    df = df.copy()
    df['minor_crashes'] = 0
    df['major_crashes'] = 0
    df['fatal_crashes'] = 0
    df['crash_count'] = 0
    df['crash_risk_score'] = 0.0

    if active_crashes:
        cdf = pd.DataFrame(active_crashes)
        minor_counts = cdf[cdf['severity'] == 'Minor'].groupby('segment_id').size()
        major_counts = cdf[cdf['severity'] == 'Major'].groupby('segment_id').size()
        fatal_counts = cdf[cdf['severity'] == 'Fatal'].groupby('segment_id').size()

        df['minor_crashes'] = df['segment_id'].map(minor_counts).fillna(0).astype(int)
        df['major_crashes'] = df['segment_id'].map(major_counts).fillna(0).astype(int)
        df['fatal_crashes'] = df['segment_id'].map(fatal_counts).fillna(0).astype(int)
        df['crash_count'] = df['minor_crashes'] + df['major_crashes'] + df['fatal_crashes']

        df['crash_risk_score'] = (
            df['minor_crashes'] * 10 + df['major_crashes'] * 25 + df['fatal_crashes'] * 45
        ).clip(upper=100)
        
    else:
        df['blackspot_flag'] = 'No'

    if model is not None:
        try:
            X = df[FEATURES]
            pred_classes = model.predict(X)
            pred_probs = model.predict_proba(X)

            labels = ['Aligned', 'Moderate Misalignment', 'High Misalignment', 'Critical Misalignment']
            df['ai_risk_label'] = [labels[c] for c in pred_classes]
            df['risk_category'] = df['ai_risk_label']
            df['ai_risk_probability'] = [pred_probs[i][pred_classes[i]] for i in range(len(df))]

            df['prob_low_risk'] = pred_probs[:, 0]
            df['prob_medium_risk'] = pred_probs[:, 1]
            df['prob_high_risk'] = pred_probs[:, 2]
            df['prob_critical_risk'] = pred_probs[:, 3]

            # ── Fused weather severity calculations ──
            api_sev = weather.get("severity", "clear") if weather else "clear"
            
            def _segment_weather_metrics(row):
                w_scalar, fused_cat, conf, expl = weather_service.fused_weather_scalar(row, api_sev)
                return pd.Series([w_scalar, fused_cat, conf, expl])

            df[['weather_scalar', 'fused_wx_severity', 'wx_confidence', 'weather_explanation']] = df.apply(_segment_weather_metrics, axis=1)

            def _row_exposure_multiplier(row):
                return weather_service.get_weather_exposure_multiplier(row['weather_scalar'])
            df['weather_exposure_multiplier'] = df.apply(_row_exposure_multiplier, axis=1)

            def _row_weather_penalty(row):
                return weather_service.get_weather_penalty(row['road_type'], row['weather_scalar'])
            df['weather_penalty'] = df.apply(_row_weather_penalty, axis=1)

            # Update top_ai_factors dynamically if weather penalty is active
            def _update_top_factors(row):
                orig = str(row.get('top_ai_factors', '') or '')
                wp = float(row.get('weather_penalty', 0) or 0)
                if wp > 0:
                    wx_factor = f"Weather conditions: {str(row.get('fused_wx_severity', 'clear')).title()} (-{int(wp)} km/h)"
                    if orig and orig != '—' and orig != 'nan':
                        if wx_factor not in orig:
                            return f"{orig} | {wx_factor}"
                        return orig
                    return wx_factor
                return orig
            df['top_ai_factors'] = df.apply(_update_top_factors, axis=1)


            # ── Continuous risk scoring ──
            df['base_risk'] = (
                df['prob_low_risk'] * 10 + df['prob_medium_risk'] * 40 +
                df['prob_high_risk'] * 75 + df['prob_critical_risk'] * 100
            ).round().astype(int)

            df['base_risk'] = (
                df['base_risk'] * 0.7 +
                df['crash_risk_score'] * 0.3
            ).round().astype(int)

            df['road_risk_score'] = (
                df['base_risk'] * df['weather_exposure_multiplier'] + df['weather_penalty']
            ).clip(0, 100).round().astype(int)

            df['segment_risk_score'] = (
                df['road_risk_score'] +
                df['crash_risk_score']
            ).clip(upper=100).astype(int)

            df['blackspot_flag'] = np.where(
                df['segment_risk_score'] >= 80,
                "Yes",
                "No"
            )

            # hotspot_score: misalignment is the dominant weight (40%);
            # exposure 25%; crash history is a secondary VALIDATION
            # weight (25%); infrastructure deficit 10%.
            df['hotspot_score'] = (
                0.40 * df['misalignment_score'] +
                0.25 * df['exposure_score'] +
                0.25 * df['crash_risk_score'] +
                0.10 * (100 - df['infrastructure_score'])
            ).round(1)

            def _hotspot_cat(score):
                if score >= 75: return 'Severe Hotspot'
                if score >= 50: return 'High Risk'
                if score >= 25: return 'Moderate Risk'
                return 'Safe'
            df['hotspot_category'] = df['hotspot_score'].apply(_hotspot_cat)

            df['ai_recommended_speed'] = np.minimum(df['speed_p85'], df['human_tolerance_limit']).round().astype(int)
            if 'original_safe_speed' not in df.columns:
                df['original_safe_speed'] = df['ai_recommended_speed']

            df['recommended_safe_speed'] = (
                df['ai_recommended_speed'] - (df['crash_risk_score'] / 5) - df['weather_penalty']
            ).clip(lower=20).round().astype(int)

            df['speed_safety_score'] = (100 - (
                df['misalignment_score'] * 0.6 +
                df['crash_risk_score'] * 0.2 +
                (100 - df['infrastructure_score']) * 0.2
            )).clip(0, 100).round(1)
        except Exception as e:
            print(f"[prediction] model scoring failed: {e}")

    return df


# ─── Hazard overrides ──────────────────────────────────────────────────────
def get_active_hazard_segs(hazards, sel_date, sel_time):
    active = set()
    for hz in hazards:
        try:
            hz_date = datetime.strptime(str(hz['date']), "%Y-%m-%d").date()
            if hz_date != sel_date:
                continue
            start = datetime.strptime(str(hz['start_time']), "%H:%M").time()
            end = datetime.strptime(str(hz['end_time']), "%H:%M").time()
            now_t = datetime.strptime(sel_time, "%H:%M").time()
            if is_time_in_range(start, end, now_t):
                active.add(int(hz['segment_id']))
        except Exception:
            continue
    return active


def get_hazard_temp_speed(hazards, segment_id, sel_date, sel_time, df):
    for hz in hazards:
        try:
            if int(hz['segment_id']) != segment_id:
                continue
            hz_date = datetime.strptime(str(hz['date']), "%Y-%m-%d").date()
            if hz_date != sel_date:
                continue
            start = datetime.strptime(str(hz['start_time']), "%H:%M").time()
            end = datetime.strptime(str(hz['end_time']), "%H:%M").time()
            now_t = datetime.strptime(sel_time, "%H:%M").time()
            if is_time_in_range(start, end, now_t):
                spd = hz.get('temp_speed')
                if spd:
                    return int(float(spd))
                r_type = df.loc[df['segment_id'] == segment_id, 'road_type']
                r_type = r_type.iloc[0] if len(r_type) else ""
                return default_hazard_speed(r_type)
        except Exception:
            continue
    return None


def default_hazard_speed(road_type):
    if road_type == "National Highway": return 60
    if road_type == "State Highway":    return 50
    return 30  # Urban Road


def apply_dynamic_hazard_speeds(df, hazards, sel_date, sel_time):
    df = df.copy()
    if 'original_safe_speed' not in df.columns:
        df['original_safe_speed'] = df['recommended_safe_speed'].copy()

    df['recommended_safe_speed'] = (
        df['ai_recommended_speed'] - (df['crash_risk_score'] / 5)
    ).clip(lower=20).round().astype(int)

    if 'weather_penalty' in df.columns:
        df['recommended_safe_speed'] = (
            df['recommended_safe_speed'] - df['weather_penalty']
        ).clip(lower=20).round().astype(int)

    for hz in hazards:
        try:
            hz_date = datetime.strptime(str(hz['date']), "%Y-%m-%d").date()
            if hz_date != sel_date:
                continue
            start = datetime.strptime(str(hz['start_time']), "%H:%M").time()
            end = datetime.strptime(str(hz['end_time']), "%H:%M").time()
            now_t = datetime.strptime(sel_time, "%H:%M").time()
            if is_time_in_range(start, end, now_t):
                sid = int(hz['segment_id'])
                spd = hz.get('temp_speed')
                if not spd:
                    r_type = df.loc[df['segment_id'] == sid, 'road_type']
                    r_type = r_type.iloc[0] if len(r_type) else ""
                    spd = default_hazard_speed(r_type)
                df.loc[df['segment_id'] == sid, 'recommended_safe_speed'] = int(float(spd))
        except Exception:
            continue
    return df


# ─── Top-level state computation ──────────────────────────────────────────
def compute_state(sel_date, sel_time, lat=12.9716, lon=77.5946):
    """Returns (df, crashes, hazards, active_crashes) for the given
    assessment date (a date object) and time ('HH:MM' string) — the full,
    unfiltered network with all scores/overrides freshly applied."""
    crashes = db.get_all_crashes()
    hazards = db.get_all_hazards()
    active_crashes = get_active_crashes(crashes, sel_date)

    weather = weather_service.get_current_weather(lat, lon)

    df = sync_segment_crashes(_SOURCE_DF, active_crashes, get_active_model(), weather=weather)
    df = apply_dynamic_hazard_speeds(df, hazards, sel_date, sel_time)

    sel_hour = int(sel_time.split(':')[0])
    weekday = sel_date.weekday()
    df['final_safe_speed'] = df.apply(
        lambda r: apply_school_zone_speed(r, r['recommended_safe_speed'], sel_hour, weekday), axis=1)
    df['temporal_exposure'] = df.apply(lambda r: temporal_exposure(r, sel_hour), axis=1)
    return df, crashes, hazards, active_crashes


def apply_filters(df, road_type=None, risk_cat=None, hotspot_cat=None,
                   speed_min=None, speed_max=None):
    df_f = df
    if road_type and road_type != 'All':
        df_f = df_f[df_f['road_type'] == road_type]
    if risk_cat and risk_cat != 'All':
        df_f = df_f[df_f['ai_risk_label'] == risk_cat]
    if hotspot_cat and hotspot_cat != 'All':
        df_f = df_f[df_f['hotspot_category'] == hotspot_cat]
    if speed_min is not None:
        df_f = df_f[df_f['posted_speed_limit'] >= speed_min]
    if speed_max is not None:
        df_f = df_f[df_f['posted_speed_limit'] <= speed_max]
    return df_f


# ─── Standalone /api/predict — simplified quick-estimate endpoint ─────────
# NOTE: this implements the exact request/response contract requested in
# the migration brief (infrastructure_score / exposure_score /
# crash_risk_score / operating_speed -> recommended_safe_speed). It is a
# transparent Vision-Zero-style formula, deliberately separate from the
# full 5-feature Gradient-Boosting/Random-Forest classifier that powers
# the per-segment dashboard (see /api/segments and FEATURES above) —
# that model was trained on road_function_score/human_tolerance_limit/
# operating_speed_score and cannot be queried with only these four inputs.
def predict_quick(infrastructure_score, exposure_score, crash_risk_score, operating_speed):
    tolerance = 80.0
    tolerance -= (100 - infrastructure_score) * 0.2
    tolerance -= exposure_score * 0.3
    tolerance -= crash_risk_score * 0.2
    tolerance = max(20.0, min(80.0, tolerance))
    recommended = min(float(operating_speed), tolerance)
    return int(round(recommended))
