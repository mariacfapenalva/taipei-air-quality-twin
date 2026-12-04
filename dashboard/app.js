const LEVELS = [
  { name: "Good",                           short: "Good",             max: 50,  color: "#3FAE49", text: "#FFFFFF" },
  { name: "Moderate",                       short: "Moderate",         max: 100, color: "#F2C230", text: "#3A2E00" },
  { name: "Unhealthy for Sensitive Groups", short: "Sensitive groups", max: 150, color: "#F28C28", text: "#FFFFFF" },
  { name: "Unhealthy",                      short: "Unhealthy",        max: 200, color: "#E03131", text: "#FFFFFF" },
  { name: "Very Unhealthy",                 short: "Very unhealthy",   max: 300, color: "#8F3F97", text: "#FFFFFF" },
  { name: "Hazardous",                      short: "Hazardous",        max: 999, color: "#7E0023", text: "#FFFFFF" },
];

function levelOf(aqi) {
  if (aqi === null || aqi === undefined) return { short: "No data", color: "#B5BECA", text: "#FFFFFF" };
  return LEVELS.find(l => aqi <= l.max);
}

const $ = id => document.getElementById(id);
const hhmm = iso => iso.slice(11, 16);

function niceTime(iso) {
  const d = new Date(iso.slice(0, 19));
  const day = d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric" });
  return `${day}, ${hhmm(iso)}`;
}

let selected = "Wanhua";
let lastState = null;
const history = {};

function drawKpis(state) {
  const list = Object.entries(state.stations).filter(([, s]) => s.aqi !== null);
  const [worstName, worst] = list.sort((a, b) => b[1].aqi - a[1].aqi)[0];
  const lv = levelOf(worst.aqi);
  $("worst-aqi").textContent = worst.aqi;
  $("worst-aqi").style.color = lv.short === "Moderate" ? "#B38A00" : lv.color;
  $("worst-note").textContent = `${worstName}, ${lv.short.toLowerCase()}`;
  $("kpi-worst").style.borderTopColor = lv.color;

  const all = Object.values(state.stations);
  $("episodes").textContent = `${all.filter(s => s.episode !== "Normal").length} of 7`;
  $("warnings").textContent = `${all.filter(s => s.forecast_warning).length} of 7`;

  const f = state.fidelity;
  const ok = f.model_state === "OK";
  $("model-state").textContent = ok ? "Reliable" : "Drift";
  $("model-state").style.color = ok ? "#3FAE49" : "#E03131";
  $("kpi-model").style.borderTopColor = ok ? "#3FAE49" : "#E03131";
  if (f.mae_model == null) {
    $("model-note").textContent = "Not enough forecasts checked yet";
  } else if (ok) {
    $("model-note").textContent = `Average error ${f.mae_model.toFixed(1)} µg/m³ (no change guess ${f.mae_persistence.toFixed(1)})`;
  } else {
    $("model-note").textContent = "Error has risen at several stations since testing, retraining advised";
  }
}

const svg = $("map");
const W = 600, H = 560;
const NS = "http://www.w3.org/2000/svg";

const lonMin = 121.445, lonMax = 121.635, latMin = 25.0, latMax = 25.2;

const kx = Math.cos(25 * Math.PI / 180);
const scale = Math.min(W / ((lonMax - lonMin) * kx), H / (latMax - latMin));
const offX = (W - (lonMax - lonMin) * kx * scale) / 2;
const offY = (H - (latMax - latMin) * scale) / 2;

function project(lon, lat) {
  return [offX + (lon - lonMin) * kx * scale, offY + (latMax - lat) * scale];
}

function el(tag, attrs, parent) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  parent.appendChild(e);
  return e;
}
function polygonsOf(geom) {
  return geom.type === "Polygon" ? [geom.coordinates] : geom.coordinates;
}
function pathOf(geom) {
  return polygonsOf(geom).map(rings => rings.map(ring =>
    "M" + ring.map(([lon, lat]) => project(lon, lat).map(v => v.toFixed(1)).join(",")).join("L") + "Z"
  ).join("")).join("");
}

const districtLayer = el("g", {}, svg);
for (const f of DISTRICTS.features) {
  const cls = f.properties.city === "Taipei" ? "district" : "district outside";
  el("path", { d: pathOf(f.geometry), class: cls }, districtLayer);
}

const SHOW_NAMES = ["Beitou", "Neihu", "Nangang", "Wenshan", "Xinyi", "Da'an"];
for (const f of DISTRICTS.features) {
  const name = f.properties.name.replace(" District", "");
  if (f.properties.city !== "Taipei" || !SHOW_NAMES.includes(name)) continue;
  const pts = polygonsOf(f.geometry).flat(2).map(([lon, lat]) => project(lon, lat));
  const cx = pts.reduce((s, p) => s + p[0], 0) / pts.length;
  const cy = pts.reduce((s, p) => s + p[1], 0) / pts.length;
  el("text", { x: cx, y: cy, class: "district-name" }, districtLayer).textContent = name;
}

const marker = el("marker", { id: "arrow", viewBox: "0 0 10 10", refX: 9, refY: 5,
                              markerWidth: 7, markerHeight: 7, orient: "auto" }, el("defs", {}, svg));
el("path", { d: "M0,0 L10,5 L0,10 Z", fill: "#334773" }, marker);

const lineLayer = el("g", {}, svg);
const stationLayer = el("g", {}, svg);

const NUDGE = { Datong: [-34, -22], Wanhua: [-30, 26], Zhongshan: [22, -6] };
const LABEL_LEFT = ["Datong", "Wanhua"];

function stationXY(name, s) {
  const [x, y] = project(s.longitude, s.latitude);
  const [dx, dy] = NUDGE[name] || [0, 0];
  return { x: x + dx, y: y + dy, realX: x, realY: y };
}

function drawMap(state) {
  lineLayer.innerHTML = "";
  stationLayer.innerHTML = "";

  for (const [a, b] of state.upwind) {
    const A = stationXY(a, state.stations[a]);
    const B = stationXY(b, state.stations[b]);
    const len = Math.hypot(B.x - A.x, B.y - A.y);
    const ux = (B.x - A.x) / len, uy = (B.y - A.y) / len;
    el("line", { x1: A.x + ux * 27, y1: A.y + uy * 27,
                 x2: B.x - ux * 29, y2: B.y - uy * 29,
                 class: "upwind", "marker-end": "url(#arrow)" }, lineLayer);
  }

  for (const [name, s] of Object.entries(state.stations)) {
    const { x, y, realX, realY } = stationXY(name, s);
    const lv = levelOf(s.aqi);
    const g = el("g", { class: name === selected ? "station selected" : "station" }, stationLayer);
    g.addEventListener("click", () => select(name));

    if (x !== realX || y !== realY) {
      el("line", { x1: realX, y1: realY, x2: x, y2: y, class: "leader" }, g);
      el("circle", { cx: realX, cy: realY, r: 3, class: "real" }, g);
    }
    if (s.episode !== "Normal") el("circle", { cx: x, cy: y, r: 25, class: "ring" }, g);
    el("circle", { cx: x, cy: y, r: 18, fill: lv.color, class: "dot" }, g);
    el("text", { x, y, class: "aqi", fill: lv.text }, g).textContent = s.aqi ?? "–";

    const left = LABEL_LEFT.includes(name);
    el("text", { x: left ? x - 30 : x + 30, y: y + 5, class: "name",
                 "text-anchor": left ? "end" : "start" }, g).textContent = name;
  }
}

$("legend").innerHTML =
  LEVELS.slice(0, 5).map(l => `<span><i style="background:${l.color}"></i>${l.short}</span>`).join("") +
  `<span><i class="legend-ring"></i>Episode</span>` +
  `<span><i class="legend-line"></i>Upwind of</span>`;

function drawTable(state) {
  const rows = Object.entries(state.stations).sort((a, b) => (b[1].aqi ?? -1) - (a[1].aqi ?? -1));

  $("station-rows").innerHTML = rows.map(([name, s]) => {
    const lv = levelOf(s.aqi);

    const now = state.sensors[`${name.toLowerCase()}_pm25`]?.value;
    let arrow = "→";
    if (now != null && s.forecast_pm25 != null) {
      if (s.forecast_pm25 > now + 3) arrow = "↑";
      else if (s.forecast_pm25 < now - 3) arrow = "↓";
    }
    const forecast = s.forecast_pm25 == null ? "–"
      : `<span class="${s.forecast_warning ? "fc-high" : "fc-ok"}">${s.forecast_pm25}</span> <span class="arrow">${arrow}</span>`;

    const silent = Object.entries(state.sensors)
      .filter(([id, x]) => id.startsWith(name.toLowerCase() + "_") && x.status === "Silent").length;

    const tags = [
      s.episode !== "Normal" ? `<span class="tag episode">Episode</span>` : "",
      s.forecast_warning     ? `<span class="tag warning">Warning</span>` : "",
      s.upwind_alert         ? `<span class="tag upwind">Upwind</span>` : "",
      s.anomaly              ? `<span class="tag sensor">Check sensors</span>` : "",
      silent                 ? `<span class="tag sensor">${silent} silent</span>` : "",
    ].join("");

    return `<tr data-name="${name}" class="${name === selected ? "selected" : ""}">
      <td><strong>${name}</strong></td>
      <td><span class="chip" style="background:${lv.color};color:${lv.text}">${s.aqi ?? "–"}</span></td>
      <td>${lv.short}</td>
      <td>${forecast}</td>
      <td>${tags || '<span class="none">None</span>'}</td>
    </tr>`;
  }).join("");

  for (const tr of $("station-rows").querySelectorAll("tr")) {
    tr.addEventListener("click", () => select(tr.dataset.name));
  }
}

const ADVICE = {
  "Good":             ["Air quality is good", "Everyone can enjoy outdoor activities as usual."],
  "Moderate":         ["Air quality is acceptable", "Very sensitive people should watch for symptoms such as coughing."],
  "Sensitive groups": ["Sensitive groups should take care", "People with heart or lung disease, children and older adults should reduce long or intense outdoor activity."],
  "Unhealthy":        ["Everyone should reduce outdoor activity", "Sensitive groups should stay indoors and keep the windows closed."],
  "Very unhealthy":   ["Avoid outdoor activity", "Everyone should stay indoors. Sensitive groups should wear a mask if they go out."],
  "Hazardous":        ["Stay indoors", "Everyone should avoid all outdoor activity."],
};

function drawAdvice(state) {
  const list = Object.entries(state.stations).filter(([, s]) => s.aqi !== null);
  const [worstName, worst] = list.sort((a, b) => b[1].aqi - a[1].aqi)[0];
  const lv = levelOf(worst.aqi);
  const [title, text] = ADVICE[lv.short];
  $("advice").style.borderLeftColor = lv.color;
  $("advice-title").textContent = title;
  $("advice-text").textContent = lv.short === "Good" ? text : `${text} The worst area right now is ${worstName}.`;
}

function remember(state) {
  for (const [name, s] of Object.entries(state.stations)) {
    history[name] ??= { measured: {}, forecast: {} };
    const pm = state.sensors[`${name.toLowerCase()}_pm25`]?.value;
    if (pm != null) history[name].measured[state.time] = pm;
    if (s.forecast_pm25 != null) history[name].forecast[s.forecast_for] = s.forecast_pm25;
  }
}

const chart = new Chart($("chart"), {
  type: "line",
  data: { labels: [], datasets: [
    { label: "Measured", data: [], borderColor: "#334773", backgroundColor: "#334773",
      borderWidth: 2.5, pointRadius: 0, tension: 0.3 },
    { label: "Forecast (made 3 h earlier)", data: [], borderColor: "#F28C28", backgroundColor: "#F28C28",
      borderWidth: 2.5, borderDash: [6, 4], pointRadius: 0, tension: 0.3 },
    { label: "Warning level 30.4", data: [], borderColor: "#E03131", backgroundColor: "#E03131",
      borderWidth: 1, borderDash: [2, 3], pointRadius: 0 },
  ]},
  options: {
    animation: false,
    maintainAspectRatio: false,
    interaction: { mode: "index", intersect: false },
    plugins: { legend: { position: "bottom", labels: { font: { family: "Arial", size: 13 }, boxWidth: 22, boxHeight: 2 } } },
    scales: {
      x: { ticks: { font: { family: "Arial", size: 12 }, color: "#5E6A7A", maxTicksLimit: 9 }, grid: { display: false } },
      y: { beginAtZero: true, ticks: { font: { family: "Arial", size: 12 }, color: "#5E6A7A" }, grid: { color: "#EEF1F5" },
           title: { display: true, text: "PM2.5 (µg/m³)", font: { family: "Arial", size: 12 }, color: "#5E6A7A" } },
    },
  },
});

function drawChart() {
  const h = history[selected];
  if (!h || !lastState) return;
  const times = [...new Set([...Object.keys(h.measured), ...Object.keys(h.forecast)])].sort();
  const end = times.indexOf(lastState.time) + 4;
  const shown = times.slice(Math.max(0, end - 51), end);
  chart.data.labels = shown.map(t => (t.slice(11, 13) === "00" ? `${t.slice(8, 10)}/${t.slice(5, 7)} ` : "") + hhmm(t));
  chart.data.datasets[0].data = shown.map(t => h.measured[t] ?? null);
  chart.data.datasets[1].data = shown.map(t => h.forecast[t] ?? null);
  chart.data.datasets[2].data = shown.map(() => 30.4);
  chart.update();
  $("chart-station").textContent = selected;
}

function select(name) {
  selected = name;
  drawMap(lastState);
  drawTable(lastState);
  drawChart();
}

function describe(e) {
  const d = e.details;
  switch (e.type) {
    case "level_change": {
      const [from, rest] = d.split(" -> ");
      const aqi = rest.match(/AQI (\d+)/)[1];
      const to = rest.replace(/ \(AQI \d+\)/, "");
      const worse = LEVELS.findIndex(l => l.name === to) > LEVELS.findIndex(l => l.name === from);
      return [worse ? "bad" : "good", `<strong>${e.subject}</strong> is now ${levelOf(+aqi).short.toLowerCase()} (AQI ${aqi})`];
    }
    case "episode_start":    return ["bad",    `<strong>Pollution episode</strong> started at ${e.subject}`];
    case "episode_end":      return ["good",   `Pollution episode ended at <strong>${e.subject}</strong>`];
    case "upwind_alert":     return ["bad",    `<strong>${e.subject}</strong> is downwind of polluted air (${d.split(" at ")[1]})`];
    case "forecast_warning": return ["bad",    `<strong>${e.subject}</strong>, ${d.replace("ug/m3", "µg/m³")}`];
    case "station_anomaly":  return ["bad",    `<strong>${e.subject}</strong>, forecast error is unusually high, check the sensors`];
    case "anomaly_end":      return ["good",   `<strong>${e.subject}</strong>, forecast error back to normal`];
    case "model_drift":      return ["bad",    `<strong>Model drift</strong>, the forecast is getting worse across the city, retraining advised`];
    case "drift_end":        return ["good",   `<strong>Model</strong> back to normal`];
    case "sensor_silent":    return ["sensor", `Sensor <strong>${e.subject}</strong> stopped sending data`];
    case "sensor_back":      return ["sensor", `Sensor <strong>${e.subject}</strong> is sending data again`];
    default:                 return ["",       `<strong>${e.subject}</strong> ${d}`];
  }
}

function drawEvents(state) {
  $("events").innerHTML = [...state.events].reverse().map(e => {
    const [kind, text] = describe(e);
    const when = `${e.time.slice(8, 10)}/${e.time.slice(5, 7)} ${hhmm(e.time)}`;
    return `<li><span class="when">${when}</span><span class="what ${kind}">${text}</span></li>`;
  }).join("");
}

function handleState(state) {
  lastState = state;
  remember(state);
  $("time").textContent = niceTime(state.time);
  drawKpis(state);
  drawMap(state);
  drawTable(state);
  drawAdvice(state);
  drawChart();
  drawEvents(state);
}

const client = mqtt.connect("ws://localhost:9001");

client.on("connect", () => {
  $("connection").textContent = "Live";
  $("connection").classList.add("online");
  client.subscribe("taipei/twin/state");
});

client.on("close", () => {
  $("connection").textContent = "Disconnected";
  $("connection").classList.remove("online");
});

client.on("message", (topic, payload) => handleState(JSON.parse(payload.toString())));
