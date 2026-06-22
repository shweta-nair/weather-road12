/* weatherTab.js — TAB 10: Weather Intelligence. */
const WeatherTab = (function () {
  function renderWeatherDist(dist) {
    plot(
      "chart-weather-dist",
      [
        {
          type: "bar",
          x: dist.map((d) => d.label),
          y: dist.map((d) => d.count),
          marker: {
            color: dist.map((d) => {
              const colors = {
                clear: "#22c55e",
                cloudy: "#94a3b8",
                drizzle: "#60a5fa",
                rain: "#3b82f6",
                fog: "#a78bfa",
                heavy_rain: "#fbbf24",
                storm: "#ef4444",
              };
              return colors[d.label.toLowerCase()] || "#64748b";
            }),
          },
          hovertemplate: "%{x}: %{y} segments<extra></extra>",
        },
      ],
      {
        margin: { t: 10, b: 40, l: 40, r: 10 },
        xaxis: { title: { text: "Fused Condition", font: { size: 10 } } },
        yaxis: { title: { text: "Segments", font: { size: 10 } } },
      }
    );
  }

  function renderSpeedComp(comp) {
    plot(
      "chart-weather-speed-comp",
      [
        {
          name: "Before Weather",
          type: "bar",
          x: comp.map((c) => c.road_type),
          y: comp.map((c) => c.before),
          marker: { color: "#60a5fa" },
          hovertemplate: "Before: %{y} km/h<extra></extra>",
        },
        {
          name: "After Weather",
          type: "bar",
          x: comp.map((c) => c.road_type),
          y: comp.map((c) => c.after),
          marker: { color: "#ef4444" },
          hovertemplate: "After: %{y} km/h<extra></extra>",
        },
      ],
      {
        barmode: "group",
        margin: { t: 10, b: 40, l: 40, r: 10 },
        xaxis: { title: { text: "Road Type", font: { size: 10 } } },
        yaxis: { title: { text: "Avg Speed (km/h)", font: { size: 10 } } },
        legend: { font: { size: 9 }, bgcolor: "rgba(0,0,0,0)" },
      }
    );
  }

  function renderWeatherTable(rows) {
    const cols = [
      ["human_segment_id", "Segment"],
      ["road_name", "Road"],
      ["road_type", "Type"],
      ["road_risk_score", "Risk Score"],
      ["fused_wx_severity", "Fused Condition"],
      ["wx_confidence", "Confidence"],
      ["weather_penalty", "Penalty"],
    ];
    const el = document.getElementById("weather-risk-table");
    if (!rows.length) {
      el.innerHTML = `<div class="loading-row">No segment data found.</div>`;
      return;
    }
    el.innerHTML = `<div class="data-table-wrap"><table class="data-table">
      <thead><tr>${cols.map((c) => `<th>${c[1]}</th>`).join("")}</tr></thead>
      <tbody>${rows
        .map(
          (r) =>
            `<tr>${cols
              .map((c) => {
                let val = r[c[0]];
                if (c[0] === "wx_confidence") {
                  val = `${(val * 100).toFixed(0)}%`;
                } else if (c[0] === "weather_penalty") {
                  val = `-${val} km/h`;
                }
                return `<td>${escapeHtml(val)}</td>`;
              })
              .join("")}</tr>`
        )
        .join("")}</tbody>
    </table></div>`;
  }

  async function refresh() {
    let data;
    try {
      data = await apiGet("/analytics/weather", baseParams());
    } catch (e) {
      console.error(e);
      return;
    }
    renderWeatherDist(data.fused_dist);
    renderSpeedComp(data.speed_comp);
    renderWeatherTable(data.top25);
  }

  return { refresh };
})();
