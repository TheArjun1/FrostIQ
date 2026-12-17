"use strict";
const CFG = window.FROSTIQ || { apiBase: "", cognito: null };
const CLOUD = Boolean(CFG.cognito);
let session = null;
try { session = JSON.parse(sessionStorage.getItem("frostiq")); } catch (e) { session = null; }
let timer = null;
let renderId = 0;
let shownKey = null; // device API key, displayed once after it is issued

// DOM builder: text is always inserted as text nodes, never as HTML.
function h(tag, attrs, ...kids) {
  const svg = ["svg", "line", "polyline", "text", "rect", "circle"].includes(tag);
  const el = svg ? document.createElementNS("http://www.w3.org/2000/svg", tag) : document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat(Infinity)) if (kid != null && kid !== false) el.append(kid.nodeType ? kid : String(kid));
  return el;
}
const fmt = (v, d = 1, unit = "") => (v == null ? "—" : Number(v).toFixed(d) + unit);
const when = (iso) => (iso ? new Date(iso).toLocaleString() : "—");
const nice = (s) => String(s).replaceAll("_", " ");
const tag = (s) => h("span", { class: "tag " + s }, nice(s));
const card = (title, ...body) => h("div", { class: "card" }, title ? h("h2", {}, title) : null, body);
const stat = (label, value) => h("div", { class: "card" }, h("div", { class: "muted" }, label), h("div", { class: "big" }, value));
const table = (heads, rows, empty = "Nothing to show yet.") => rows.length
  ? h("table", {}, h("thead", {}, h("tr", {}, heads.map((x) => h("th", {}, x)))),
      h("tbody", {}, rows.map((r) => h("tr", {}, r.map((c) => h("td", {}, c))))))
  : h("p", { class: "muted" }, empty);
const link = (href, text) => h("a", { href: "#/" + href }, text);

function logout() { session = null; try { sessionStorage.removeItem("frostiq"); } catch (e) {} render(); }

async function api(path, body) {
  const res = await fetch(CFG.apiBase + path, {
    method: body ? "POST" : "GET",
    headers: { Authorization: "Bearer " + session.token, "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (res.status === 401) { logout(); throw new Error("Session expired"); }
  const type = res.headers.get("content-type") || "";
  const data = type.includes("json") ? await res.json() : await res.text();
  if (!res.ok) throw new Error(data.error || data.message || "Request failed (" + res.status + ")");
  return data;
}

async function login(username, password) {
  if (!CLOUD) {
    const res = await fetch("/api/login", { method: "POST", body: JSON.stringify({ username, password }) });
    if (!res.ok) throw new Error("Login failed");
    const data = await res.json();
    return { token: data.token, name: username };
  }
  const res = await fetch(`https://cognito-idp.${CFG.cognito.region}.amazonaws.com/`, {
    method: "POST",
    headers: { "Content-Type": "application/x-amz-json-1.1", "X-Amz-Target": "AWSCognitoIdentityProviderService.InitiateAuth" },
    body: JSON.stringify({ AuthFlow: "USER_PASSWORD_AUTH", ClientId: CFG.cognito.clientId, AuthParameters: { USERNAME: username, PASSWORD: password } }),
  });
  const data = await res.json();
  if (!data.AuthenticationResult) throw new Error(data.message || "Login needs a permanent password");
  return { token: data.AuthenticationResult.AccessToken, name: username };
}

function loginView() {
  const user = h("input", { id: "user", placeholder: "Username", autocomplete: "username", "aria-label": "Username" });
  const pass = h("input", { id: "pass", type: "password", placeholder: "Password", autocomplete: "current-password", "aria-label": "Password" });
  const msg = h("div", { class: "error", role: "alert" });
  return h("form", { class: "card login", onsubmit: async (e) => {
    e.preventDefault(); msg.textContent = "";
    try {
      session = await login(user.value.trim(), pass.value);
      try { sessionStorage.setItem("frostiq", JSON.stringify(session)); } catch (err) {}
      render();
    } catch (err) { msg.textContent = err.message; }
  } }, h("h1", {}, "FROSTIQ"), h("p", { class: "muted" }, "Every Degree Matters. Every Delivery Protected."),
    user, pass, h("button", {}, "Sign in"), msg);
}

function chart(rows, cfg, key = "temperature_c", label = "Temperature °C") {
  const pts = rows.filter((r) => !r.late);
  const vals = pts.map((r) => r[key]).filter((v) => v != null);
  if (!vals.length) return h("p", { class: "muted" }, "No readings yet.");
  const limits = cfg ? [cfg.min_c, cfg.max_c] : [];
  const lo = Math.min(...vals, ...limits) - 1, hi = Math.max(...vals, ...limits) + 1;
  const t0 = Date.parse(pts[0].measurement_timestamp), t1 = Date.parse(pts.at(-1).measurement_timestamp);
  const x = (r) => 40 + (t1 === t0 ? 0 : (Date.parse(r.measurement_timestamp) - t0) / (t1 - t0)) * 750;
  const y = (v) => 190 - ((v - lo) / (hi - lo)) * 175;
  const svg = h("svg", { viewBox: "0 0 800 215", role: "img", "aria-label": label });
  for (const v of [lo, (lo + hi) / 2, hi]) svg.append(h("text", { x: 0, y: y(v) + 4, "font-size": 11, fill: "#566474" }, v.toFixed(1)));
  for (const v of limits) svg.append(h("line", { x1: 40, x2: 790, y1: y(v), y2: y(v), stroke: "#b3261e", "stroke-dasharray": "5 4" }));
  // Break the line wherever data is missing so gaps stay visible.
  let seg = [];
  const flush = () => { if (seg.length) svg.append(h("polyline", { points: seg.join(" "), fill: "none", stroke: "#0b5cad", "stroke-width": 2 })); seg = []; };
  let prev = null;
  for (const r of pts) {
    const t = Date.parse(r.measurement_timestamp);
    if (r[key] == null || (prev && cfg && t - prev > cfg.max_gap_s * 1000)) flush();
    if (r[key] != null) { seg.push(x(r) + "," + y(r[key])); if (key === "temperature_c" && r.anomalies && r.anomalies.length) svg.append(h("circle", { cx: x(r), cy: y(r[key]), r: 3, fill: "#8a5300" })); }
    prev = t;
  }
  flush();
  svg.append(h("text", { x: 40, y: 210, "font-size": 11, fill: "#566474" }, new Date(t0).toLocaleTimeString()));
  svg.append(h("text", { x: 790, y: 210, "font-size": 11, fill: "#566474", "text-anchor": "end" }, new Date(t1).toLocaleTimeString()));
  return h("div", {}, h("div", { class: "muted" }, label + (cfg ? " (dashed: limits, dots: statistical anomaly)" : "")), svg);
}

const shipmentTable = (list) => table(
  ["Shipment", "Product", "Temp", "Humidity", "Battery", "Connectivity", "Risk", "Last reading"],
  list.map((s) => [link("shipment/" + s.shipment_id, s.shipment_id), s.product,
    fmt(s.state.temperature_c, 2, " °C"), fmt(s.state.humidity_percent, 0, "%"), fmt(s.state.battery_percent, 0, "%"),
    tag(s.connectivity), h("span", {}, tag(s.risk.category), " ", s.risk.score ?? ""),
    s.state.last_received ? new Date(s.state.last_received * 1000).toLocaleTimeString() : "—"]));

const incidentTable = (list, base = "incident/") => table(
  ["Incident", "Shipment", "Type", "Severity", "Status", "Condition", "Started"],
  list.map((i) => [link(base + i.incident_id, i.incident_id), i.shipment_id, nice(i.type), tag(i.severity), tag(i.status),
    i.condition_active ? "active" : "cleared", when(i.started_at)]));

function form(fields, submitLabel, onSubmit) {
  const inputs = {};
  const els = fields.map(([name, label, options, value]) => {
    inputs[name] = options
      ? h("select", { name, "aria-label": label }, options.map((o) => h("option", { value: o, selected: o === value }, o)))
      : h("input", { name, placeholder: label, "aria-label": label, value: value ?? "" });
    return h("label", {}, h("div", { class: "muted" }, label), inputs[name]);
  });
  const msg = h("span", { class: "error", role: "alert" });
  return h("form", { class: "row", onsubmit: async (e) => {
    e.preventDefault();
    try { await onSubmit(Object.fromEntries(Object.entries(inputs).map(([k, v]) => [k, v.value]))); render(); }
    catch (err) { msg.textContent = err.message; }
  } }, els, h("button", {}, submitLabel), msg);
}

const views = {
  async dashboard() {
    const [o, notes] = await Promise.all([api("/api/overview"), api("/api/notifications?limit=8")]);
    return [h("h1", {}, "Dashboard"),
      h("div", { class: "grid" }, stat("Shipments", o.total_shipments), stat("Active devices", o.active_devices),
        stat("Healthy shipments", o.healthy_shipments), stat("Unresolved incidents", o.active_incidents), stat("Critical alerts", o.critical_alerts)),
      card("Shipments", shipmentTable(o.shipments)),
      card("Recent notifications", table(["Time", "Subject", "Delivery"], notes.map((n) => [when(n.created_at), n.subject,
        CLOUD ? tag(n.status) : (n.status === "sent" ? "printed to console (local mode, no email)" : tag(n.status))])))];
  },
  async shipments() {
    const [list, configs] = await Promise.all([api("/api/shipments"), api("/api/configs")]);
    return [h("h1", {}, "Shipments"), card(null, shipmentTable(list)),
      card("New shipment (admin)", form([["shipment_id", "Shipment ID"], ["product", "Product"], ["origin", "Origin"], ["destination", "Destination"],
        ["config_id", "Monitoring profile", configs.map((c) => c.config_id)]], "Create", (v) => api("/api/shipments", v)))];
  },
  async shipment(id) {
    const [s, tel, incidents] = await Promise.all([api("/api/shipments/" + id), api(`/api/shipments/${id}/telemetry?limit=300`), api("/api/incidents")]);
    const items = tel.items;
    return [h("h1", {}, `${s.shipment_id} · ${s.product}`),
      h("p", { class: "muted" }, `${s.origin} → ${s.destination} · device ${s.device_id || "unassigned"} · profile ${s.config.name}`),
      h("div", { class: "grid" }, stat("Temperature", fmt(s.state.temperature_c, 2, " °C")), stat("Humidity", fmt(s.state.humidity_percent, 0, "%")),
        stat("Battery", fmt(s.state.battery_percent, 0, "%")), stat("Time outside limits", fmt(s.state.exposure_s, 0, " s")),
        stat("Unmonitored gaps", fmt(s.state.unknown_gap_s, 0, " s")), h("div", { class: "card" }, h("div", { class: "muted" }, "Connectivity"), tag(s.connectivity))),
      card("Temperature history", chart(items, s.config)),
      card("Humidity history", chart(items, null, "humidity_percent", "Relative humidity %")),
      card(`Operational risk: ${s.risk.score ?? "—"} / 100 (${nice(s.risk.category)})`,
        table(["Points", "Contributing factor"], s.risk.factors.map((f) => [f.points, f.reason]), "No risk factors."),
        h("p", { class: "muted" }, `Calculated ${new Date(s.risk.calculated_at * 1000).toLocaleString()}. ${s.risk.limitations}`)),
      card("Anomaly flags (latest reading)", table(["Flag", "Detail"], s.state.anomalies.map((a) => [nice(a.type), a.detail]), "None."),
        s.state.projection ? h("p", {}, `Estimate: limit ${s.state.projection.limit_c} °C in about ${s.state.projection.minutes} min. ${s.state.projection.note}.`) : null),
      card("Incidents", incidentTable(incidents.filter((i) => i.shipment_id === id))),
      card(null, h("div", { class: "row" }, link("twin/" + id, "Open digital twin replay →"),
        h("button", { class: "alt", onclick: async () => {
          const text = await api(`/api/shipments/${id}/export`);
          const url = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
          h("a", { href: url, download: id + "-telemetry.csv" }).click(); URL.revokeObjectURL(url);
        } }, "Export CSV")))];
  },
  async twin(id) {
    const [s, tel] = await Promise.all([api("/api/shipments/" + id), api(`/api/shipments/${id}/telemetry?limit=500`)]);
    const items = tel.items.filter((r) => !r.late);
    if (!items.length) return [h("h1", {}, "Digital twin"), card(null, "No telemetry to replay.")];
    const box = h("div", { class: "twin" });
    const slider = h("input", { type: "range", min: 0, max: items.length - 1, value: 0, style: "width:100%", "aria-label": "Replay position" });
    const show = () => {
      const r = items[+slider.value], t = r.temperature_c;
      const out = t != null && (t > s.config.max_c || t < s.config.min_c);
      box.className = "twin " + (t == null ? "nodata" : out ? "out" : "");
      box.replaceChildren(h("div", { class: "muted" }, `${id} · virtual container · ${r.source_type.toUpperCase()} data`),
        h("div", { class: "big" }, t == null ? "NO SENSOR VALUE" : t.toFixed(2) + " °C"),
        h("div", {}, t == null ? "Sensor fault" : out ? "Outside limits" : "Inside limits"),
        h("div", { class: "muted" }, when(r.measurement_timestamp)));
    };
    let playing = null;
    slider.addEventListener("input", show); show();
    const play = h("button", { onclick: () => {
      if (playing) { clearInterval(playing); playing = null; play.textContent = "Play"; return; }
      play.textContent = "Pause";
      if (+slider.value >= items.length - 1) slider.value = 0;
      playing = setInterval(() => {
        if (!slider.isConnected || +slider.value >= items.length - 1) { clearInterval(playing); playing = null; play.textContent = "Play"; return; }
        slider.value = +slider.value + 1; show();
      }, 150);
    } }, "Play");
    return [h("h1", {}, "Digital twin replay: " + id), card(null, box, slider, play), card("Recorded temperature", chart(items, s.config)), link("shipment/" + id, "← Back to shipment")];
  },
  async devices() {
    const [devices, shipments] = await Promise.all([api("/api/devices"), api("/api/shipments")]);
    const free = shipments.filter((s) => !s.device_id).map((s) => s.shipment_id);
    const unassigned = devices.filter((d) => !d.shipment_id).map((d) => d.device_id);
    const reveal = shownKey; shownKey = null;
    return [h("h1", {}, "Devices"),
      reveal ? h("div", { class: "card", role: "status" }, h("h2", {}, "New API key for " + reveal.device),
        h("p", {}, "Copy it now. It is shown only once and cannot be recovered; rotate the key if lost."),
        h("code", {}, reveal.key)) : null,
      card(null, table(["Device", "Shipment", "Connectivity", "Battery"], devices.map((d) => {
        const s = shipments.find((x) => x.shipment_id === d.shipment_id);
        return [d.device_id, d.shipment_id || "unassigned", s ? tag(s.connectivity) : "—", s ? fmt(s.state.battery_percent, 0, "%") : "—"];
      }))),
      card("Register device (admin)", form([["device_id", "Device ID"]], "Register", async (v) => { const r = await api("/api/devices", v); shownKey = { device: r.device_id, key: r.api_key }; })),
      card("Rotate device key (admin)", form([["device_id", "Device", devices.map((d) => d.device_id)]], "Rotate key",
        async (v) => { const r = await api(`/api/devices/${v.device_id}/rotate-key`, {}); shownKey = { device: r.device_id, key: r.api_key }; })),
      free.length && unassigned.length ? card("Assign device (admin)", form([["device_id", "Device", unassigned], ["shipment_id", "Shipment", free]], "Assign",
        (v) => api(`/api/devices/${v.device_id}/assign`, { shipment_id: v.shipment_id }))) : null];
  },
  async lab() {
    if (CLOUD) return [h("h1", {}, "Simulator lab"), card(null, "In AWS mode, run scripts/publish_mqtt.py from your computer. See README.")];
    const [lab, devices] = await Promise.all([api("/api/lab"), api("/api/devices")]);
    return [h("h1", {}, "Simulator lab"),
      card("Start a scenario", form([["device_id", "Device", devices.map((d) => d.device_id)], ["scenario", "Scenario", Object.keys(lab.scenarios), "sustained"],
        ["interval_s", "Seconds between readings", null, "2"]], "Start", (v) => api("/api/lab/start", { ...v, interval_s: Number(v.interval_s) })),
        table(["Scenario", "What it does"], Object.entries(lab.scenarios).map(([k, v]) => [k, v]))),
      card("Running simulations", table(["Device", "Scenario", "Interval", ""], Object.entries(lab.running).map(([d, r]) => [d, r.scenario, r.interval_s + " s",
        h("button", { class: "alt", onclick: async () => { await api("/api/lab/stop", { device_id: d }); render(); } }, "Disconnect")]), "No simulations running."))];
  },
  async incidents() { return [h("h1", {}, "Incidents"), card(null, incidentTable(await api("/api/incidents")))]; },
  async copilot(id) {
    if (!id) return [h("h1", {}, "Incident Copilot"), card(null, h("p", {}, "Choose an incident. Summaries are rule-based and built only from stored records; no language model is used."),
      incidentTable(await api("/api/incidents"), "copilot/"))];
    const s = await api(`/api/incidents/${id}/summary`);
    return [h("h1", {}, "Incident report: " + id), card(null, h("p", { class: "muted" }, "Generator: " + s.generator), s.lines.map((l) => h("p", {}, l)),
      h("div", { class: "row" }, h("button", { onclick: () => window.print() }, "Print / save as PDF"), link("incident/" + id, "Open investigation")))];
  },
  async incident(id) {
    const i = await api("/api/incidents/" + id);
    const msg = h("div", { class: "error", role: "alert" });
    const act = async (action, body) => { try { await api(`/api/incidents/${id}/${action}`, body); render(); } catch (e) { msg.textContent = e.message; } };
    const note = h("textarea", { rows: 3, style: "width:100%", placeholder: "Investigation or resolution note", "aria-label": "Note" });
    return [h("h1", {}, i.incident_id),
      card(null, h("p", {}, tag(i.severity), " ", tag(i.status), " ", nice(i.type), " on ", link("shipment/" + i.shipment_id, i.shipment_id),
        i.condition_active ? " · condition active" : " · condition cleared", i.escalated ? " · escalated" : ""),
        h("p", {}, "Rule: " + i.rule), h("p", {}, `Started ${when(i.started_at)} · Peak ${fmt(i.peak_c, 2, " °C")} · Exposure ${fmt(i.exposure_s, 0, " s")} · Source: ${i.source_type || "—"}`),
        link("copilot/" + id, "Generate summary report →")),
      card("Investigation checklist", i.checklist.map((c, n) => h("label", { class: "chk" },
        h("input", { type: "checkbox", checked: c.done, disabled: i.status === "resolved", onchange: (e) => act("checklist", { index: n, done: e.target.checked }) }), " " + c.item))),
      i.status !== "resolved" ? card("Operator action", note, h("div", { class: "row" },
        i.status === "open" ? h("button", { onclick: () => act("acknowledge", {}) }, "Acknowledge") : null,
        h("button", { class: "alt", onclick: () => act("note", { note: note.value }) }, "Add note"),
        h("button", { class: "alt", onclick: () => act("resolve", { note: note.value }) }, "Resolve")), msg) : card("Resolution", i.resolution),
      card("Timeline", table(["Time", "Who", "Event"], i.timeline.map((t) => [when(t.at), t.actor, t.text])))];
  },
  async analytics() {
    const a = await api("/api/analytics");
    return [h("h1", {}, "Analytics and reports"), h("p", { class: "muted" }, "Values are " + a.value_type + "."),
      h("div", { class: "grid" }, stat("Incidents (all time)", a.total_incidents), Object.entries(a.incidents_by_type).map(([k, v]) => stat(nice(k), v))),
      card("Exposure and device reliability", table(["Shipment", "Device", "Outside limits (s)", "Gaps (s)", "Excursions", "Accepted", "Faults", "Late", "Duplicates", "Usable %"],
        a.rows.map((r) => [link("shipment/" + r.shipment_id, r.shipment_id), r.device_id, fmt(r.exposure_s, 0), fmt(r.unknown_gap_s, 0), r.excursions, r.accepted, r.sensor_fault, r.late, r.duplicate, fmt(r.usable_percent)]))),
      h("button", { onclick: () => window.print() }, "Print / save as PDF")];
  },
  async audit() {
    const [events, rejected] = await Promise.all([api("/api/audit"), api("/api/rejected")]);
    return [h("h1", {}, "Audit history"), card("Events", table(["Time", "Actor", "Action", "Target"], events.map((e) => [when(e.at), e.actor, nice(e.action), e.target]))),
      card("Rejected messages", table(["Time", "Reason", "Payload"], rejected.map((r) => [when(r.at), r.reason, r.payload]), "No rejected messages."))];
  },
  async settings() {
    const configs = await api("/api/configs");
    const keys = ["min_c", "max_c", "persist_s", "recover_s", "hysteresis_c", "max_gap_s", "offline_after_s", "critical_delta_c", "critical_duration_s", "fault_count", "escalate_after_s", "min_humidity", "max_humidity"];
    return [h("h1", {}, "Monitoring configuration"), h("p", { class: "muted" }, "Limits must come from approved product requirements; the values shown are examples. Leave both humidity limits empty to disable the humidity rule. Only admins can save."),
      configs.map((c) => card(`${c.config_id}: ${c.name}`, form(keys.map((k) => [k, nice(k), null, c[k]]), "Save",
        (v) => api("/api/configs/" + c.config_id, Object.fromEntries(Object.entries(v).map(([k, x]) => [k, x.trim() === "" ? null : Number(x)]))))))];
  },
};

const NAV = [["dashboard", "Dashboard"], ["shipments", "Shipments"], ["devices", "Devices"], ["lab", "Simulator lab"], ["incidents", "Incidents"],
  ["copilot", "Incident Copilot"], ["analytics", "Analytics"], ["audit", "Audit history"], ["settings", "Settings"]];
// Pages without forms or sliders refresh themselves.
const LIVE = ["dashboard", "shipment", "incidents", "analytics"];

async function render() {
  const mine = ++renderId;
  clearTimeout(timer);
  const root = document.getElementById("app");
  if (!session) { root.replaceChildren(loginView()); return; }
  const [name, id] = (location.hash.slice(2) || "dashboard").split("/");
  const page = Object.hasOwn(views, name) ? name : "dashboard";
  let main = root.querySelector("main");
  const samePage = main && main.dataset.route === location.hash;
  if (!samePage) {
    main = h("main", {}, h("p", { class: "muted" }, "Loading…"));
    main.dataset.route = location.hash;
    root.replaceChildren(h("div", { class: "layout" }, h("nav", {}, h("b", {}, "FROSTIQ"),
      NAV.map(([k, v]) => h("a", { href: "#/" + k, class: k === page ? "on" : "" }, v)),
      h("button", { class: "link", onclick: logout }, `Sign out (${session.name})`)), main));
  }
  let content;
  try { content = await views[page](id); }
  catch (err) { content = [h("div", { class: "card error", role: "alert" }, "Could not load: " + err.message)]; }
  if (mine !== renderId || !session) return;
  main.replaceChildren(...[h("div", { class: "banner" }, "Operational monitoring and decision support only. Readings marked SIMULATED are not physical measurements. Not a product-safety determination."), content].flat(Infinity).filter(Boolean));
  if (LIVE.includes(page)) timer = setTimeout(render, 3000);
}
window.addEventListener("hashchange", render);
render();
