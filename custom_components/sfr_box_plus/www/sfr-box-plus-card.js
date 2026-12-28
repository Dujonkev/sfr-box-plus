/* SFR Box Plus : carte Lovelace (licence MIT). */
(() => {
/* Socle commun des cartes Django (Dujonkev) : rendu, entités, thème et langue. */
const esc = (v) =>
  String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const icon = (name) => `<ha-icon icon="mdi:${name}"></ha-icon>`;
const BAD = new Set(["unknown", "unavailable", "", undefined, null]);

class DjCard extends HTMLElement {
  /* À définir : static platform, anchor (translation_key repère), hero, texts ; body(). */
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._ids = {};
    this._sig = "";
    this.shadowRoot.addEventListener("click", (ev) => this._click(ev));
  }

  static getStubConfig() { return {}; }

  static getConfigForm() {
    return {
      schema: [
        { name: "title", selector: { text: {} } },
        { name: "device", selector: { device: { integration: this.platform } } },
      ],
    };
  }

  setConfig(config) {
    this._config = { ...(config || {}) };
    this._sig = "";
    if (this._hass) this._refresh();
  }

  getCardSize() { return 6; }
  getGridOptions() { return { columns: 12, min_columns: 6, rows: "auto" }; }

  set hass(hass) {
    const first = !this._hass || this._hass.entities !== hass.entities;
    this._hass = hass;
    if (first) this._map();
    this._refresh();
  }

  connectedCallback() {
    this._timer = setInterval(() => this._refresh(true), 30000);
  }
  disconnectedCallback() { clearInterval(this._timer); }

  get fr() { return (this._hass?.language || "fr").toLowerCase().startsWith("fr"); }
  t(key) { const x = this.constructor.texts[key]; return x ? x[this.fr ? 0 : 1] : key; }

  /* Entités retrouvées par leur rôle (translation_key) : renommer une entité ne casse rien. */
  _map() {
    const { platform, anchor, wide } = this.constructor;
    const all = Object.values(this._hass.entities || {}).filter((e) => e.platform === platform);
    const device = this._config.device || all.find((e) => e.translation_key === anchor)?.device_id;
    this._device = device;
    this._ids = {};
    this._all = wide ? all : all.filter((e) => e.device_id === device);
    for (const e of this._all) {
      const key = `${e.entity_id.split(".")[0]}.${e.translation_key}`;
      if (!(key in this._ids)) this._ids[key] = e.entity_id;
    }
  }

  id(key) { return this._ids[key]; }
  st(key) { return this._hass.states[this._ids[key]]; }
  ok(key) { const s = this.st(key); return s && !BAD.has(s.state) ? s : null; }
  val(key) { return this.ok(key)?.state ?? null; }
  num(key) { const v = parseFloat(this.val(key)); return Number.isFinite(v) ? v : null; }
  on(key) { return this.val(key) === "on"; }
  attr(key, name) { return this.st(key)?.attributes?.[name]; }
  /* État affiché comme dans Home Assistant : traduit, avec unité. */
  show(key) {
    const s = this.ok(key);
    if (!s) return "—";
    return this._hass.formatEntityState ? this._hass.formatEntityState(s) : `${s.state} ${s.attributes.unit_of_measurement || ""}`.trim();
  }
  fmt(n, digits = 0) {
    return n == null ? "—" : Number(n).toLocaleString(this.fr ? "fr-FR" : "en-GB", { maximumFractionDigits: digits });
  }
  minutes(m) {
    if (m == null) return "—";
    m = Math.round(m);
    return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}`;
  }
  ago(iso) {
    const ms = Date.now() - Date.parse(iso);
    if (!Number.isFinite(ms)) return "—";
    const m = Math.max(0, Math.round(ms / 60000));
    const txt = m < 1 ? null : m < 60 ? `${m} min` : m < 1440 ? `${Math.floor(m / 60)} h` : `${Math.floor(m / 1440)} ${this.fr ? "j" : "d"}`;
    if (!txt) return this.fr ? "à l'instant" : "just now";
    return this.fr ? `il y a ${txt}` : `${txt} ago`;
  }
  time(iso) { return new Date(iso).toLocaleTimeString(this.fr ? "fr-FR" : "en-GB", { hour: "2-digit", minute: "2-digit" }); }
  day(iso) {
    const d = new Date(iso), days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(iso).setHours(0, 0, 0, 0)) / 864e5);
    if (days === 0) return this.fr ? "Aujourd'hui" : "Today";
    if (days === 1) return this.fr ? "Hier" : "Yesterday";
    return d.toLocaleDateString(this.fr ? "fr-FR" : "en-GB", { weekday: "short", day: "numeric", month: "short" });
  }

  call(domain, service, data, target) {
    return this._hass.callService(domain, service, data || {}, target).catch((err) => this.toast(err?.message || String(err)));
  }
  toast(message) {
    this.dispatchEvent(new CustomEvent("hass-notification", { bubbles: true, composed: true, detail: { message } }));
  }
  more(entityId) {
    if (entityId) this.dispatchEvent(new CustomEvent("hass-more-info", { bubbles: true, composed: true, detail: { entityId } }));
  }

  _click(ev) {
    const el = ev.composedPath().find((n) => n.dataset && (n.dataset.act || n.dataset.more));
    if (!el || el.disabled) return;
    if (el.dataset.more) return this.more(el.dataset.more);
    this.act(el.dataset.act, el.dataset.arg, el);
  }
  act() {}

  /* Confirmation en deux appuis pour les gestes sensibles. */
  confirm(key) {
    if (this._confirm === key) { this._confirm = null; clearTimeout(this._confirmTimer); return true; }
    this._confirm = key;
    clearTimeout(this._confirmTimer);
    this._confirmTimer = setTimeout(() => { this._confirm = null; this._refresh(true); }, 4000);
    this._refresh(true);
    return false;
  }

  _refresh(force) {
    if (!this._hass) return;
    const sig = this._all?.map((e) => { const s = this._hass.states[e.entity_id]; return s ? s.state + s.last_updated : ""; }).join("|") + this._hass.language;
    if (!force && sig === this._sig) return;
    this._sig = sig;
    // Une saisie en cours survit au nouveau rendu.
    const active = this.shadowRoot.activeElement;
    const inputs = [...this.shadowRoot.querySelectorAll("input[id]")].map((i) => [i.id, i.value, i === active, i.selectionStart]);
    const missing = !this._all?.length;
    const [a, b] = this.constructor.hero;
    this.shadowRoot.innerHTML = `<style>${BASE_CSS}${this.constructor.css || ""}</style>
      <ha-card style="--a:${a};--b:${b}">${missing ? `<div class="empty">${esc(this.t("missing"))}</div>` : this.body()}</ha-card>`;
    for (const [id, value, focus, pos] of inputs) {
      const el = this.shadowRoot.getElementById(id);
      if (!el) continue;
      el.value = value;
      if (focus) { el.focus(); try { el.setSelectionRange(pos, pos); } catch { /* champ sans sélection */ } }
    }
    this.after?.();
  }

  /* Morceaux réutilisés. */
  tile(ic, value, label, key, tone = "") {
    // Espace sécable avant l'unité : « 13,1 / Mbit/s » plutôt que « 13,1 Mbi / t/s ».
    value = String(value).replace(/[\u00a0\u202f](?=\D+$)/, " ");
    const id = key && this.id(key);
    return `<${id ? `button data-more="${esc(id)}"` : "div"} class="tile ${tone}">${icon(ic)}<b>${esc(value)}</b><small>${esc(label)}</small></${id ? "button" : "div"}>`;
  }
  btn(act, ic, label, cls = "", arg = "") {
    return `<button class="btn ${cls}" data-act="${act}" data-arg="${esc(arg)}">${ic ? icon(ic) : ""}<span>${esc(label)}</span></button>`;
  }
  bar(pct, tone = "") {
    return `<div class="bar ${tone}"><i style="width:${Math.max(0, Math.min(100, pct || 0))}%"></i></div>`;
  }
}

const BASE_CSS = `
:host{display:block}*{box-sizing:border-box}
ha-card{container-type:inline-size;--ic:color-mix(in srgb,var(--a) 72%,var(--primary-text-color));overflow:hidden;padding:0;color:var(--primary-text-color)}
button{font:inherit;color:inherit;border:0;background:none;padding:0;margin:0;cursor:pointer;text-align:inherit}
button:focus-visible,input:focus-visible{outline:2px solid var(--primary-color);outline-offset:2px}
button:disabled{opacity:.45;cursor:default}
ha-icon{--mdc-icon-size:20px;display:inline-flex;flex:none}
.hero{padding:18px;color:#fff;background:linear-gradient(135deg,var(--a),var(--b));display:flex;flex-direction:column;gap:14px}
.top{display:flex;align-items:center;gap:12px}.grow{flex:1;min-width:0}
.name{font-size:20px;font-weight:700;line-height:1.2;overflow-wrap:break-word}
.sub{font-size:13.5px;opacity:.9;margin-top:2px}
.big{flex:none;white-space:nowrap;font-size:44px;font-weight:750;line-height:1;font-variant-numeric:tabular-nums;letter-spacing:-.02em}
.pill{display:inline-flex;align-items:center;gap:6px;padding:6px 11px;border-radius:99px;background:rgba(255,255,255,.2);font-size:13px;font-weight:600;white-space:nowrap}
.pill ha-icon{--mdc-icon-size:16px}
.row{display:flex;gap:10px;align-items:center}
.in{padding:16px;display:flex;flex-direction:column;gap:12px}
.h{display:flex;justify-content:space-between;align-items:center;font-size:15px;font-weight:700;margin-top:4px}
.h small{font-weight:500;font-size:13px;color:var(--secondary-text-color)}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(96px,1fr));gap:8px}
.tile{display:flex;flex-direction:column;gap:3px;padding:12px;border-radius:16px;background:var(--secondary-background-color,rgba(127,127,127,.1));min-width:0}
.tile ha-icon{color:var(--ic);margin-bottom:4px}.tile b{font-size:17px;font-weight:700;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
.tile small{font-size:12.5px;color:var(--secondary-text-color);line-height:1.25}
.tile.warn ha-icon{color:var(--warning-color,#c77700)}.tile.bad ha-icon{color:var(--error-color,#d33)}.tile.good ha-icon{color:var(--success-color,#2e9d57)}
.btns{display:flex;gap:8px;flex-wrap:wrap}
.btn{flex:1 1 0;min-width:88px;min-height:46px;display:flex;align-items:center;justify-content:center;gap:8px;padding:8px 12px;border-radius:14px;font-size:14.5px;font-weight:650;background:var(--secondary-background-color,rgba(127,127,127,.12));transition:transform .1s}
.btn:active{transform:scale(.97)}
.btn.main{background:var(--a);color:#fff}.btn.hot{background:var(--error-color,#d33);color:#fff}
.hero .btn{background:rgba(255,255,255,.2);color:#fff}.hero .btn.main{background:#fff;color:var(--b)}.hero .btn.on{background:#fff;color:var(--b)}
.bar{height:9px;border-radius:9px;background:var(--divider-color,rgba(127,127,127,.25));overflow:hidden}
.bar i{display:block;height:100%;border-radius:9px;background:var(--a);transition:width .4s}.bar.good i{background:var(--success-color,#2e9d57)}.bar.warn i{background:var(--warning-color,#c77700)}
.hero .bar{background:rgba(255,255,255,.28)}.hero .bar i{background:#fff}
.list{display:flex;flex-direction:column}
.item{display:flex;align-items:center;gap:12px;padding:10px 0;width:100%}.item+.item{border-top:1px solid var(--divider-color,rgba(127,127,127,.2))}
.item .ic{width:36px;height:36px;border-radius:12px;display:grid;place-items:center;background:var(--secondary-background-color,rgba(127,127,127,.12));color:var(--ic)}
.item b{display:block;font-size:14.5px;font-weight:650;overflow:hidden;text-overflow:ellipsis}.item small{display:block;font-size:13px;color:var(--secondary-text-color)}
.item .end{margin-left:auto;font-size:13.5px;font-weight:600;white-space:nowrap;font-variant-numeric:tabular-nums}
.note{display:flex;gap:10px;align-items:center;padding:11px 13px;border-radius:14px;font-size:14px;background:color-mix(in srgb,var(--warning-color,#c77700) 18%,transparent)}
.note.bad{background:color-mix(in srgb,var(--error-color,#d33) 16%,transparent)}
.empty{padding:28px 18px;text-align:center;color:var(--secondary-text-color);font-size:14.5px}
input[type=text]{flex:1;min-width:0;height:46px;padding:0 14px;border-radius:14px;border:1px solid var(--divider-color,rgba(127,127,127,.35));background:var(--card-background-color,#fff);color:var(--primary-text-color);font:inherit;font-size:16px}
@container (max-width:340px){.hero{padding:14px;gap:10px}.big{font-size:34px}.in{padding:12px;gap:10px}.tiles{grid-template-columns:repeat(2,minmax(0,1fr))}.btn{min-width:0;font-size:13.5px;padding:8px}}
@media (prefers-reduced-motion:reduce){*{transition:none!important;animation:none!important}}
`;

const register = (type, cls, name, description, repo) => {
  if (!customElements.get(type)) customElements.define(type, cls);
  window.customCards = window.customCards || [];
  if (!window.customCards.some((c) => c.type === type)) {
    window.customCards.push({ type, name, description, preview: true, documentationURL: `https://github.com/Dujonkev/${repo}` });
  }
};

class SfrBoxPlusCard extends DjCard {
  static platform = "sfr_box_plus";
  static anchor = "internet";
  static hero = ["#c8102e", "#7a1fa2"];
  static texts = {
    missing: ["Aucune box SFR trouvée.", "No SFR box found."], up: ["Internet fonctionne", "Internet is up"], down: ["Coupure internet", "Internet is down"], since: ["depuis", "for"],
    avail: ["de disponibilité sur 7 jours", "available over 7 days"], devices: ["Appareils connectés", "Connected devices"], today: ["coupures aujourd'hui", "outages today"], down_rate: ["en réception", "download"], up_rate: ["en envoi", "upload"], temp: ["température", "temperature"], ip: ["adresse IP", "IP address"],
    last: ["Dernières coupures", "Latest outages"], none: ["Aucune coupure depuis le début du suivi.", "No outage since tracking started."], ongoing: ["en cours", "ongoing"], unknown: ["durée inconnue", "unknown duration"],
    wifiOn: ["Wi-Fi allumé", "Wi-Fi on"], wifiOff: ["Wi-Fi éteint", "Wi-Fi off"], sure: ["Couper le Wi-Fi ?", "Turn Wi-Fi off?"],
    health: ["santé réseau", "network health"], cgnat: ["CGNAT détecté sur l'IPv4 WAN (accès entrant limité).", "CGNAT detected on WAN IPv4 (inbound access limited)."],
    inCall: ["Appel en cours", "Call active"], ledsOn: ["LEDs allumées", "LEDs on"], ledsOff: ["LEDs éteintes", "LEDs off"], wps: ["WPS", "WPS"], wpsSent: ["Appairage WPS lancé", "WPS pairing started"],
  };
  static css = `.split{display:flex;height:14px;border-radius:9px;overflow:hidden;gap:2px;background:var(--divider-color)}.split i{display:block}.legend{display:flex;flex-wrap:wrap;gap:6px 16px;font-size:13.5px}.legend span::before{content:"";display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:6px;background:var(--c)}`;

  body() {
    const up = this.on("binary_sensor.internet"), known = !!this.ok("binary_sensor.internet");
    const since = this.val("sensor.wan_connected_since"), avail = this.num("sensor.availability");
    const kinds = [["Wi-Fi 5 GHz", this.num("sensor.wifi_5_devices"), "#7a1fa2"], ["Wi-Fi 2,4 GHz", this.num("sensor.wifi_2_4_devices"), "#e8590c"], ["Ethernet", this.num("sensor.ethernet_devices"), "#1c7ed6"]];
    const total = this.num("sensor.connected_devices"), outs = this.attr("sensor.availability", "outages");
    const wifi = this.st("switch.wifi"), leds = this.st("switch.leds"), wps = this.st("button.wps"), temp = this.ok("sensor.temperature"), today = this.num("sensor.outages_today");
    const health = this.num("sensor.network_health"), cgnat = this.on("binary_sensor.cgnat"), inCall = this.on("binary_sensor.voip_in_call");
    const hasActions = (wifi && !BAD.has(wifi.state)) || (leds && !BAD.has(leds.state)) || (wps && wps.state !== "unavailable");
    return `<div class="hero" ${known && !up ? 'style="background:linear-gradient(135deg,#3b3f46,#15171a)"' : ""}><div class="top"><ha-icon icon="mdi:${up ? "web-check" : "web-off"}" style="--mdc-icon-size:40px"></ha-icon>
        <div class="grow"><div class="name">${esc(this._config.title || (known ? this.t(up ? "up" : "down") : "SFR Box"))}</div><div class="sub">${up && since ? `${esc(this.t("since"))} ${esc(this._span(since))}` : ""}</div></div>
        ${inCall ? `<span class="pill">${icon("phone-in-talk")}${esc(this.t("inCall"))}</span>` : ""}
        ${this.ok("sensor.net_infra") ? `<span class="pill">${esc(this.show("sensor.net_infra"))}</span>` : ""}</div>
        ${avail != null ? `<div class="row" style="align-items:baseline"><span class="big">${this.fmt(avail, 2)} %</span><span class="sub">${esc(this.t("avail"))}</span></div>` : ""}</div>
      <div class="in">
        ${cgnat ? `<div class="note">${icon("alert-circle-outline")}<span>${esc(this.t("cgnat"))}</span></div>` : ""}
        ${total != null ? `<div class="h"><span>${esc(this.t("devices"))}</span><small>${this.fmt(total)}</small></div>
        <div class="split">${kinds.filter(([, n]) => n > 0).map(([, n, c]) => `<i style="flex:${n};background:${c}"></i>`).join("")}</div>
        <div class="legend">${kinds.filter(([, n]) => n != null).map(([l, n, c]) => `<span style="--c:${c}">${esc(l)} : ${this.fmt(n)}</span>`).join("")}</div>` : ""}
        <div class="tiles">${health != null ? this.tile("heart-pulse", `${this.fmt(health)} %`, this.t("health"), "sensor.network_health", health >= 85 ? "good" : health >= 60 ? "warn" : "bad") : ""}
          ${today != null ? this.tile("lan-disconnect", this.fmt(today), this.t("today"), "sensor.outages_today", today > 0 ? "warn" : "good") : ""}
          ${this.ok("sensor.download_rate") ? this.tile("download-network", this.show("sensor.download_rate"), this.t("down_rate"), "sensor.download_rate") : ""}
          ${this.ok("sensor.upload_rate") ? this.tile("upload-network", this.show("sensor.upload_rate"), this.t("up_rate"), "sensor.upload_rate") : ""}
          ${temp ? this.tile("thermometer", this.show("sensor.temperature"), this.t("temp"), "sensor.temperature") : ""}
          ${this.ok("sensor.wan_ip") && this._config.show_ip ? this.tile("ip-network", this.val("sensor.wan_ip"), this.t("ip"), "sensor.wan_ip") : ""}</div>
        ${Array.isArray(outs) ? `<div class="h"><span>${esc(this.t("last"))}</span></div>${outs.length ? `<div class="list">${outs.slice(0, 4).map((o) => `<div class="item"><span class="ic">${icon("lan-disconnect")}</span><span><b>${esc(this.day(o.start))}</b><small>${esc(this.time(o.start))}</small></span><span class="end">${esc(o.ongoing ? this.t("ongoing") : o.duration == null ? this.t("unknown") : o.duration < 60 ? `${Math.round(o.duration)} s` : this.minutes(o.duration / 60))}</span></div>`).join("")}</div>` : `<div style="font-size:14px;color:var(--secondary-text-color)">${esc(this.t("none"))}</div>`}` : ""}
        ${hasActions ? `<div class="btns">${wifi && !BAD.has(wifi.state) ? this.btn("wifi", wifi.state === "on" ? "wifi" : "wifi-off", this._confirm === "wifi" ? this.t("sure") : this.t(wifi.state === "on" ? "wifiOn" : "wifiOff"), this._confirm === "wifi" ? "hot" : "") : ""}${leds && !BAD.has(leds.state) ? this.btn("leds", leds.state === "on" ? "led-on" : "led-off", this.t(leds.state === "on" ? "ledsOn" : "ledsOff")) : ""}${wps && wps.state !== "unavailable" ? this.btn("wps", "wifi-sync", this.t("wps")) : ""}</div>` : ""}
      </div>`;
  }
  _span(iso) { const m = Math.max(0, (Date.now() - Date.parse(iso)) / 60000); return m < 1440 ? this.minutes(m) : `${Math.floor(m / 1440)} ${this.fr ? "jours" : "days"}`; }
  act(what) {
    // Couper le Wi-Fi peut couper le téléphone qui affiche la carte : deux appuis.
    if (what === "wifi" && (!this.on("switch.wifi") || this.confirm("wifi"))) { this.call("switch", "toggle", {}, { entity_id: this.id("switch.wifi") }); this._refresh(true); }
    else if (what === "leds") { this.call("switch", "toggle", {}, { entity_id: this.id("switch.leds") }); }
    else if (what === "wps") { this.call("button", "press", {}, { entity_id: this.id("button.wps") }).then(() => this.toast(this.t("wpsSent"))); }
  }
  static getConfigForm() { const f = super.getConfigForm(); f.schema.push({ name: "show_ip", selector: { boolean: {} } }); return f; }
}
register("sfr-box-plus-card", SfrBoxPlusCard, "SFR Box Plus", "État d'internet, disponibilité, appareils et coupures.", "sfr-box-plus");
})();
