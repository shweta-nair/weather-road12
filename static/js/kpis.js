/* kpis.js — top KPI row (ported from the `kpis = [...]` list in unified_platform.py). */
const KpiModule = (function () {
  async function refresh() {
    let k;
    try {
      k = await apiGet("/kpis", baseParams());
    } catch (e) {
      console.error(e);
      return;
    }
    const items = [];
    if (k.weather) {
      items.push([
        k.weather.fetched_ok ? `${k.weather.temp_c}°C ${k.weather.icon}` : "Offline ❓",
        k.weather.fetched_ok ? `Weather: ${k.weather.description} (${k.weather.risk_multiplier.toFixed(2)}x)` : "Weather Offline",
        "sky"
      ]);
    }
    items.push(
      [k.segments, "Segments", "sky"],
      [k.minor_crashes, "Minor Crashes", "green"],
      [k.major_crashes, "Major Crashes", "green"],
      [k.fatal_crashes, "Fatal Crashes", "red"],
      [k.total_crashes, "Total Crashes", "orange"],
      [k.severe_hotspots, "Severe Hotspots", "red"],
      [k.high_misalignment, "High Misalignment Roads", "orange"],
      [k.congested_now, "Congested Now", "yellow"],
      [`${k.avg_safe_speed} km/h`, "Avg Safe Speed", "blue"],
      [k.avg_exposure, "Avg Exposure", "purple"],
      [k.avg_risk_score, "Avg Risk Score", "pink"]
    );
    document.getElementById("kpi-row").innerHTML = items
      .map(
        ([val, label, cls]) =>
          `<div class="kpi"><div class="kpi-v ${cls}">${escapeHtml(val)}</div><div class="kpi-l">${escapeHtml(label)}</div></div>`
      )
      .join("");
  }
  return { refresh };
})();
