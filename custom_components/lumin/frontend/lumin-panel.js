/* Lumin Smart Panel dashboard (Home Assistant custom panel).
 *
 * Dependency-free native Web Component + Shadow DOM.  Everything is discovered
 * dynamically from hass.states; no Lovelace YAML or fixed entity IDs are
 * required.  Controls call standard Home Assistant services via
 * hass.callService; per-relay 24h power graphs come from recorder statistics
 * (falling back to history/history_during_period) via hass.callWS.
 */

const SVG_NS = "http://www.w3.org/2000/svg";
const HISTORY_WINDOW_MS = 24 * 60 * 60 * 1000;
const HISTORY_REFRESH_MS = 5 * 60 * 1000;
const HISTORY_MAX_POINTS = 240;
const CATEGORY_OPTIONS = ["essential", "optional", "undesired"];
const CATEGORY_LABELS = {
  essential: "Essential",
  optional: "Optional",
  undesired: "Undesired",
};

const STYLE = `
:host {
  display: block;
  width: 100%;
  min-height: 100%;
  box-sizing: border-box;
  color: var(--primary-text-color, #212121);
  background: var(--lovelace-background, var(--primary-background-color, #f5f5f5));
  font-family: var(--paper-font-body1_-_font-family, Roboto, sans-serif);
}
*, *::before, *::after { box-sizing: border-box; }
.page {
  width: 100%;
  max-width: none;
  padding: clamp(12px, 2vw, 28px);
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.page-header {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  justify-content: space-between;
  gap: 8px 20px;
}
.page-title {
  margin: 0;
  font-size: clamp(1.5rem, 2.6vw, 2.1rem);
  font-weight: 500;
  line-height: 1.2;
  overflow-wrap: anywhere;
}
.page-subtitle {
  margin-top: 4px;
  color: var(--secondary-text-color, #727272);
  font-size: 0.9rem;
  overflow-wrap: anywhere;
}
.banner {
  border-radius: 8px;
  padding: 10px 14px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  overflow-wrap: anywhere;
}
.banner.error {
  background: var(--error-color, #db4437);
  color: #fff;
}
.banner button {
  background: transparent;
  border: 1px solid rgba(255,255,255,0.7);
  color: inherit;
  border-radius: 6px;
  padding: 4px 10px;
  cursor: pointer;
}
.panel-section {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.panel-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 16px;
  border-bottom: 1px solid var(--divider-color, rgba(0,0,0,0.12));
  padding-bottom: 8px;
}
.panel-title {
  margin: 0;
  font-size: clamp(1.25rem, 2vw, 1.6rem);
  font-weight: 500;
  overflow-wrap: anywhere;
}
.panel-meta {
  color: var(--secondary-text-color, #727272);
  font-size: 0.82rem;
  overflow-wrap: anywhere;
}
.summary-grid, .mode-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 200px), 1fr));
  gap: 12px;
}
.mode-card, .summary-card, .circuit-card, .empty-card {
  background: var(--card-background-color, var(--ha-card-background, #fff));
  border: 1px solid var(--divider-color, rgba(0,0,0,0.12));
  border-radius: 12px;
  padding: 14px;
  box-shadow: 0 1px 2px rgba(0,0,0,0.06);
  min-width: 0;
}
.summary-card {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.summary-label, .stat-label, .control-label {
  color: var(--secondary-text-color, #727272);
  font-size: 0.8rem;
  overflow-wrap: anywhere;
}
.summary-value {
  font-size: clamp(1.15rem, 2vw, 1.5rem);
  font-weight: 500;
  overflow-wrap: anywhere;
}
.summary-sub {
  color: var(--secondary-text-color, #727272);
  font-size: 0.78rem;
  overflow-wrap: anywhere;
}
.mode-section-title, .circuits-section-title {
  margin: 4px 0 0;
  font-size: 1.05rem;
  font-weight: 500;
  color: var(--secondary-text-color, #727272);
  overflow-wrap: anywhere;
}
.mode-card {
  display: flex;
  flex-direction: column;
  gap: 12px;
  grid-column: 1 / -1;
}
.mode-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px 16px;
}
.mode-title-wrap {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 10px;
  min-width: 0;
}
.mode-title {
  margin: 0;
  font-size: clamp(1.05rem, 1.8vw, 1.3rem);
  font-weight: 500;
  overflow-wrap: anywhere;
}
.badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border-radius: 999px;
  padding: 3px 10px;
  font-size: 0.76rem;
  font-weight: 500;
  line-height: 1.4;
  white-space: normal;
  overflow-wrap: anywhere;
  border: 1px solid transparent;
}
.badge.active {
  background: rgba(67, 160, 71, 0.15);
  color: var(--success-color, #43a047);
  border-color: rgba(67, 160, 71, 0.45);
}
.badge.inactive {
  background: rgba(117, 117, 117, 0.14);
  color: var(--secondary-text-color, #616161);
  border-color: rgba(117, 117, 117, 0.35);
}
.badge.unavailable {
  background: rgba(219, 68, 55, 0.12);
  color: var(--error-color, #db4437);
  border-color: rgba(219, 68, 55, 0.4);
}
.badge.warning {
  background: rgba(255, 152, 0, 0.15);
  color: var(--warning-color, #ef6c00);
  border-color: rgba(255, 152, 0, 0.45);
}
.mode-stats {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 150px), 1fr));
  gap: 10px;
}
.stat-tile {
  border: 1px solid var(--divider-color, rgba(0,0,0,0.1));
  border-radius: 8px;
  padding: 8px 10px;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
  background: var(--secondary-background-color, rgba(0,0,0,0.02));
}
.stat-value {
  font-size: 1.05rem;
  font-weight: 500;
  overflow-wrap: anywhere;
}
.controls-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 220px), 1fr));
  gap: 10px 16px;
}
.control-row {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}
.control-inline {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.switch-toggle {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  border: 1px solid var(--divider-color, rgba(0,0,0,0.2));
  background: var(--secondary-background-color, rgba(0,0,0,0.04));
  color: var(--primary-text-color, #212121);
  border-radius: 999px;
  padding: 4px 10px 4px 4px;
  cursor: pointer;
  font: inherit;
  font-size: 0.85rem;
  min-height: 34px;
  max-width: 100%;
}
.switch-toggle .switch-knob {
  width: 24px;
  height: 24px;
  border-radius: 50%;
  background: var(--secondary-text-color, #9e9e9e);
  flex: 0 0 auto;
  transition: background 0.15s ease, transform 0.15s ease;
}
.switch-toggle.on {
  border-color: var(--primary-color, #03a9f4);
  background: rgba(3, 169, 244, 0.14);
}
.switch-toggle.on .switch-knob {
  background: var(--primary-color, #03a9f4);
}
.switch-toggle:disabled, .switch-toggle.unavailable,
select:disabled, input:disabled {
  cursor: not-allowed;
  opacity: 0.6;
}
.switch-state {
  overflow-wrap: anywhere;
}
.select-input, .number-input {
  background: var(--card-background-color, #fff);
  color: var(--primary-text-color, #212121);
  border: 1px solid var(--divider-color, rgba(0,0,0,0.25));
  border-radius: 8px;
  padding: 7px 9px;
  font: inherit;
  font-size: 0.9rem;
  max-width: 100%;
  min-width: 0;
}
.select-input {
  width: 100%;
  max-width: 260px;
}
.number-input {
  width: 8.5em;
}
.unit {
  color: var(--secondary-text-color, #727272);
  font-size: 0.82rem;
}
.caption {
  color: var(--secondary-text-color, #727272);
  font-size: 0.78rem;
  overflow-wrap: anywhere;
}
.mode-legend {
  color: var(--secondary-text-color, #727272);
  font-size: 0.8rem;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.priority-list {
  margin: 4px 0 0;
  padding-left: 1.2em;
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 0.84rem;
  overflow-wrap: anywhere;
}
.priority-list li {
  overflow-wrap: anywhere;
}
.circuit-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 340px), 1fr));
  gap: 14px;
  align-items: stretch;
}
.circuit-card {
  display: flex;
  flex-direction: column;
  gap: 11px;
  min-width: 0;
}
.circuit-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px 12px;
}
.circuit-title-wrap {
  min-width: 0;
  flex: 1 1 180px;
}
.circuit-title {
  margin: 0;
  font-size: 1.05rem;
  font-weight: 500;
  line-height: 1.3;
  white-space: normal;
  overflow-wrap: anywhere;
  word-break: break-word;
}
.circuit-subtitle {
  color: var(--secondary-text-color, #727272);
  font-size: 0.78rem;
  margin-top: 2px;
  overflow-wrap: anywhere;
}
.circuit-readings {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 110px), 1fr));
  gap: 8px;
}
.reading {
  border: 1px solid var(--divider-color, rgba(0,0,0,0.1));
  border-radius: 8px;
  padding: 6px 8px;
  background: var(--secondary-background-color, rgba(0,0,0,0.02));
  min-width: 0;
}
.reading-label {
  color: var(--secondary-text-color, #727272);
  font-size: 0.72rem;
  text-transform: uppercase;
  letter-spacing: 0.02em;
}
.reading-value {
  font-size: 1.05rem;
  font-weight: 500;
  overflow-wrap: anywhere;
}
.reading-value.unavailable {
  color: var(--error-color, #db4437);
  font-size: 0.9rem;
  font-weight: 400;
}
.circuit-controls {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 145px), 1fr));
  gap: 9px 12px;
  align-items: start;
}
.graph {
  position: relative;
  border: 1px solid var(--divider-color, rgba(0,0,0,0.1));
  border-radius: 8px;
  padding: 8px 8px 6px;
  background: var(--secondary-background-color, rgba(0,0,0,0.02));
  min-width: 0;
}
.sparkline {
  display: block;
  width: 100%;
  height: 96px;
  overflow: visible;
}
.spark-area {
  fill: var(--primary-color, #03a9f4);
  fill-opacity: 0.16;
  stroke: none;
}
.spark-line {
  fill: none;
  stroke: var(--primary-color, #03a9f4);
  stroke-width: 2;
  stroke-linejoin: round;
  stroke-linecap: round;
  vector-effect: non-scaling-stroke;
}
.spark-base {
  stroke: var(--divider-color, rgba(0,0,0,0.16));
  stroke-width: 1;
  vector-effect: non-scaling-stroke;
}
.graph-meta {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 4px 10px;
  color: var(--secondary-text-color, #727272);
  font-size: 0.76rem;
  margin-top: 4px;
  overflow-wrap: anywhere;
}
.graph-status {
  color: var(--secondary-text-color, #727272);
  font-size: 0.8rem;
  padding: 4px 2px 2px;
  overflow-wrap: anywhere;
}
.graph-status[hidden] { display: none; }
.raw-details {
  border-top: 1px solid var(--divider-color, rgba(0,0,0,0.08));
  padding-top: 8px;
}
.raw-details summary {
  cursor: pointer;
  color: var(--secondary-text-color, #727272);
  font-size: 0.84rem;
  overflow-wrap: anywhere;
}
.raw-details pre {
  margin: 8px 0 0;
  padding: 10px;
  background: var(--secondary-background-color, rgba(0,0,0,0.04));
  border-radius: 8px;
  font-size: 0.74rem;
  line-height: 1.4;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  max-height: 320px;
  overflow: auto;
}
.muted-note {
  color: var(--secondary-text-color, #727272);
  font-size: 0.88rem;
  padding: 10px 12px;
  border: 1px dashed var(--divider-color, rgba(0,0,0,0.2));
  border-radius: 8px;
  overflow-wrap: anywhere;
}
.progress {
  height: 8px;
  border-radius: 999px;
  background: var(--divider-color, rgba(0,0,0,0.12));
  overflow: hidden;
  margin-top: 4px;
}
.progress-fill {
  height: 100%;
  background: var(--primary-color, #03a9f4);
  border-radius: 999px;
  transition: width 0.2s ease;
}
@media (max-width: 600px) {
  .number-input { width: 100%; max-width: 160px; }
  .select-input { max-width: 100%; }
  .sparkline { height: 88px; }
}
`;

function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  applyAttrs(el, attrs);
  appendChildren(el, children);
  return el;
}

function createSvg(tag, attrs = {}) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === undefined || value === null || value === false) continue;
    el.setAttribute(key, String(value));
  }
  return el;
}

function applyAttrs(el, attrs) {
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") el.className = value;
    else if (key === "text") el.textContent = value;
    else if (key === "dataset") Object.assign(el.dataset, value);
    else if (key.startsWith("on") && typeof value === "function") {
      el.addEventListener(key.slice(2), value);
    } else if (value === true) {
      el.setAttribute(key, "");
    } else {
      el.setAttribute(key, String(value));
    }
  }
}

function appendChildren(el, children) {
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
}

function normalizeLsp(value) {
  if (value === undefined || value === null || value === "") return null;
  const num = Number(value);
  if (!Number.isFinite(num)) return String(value);
  return num === 0 ? null : num;
}

function toNumber(value) {
  if (value === "" || value === null || value === undefined) return null;
  const num = Number(value);
  return Number.isFinite(num) ? num : null;
}

function isUnavailableState(state) {
  return !state || state.state === "unavailable";
}

function isUsableControl(state) {
  return (
    !!state &&
    state.state !== "unavailable" &&
    state.state !== "unknown"
  );
}

function formatNumber(value, digits = 1) {
  const num = toNumber(value);
  if (num === null) return null;
  if (Number.isInteger(num)) return String(num);
  return num.toFixed(digits).replace(/\.0+$/, "");
}

function formatWatts(value) {
  const num = toNumber(value);
  if (num === null) return "";
  const abs = Math.abs(num);
  if (abs >= 1000) return `${(num / 1000).toFixed(abs >= 10000 ? 1 : 2)} kW`;
  return `${Math.round(num)} W`;
}

function stateDisplay(state, fallbackUnit = "") {
  if (!state) return { text: "Missing", unavailable: true };
  if (state.state === "unavailable") return { text: "Unavailable", unavailable: true };
  if (state.state === "unknown") return { text: "Unknown", unavailable: true };
  const unit = state.attributes?.unit_of_measurement || fallbackUnit;
  const text = state.state;
  return {
    text: unit ? `${text} ${unit}` : text,
    unavailable: false,
  };
}

function stateNumber(state) {
  if (!state || state.state === "unavailable" || state.state === "unknown") {
    return null;
  }
  return toNumber(state.state);
}

function stripEntityName(name, panelName) {
  let text = String(name || "").trim();
  if (panelName && text.toLowerCase().startsWith(`${panelName.toLowerCase()} `)) {
    text = text.slice(panelName.length + 1);
  }
  text = text.replace(
    /\s+(Power|Peak Power|Energy|Active|Off-Grid Category|Off-Grid Shed SOC|Off-Grid Protected|Status|Smart Power Mode|Off-Grid Mode|Panel Connected)$/i,
    ""
  );
  text = text.replace(/\s+(Smart Power Mode|Off-Grid Mode|Smart Off-Grid Mode)$/i, "");
  return text.trim();
}

function classifyState(state) {
  if (!state || typeof state.entity_id !== "string") return null;
  const attrs = state.attributes || {};
  if (typeof attrs.lumin_kind === "string" && attrs.lumin_kind) {
    return attrs.lumin_kind;
  }
  const entityId = state.entity_id;
  const domain = entityId.split(".")[0];

  if (domain === "sensor") {
    if (attrs.mode_id !== undefined && attrs.raw_mode !== undefined) {
      return "mode_status";
    }
    if (
      attrs.uuid !== undefined &&
      (attrs.state_of_charge !== undefined || attrs.integration_name !== undefined)
    ) {
      return "battery_soc";
    }
    if (attrs.circuit_id !== undefined) {
      if (
        attrs.unit_of_measurement === "kWh" ||
        attrs.device_class === "energy"
      ) {
        return "circuit_energy";
      }
      if (entityId.includes("peak_power") || entityId.includes("max_power")) {
        return "circuit_max_power";
      }
      return "circuit_power";
    }
    if (entityId.includes("total_power")) return "panel_total_power";
    if (entityId.includes("total_energy")) return "panel_total_energy";
    return null;
  }
  if (domain === "switch") {
    if (attrs.mode_id !== undefined) return "mode_switch";
    if (attrs.circuit_id !== undefined) {
      if (entityId.includes("protected")) return "circuit_off_grid_protected";
      return "circuit_switch";
    }
    return null;
  }
  if (domain === "select") {
    if (attrs.circuit_id !== undefined) return "circuit_off_grid_category";
    return null;
  }
  if (domain === "number") {
    if (attrs.circuit_id !== undefined) return "circuit_off_grid_shed_soc";
    if (attrs.mode_id !== undefined) return "mode_power_limit";
    return null;
  }
  if (domain === "binary_sensor") {
    if (attrs.mode_id !== undefined) return "mode_active";
    if (attrs.circuit_id !== undefined) return "circuit_active";
    if (
      attrs.panel_name !== undefined &&
      (attrs.device_class === "connectivity" ||
        entityId.includes("panel_connected"))
    ) {
      return "panel_connectivity";
    }
    return null;
  }
  return null;
}

function newPanel(key, lspId, name, guid) {
  return {
    key,
    lspId,
    name,
    guid,
    modeStatus: [],
    modeSwitch: [],
    modeActive: [],
    modePowerLimit: [],
    circuits: new Map(),
    panelTotalPower: null,
    panelTotalEnergy: null,
    panelConnectivity: null,
    batteries: [],
    entityIds: [],
  };
}

function ensureCircuit(panel, state) {
  const attrs = state.attributes || {};
  const key = String(
    attrs.circuit_id !== undefined ? attrs.circuit_id : state.entity_id
  );
  let circuit = panel.circuits.get(key);
  if (!circuit) {
    circuit = {
      key,
      id: attrs.circuit_id,
      num: toNumber(attrs.circuit_num),
      name: attrs.circuit_name || null,
      main: Boolean(attrs.main),
      switch: null,
      protectedSwitch: null,
      category: null,
      shedSoc: null,
      power: null,
      maxPower: null,
      energy: null,
      active: null,
    };
    panel.circuits.set(key, circuit);
  }
  if (attrs.circuit_name && !circuit.name) circuit.name = attrs.circuit_name;
  if (circuit.num === null && attrs.circuit_num !== undefined) {
    circuit.num = toNumber(attrs.circuit_num);
  }
  if (attrs.main !== undefined) circuit.main = Boolean(attrs.main);
  if (attrs.circuit_id !== undefined) circuit.id = attrs.circuit_id;
  return circuit;
}

function downsamplePoints(points, maxPoints) {
  if (points.length <= maxPoints) return points;
  const result = [];
  const bucketSize = points.length / maxPoints;
  for (let i = 0; i < maxPoints; i += 1) {
    const start = Math.floor(i * bucketSize);
    const end = Math.max(start + 1, Math.floor((i + 1) * bucketSize));
    let best = points[start];
    for (let j = start + 1; j < end && j < points.length; j += 1) {
      if (Math.abs(points[j].v) > Math.abs(best.v)) best = points[j];
    }
    result.push(best);
  }
  return result;
}

class LuminPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._narrow = false;
    this._panel = null;
    this._connected = false;
    this._signature = "";
    this._bindings = [];
    this._history = {};
    this._historyEntityKey = "";
    this._historyLastLoaded = 0;
    this._historyInFlight = false;
    this._historyPending = false;
    this._historyTimer = null;
    this._powerEntityIds = [];
    this._renderQueued = false;
    this._needsForce = false;
    this._errorMessage = "";

    const style = document.createElement("style");
    style.textContent = STYLE;

    this._banner = h("div", { class: "banner error", hidden: true });
    const dismiss = h("button", { type: "button", text: "Dismiss" });
    dismiss.addEventListener("click", () => this._setError(""));
    this._bannerText = h("span");
    this._banner.append(this._bannerText, dismiss);

    this._content = h("div", { class: "panel-content" });
    this._page = h(
      "div",
      { class: "page" },
      h(
        "div",
        { class: "page-header" },
        h(
          "div",
          {},
          h("h1", { class: "page-title", text: "Lumin" }),
          h("div", {
            class: "page-subtitle",
            text:
              "Smart Power Mode, per-circuit relays, off-grid settings and 24h power history",
          })
        )
      ),
      this._banner,
      this._content
    );
    this.shadowRoot.append(style, this._page);
  }

  set hass(value) {
    this._hass = value;
    if (this._connected) this._scheduleRender();
  }

  get hass() {
    return this._hass;
  }

  set narrow(value) {
    this._narrow = Boolean(value);
  }

  get narrow() {
    return this._narrow;
  }

  set panel(value) {
    this._panel = value;
  }

  get panel() {
    return this._panel;
  }

  connectedCallback() {
    this._connected = true;
    this._render(true);
    if (!this._historyTimer) {
      this._historyTimer = setInterval(() => {
        this._maybeLoadHistory(true);
      }, HISTORY_REFRESH_MS);
    }
  }

  disconnectedCallback() {
    this._connected = false;
    if (this._historyTimer) {
      clearInterval(this._historyTimer);
      this._historyTimer = null;
    }
  }

  _scheduleRender(force = false) {
    if (force) this._needsForce = true;
    if (this._renderQueued) return;
    this._renderQueued = true;
    const run = () => {
      this._renderQueued = false;
      const forceNow = this._needsForce;
      this._needsForce = false;
      if (this._connected) this._render(forceNow);
    };
    if (typeof queueMicrotask === "function") queueMicrotask(run);
    else Promise.resolve().then(run);
  }

  _state(entityId) {
    return this._hass?.states?.[entityId] || null;
  }

  _activeElement() {
    return this.shadowRoot?.activeElement || null;
  }

  _bind(fn) {
    this._bindings.push(fn);
  }

  _runBindings() {
    for (const fn of this._bindings) {
      try {
        fn();
      } catch (err) {
        console.error("Lumin panel render error:", err);
      }
    }
  }

  _setError(message) {
    this._errorMessage = message || "";
    this._bannerText.textContent = this._errorMessage;
    this._banner.hidden = !this._errorMessage;
  }

  async _call(domain, service, data) {
    if (!this._hass || typeof this._hass.callService !== "function") {
      this._setError("Home Assistant service API is not available");
      return;
    }
    this._setError("");
    try {
      await this._hass.callService(domain, service, data);
    } catch (err) {
      const message = err?.message || String(err);
      this._setError(`${domain}.${service} failed: ${message}`);
      console.error("Lumin panel service call failed:", domain, service, data, err);
    }
  }

  _collect() {
    const states = Object.values(this._hass?.states || {});
    const nameToLsp = new Map();
    for (const state of states) {
      const attrs = state.attributes || {};
      const lsp = normalizeLsp(attrs.lsp_id);
      if (lsp !== null && attrs.panel_name) {
        nameToLsp.set(attrs.panel_name, lsp);
      }
    }

    const panels = new Map();
    const entityIds = [];
    const powerEntityIds = [];

    for (const state of states) {
      const kind = classifyState(state);
      if (!kind) continue;
      const attrs = state.attributes || {};
      const lsp =
        normalizeLsp(attrs.lsp_id) ??
        (attrs.panel_name ? nameToLsp.get(attrs.panel_name) : null) ??
        null;
      const guid = attrs.panel_guid || null;
      const name = attrs.panel_name || null;
      const key =
        lsp !== null
          ? `lsp:${lsp}`
          : guid
            ? `guid:${guid}`
            : name
              ? `name:${name}`
              : "unknown";

      let panel = panels.get(key);
      if (!panel) {
        panel = newPanel(key, lsp, name || `Panel ${lsp ?? ""}`.trim(), guid);
        panels.set(key, panel);
      }
      if (name && (!panel.name || panel.name.startsWith("Panel "))) {
        panel.name = name;
      }
      if (guid && !panel.guid) panel.guid = guid;
      panel.entityIds.push(state.entity_id);
      entityIds.push(state.entity_id);

      if (kind === "mode_status") {
        panel.modeStatus.push(state);
      } else if (kind === "mode_switch") {
        panel.modeSwitch.push(state);
      } else if (kind === "mode_active") {
        panel.modeActive.push(state);
      } else if (kind === "mode_power_limit") {
        panel.modePowerLimit.push(state);
      } else if (kind === "panel_total_power") {
        panel.panelTotalPower = state;
      } else if (kind === "panel_total_energy") {
        panel.panelTotalEnergy = state;
      } else if (kind === "panel_connectivity") {
        panel.panelConnectivity = state;
      } else if (kind === "battery_soc") {
        panel.batteries.push(state);
      } else {
        const circuit = ensureCircuit(panel, state);
        if (kind === "circuit_switch") circuit.switch = state;
        else if (kind === "circuit_off_grid_protected") circuit.protectedSwitch = state;
        else if (kind === "circuit_off_grid_category") circuit.category = state;
        else if (kind === "circuit_off_grid_shed_soc") circuit.shedSoc = state;
        else if (kind === "circuit_power") {
          circuit.power = state;
          powerEntityIds.push(state.entity_id);
        } else if (kind === "circuit_max_power") circuit.maxPower = state;
        else if (kind === "circuit_energy") circuit.energy = state;
        else if (kind === "circuit_active") circuit.active = state;
      }
    }

    const list = Array.from(panels.values()).sort((a, b) =>
      String(a.name || a.key).localeCompare(String(b.name || b.key))
    );
    for (const panel of list) {
      panel.entityIds.sort();
    }
    entityIds.sort();
    powerEntityIds.sort();
    const signature = list
      .map((panel) => `${panel.key}:${panel.entityIds.join(",")}`)
      .join("|");
    return { panels: list, signature, powerEntityIds };
  }

  _render(force = false) {
    if (!this._hass) return;
    const model = this._collect();
    this._powerEntityIds = model.powerEntityIds;
    if (force || model.signature !== this._signature || this._bindings.length === 0) {
      this._build(model);
    } else {
      this._runBindings();
    }
    this._maybeLoadHistory(false);
  }

  _build(model) {
    this._signature = model.signature;
    this._bindings = [];
    const container = h("div", { class: "content" });

    if (!model.panels.length) {
      container.append(
        h("div", { class: "empty-card muted-note" }, [
          "No Lumin entities were found. Make sure the Lumin Smart Panel integration is loaded and its entities are enabled.",
        ])
      );
      this._content.replaceChildren(container);
      return;
    }

    for (const panel of model.panels) {
      container.append(this._buildPanel(panel));
    }
    this._content.replaceChildren(container);
    this._runBindings();
  }

  _buildPanel(panel) {
    const section = h("section", { class: "panel-section" });

    const header = h(
      "div",
      { class: "panel-header" },
      h(
        "div",
        {},
        h("h2", { class: "panel-title", text: panel.name || "Lumin Panel" }),
        h("div", {
          class: "panel-meta",
          text: [
            panel.lspId !== null ? `Panel ID ${panel.lspId}` : null,
            panel.guid ? `GUID ${panel.guid}` : null,
          ]
            .filter(Boolean)
            .join(" · "),
        })
      )
    );
    if (panel.panelConnectivity) {
      const badge = h("span", { class: "badge inactive" });
      header.append(badge);
      this._bind(() => {
        const state = this._state(panel.panelConnectivity.entity_id);
        if (!state) {
          badge.textContent = "Connectivity missing";
          badge.className = "badge unavailable";
          return;
        }
        if (state.state === "unavailable") {
          badge.textContent = "Panel unavailable";
          badge.className = "badge unavailable";
        } else if (state.state === "on") {
          badge.textContent = "Connected";
          badge.className = "badge active";
        } else if (state.state === "off") {
          badge.textContent = "Disconnected";
          badge.className = "badge warning";
        } else {
          badge.textContent = state.state;
          badge.className = "badge inactive";
        }
      });
    }
    section.append(header);

    const summary = h("div", { class: "summary-grid" });
    this._buildSummaryCards(panel, summary);
    section.append(summary);

    const modeHeading = h("h3", {
      class: "mode-section-title",
      text: "Smart Power / Off-Grid Modes",
    });
    section.append(modeHeading);
    this._buildModes(panel, section);

    const circuitCards = this._renderableCircuits(panel);
    const circuitsHeading = h("h3", {
      class: "circuits-section-title",
      text: `Circuits (${circuitCards.length})`,
    });
    section.append(circuitsHeading);
    if (!circuitCards.length) {
      section.append(
        h("div", {
          class: "muted-note",
          text: "No controllable circuits or circuit power sensors were found for this panel.",
        })
      );
    } else {
      const grid = h("div", { class: "circuit-grid" });
      for (const circuit of circuitCards) {
        grid.append(this._buildCircuitCard(panel, circuit));
      }
      section.append(grid);
    }
    return section;
  }

  _buildSummaryCards(panel, target) {
    if (panel.panelTotalPower) {
      const state = panel.panelTotalPower;
      const card = h(
        "div",
        { class: "summary-card" },
        h("div", { class: "summary-label", text: "Total Power" }),
        h("div", { class: "summary-value" }),
        h("div", { class: "summary-sub", text: "Whole-panel live load" })
      );
      const valueEl = card.querySelector(".summary-value");
      target.append(card);
      this._bind(() => {
        const current = this._state(state.entity_id);
        const display = stateDisplay(current, "W");
        valueEl.textContent = display.text;
        valueEl.classList.toggle("unavailable", display.unavailable);
      });
    }

    if (panel.panelTotalEnergy) {
      const state = panel.panelTotalEnergy;
      const card = h(
        "div",
        { class: "summary-card" },
        h("div", { class: "summary-label", text: "Total Energy" }),
        h("div", { class: "summary-value" }),
        h("div", { class: "summary-sub", text: "Accumulated panel energy" })
      );
      const valueEl = card.querySelector(".summary-value");
      target.append(card);
      this._bind(() => {
        const current = this._state(state.entity_id);
        const display = stateDisplay(current, "kWh");
        valueEl.textContent = display.text;
        valueEl.classList.toggle("unavailable", display.unavailable);
      });
    }

    if (panel.batteries.length) {
      for (const batteryState of panel.batteries) {
        const card = h("div", { class: "summary-card" });
        const label = h("div", { class: "summary-label" });
        const value = h("div", { class: "summary-value" });
        const progress = h("div", { class: "progress" });
        const fill = h("div", { class: "progress-fill" });
        progress.append(fill);
        const sub = h("div", { class: "summary-sub" });
        card.append(label, value, progress, sub);
        target.append(card);
        this._bind(() => {
          const current = this._state(batteryState.entity_id);
          const attrs = current?.attributes || batteryState.attributes || {};
          label.textContent = `${attrs.label || attrs.integration_name || "Battery"} state of charge`;
          if (!current) {
            value.textContent = "Missing";
            value.classList.add("unavailable");
            fill.style.width = "0%";
            sub.textContent = "";
            return;
          }
          if (current.state === "unavailable") {
            value.textContent = "Unavailable";
            value.classList.add("unavailable");
            fill.style.width = "0%";
            sub.textContent = "Battery integration unavailable";
            return;
          }
          if (current.state === "unknown") {
            value.textContent = "Unknown";
            value.classList.add("unavailable");
            fill.style.width = "0%";
            sub.textContent = "";
            return;
          }
          value.classList.remove("unavailable");
          const soc = toNumber(current.state);
          value.textContent = `${formatNumber(current.state, 1)}%`;
          fill.style.width = `${Math.max(0, Math.min(100, soc ?? 0))}%`;
          const status = attrs.integration_status;
          const parts = [];
          if (status) parts.push(`Status: ${status}`);
          if (attrs.capacity_wh !== null && attrs.capacity_wh !== undefined) {
            parts.push(`Capacity: ${attrs.capacity_wh} Wh`);
          }
          if (
            attrs.energy_available_wh !== null &&
            attrs.energy_available_wh !== undefined
          ) {
            parts.push(`Remaining: ${attrs.energy_available_wh} Wh`);
          }
          sub.textContent = parts.join(" · ");
        });
      }
    } else {
      target.append(
        h(
          "div",
          { class: "summary-card" },
          h("div", { class: "summary-label", text: "Battery" }),
          h("div", { class: "summary-value", text: "Not reported" }),
          h("div", {
            class: "summary-sub",
            text: "No battery/storage status reported by Lumin for this panel",
          })
        )
      );
    }
  }

  _buildModes(panel, target) {
    const modeIds = new Set();
    for (const state of panel.modeStatus) {
      if (state.attributes?.mode_id !== undefined) modeIds.add(String(state.attributes.mode_id));
    }
    for (const state of panel.modeSwitch) {
      if (state.attributes?.mode_id !== undefined) modeIds.add(String(state.attributes.mode_id));
    }
    for (const state of panel.modeActive) {
      if (state.attributes?.mode_id !== undefined) modeIds.add(String(state.attributes.mode_id));
    }
    for (const state of panel.modePowerLimit) {
      if (state.attributes?.mode_id !== undefined) modeIds.add(String(state.attributes.mode_id));
    }

    if (!modeIds.size) {
      target.append(
        h("div", {
          class: "muted-note",
          text: "No Smart Power Mode / Off-Grid Mode entities are reported for this panel.",
        })
      );
      return;
    }

    const grid = h("div", { class: "mode-grid" });
    for (const modeId of Array.from(modeIds).sort()) {
      const statusState = panel.modeStatus.find(
        (item) => String(item.attributes?.mode_id) === modeId
      );
      const switchState = panel.modeSwitch.find(
        (item) => String(item.attributes?.mode_id) === modeId
      );
      const activeState = panel.modeActive.find(
        (item) => String(item.attributes?.mode_id) === modeId
      );
      const limitState = panel.modePowerLimit.find(
        (item) => String(item.attributes?.mode_id) === modeId
      );
      grid.append(
        this._buildModeCard(
          panel,
          modeId,
          statusState,
          switchState,
          activeState,
          limitState
        )
      );
    }
    target.append(grid);
  }

  _modeName(modeId, statusState, switchState, limitState, activeState) {
    const candidates = [statusState, switchState, limitState, activeState];
    for (const state of candidates) {
      if (!state) continue;
      const attrs = state.attributes || {};
      if (attrs.mode_name) return attrs.mode_name;
      if (state.entity_id && state.entity_id.includes("off_grid")) return "Off-Grid Mode";
      if (attrs.friendly_name) {
        return stripEntityName(attrs.friendly_name, null);
      }
    }
    return `Mode ${modeId}`;
  }

  _buildModeCard(
    panel,
    modeId,
    statusState,
    switchState,
    activeState,
    limitState
  ) {
    const card = h("div", { class: "mode-card" });
    const modeName = this._modeName(
      modeId,
      statusState,
      switchState,
      limitState,
      activeState
    );

    const activeBadge = h("span", { class: "badge unavailable", text: "Status unavailable" });
    const modeTitle = h("h4", { class: "mode-title", text: modeName });
    const titleWrap = h(
      "div",
      { class: "mode-title-wrap" },
      modeTitle,
      activeBadge
    );
    const head = h("div", { class: "mode-head" }, titleWrap);

    if (switchState) {
      const control = this._makeSwitchControl(
        "Enable mode",
        () => switchState.entity_id,
        { inline: true }
      );
      head.append(control.wrap);
    } else {
      const enabledBadge = h("span", { class: "badge inactive", text: "Enable switch missing" });
      head.append(enabledBadge);
      if (statusState) {
        this._bind(() => {
          const state = this._state(statusState.entity_id);
          const enabled = Boolean(state?.attributes?.enabled);
          enabledBadge.textContent = enabled ? "Enabled" : "Disabled";
          enabledBadge.className = enabled ? "badge active" : "badge inactive";
        });
      }
    }
    card.append(head);

    // Runtime status / active badge binding
    this._bind(() => {
      const status = statusState ? this._state(statusState.entity_id) : null;
      const activeBinary = activeState ? this._state(activeState.entity_id) : null;
      const attrs = status?.attributes || {};
      const isUnavailable =
        (status && status.state === "unavailable") ||
        (activeBinary && activeBinary.state === "unavailable");
      const isActive =
        activeBinary?.state === "on" ||
        status?.state === "active" ||
        Boolean(attrs.active);
      if (isUnavailable) {
        activeBadge.textContent = "Unavailable";
        activeBadge.className = "badge unavailable";
      } else if (isActive) {
        activeBadge.textContent = "Active — shedding / outage mode running";
        activeBadge.className = "badge active";
      } else {
        activeBadge.textContent = "Standby / inactive";
        activeBadge.className = "badge inactive";
      }
    });

    const statAttrs = statusState?.attributes || {};
    const smartFlag = statusState ? statAttrs.smart_power_mode : undefined;
    const isSmart =
      smartFlag === true ||
      Boolean(limitState) ||
      (smartFlag !== false &&
        statAttrs.power_limit_w !== null &&
        statAttrs.power_limit_w !== undefined);

    if (isSmart) {
      const controls = h("div", { class: "controls-grid" });
      if (limitState) {
        const control = this._makeNumberControl(
          "Power limit",
          limitState.entity_id,
          { min: 0, max: 100000, step: 1, unit: "W", caption: "Smart Power Mode power cap" }
        );
        controls.append(control);
      } else if (statAttrs.power_limit_w !== undefined) {
        const tile = h(
          "div",
          { class: "stat-tile" },
          h("span", { class: "stat-label", text: "Power limit" }),
          h("span", { class: "stat-value" })
        );
        const valueEl = tile.querySelector(".stat-value");
        controls.append(tile);
        this._bind(() => {
          const state = statusState ? this._state(statusState.entity_id) : null;
          const limit = state?.attributes?.power_limit_w;
          valueEl.textContent =
            limit === null || limit === undefined ? "Not set" : `${limit} W`;
        });
      }

      const stats = h("div", { class: "mode-stats" });
      const tiles = {};
      for (const [key, label] of [
        ["essential", "Essential"],
        ["optional", "Optional"],
        ["undesired", "Undesired"],
        ["monitor", "Monitored circuits"],
        ["protected", "Protected"],
        ["battery", "Battery SOC / status"],
      ]) {
        const tile = h(
          "div",
          { class: "stat-tile" },
          h("span", { class: "stat-label", text: label }),
          h("span", { class: "stat-value" })
        );
        tiles[key] = tile.querySelector(".stat-value");
        stats.append(tile);
      }
      this._bind(() => {
        const state = statusState ? this._state(statusState.entity_id) : null;
        const attrs = state?.attributes || {};
        const len = (value) => (Array.isArray(value) ? value.length : null);
        const circuitList = panel.circuits;
        let circuitCounts = null;
        if (!len(attrs.essential_circuits) && !len(attrs.optional_circuits) && !len(attrs.undesired_circuits)) {
          circuitCounts = { essential: 0, optional: 0, undesired: 0 };
          for (const circuit of circuitList.values()) {
            const stateNow = circuit.category ? this._state(circuit.category.entity_id) : null;
            const cat = stateNow?.state;
            if (cat && circuitCounts[cat] !== undefined) circuitCounts[cat] += 1;
          }
        }
        tiles.essential.textContent = String(
          len(attrs.essential_circuits) ?? circuitCounts?.essential ?? 0
        );
        tiles.optional.textContent = String(
          len(attrs.optional_circuits) ?? circuitCounts?.optional ?? 0
        );
        tiles.undesired.textContent = String(
          len(attrs.undesired_circuits) ?? circuitCounts?.undesired ?? 0
        );
        tiles.monitor.textContent = String(
          len(attrs.monitor_circuits) ?? len(attrs.spm_monitor_circuit_ids) ?? 0
        );
        tiles.protected.textContent = String(
          len(attrs.protected_circuits) ?? 0
        );
        const modeBatteries = Array.isArray(attrs.batteries) ? attrs.batteries : [];
        const batteryBits = [];
        for (const item of modeBatteries) {
          if (!item || typeof item !== "object") continue;
          const label = item.label || item.integration_name || "Battery";
          const soc = item.state_of_charge;
          const status = item.integration_status;
          batteryBits.push(
            `${label}${soc !== null && soc !== undefined ? ` ${soc}%` : ""}${
              status ? ` (${status})` : ""
            }`
          );
        }
        if (!batteryBits.length) {
          for (const batteryState of panel.batteries) {
            const bState = this._state(batteryState.entity_id);
            const bAttrs = bState?.attributes || batteryState.attributes || {};
            const label = bAttrs.label || bAttrs.integration_name || "Battery";
            const soc = bState?.state;
            if (soc && soc !== "unavailable" && soc !== "unknown") {
              batteryBits.push(`${label} ${soc}%`);
            }
          }
        }
        tiles.battery.textContent = batteryBits.length
          ? batteryBits.join(" · ")
          : "Not reported";
      });

      const detailsGrid = h("div", { class: "controls-grid" });
      const monitorRow = h(
        "div",
        { class: "control-row" },
        h("span", { class: "control-label", text: "Monitored / measuring circuits" }),
        h("div", { class: "caption" })
      );
      const monitorCaption = monitorRow.querySelector(".caption");
      detailsGrid.append(monitorRow);
      this._bind(() => {
        const state = statusState ? this._state(statusState.entity_id) : null;
        const attrs = state?.attributes || {};
        const monitor = attrs.monitor_circuits || [];
        const names = Array.isArray(monitor)
          ? monitor.map((item) => (typeof item === "string" ? item : item?.name || item?.id)).filter(Boolean)
          : [];
        monitorCaption.textContent = names.length ? names.join(", ") : "None selected";
      });

      const priorityRow = h(
        "div",
        { class: "control-row" },
        h("span", { class: "control-label", text: "Optional priority order (top = highest priority)" }),
        h("ol", { class: "priority-list" })
      );
      const priorityList = priorityRow.querySelector(".priority-list");
      detailsGrid.append(priorityRow);
      this._bind(() => {
        const state = statusState ? this._state(statusState.entity_id) : null;
        const attrs = state?.attributes || {};
        const optional = Array.isArray(attrs.optional_circuits)
          ? attrs.optional_circuits
          : [];
        priorityList.replaceChildren();
        if (!optional.length) {
          const li = h("li", { class: "caption", text: "None" });
          priorityList.append(li);
          return;
        }
        optional.forEach((item, index) => {
          const name = typeof item === "string" ? item : item?.name || item?.id || "Circuit";
          const soc =
            item && typeof item === "object" && item.shed_at_soc !== undefined && item.shed_at_soc !== null
              ? ` — sheds at ${item.shed_at_soc}% battery`
              : "";
          priorityList.append(
            h("li", { text: `${index + 1}. ${name}${soc}` })
          );
        });
      });

      const legend = h(
        "div",
        { class: "mode-legend" },
        [
          "Essential circuits stay on; Optional circuits are shed in priority order when the power limit is exceeded or battery SOC drops below their threshold; Undesired circuits are shed immediately during an outage.",
        ]
      );
      card.append(controls, stats, detailsGrid, legend);
    } else {
      const legacyStats = h("div", { class: "mode-stats" });
      const protectedTile = h(
        "div",
        { class: "stat-tile" },
        h("span", { class: "stat-label", text: "Protected circuits" }),
        h("span", { class: "stat-value" })
      );
      const shedTile = h(
        "div",
        { class: "stat-tile" },
        h("span", { class: "stat-label", text: "Shed on outage" }),
        h("span", { class: "stat-value" })
      );
      legacyStats.append(protectedTile, shedTile);
      card.append(legacyStats);
      this._bind(() => {
        const state = statusState ? this._state(statusState.entity_id) : null;
        const attrs = state?.attributes || {};
        const protectedCount = Array.isArray(attrs.protected_circuits)
          ? attrs.protected_circuits.length
          : 0;
        const shedCount = Array.isArray(attrs.shed_circuits)
          ? attrs.shed_circuits.length
          : 0;
        protectedTile.querySelector(".stat-value").textContent = String(protectedCount);
        shedTile.querySelector(".stat-value").textContent = String(shedCount);
      });
    }

    // Collapsible raw mode details
    const details = h(
      "details",
      { class: "raw-details" },
      h("summary", { text: "Raw mode details" }),
      h("pre")
    );
    const pre = details.querySelector("pre");
    const rawSource = statusState || switchState || limitState;
    if (rawSource) {
      let lastText = "";
      this._bind(() => {
        const state = this._state(rawSource.entity_id);
        if (!state) {
          pre.textContent = "Entity unavailable";
          return;
        }
        const attrs = state.attributes || {};
        const raw = attrs.raw_mode !== undefined ? attrs.raw_mode : attrs;
        let text;
        try {
          text = JSON.stringify(raw, null, 2);
        } catch (err) {
          text = String(raw);
        }
        if (text !== lastText) {
          lastText = text;
          pre.textContent = text;
        }
      });
      card.append(details);
    }
    return card;
  }

  _renderableCircuits(panel) {
    return Array.from(panel.circuits.values())
      .filter((circuit) => {
        if (circuit.main && !circuit.switch && !circuit.category && !circuit.shedSoc && !circuit.protectedSwitch) {
          return false;
        }
        return Boolean(
          circuit.switch ||
            circuit.category ||
            circuit.shedSoc ||
            circuit.protectedSwitch ||
            circuit.power ||
            circuit.energy ||
            circuit.maxPower ||
            circuit.active
        );
      })
      .sort((a, b) => {
        const numA = a.num ?? Number.MAX_SAFE_INTEGER;
        const numB = b.num ?? Number.MAX_SAFE_INTEGER;
        if (numA !== numB) return numA - numB;
        return String(a.name || a.key).localeCompare(String(b.name || b.key));
      });
  }

  _circuitName(panel, circuit) {
    if (circuit.name) return circuit.name;
    const candidates = [
      circuit.power,
      circuit.switch,
      circuit.category,
      circuit.shedSoc,
      circuit.energy,
      circuit.maxPower,
      circuit.active,
      circuit.protectedSwitch,
    ];
    for (const state of candidates) {
      if (!state) continue;
      const attrs = state.attributes || {};
      if (attrs.circuit_name) return attrs.circuit_name;
      if (attrs.friendly_name) return stripEntityName(attrs.friendly_name, panel.name);
    }
    return `Circuit ${circuit.id ?? circuit.key}`;
  }

  _buildCircuitCard(panel, circuit) {
    const card = h("div", { class: "circuit-card" });
    const title = h("h4", {
      class: "circuit-title",
      text: this._circuitName(panel, circuit),
    });
    const subtitle = h("div", { class: "circuit-subtitle" });
    const head = h(
      "div",
      { class: "circuit-head" },
      h("div", { class: "circuit-title-wrap" }, title, subtitle)
    );
    if (circuit.active) {
      const activeBadge = h("span", { class: "badge inactive" });
      head.append(activeBadge);
      this._bind(() => {
        const state = this._state(circuit.active.entity_id);
        if (!state) {
          activeBadge.textContent = "Active missing";
          activeBadge.className = "badge unavailable";
        } else if (state.state === "unavailable") {
          activeBadge.textContent = "Active unavailable";
          activeBadge.className = "badge unavailable";
        } else if (state.state === "on") {
          activeBadge.textContent = "Drawing power";
          activeBadge.className = "badge active";
        } else if (state.state === "off") {
          activeBadge.textContent = "Idle";
          activeBadge.className = "badge inactive";
        } else {
          activeBadge.textContent = state.state;
          activeBadge.className = "badge inactive";
        }
      });
    }
    card.append(head);

    // Name / subtitle stay current if the circuit is renamed in Lumin
    let lastName = title.textContent;
    this._bind(() => {
      const candidate =
        circuit.category ||
        circuit.shedSoc ||
        circuit.switch ||
        circuit.power ||
        circuit.energy;
      const attrs = candidate ? this._state(candidate.entity_id)?.attributes : null;
      const name = attrs?.circuit_name || this._circuitName(panel, circuit);
      if (name && name !== lastName) {
        lastName = name;
        title.textContent = name;
      }
      const numText = circuit.num !== null ? `Line ${circuit.num}` : "Circuit";
      const idText = circuit.id !== undefined ? `ID ${circuit.id}` : "";
      subtitle.textContent = [numText, idText].filter(Boolean).join(" · ");
    });

    const readings = h("div", { class: "circuit-readings" });
    const makeReading = (label, stateRef, fallbackUnit, kind) => {
      if (!stateRef) return null;
      const value = h("div", { class: "reading-value" });
      const tile = h(
        "div",
        { class: "reading" },
        h("div", { class: "reading-label", text: label }),
        value
      );
      readings.append(tile);
      this._bind(() => {
        const state = this._state(stateRef.entity_id);
        const display = stateDisplay(state, fallbackUnit);
        value.textContent = display.text;
        value.classList.toggle("unavailable", display.unavailable);
      });
      return tile;
    };
    makeReading("Live power", circuit.power, "W", "power");
    makeReading("Total energy", circuit.energy, "kWh", "energy");
    makeReading("Peak power", circuit.maxPower, "W", "max_power");
    if (readings.childElementCount) card.append(readings);

    const controls = h("div", { class: "circuit-controls" });

    if (circuit.switch) {
      const relay = this._makeSwitchControl(
        "Relay",
        () => circuit.switch.entity_id
      );
      controls.append(relay.wrap);
    } else {
      controls.append(
        h(
          "div",
          { class: "control-row" },
          h("span", { class: "control-label", text: "Relay" }),
          h("span", { class: "caption", text: "No relay switch entity" })
        )
      );
    }

    if (circuit.category) {
      const categoryControl = this._makeSelectControl(
        "Off-grid category",
        circuit.category.entity_id
      );
      controls.append(categoryControl);
    } else {
      controls.append(
        h(
          "div",
          { class: "control-row" },
          h("span", { class: "control-label", text: "Off-grid category" }),
          h("span", { class: "caption", text: "Not available for this circuit" })
        )
      );
    }

    if (circuit.shedSoc) {
      const shedControl = this._makeNumberControl(
        "Battery shed SOC",
        circuit.shedSoc.entity_id,
        { min: 0, max: 100, step: 1, unit: "%", caption: "Shed at this battery state of charge" }
      );
      controls.append(shedControl);
    } else {
      controls.append(
        h(
          "div",
          { class: "control-row" },
          h("span", { class: "control-label", text: "Battery shed SOC" }),
          h("span", { class: "caption", text: "Not available for this circuit" })
        )
      );
    }

    if (circuit.protectedSwitch) {
      const protectedControl = this._makeSwitchControl(
        "Off-grid protected",
        () => circuit.protectedSwitch.entity_id
      );
      controls.append(protectedControl.wrap);
    }

    card.append(controls);

    if (circuit.power) {
      const graph = this._createGraph();
      card.append(graph.wrap);
      this._bind(() => {
        this._updateSparkline(circuit.power.entity_id, graph);
      });
    } else {
      card.append(
        h("div", {
          class: "muted-note",
          text: "No live power sensor is available for this circuit.",
        })
      );
    }

    return card;
  }

  _makeSwitchControl(label, entityIdGetter, options = {}) {
    const button = h("button", {
      type: "button",
      class: "switch-toggle",
      role: "switch",
      "aria-checked": "false",
      "aria-label": label,
    });
    const knob = h("span", { class: "switch-knob" });
    const stateText = h("span", { class: "switch-state", text: "—" });
    button.append(knob, stateText);
    button.addEventListener("click", () => {
      const entityId = entityIdGetter();
      const state = this._state(entityId);
      if (!isUsableControl(state)) return;
      const isOn = state.state === "on";
      this._call(
        "switch",
        isOn ? "turn_off" : "turn_on",
        { entity_id: entityId }
      );
    });
    const wrap = h(
      "div",
      { class: options.inline ? "control-inline" : "control-row" },
      h("span", { class: "control-label", text: label }),
      button
    );
    this._bind(() => {
      const entityId = entityIdGetter();
      const state = this._state(entityId);
      const usable = isUsableControl(state);
      const isOn = state?.state === "on";
      button.disabled = !usable;
      button.classList.toggle("on", isOn && usable);
      button.classList.toggle("unavailable", !usable);
      button.setAttribute("aria-checked", String(isOn && usable));
      if (!state) stateText.textContent = "Missing";
      else if (state.state === "unavailable") stateText.textContent = "Unavailable";
      else if (state.state === "unknown") stateText.textContent = "Unknown";
      else stateText.textContent = isOn ? "On" : "Off";
      button.title = !usable
        ? `${label}: ${stateText.textContent}`
        : `${label}: ${stateText.textContent} (click to ${isOn ? "turn off" : "turn on"})`;
    });
    return { wrap, button };
  }

  _makeSelectControl(label, entityId) {
    const state = this._state(entityId);
    const options =
      Array.isArray(state?.attributes?.options) && state.attributes.options.length
        ? state.attributes.options
        : CATEGORY_OPTIONS.slice();
    const select = h("select", {
      class: "select-input",
      "aria-label": label,
    });
    for (const option of options) {
      select.append(
        h("option", {
          value: option,
          text: CATEGORY_LABELS[option] || option,
        })
      );
    }
    select.addEventListener("change", () => {
      const current = this._state(entityId);
      if (!isUsableControl(current)) return;
      this._call("select", "select_option", {
        entity_id: entityId,
        option: select.value,
      });
    });
    const wrap = h(
      "div",
      { class: "control-row" },
      h("span", { class: "control-label", text: label }),
      select
    );
    this._bind(() => {
      const current = this._state(entityId);
      const usable = isUsableControl(current);
      select.disabled = !usable;
      select.classList.toggle("unavailable", !usable);
      if (this._activeElement() !== select) {
        const currentValue = current?.state;
        if (options.includes(currentValue)) {
          select.value = currentValue;
        } else if (!current) {
          select.value = "";
        }
      }
    });
    return wrap;
  }

  _makeNumberControl(label, entityId, options = {}) {
    const min = options.min ?? 0;
    const max = options.max ?? 100;
    const step = options.step ?? 1;
    const unitText = options.unit || "";
    const input = h("input", {
      type: "number",
      class: "number-input",
      min,
      max,
      step,
      inputmode: "decimal",
      "aria-label": label,
    });
    const unit = h("span", { class: "unit", text: unitText });
    const caption = h("span", { class: "caption", text: options.caption || "" });
    input.addEventListener("change", () => {
      const current = this._state(entityId);
      if (!isUsableControl(current)) return;
      const num = toNumber(input.value);
      if (num === null || num < min || num > max) {
        const currentValue = toNumber(current.state);
        input.value = currentValue === null ? "" : String(currentValue);
        return;
      }
      this._call("number", "set_value", {
        entity_id: entityId,
        value: num,
      });
    });
    const wrap = h(
      "div",
      { class: "control-row" },
      h("span", { class: "control-label", text: label }),
      h("div", { class: "control-inline" }, input, unit),
      caption
    );
    this._bind(() => {
      const current = this._state(entityId);
      const usable = isUsableControl(current);
      input.disabled = !usable;
      input.classList.toggle("unavailable", !usable);
      if (this._activeElement() !== input) {
        if (!current) {
          input.value = "";
          input.placeholder = "Missing";
        } else if (current.state === "unavailable") {
          input.value = "";
          input.placeholder = "Unavailable";
        } else if (current.state === "unknown") {
          input.value = "";
          input.placeholder = "Unknown";
        } else {
          input.value = current.state;
          input.placeholder = "";
        }
      }
      const attrs = current?.attributes || {};
      if (options.caption) {
        let text = options.caption;
        if (attrs.explicitly_set === false) {
          text = `${options.caption} (default ${attrs.default_soc ?? 50}%)`;
        }
        caption.textContent = text;
      }
    });
    return wrap;
  }

  _createGraph() {
    const svg = createSvg("svg", {
      class: "sparkline",
      viewBox: "0 0 360 96",
      preserveAspectRatio: "none",
      role: "img",
      "aria-label": "24 hour power history graph",
    });
    const base = createSvg("line", {
      class: "spark-base",
      x1: "0",
      y1: "95",
      x2: "360",
      y2: "95",
    });
    const area = createSvg("path", { class: "spark-area", d: "" });
    const line = createSvg("path", { class: "spark-line", d: "" });
    svg.append(base, area, line);
    const status = h("div", { class: "graph-status", text: "Loading 24h history…" });
    const peak = h("span", { class: "graph-peak" });
    const meta = h(
      "div",
      { class: "graph-meta" },
      h("span", { text: "Power history (24h)" }),
      peak
    );
    const wrap = h("div", { class: "graph" }, svg, status, meta);
    return { wrap, svg, area, line, status, peak };
  }

  _updateSparkline(entityId, graph) {
    const state = this._state(entityId);
    const entry = this._history[entityId];
    const historyPoints = Array.isArray(entry?.points) ? entry.points : [];
    const now = Date.now();
    const start = now - HISTORY_WINDOW_MS;
    const live = stateNumber(state);
    const points = historyPoints
      .filter(
        (point) =>
          Number.isFinite(point.t) &&
          Number.isFinite(point.v) &&
          point.t >= start - 5 * 60 * 1000
      )
      .map((point) => ({ t: point.t, v: point.v }));
    if (live !== null) points.push({ t: now, v: live });
    points.sort((a, b) => a.t - b.t);

    graph.area.setAttribute("d", "");
    graph.line.setAttribute("d", "");
    graph.peak.textContent = "";

    if (points.length < 2) {
      let text = "Collecting 24h history…";
      if (!state) text = "Power sensor missing";
      else if (state.state === "unavailable") text = "Power sensor unavailable";
      else if (entry?.loading) text = "Loading 24h history…";
      else if (entry?.error) text = `History unavailable: ${entry.error}`;
      else if (!historyPoints.length) text = "No 24h history yet";
      graph.status.hidden = false;
      graph.status.textContent = text;
      graph.svg.setAttribute("aria-label", text);
      return;
    }

    graph.status.hidden = true;
    graph.status.textContent = "";

    let minValue = 0;
    let maxValue = 0;
    for (const point of points) {
      if (point.v < minValue) minValue = point.v;
      if (point.v > maxValue) maxValue = point.v;
    }
    if (maxValue === minValue) maxValue = minValue + 1;
    const top = 8;
    const bottom = 88;
    const left = 2;
    const right = 358;
    const spanX = now - start;
    const spanY = maxValue - minValue;
    const xFor = (t) =>
      left + Math.max(0, Math.min(1, (t - start) / spanX)) * (right - left);
    const yFor = (v) =>
      bottom - ((v - minValue) / spanY) * (bottom - top);

    const lineParts = [];
    const areaParts = [];
    let firstX = null;
    let lastX = null;
    for (let i = 0; i < points.length; i += 1) {
      const point = points[i];
      const x = xFor(point.t);
      const y = yFor(point.v);
      if (firstX === null) firstX = x;
      lastX = x;
      lineParts.push(`${i === 0 ? "M" : "L"} ${x.toFixed(2)} ${y.toFixed(2)}`);
    }
    areaParts.push(`M ${firstX.toFixed(2)} ${bottom}`);
    areaParts.push(`L ${lineParts[0].slice(2)}`);
    for (let i = 1; i < lineParts.length; i += 1) {
      areaParts.push(`L ${lineParts[i].slice(2)}`);
    }
    areaParts.push(`L ${lastX.toFixed(2)} ${bottom}`);
    areaParts.push("Z");

    graph.line.setAttribute("d", lineParts.join(" "));
    graph.area.setAttribute("d", areaParts.join(" "));
    const peakText = `Peak ${formatWatts(maxValue)}`;
    graph.peak.textContent = peakText;
    graph.svg.setAttribute(
      "aria-label",
      `24 hour power history, current ${stateDisplay(state, "W").text}, ${peakText}`
    );
  }

  _maybeLoadHistory(force = false) {
    if (!this._hass || typeof this._hass.callWS !== "function") return;
    const ids = this._powerEntityIds || [];
    if (!ids.length) return;
    const key = ids.join(",");
    const keyChanged = key !== this._historyEntityKey;
    if (keyChanged) {
      this._historyEntityKey = key;
      // Drop cached entries for sensors that disappeared, keep valid ones.
      for (const existing of Object.keys(this._history)) {
        if (!ids.includes(existing)) delete this._history[existing];
      }
    }
    const now = Date.now();
    const needsFresh = keyChanged || force || now - this._historyLastLoaded > HISTORY_REFRESH_MS;
    const missingData = ids.some((id) => !this._history[id]);
    if (!needsFresh && !missingData) return;
    if (this._historyInFlight) {
      if (force || keyChanged || missingData) this._historyPending = true;
      return;
    }
    this._loadHistory(ids);
  }

  async _loadHistory(ids) {
    this._historyInFlight = true;
    for (const id of ids) {
      const existing = this._history[id];
      this._history[id] = existing
        ? { ...existing, loading: true }
        : { points: [], loading: true, error: null, source: "loading" };
    }
    this._runBindings();

    const end = new Date();
    const start = new Date(end.getTime() - HISTORY_WINDOW_MS);
    const missing = new Set(ids);
    let statsError = null;
    let historyError = null;

    try {
      let stats = null;
      try {
        stats = await this._hass.callWS({
          type: "recorder/statistics_during_period",
          start_time: start.toISOString(),
          end_time: end.toISOString(),
          statistic_ids: ids,
          period: "5minute",
          types: ["mean", "max"],
        });
      } catch (err) {
        statsError = err?.message || String(err);
        console.warn("Lumin panel: statistics query failed:", err);
      }

      if (stats && typeof stats === "object") {
        for (const id of ids) {
          const rows = stats[id];
          if (!Array.isArray(rows)) continue;
          const points = [];
          for (const row of rows) {
            if (!row || typeof row !== "object") continue;
            const t = toNumber(row.start);
            let raw = row.mean;
            if (raw === null || raw === undefined) raw = row.max;
            if (raw === null || raw === undefined) raw = row.min;
            if (raw === null || raw === undefined) raw = row.state;
            const v = toNumber(raw);
            if (t !== null && v !== null) points.push({ t, v });
          }
          if (points.length) {
            points.sort((a, b) => a.t - b.t);
            this._history[id] = {
              points: downsamplePoints(points, HISTORY_MAX_POINTS),
              loading: false,
              error: null,
              source: "statistics",
            };
            missing.delete(id);
          }
        }
      }

      if (missing.size) {
        let historyResult = null;
        try {
          historyResult = await this._hass.callWS({
            type: "history/history_during_period",
            start_time: start.toISOString(),
            end_time: end.toISOString(),
            entity_ids: Array.from(missing),
            include_start_time_state: true,
            significant_changes_only: true,
            minimal_response: true,
            no_attributes: true,
          });
        } catch (err) {
          historyError = err?.message || String(err);
          console.warn("Lumin panel: history query failed:", err);
        }
        if (historyResult && typeof historyResult === "object") {
          for (const id of missing) {
            const rows = historyResult[id];
            const points = [];
            if (Array.isArray(rows)) {
              for (const row of rows) {
                if (!row || typeof row !== "object") continue;
                const rawState = row.s !== undefined ? row.s : row.state;
                const rawTime =
                  row.lu !== undefined
                    ? row.lu
                    : row.last_updated !== undefined
                      ? row.last_updated
                      : row.lc !== undefined
                        ? row.lc
                        : row.last_changed;
                let t = null;
                if (typeof rawTime === "number") t = rawTime;
                else if (typeof rawTime === "string") t = Date.parse(rawTime);
                const v = toNumber(rawState);
                if (Number.isFinite(t) && v !== null) points.push({ t, v });
              }
            }
            if (points.length) {
              points.sort((a, b) => a.t - b.t);
              this._history[id] = {
                points: downsamplePoints(points, HISTORY_MAX_POINTS),
                loading: false,
                error: null,
                source: "history",
              };
            } else {
              this._history[id] = {
                points: [],
                loading: false,
                error: historyError && statsError ? historyError : null,
                source: "empty",
              };
            }
          }
        } else {
          for (const id of missing) {
            this._history[id] = {
              ...(this._history[id] || { points: [] }),
              loading: false,
              error: historyError || statsError || null,
              source: "empty",
            };
          }
        }
      }
    } catch (err) {
      console.error("Lumin panel history load failed:", err);
      for (const id of ids) {
        const existing = this._history[id] || { points: [] };
        this._history[id] = {
          ...existing,
          loading: false,
          error: existing.points?.length ? null : err?.message || String(err),
          source: existing.source || "error",
        };
      }
    } finally {
      this._historyLastLoaded = Date.now();
      this._historyInFlight = false;
      if (this._connected) this._runBindings();
      if (this._historyPending) {
        this._historyPending = false;
        this._maybeLoadHistory(true);
      }
    }
  }
}

if (!customElements.get("lumin-panel")) {
  customElements.define("lumin-panel", LuminPanel);
}
