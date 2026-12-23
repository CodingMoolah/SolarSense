let metric = "voltage"
let range = "day"
let mock = "live"
let latest = {}
let mock_cache = null
let chart_points = []

const units = {voltage: "V", temperature: "°C", humidity: "%", pressure: "hPa"}
const gaps = {day: 900e3, week: 3600e3, month: 10800e3}
const ease = "cubic-bezier(0.2, 0.7, 0.2, 1)"

const num = (value, digits) => value == null ? "-" : value.toFixed(digits)
const time_of = value => new Date(value).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})
const day_of = value => new Date(value).toLocaleDateString([], {month: "short", day: "numeric"})
const by_id = id => document.getElementById(id)
const rated_voltage = () => Number(localStorage.getItem("rated_voltage")) || 6.0

const groups = {
  tiles: [
    ["Temperature", r => `${num(r.temperature, 1)} °C`, "temperature"],
    ["Humidity", r => `${num(r.humidity, 1)} %`, "humidity"],
    ["Altitude", r => `${num(r.altitude, 1)} m`],
  ],
  solar: [
    ["Min / max / avg", r => `${num(r.min_v, 2)} / ${num(r.max_v, 2)} / ${num(r.avg_v, 2)} V`],
    ["Trend", r => `${num(r.v_trend, 2)} V/min`],
    ["Ripple", r => `${num(r.ripple, 3)} V`],
    ["Sun time", r => `${num(r.sun_min, 1)} min`],
    ["Thermal loss", r => `${num(r.thermal_loss, 1)} %`],
  ],
  environment: [
    ["Pressure", r => `${num(r.pressure, 1)} hPa` + (r.p_trend == null ? "" : ` (${num(r.p_trend, 2)} hPa/h)`), "pressure"],
    ["Dew point", r => `${num(r.dew_point, 1)} °C`],
    ["Heat index", r => `${num(r.heat_index, 1)} °C`],
    ["Absolute humidity", r => `${num(r.abs_humidity, 1)} g/m³`],
    ["VPD", r => `${num(r.vpd, 2)} kPa`],
    ["Air density", r => `${num(r.air_density, 3)} kg/m³`],
  ],
}

const mocks = {
  clean: {state: "Strong Sun / Peak", voltage: 5.62, max_v: 5.7, thermal_loss: 2.0, ripple: 0.02, p_trend: 0.3, temperature: 30, dew_point: 9.8, humidity: 28},
  dusty: {state: "Partial Sun / Charging", voltage: 4.6, max_v: 4.7, thermal_loss: 1.0, ripple: 0.02, p_trend: 0.2, temperature: 27, dew_point: 8.5, humidity: 31},
  dirty: {state: "Partial Sun / Charging", voltage: 3.8, max_v: 3.9, thermal_loss: 1.2, ripple: 0.03, p_trend: -0.4, temperature: 28, dew_point: 9.1, humidity: 30},
  mud: {state: "Partial Sun / Charging", voltage: 5.3, max_v: 5.45, thermal_loss: 0.0, ripple: 0.02, p_trend: 0.4, temperature: 18, dew_point: 16.6, humidity: 82},
  unstable: {state: "Partial Sun / Charging", voltage: 4.9, max_v: 5.4, thermal_loss: 0.8, ripple: 0.08, p_trend: -3.4, temperature: 24, dew_point: 12, humidity: 55},
  night: {state: "Dark / Disconnected", voltage: 0.2, max_v: 5.4, thermal_loss: 0.0, ripple: 0.01, p_trend: 0.1, temperature: 14, dew_point: 9, humidity: 70},
}

const tiers = [
  [85, "clean", "Clean", "Optimal performance."],
  [70, "dusty", "Dusty", "Moderate buildup, schedule a cleaning."],
  [0, "dirty", "Needs cleaning now", "Significant efficiency loss."],
]

function calculate_cleaning_status(data, rated_voltage = 6.0, cached = null) {
  const dew_spread = data.temperature != null && data.dew_point != null ? data.temperature - data.dew_point : null
  const mud_risk = (dew_spread != null && dew_spread < 2) || data.humidity > 75
  let air = ""
  if (dew_spread != null) {
    air = mud_risk
      ? ` Air is damp (${dew_spread.toFixed(1)} °C above dew point), so dust can turn into sticky grime that won't blow off.`
      : ` Air is dry (${dew_spread.toFixed(1)} °C above dew point), so dust stays loose.`
  }
  const empty = {status: "none", label: "No data", score: null, reason: "No sunny reading yet."}

  // at night the voltage says nothing about dust, so keep the last daytime result
  const sunny = data.voltage != null && !/dark/i.test(data.state || "") && data.voltage / rated_voltage >= 0.2
  if (!sunny) {
    return {...(cached || empty), note: cached ? "Cached from last sunny window" : "", mud_risk, air}
  }

  const stable = data.p_trend != null && Math.abs(data.p_trend) < 1.5 && data.ripple != null && data.ripple < 0.05
  if (!stable) {
    const why = data.p_trend == null
      ? "The pressure trend needs about 10 minutes of readings."
      : `Weather is changing (${num(data.p_trend, 2)} hPa/h, ripple ${num(data.ripple, 3)} V).`
    return {...(cached || empty), note: "Waiting for clear sky", mud_risk, air, reason: cached ? `${why} Last steady check: ${cached.reason}` : why}
  }

  const peak = data.max_v ?? data.voltage
  const score = Math.min(100, peak * (1 + (data.thermal_loss || 0) / 100) / rated_voltage * 100)
  const [, status, label, advice] = tiers.find(([limit]) => score >= limit)
  const reason = `Efficiency is ${score.toFixed(0)}% after heat adjustment (${peak.toFixed(2)} V peak, ${num(data.thermal_loss, 1)}% heat loss). ${advice}`
  return {status, label, score, reason, note: "", mud_risk, air}
}

async function get_json(path, options) {
  const response = await fetch(path, options)
  const data = await response.json()
  if (!response.ok) throw new Error(data.error)
  return data
}

function make(tag, text, class_name) {
  const element = document.createElement(tag)
  element.textContent = text
  if (class_name) element.className = class_name
  return element
}

function set_text(element, text) {
  if (element.textContent === text) return
  element.textContent = text
  element.animate([{opacity: 0, transform: "translateY(6px)"}, {opacity: 1, transform: "none"}], {duration: 450, easing: ease})
}

function fill_list(id, items) {
  by_id(id).replaceChildren(...items.map(text => make("li", text)))
}

const mouths = {happy: "M311,54 Q320,62 329,54", flat: "M312,57 Q320,57 328,57", sad: "M311,60 Q320,52 329,60"}
const verdicts = {
  ok: "All good",
  check: "Worth a look",
  low: "Low output",
  dark: "Too dark to judge",
  offline: "Not connected",
}

const point = (u, v) => [40 + u * 260 + v * 50, 230 - v * 120]
const points_of = list => list.map(([u, v]) => point(u, v).map(n => n.toFixed(1)).join(",")).join(" ")

function build_scene(svg) {
  let cells = ""
  for (let row = 0; row < 3; row++) {
    for (let col = 0; col < 6; col++) {
      const [u0, u1, v0, v1] = [col / 6 + 0.012, (col + 1) / 6 - 0.012, row / 3 + 0.025, (row + 1) / 3 - 0.025]
      cells += `<polygon class="cell" style="transition-delay:${(row * 6 + col) * 35}ms" points="${points_of([[u0, v0], [u1, v0], [u1, v1], [u0, v1]])}"/>`
    }
  }
  let specks = ""
  for (let i = 0; i < 70; i++) {
    const [x, y] = point((i * 37 % 97) / 97, (i * 53 % 89) / 89)
    specks += `<circle class="speck" style="opacity:0" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${1.2 + i % 3 * 0.7}"/>`
  }
  let drops = ""
  for (let i = 0; i < 9; i++) {
    const [x, y] = point(0.08 + i * 0.105, 0.2 + (i % 3) * 0.28)
    drops += `<path class="drop" d="M${x.toFixed(1)},${(y - 6).toFixed(1)}c3,4 3,7 0,7c-3,0 -3,-3 0,-7z"/>`
  }
  let rays = ""
  for (let i = 0; i < 12; i++) {
    const [c, s] = [Math.cos(i * Math.PI / 6), Math.sin(i * Math.PI / 6)]
    rays += `<line x1="${320 + 34 * c}" y1="${50 + 34 * s}" x2="${320 + 46 * c}" y2="${50 + 46 * s}"/>`
  }
  const outline = points_of([[0, 0], [1, 0], [1, 1], [0, 1]])
  const [front_x, front_y] = point(0.2, 0)
  const [back_x, back_y] = point(0.8, 0.6)
  svg.innerHTML = `
    <defs><clipPath id="${svg.id}_clip"><polygon points="${outline}"/></clipPath></defs>
    <g class="rays">${rays}</g>
    <circle class="sun" cx="320" cy="50" r="22"/>
    <g class="face">
      <circle class="eye" cx="312" cy="45" r="2.8"/>
      <circle class="eye" cx="328" cy="45" r="2.8"/>
      <path class="mouth" d="${mouths.happy}"/>
    </g>
    <line class="leg" x1="${back_x}" y1="${back_y}" x2="${back_x}" y2="282"/>
    <line class="leg" x1="${front_x}" y1="${front_y}" x2="${front_x}" y2="282"/>
    <line class="ground" x1="0" y1="282" x2="400" y2="282"/>
    <g>${cells}</g>
    <g clip-path="url(#${svg.id}_clip)"><polygon class="shine" points="40,240 58,240 128,100 110,100"/>${specks}${drops}</g>
    <polygon class="frame" points="${outline}"/>`
  svg.querySelectorAll(".drop").forEach(drop => drop.style.display = "none")
}

function update_scene(svg, lit, specks = 0, drops = false, mood = "happy") {
  svg.querySelector(".mouth").setAttribute("d", mouths[mood])
  svg.querySelectorAll(".cell").forEach((cell, i) => cell.classList.toggle("lit", i < lit))
  svg.querySelectorAll(".speck").forEach((speck, i) => speck.style.opacity = i < specks ? 1 : 0)
  svg.querySelectorAll(".drop").forEach(drop => drop.style.display = drops ? "" : "none")
}

const value_cells = []

function build_groups() {
  for (const [id, rows] of Object.entries(groups)) {
    const box = by_id(id)
    const table = box.tagName === "TABLE"
    for (const [label, format, chart] of rows) {
      const row = document.createElement(table ? "tr" : "div")
      const value = make(table ? "td" : "strong", "-")
      row.append(make(table ? "td" : "span", label), value)
      if (chart) {
        row.classList.add("link")
        row.addEventListener("click", () => show_chart(chart))
      }
      box.append(row)
      value_cells.push([value, format])
    }
  }
}

async function load_latest() {
  let state = "offline"
  let word = "No server"
  let text = ""
  latest = {}
  try {
    const data = await get_json("/api/latest")
    word = "Offline"
    text = "Arduino not connected"
    if (data.connected) {
      const fresh = Date.now() - new Date(data.ts) < 30e3
      state = fresh ? "online" : "stale"
      word = fresh ? "Online" : "Stale"
      text = `${data.port} · ${new Date(data.ts).toLocaleTimeString()}`
      if (fresh) latest = data
    }
  } catch {}
  document.body.className = state
  set_text(by_id("status_word"), word)
  by_id("status_text").textContent = text
  for (const [element, format] of value_cells) set_text(element, format(latest))

  const ratio = latest.voltage == null ? 0 : latest.voltage / rated_voltage()
  set_text(by_id("hero_voltage"), num(latest.voltage, 2))
  set_text(by_id("hero_state"), latest.state || "Waiting for readings")
  set_text(by_id("hero_pct"), latest.voltage == null ? "-" : `${Math.round(ratio * 100)}%`)
  update_scene(by_id("hero_picture"), Math.round(Math.min(Math.max(ratio, 0), 1) * 18), 0, false, ratio < 0.2 ? "flat" : "happy")
  if (mock === "live") show_cleaning(latest)
}

function show_cleaning(data) {
  const live = mock === "live"
  const cached = live ? JSON.parse(localStorage.getItem("cleaning") || "null") : mock_cache
  const result = calculate_cleaning_status(data, rated_voltage(), cached)
  if (result.status !== "none" && !result.note) {
    if (live) localStorage.setItem("cleaning", JSON.stringify(result))
    else mock_cache = result
  }
  set_text(by_id("clean_label"), result.label)
  by_id("clean_label").className = `verdict ${result.status}`
  by_id("clean_note").hidden = !result.note
  by_id("clean_note").textContent = result.note
  set_text(by_id("clean_score"), result.score == null ? "-" : `${result.score.toFixed(0)}%`)
  by_id("clean_bar").style.width = `${result.score || 0}%`
  by_id("clean_bar").className = result.status
  by_id("mud_warning").hidden = !result.mud_risk
  by_id("clean_summary").textContent = result.reason + result.air
  const specks = result.score == null ? 0 : Math.round((100 - result.score) * 1.6)
  const mood = {dusty: "flat", dirty: "sad"}[result.status] || "happy"
  update_scene(by_id("clean_picture"), 18, specks, result.mud_risk, mood)
}

async function load_history(animate = false) {
  const plot = by_id("plot")
  const rows = await get_json(`/api/history?range=${range}`)
  const points = rows.filter(r => r[metric] != null).map(r => [new Date(r.ts).getTime(), r[metric]])
  chart_points = []
  if (points.length < 2) {
    plot.innerHTML = '<text x="400" y="130" class="empty">Not enough data yet</text>'
    return
  }
  const values = points.map(p => p[1])
  let low = Math.min(...values)
  let high = Math.max(...values)
  if (high - low < 0.01) {
    low -= 0.5
    high += 0.5
  }
  const start = points[0][0]
  const end = points.at(-1)[0]
  const x = t => 55 + (t - start) / (end - start) * 730
  const y = v => 225 - (v - low) / (high - low) * 200
  chart_points = points.map(([t, v]) => [x(t), y(v), t, v])

  // split where the arduino was unplugged so the line has a gap
  const segments = [[]]
  points.forEach((p, i) => {
    if (i && p[0] - points[i - 1][0] > gaps[range]) segments.push([])
    segments.at(-1).push(p)
  })
  const xy = ([t, v]) => `${x(t).toFixed(1)},${y(v).toFixed(1)}`
  const line = segments.map(seg => "M" + seg.map(xy).join("L")).join("")
  const area = segments.map(seg => `M${x(seg[0][0]).toFixed(1)},225L${seg.map(xy).join("L")}L${x(seg.at(-1)[0]).toFixed(1)},225Z`).join("")
  const label = range === "day" ? time_of : day_of
  const digits = high - low < 2 ? 2 : 1
  const draw = animate ? " draw" : ""
  plot.innerHTML = `
    <line x1="55" x2="785" y1="25" y2="25" class="grid"/>
    <line x1="55" x2="785" y1="125" y2="125" class="grid"/>
    <line x1="55" x2="785" y1="225" y2="225" class="axis"/>
    <text x="48" y="10" class="y">${units[metric]}</text>
    <text x="48" y="29" class="y">${high.toFixed(digits)}</text>
    <text x="48" y="129" class="y">${((high + low) / 2).toFixed(digits)}</text>
    <text x="48" y="229" class="y">${low.toFixed(digits)}</text>
    <text x="55" y="250">${label(start)}</text>
    <text x="785" y="250" class="end">${label(end)}</text>
    <path d="${area}" class="area${draw}"/>
    <path d="${line}" class="line${draw}" pathLength="1"/>`
}

function show_cursor(event) {
  if (!chart_points.length) return
  const box = by_id("chart").getBoundingClientRect()
  const at = (event.clientX - box.left) / box.width * 800
  const [x, y, t, v] = chart_points.reduce((best, p) => Math.abs(p[0] - at) < Math.abs(best[0] - at) ? p : best)
  by_id("cursor").removeAttribute("hidden")
  by_id("cursor_line").setAttribute("x1", x)
  by_id("cursor_line").setAttribute("x2", x)
  by_id("cursor_dot").setAttribute("cx", x)
  by_id("cursor_dot").setAttribute("cy", y)
  by_id("cursor_text").setAttribute("x", Math.min(Math.max(x, 120), 700))
  by_id("cursor_text").textContent = `${v.toFixed(2)} ${units[metric]}   ${day_of(t)} ${time_of(t)}`
}

async function load_diagnosis() {
  const result = await get_json("/api/analysis")
  set_text(by_id("diag_status"), verdicts[result.status])
  by_id("diag_status").className = `verdict ${result.status}`
  by_id("diag_summary").textContent = result.summary
  fill_list("diag_notes", result.notes)
  fill_list("diag_causes", result.causes)
  by_id("causes_label").hidden = !result.causes.length
}

async function load_alerts() {
  const alerts = await get_json("/api/alerts")
  by_id("alerts").replaceChildren(...alerts.map(alert => {
    const item = make("li", "", alert.level)
    item.append(make("time", `${day_of(alert.ts)} ${time_of(alert.ts)}`), make("b", alert.level), make("span", alert.message))
    return item
  }))
}

async function load_runs(runs) {
  runs = runs || await get_json("/api/experiments")
  const active = runs.find(run => !run.finished_at)
  by_id("run_form").hidden = !!active
  by_id("run_active").hidden = !active
  if (active) {
    by_id("run_name").textContent = active.name
    by_id("run_since").textContent = time_of(active.started_at)
  }
  by_id("runs").tBodies[0].replaceChildren(...runs.filter(run => run.finished_at).map(run => {
    const row = document.createElement("tr")
    const minutes = (new Date(run.finished_at) - new Date(run.started_at)) / 60000
    row.append(...[
      run.name, run.condition, `${day_of(run.started_at)} ${time_of(run.started_at)}`,
      num(minutes, 1), run.samples, num(run.avg_voltage, 2), num(run.avg_temperature, 1),
    ].map(text => make("td", text)))
    return row
  }))
}

async function send_run(path, body) {
  by_id("run_error").textContent = ""
  try {
    const options = {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)}
    await load_runs(await get_json(path, options))
    return true
  } catch (error) {
    by_id("run_error").textContent = error.message
    return false
  }
}

function pick_tab(id, value) {
  by_id(id).querySelectorAll("button").forEach(b => b.classList.toggle("on", b.dataset.value === value))
}

function tabs(id, pick) {
  by_id(id).addEventListener("click", event => {
    const button = event.target.closest("button")
    if (!button) return
    pick_tab(id, button.dataset.value)
    pick(button.dataset.value)
  })
}

function show_chart(name) {
  metric = name
  pick_tab("metric_tabs", name)
  location.hash = "history"
}

function move_indicator() {
  const button = document.querySelector("#nav button.on")
  if (!button) return
  by_id("indicator").style.left = `${button.offsetLeft}px`
  by_id("indicator").style.width = `${button.offsetWidth}px`
}

function open_tab(name) {
  if (!document.querySelector(`[data-panel="${name}"]`)) name = "overview"
  document.querySelectorAll("#nav button").forEach(b => b.classList.toggle("on", b.dataset.tab === name))
  document.querySelectorAll("[data-panel]").forEach(panel => panel.hidden = panel.dataset.panel !== name)
  move_indicator()
  if (name === "history") load_history(true).catch(() => {})
}

build_scene(by_id("hero_picture"))
build_scene(by_id("clean_picture"))
build_groups()

tabs("metric_tabs", value => {
  metric = value
  load_history(true)
})
tabs("range_tabs", value => {
  range = value
  by_id("export").href = `/api/export?range=${value}`
  load_history(true)
})
tabs("mock_tabs", value => {
  mock = value
  if (value === "night" && !mock_cache) mock_cache = calculate_cleaning_status(mocks.clean, rated_voltage())
  show_cleaning(value === "live" ? latest : mocks[value])
})

by_id("rated_input").value = rated_voltage().toFixed(1)
by_id("rated_input").addEventListener("change", event => {
  const value = Number(event.target.value)
  if (value >= 1 && value <= 50) localStorage.setItem("rated_voltage", value)
  event.target.value = rated_voltage().toFixed(1)
  show_cleaning(mock === "live" ? latest : mocks[mock])
})

by_id("chart").addEventListener("pointermove", show_cursor)
by_id("chart").addEventListener("pointerleave", () => by_id("cursor").setAttribute("hidden", ""))

by_id("nav").addEventListener("click", event => {
  const button = event.target.closest("button")
  if (button) location.hash = button.dataset.tab
})
window.addEventListener("hashchange", () => open_tab(location.hash.slice(1)))
window.addEventListener("resize", move_indicator)
document.fonts.ready.then(move_indicator)
open_tab(location.hash.slice(1))

by_id("run_form").addEventListener("submit", async event => {
  event.preventDefault()
  const form = event.target
  if (await send_run("/api/experiments/start", Object.fromEntries(new FormData(form)))) form.reset()
})
by_id("finish").addEventListener("click", () => send_run("/api/experiments/finish", {}))

for (const [load, seconds] of [[load_latest, 2], [load_diagnosis, 10], [load_alerts, 15], [load_runs, 15], [load_history, 30]]) {
  const run = () => load().catch(() => {})
  run()
  setInterval(run, seconds * 1000)
}
