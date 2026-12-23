/* Aus Housing Terminal — browser UI.
   Plain JavaScript, no build step. Data comes from the local JSON API in server.py.
   Text from the API is always inserted with textContent, never as HTML. */
"use strict";

(() => {
  // ------------------------------------------------------------------ constants

  const PHASES = ["Rising", "Top forming", "Falling", "Bottom forming"];
  const PHASE_CLS = { "Rising": "c-rising", "Top forming": "c-top", "Falling": "c-falling", "Bottom forming": "c-bottom", "n/a": "c-na" };
  const GROUP_ORDER = { Capital: 0, Aggregate: 1, Regional: 2 };
  const GROUP_LABEL = { Capital: "Capital cities", Aggregate: "Combined indices", Regional: "Rest of state" };
  const TYPES = ["dwellings", "houses", "units"];
  const TYPE_LABEL = { dwellings: "Dwellings", houses: "Houses", units: "Units" };
  const TYPE_CLS = { dwellings: "c-dwellings", houses: "c-houses", units: "c-units" };
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const MINUS = "−";
  const NS = "http://www.w3.org/2000/svg";

  const S = {
    status: null,
    analysis: {},
    replay: {},
    valuation: null,
    prices: null,
    dataKey: null,
    pollTimer: null,
    wasRunning: false,
  };

  // ------------------------------------------------------------------ DOM helpers

  function append(el, kids) {
    for (const kid of kids.flat(Infinity)) {
      if (kid === null || kid === undefined || kid === false) continue;
      el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
    }
    return el;
  }

  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "text") el.textContent = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? "" : String(v));
    }
    return append(el, kids);
  }

  function s(tag, attrs, ...kids) {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "text") el.textContent = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, String(v));
    }
    return append(el, kids);
  }

  const $ = (sel, root = document) => root.querySelector(sel);

  // ------------------------------------------------------------------ formatting

  function signed(v, places = 2, suffix = "") {
    if (v === null || v === undefined) return "—";
    const sign = v > 0 ? "+" : v < 0 ? MINUS : "";
    return sign + Math.abs(v).toFixed(places) + suffix;
  }
  function plain(v, places = 1, suffix = "") {
    return v === null || v === undefined ? "—" : v.toFixed(places) + suffix;
  }
  function money(v) {
    if (v === null || v === undefined) return "—";
    if (Math.abs(v) >= 1e6) return "$" + (v / 1e6).toFixed(2) + "M";
    return "$" + Math.round(v / 1000).toLocaleString("en-AU") + "k";
  }
  function moneyAxis(v) {
    if (Math.abs(v) >= 1e6) return "$" + +(v / 1e6).toFixed(2) + "M";
    return "$" + Math.round(v / 1000) + "k";
  }
  function axisSigned(v) {
    if (v === 0) return "0";
    return (v > 0 ? "+" : MINUS) + +Math.abs(v).toFixed(4);
  }
  function monthLong(label) {
    if (!label) return "—";
    return MONTHS[+label.slice(5, 7) - 1] + " " + label.slice(0, 4);
  }
  function monthShort(label) {
    return MONTHS[+label.slice(5, 7) - 1] + " " + label.slice(2, 4);
  }
  function quarter(label) {
    if (!label) return "—";
    return ["Mar", "Jun", "Sep", "Dec"][Math.floor((+label.slice(5, 7) - 1) / 3)] + " qtr " + label.slice(0, 4);
  }
  function dayLong(label) {
    if (!label) return "—";
    return +label.slice(8, 10) + " " + MONTHS[+label.slice(5, 7) - 1] + " " + label.slice(0, 4);
  }
  // When a rent or vacancy figure is from: SQM Research's are weekly (rents) or monthly (vacancy), rental reviews quarterly.
  function rentWhen(label, src) { return src === "sqm" ? "Week ending " + dayLong(label) : quarter(label); }
  function vacancyWhen(label, src) { return src === "sqm" ? monthLong(label) : quarter(label); }
  function monthBefore(label) {
    let y = +label.slice(0, 4), m = +label.slice(5, 7) - 1;
    if (m === 0) { y -= 1; m = 12; }
    return y + "-" + String(m).padStart(2, "0");
  }
  function when(iso) {
    if (!iso) return "never";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    const diff = (Date.now() - d.getTime()) / 1000;
    const abs = Math.abs(diff);
    let rel;
    if (abs < 60) rel = "just now";
    else if (abs < 3600) rel = Math.round(abs / 60) + " min";
    else if (abs < 86400) rel = Math.round(abs / 3600) + " h";
    else rel = Math.round(abs / 86400) + " days";
    if (rel !== "just now") rel = diff >= 0 ? rel + " ago" : "in " + rel;
    return d.toLocaleString("en-AU", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }) + " (" + rel + ")";
  }
  function dir(v, invert = false) {
    if (v === null || v === undefined || v === 0) return v === null || v === undefined ? "muted" : "";
    return (v > 0) !== invert ? "up" : "down";
  }
  function phaseEl(phase, big = false) {
    return h("span", { class: "phase ph-" + String(phase).replace(/ /g, "-") + (big ? " big" : ""), text: phase });
  }
  function regionName(code) {
    const r = (S.status?.regions || []).find((x) => x.code === code);
    return r ? r.name : code;
  }
  function regionGroup(code) {
    const r = (S.status?.regions || []).find((x) => x.code === code);
    return r ? r.group : "Regional";
  }

  // ------------------------------------------------------------------ API

  async function api(path, options) {
    const res = await fetch(path, options);
    let body = null;
    try { body = await res.json(); } catch (e) { /* non-JSON error page */ }
    if (!res.ok) throw new Error((body && body.error) || res.status + " " + res.statusText);
    return body;
  }

  async function ensure(keys) {
    const jobs = [];
    for (const key of keys) {
      if (key.startsWith("analysis:")) {
        const type = key.slice(9);
        if (!S.analysis[type]) jobs.push(api("/api/analysis?type=" + type).then((d) => { S.analysis[type] = d; }));
      } else if (key.startsWith("replay:")) {
        const type = key.slice(7);
        const cache = S.replay;
        if (!cache[type]) jobs.push(api("/api/replay?type=" + type).then((d) => { cache[type] = d; }));
      } else if (key === "valuation" && !S.valuation) {
        jobs.push(api("/api/valuation").then((d) => { S.valuation = d; }));
      } else if (key === "prices" && !S.prices) {
        jobs.push(api("/api/prices").then((d) => { S.prices = d; }));
      }
    }
    await Promise.all(jobs);
  }

  function dataKey(status) {
    const d = status.data;
    const sqm = [d.sqm.rents, d.sqm.vacancy].map((x) => (x ? x.as_at + ":" + x.regions.join(",") : "-")).join("/");
    return [d.loaded_from, d.latest, d.releases.length, d.rents.length, d.releases.map((r) => r.as_at + ":" + r.published).join(","), sqm].join("|");
  }

  // ------------------------------------------------------------------ routing

  function route() {
    const raw = location.hash.replace(/^#\/?/, "");
    const [path, query] = raw.split("?");
    const parts = (path || "overview").split("/");
    const params = new URLSearchParams(query || "");
    const view = ["overview", "city", "map", "valuation", "replay", "data"].includes(parts[0]) ? parts[0] : "overview";
    let type = params.get("type");
    if (!TYPES.includes(type)) type = "dwellings";
    let region = (parts[1] || params.get("region") || "").toUpperCase() || null;
    return { view, type, region, all: params.get("all") === "1" };
  }

  function go(patch) {
    const r = { ...route(), ...patch };
    const params = new URLSearchParams();
    if (r.type && r.type !== "dwellings" && ["overview", "city", "map", "replay"].includes(r.view)) params.set("type", r.type);
    let path = r.view;
    if (r.view === "city") path += "/" + (r.region || "SYD");
    if (r.view === "replay" && r.all) params.set("all", "1");
    if (["map", "replay"].includes(r.view) && r.region) params.set("region", r.region);
    const q = params.toString();
    location.hash = "#/" + path + (q ? "?" + q : "");
  }

  // ------------------------------------------------------------------ theme

  const THEMES = ["auto", "light", "dark"];
  function storedTheme() {
    try { return localStorage.getItem("aht-theme") || "auto"; } catch (e) { return "auto"; }
  }
  function applyTheme(theme) {
    if (theme === "auto") document.documentElement.removeAttribute("data-theme");
    else document.documentElement.setAttribute("data-theme", theme);
    const btn = $("#theme-toggle");
    const icons = {
      auto: [s("circle", { cx: 12, cy: 12, r: 8 }), s("path", { d: "M12 4a8 8 0 0 0 0 16z", fill: "currentColor" })],
      light: [s("circle", { cx: 12, cy: 12, r: 4 }), s("path", { d: "M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" })],
      dark: [s("path", { d: "M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z" })],
    };
    btn.replaceChildren(s("svg", { viewBox: "0 0 24 24", "aria-hidden": "true" }, icons[theme]));
    btn.setAttribute("aria-label", "Colour theme: " + theme + ". Click to change.");
    btn.title = "Theme: " + theme;
  }
  function initTheme() {
    applyTheme(storedTheme());
    $("#theme-toggle").addEventListener("click", () => {
      const next = THEMES[(THEMES.indexOf(storedTheme()) + 1) % THEMES.length];
      try { localStorage.setItem("aht-theme", next); } catch (e) { /* private window */ }
      applyTheme(next);
    });
  }

  // ------------------------------------------------------------------ tooltip

  const tip = () => $("#tooltip");
  function showTip(clientX, clientY, title, rows) {
    const el = tip();
    el.replaceChildren(h("div", { class: "tt-title", text: title }));
    for (const row of rows) {
      el.append(h("div", { class: "tt-row" },
        h("span", { class: "tt-key" }, row.cls ? h("i", { class: row.cls }) : null, row.key),
        h("span", { class: "tt-value", text: row.value })));
    }
    el.hidden = false;
    const w = el.offsetWidth, ht = el.offsetHeight;
    let x = clientX + 14, y = clientY - ht / 2;
    if (x + w > window.innerWidth - 8) x = clientX - w - 14;
    x = Math.max(8, x);
    y = Math.max(8, Math.min(window.innerHeight - ht - 8, y));
    el.style.left = x + "px";
    el.style.top = y + "px";
  }
  function hideTip() { tip().hidden = true; }

  // ------------------------------------------------------------------ chart plumbing

  const drawers = new WeakMap();
  const resizer = new ResizeObserver((entries) => {
    for (const entry of entries) {
      const el = entry.target;
      const width = Math.round(entry.contentRect.width);
      if (width > 0 && width !== el._width) {
        el._width = width;
        drawers.get(el)?.(width);
      }
    }
  });
  function responsive(build, cls = "chart") {
    const wrap = h("div", { class: cls });
    drawers.set(wrap, (width) => wrap.replaceChildren(build(width)));
    resizer.observe(wrap);
    return wrap;
  }

  function niceStep(range, count) {
    const raw = range / Math.max(1, count);
    const mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const norm = raw / mag;
    return (norm < 1.5 ? 1 : norm < 3 ? 2 : norm < 7 ? 5 : 10) * mag;
  }
  function niceDomain(values, { zero = true, count = 4 } = {}) {
    const vals = values.filter((v) => v !== null && v !== undefined && Number.isFinite(v));
    let lo = vals.length ? Math.min(...vals) : 0;
    let hi = vals.length ? Math.max(...vals) : 1;
    if (zero) { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
    if (hi - lo < 1e-9) { const pad = Math.abs(hi) * 0.1 || 1; lo -= pad; hi += pad; }
    const step = niceStep(hi - lo, count);
    lo = Math.floor(lo / step - 1e-9) * step;
    hi = Math.ceil(hi / step + 1e-9) * step;
    const ticks = [];
    for (let v = lo; v <= hi + step / 2; v += step) ticks.push(+v.toFixed(10));
    return { lo, hi, ticks };
  }

  function barPath(x, w, y0, y1, r) {
    const height = Math.abs(y1 - y0);
    if (height < 0.5) return "M" + x + "," + y0 + "h" + w + "v0.5h" + -w + "z";
    r = Math.min(r, w / 2, height);
    if (y1 < y0) {
      return `M${x},${y0}V${y1 + r}Q${x},${y1} ${x + r},${y1}H${x + w - r}Q${x + w},${y1} ${x + w},${y1 + r}V${y0}Z`;
    }
    return `M${x},${y0}V${y1 - r}Q${x},${y1} ${x + r},${y1}H${x + w - r}Q${x + w},${y1} ${x + w},${y1 - r}V${y0}Z`;
  }

  function linePath(points) {
    let d = "", pen = false;
    for (const p of points) {
      if (!p) { pen = false; continue; }
      d += (pen ? "L" : "M") + p[0].toFixed(1) + "," + p[1].toFixed(1);
      pen = true;
    }
    return d;
  }

  /* A chart over months (or weekly dates). spec: { months, height, series: [{kind: bars|line|ticks|phaseLine, name,
     values, cls (string or per-point array), phases, fmt}], guides: [{y, cls}], markers: [{i, y, shape, cls, label}],
     yFormat, include, ticks, zeroLine, tooltip(i) -> {title, rows}, label, period ("Month" or "Week": the table's
     first column), long (formats one label for the tooltip and the table; monthLong by default) } */
  function timeChart(spec) {
    return responsive((width) => drawTime(spec, width));
  }

  function drawTime(spec, width) {
    const n = spec.months.length;
    const H = spec.height || 200;
    const fmtY = spec.yFormat || axisSigned;
    const values = [];
    for (const se of spec.series) for (const v of se.values) if (v !== null && v !== undefined) values.push(v);
    for (const v of spec.include || []) values.push(v);
    const dom = niceDomain(values, { zero: spec.zeroLine !== false, count: spec.tickCount || 4 });
    if (spec.ticks) dom.ticks = spec.ticks.filter((t) => t >= dom.lo && t <= dom.hi);
    const labelW = Math.max(...dom.ticks.map((t) => fmtY(t).length)) * 6.4 + 10;
    const m = { l: Math.max(28, labelW), r: 8, t: 10, b: 24 };
    const pw = Math.max(40, width - m.l - m.r), ph = H - m.t - m.b;
    const bw = pw / Math.max(1, n);
    // Warning triangles sit 12px off their point, so keep the data that far inside the plot.
    const inset = (spec.markers || []).some((mk) => mk.shape !== "dot") ? 16 : 0;
    const X = (i) => m.l + (i + 0.5) * bw;
    const Y = (v) => m.t + inset + ((dom.hi - v) / (dom.hi - dom.lo)) * (ph - 2 * inset);
    const crisp = (y) => Math.round(y) + 0.5;
    const svg = s("svg", { viewBox: `0 0 ${width} ${H}`, height: H, role: "img", tabindex: 0,
      "aria-label": (spec.label || "Chart") + ". Use the arrow keys to read each month." });

    const grid = s("g", { class: "axis" });
    for (const t of dom.ticks) {
      grid.append(s("line", { class: "gridline", x1: m.l, x2: width - m.r, y1: crisp(Y(t)), y2: crisp(Y(t)) }));
      grid.append(s("text", { class: "tick-label", x: m.l - 8, y: Y(t) + 4, "text-anchor": "end", text: fmtY(t) }));
    }
    const step = Math.max(1, Math.ceil(54 / bw));
    for (let i = 0; i < n; i++) {
      if ((n - 1 - i) % step === 0) {
        grid.append(s("text", { class: "tick-label", x: X(i), y: H - 6, "text-anchor": "middle", text: monthShort(spec.months[i]) }));
      }
    }
    svg.append(grid);
    if (spec.zeroLine !== false && dom.lo <= 0 && dom.hi >= 0) {
      svg.append(s("line", { class: "baseline", x1: m.l, x2: width - m.r, y1: crisp(Y(0)), y2: crisp(Y(0)) }));
    }
    for (const g of spec.guides || []) {
      if (g.y >= dom.lo && g.y <= dom.hi) svg.append(s("line", { class: g.cls || "guide", x1: m.l, x2: width - m.r, y1: Y(g.y), y2: Y(g.y) }));
    }

    const barW = Math.max(1, Math.min(24, bw * 0.7));
    const y0 = Y(Math.max(dom.lo, Math.min(dom.hi, 0)));
    const clsAt = (se, i) => (Array.isArray(se.cls) ? se.cls[i] : se.cls) || "c-ink";
    for (const se of spec.series) {
      if (se.kind === "bars") {
        const g = s("g");
        se.values.forEach((v, i) => {
          if (v === null || v === undefined) return;
          g.append(s("path", { class: "fill " + clsAt(se, i), d: barPath(X(i) - barW / 2, barW, y0, Y(v), 4) }));
        });
        svg.append(g);
      } else if (se.kind === "ticks") {
        const g = s("g");
        const tw = Math.max(6, barW + 4);
        se.values.forEach((v, i) => {
          if (v === null || v === undefined) return;
          g.append(s("line", { class: "stroke " + clsAt(se, i), "stroke-width": 2, "stroke-linecap": "round",
            x1: X(i) - tw / 2, x2: X(i) + tw / 2, y1: Y(v), y2: Y(v) }));
        });
        svg.append(g);
      } else if (se.kind === "line") {
        svg.append(s("path", { class: "line " + clsAt(se, 0), d: linePath(se.values.map((v, i) => (v === null || v === undefined ? null : [X(i), Y(v)]))) }));
      } else if (se.kind === "phaseLine") {
        const g = s("g");
        for (let i = 1; i < n; i++) {
          const a = se.values[i - 1], b = se.values[i];
          if (a === null || a === undefined || b === null || b === undefined) continue;
          g.append(s("path", { class: "line " + (PHASE_CLS[se.phases[i]] || "c-na"), d: `M${X(i - 1).toFixed(1)},${Y(a).toFixed(1)}L${X(i).toFixed(1)},${Y(b).toFixed(1)}` }));
        }
        svg.append(g);
      }
    }
    for (const mk of spec.markers || []) {
      const x = X(mk.i), y = Y(mk.y);
      if (mk.shape === "dot") {
        svg.append(s("circle", { class: "fill mark-ring " + mk.cls, cx: x, cy: y, r: 5 }));
      } else {
        const off = mk.shape === "down" ? -12 : 12;
        const cy = y + off, k = 5;
        const d = mk.shape === "down"
          ? `M${x - k},${cy - k * 0.8}L${x + k},${cy - k * 0.8}L${x},${cy + k * 0.8}Z`
          : `M${x - k},${cy + k * 0.8}L${x + k},${cy + k * 0.8}L${x},${cy - k * 0.8}Z`;
        svg.append(s("path", { class: "fill " + mk.cls, d }));
      }
    }

    // hover / keyboard layer
    const layer = s("g");
    svg.append(layer);
    const overlay = s("rect", { x: m.l, y: m.t, width: pw, height: ph, fill: "transparent" });
    svg.append(overlay);
    let current = null;
    const show = (i, clientY) => {
      current = i;
      layer.replaceChildren();
      if (i === null) { hideTip(); return; }
      layer.append(s("line", { class: "crosshair", x1: crisp(X(i)), x2: crisp(X(i)), y1: m.t, y2: m.t + ph }));
      for (const se of spec.series) {
        if (se.kind !== "line" && se.kind !== "phaseLine") continue;
        const v = se.values[i];
        if (v === null || v === undefined) continue;
        const cls = se.kind === "phaseLine" ? PHASE_CLS[se.phases[i]] : clsAt(se, i);
        layer.append(s("circle", { class: "fill hover-dot " + cls, cx: X(i), cy: Y(v), r: 4.5 }));
      }
      const rect = svg.getBoundingClientRect();
      const scale = rect.width / width;
      const tipContent = spec.tooltip ? spec.tooltip(i) : {
        title: (spec.long || monthLong)(spec.months[i]),
        rows: spec.series.map((se) => ({ key: se.name, cls: clsAt(se, i), value: (se.fmt || fmtY)(se.values[i]) })),
      };
      showTip(rect.left + X(i) * scale, clientY ?? rect.top + (m.t + ph / 3) * scale, tipContent.title, tipContent.rows);
    };
    const pick = (event) => {
      const rect = svg.getBoundingClientRect();
      const x = (event.clientX - rect.left) * (width / rect.width);
      return Math.max(0, Math.min(n - 1, Math.floor((x - m.l) / bw)));
    };
    overlay.addEventListener("pointermove", (e) => show(pick(e), e.clientY));
    overlay.addEventListener("pointerdown", (e) => show(pick(e), e.clientY));
    overlay.addEventListener("pointerleave", () => show(null));
    svg.addEventListener("focus", () => show(n - 1));
    svg.addEventListener("blur", () => show(null));
    svg.addEventListener("keydown", (e) => {
      if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
        e.preventDefault();
        const base = current === null ? n - 1 : current;
        show(Math.max(0, Math.min(n - 1, base + (e.key === "ArrowLeft" ? -1 : 1))));
      } else if (e.key === "Home") { e.preventDefault(); show(0); }
      else if (e.key === "End") { e.preventDefault(); show(n - 1); }
      else if (e.key === "Escape") show(null);
    });
    return svg;
  }

  function sparkline(values, cls, w = 96, ht = 22) {
    const vals = values.filter((v) => v !== null && v !== undefined);
    const svg = s("svg", { class: "spark", width: w, height: ht, viewBox: `0 0 ${w} ${ht}`, "aria-hidden": "true" });
    if (vals.length < 2) return svg;
    const lo = Math.min(...vals), hi = Math.max(...vals);
    const X = (i) => 2 + (i / (values.length - 1)) * (w - 6);
    const Y = (v) => 3 + (hi === lo ? 0.5 : (hi - v) / (hi - lo)) * (ht - 6);
    svg.append(s("path", { class: "line thin " + cls, d: linePath(values.map((v, i) => (v === null ? null : [X(i), Y(v)]))) }));
    const last = values.length - 1;
    svg.append(s("circle", { class: "fill " + cls, cx: X(last), cy: Y(values[last]), r: 2.5 }));
    return svg;
  }

  function legend(items) {
    return h("div", { class: "legend" }, items.map((it) => h("span", { class: "key" },
      it.glyph ? h("span", { class: "glyph " + it.cls, text: it.glyph, "aria-hidden": "true" })
        : h("span", { class: "swatch " + (it.kind || "") + " " + it.cls, "aria-hidden": "true" }),
      it.label)));
  }

  function chartTable(spec) {
    const fmtY = spec.yFormat || axisSigned;
    const cols = spec.tableColumns || spec.series.map((se) => ({ name: se.name, values: se.values, fmt: se.fmt || fmtY }));
    const rows = spec.months.map((mo, i) => ({ mo, i })).reverse();
    const long = spec.long || monthLong;
    return h("table", { class: "data" },
      h("thead", {}, h("tr", {}, h("th", { text: spec.period || "Month" }), cols.map((c) => h("th", { text: c.name })))),
      h("tbody", {}, rows.map(({ mo, i }) => h("tr", {}, h("td", { text: long(mo) }),
        cols.map((c) => h("td", { text: c.values[i] === null || c.values[i] === undefined ? "—" : c.fmt(c.values[i]) }))))));
  }

  function chartCard({ title, unit, note, spec, keys, body }) {
    const tableBox = h("div", { class: "table-wrap", hidden: true });
    const btn = spec ? h("button", { class: "link-button", type: "button", "aria-expanded": "false", text: "Show table" }) : null;
    if (btn) {
      btn.addEventListener("click", () => {
        const open = tableBox.hidden;
        tableBox.hidden = !open;
        btn.setAttribute("aria-expanded", String(open));
        btn.textContent = open ? "Hide table" : "Show table";
        if (open && !tableBox.firstChild) tableBox.append(chartTable(spec));
      });
    }
    return h("section", { class: "card" },
      h("div", { class: "card-head" }, h("h2", { text: title }), btn),
      unit ? h("p", { class: "note", text: unit }) : null,
      note ? h("p", { class: "note", text: note }) : null,
      body || (spec ? timeChart(spec) : null),
      keys ? legend(keys) : null,
      tableBox);
  }

  // ------------------------------------------------------------------ momentum map

  function mapChart(spec) {
    return responsive((width) => drawMap(spec, width));
  }

  function drawMap(spec, width) {
    const eps = spec.eps;
    const H = Math.round(Math.max(340, Math.min(560, width * 0.6)));
    const xs = [0, ...spec.points.map((p) => p.x), ...spec.trail.map((p) => p.x)];
    const ys = [0, 2 * eps, -2 * eps, ...spec.points.map((p) => p.y), ...spec.trail.map((p) => p.y)];
    const xd = niceDomain(xs, { count: width < 560 ? 4 : 7 });
    const yd = niceDomain(ys, { count: 5 });
    const labelW = Math.max(...yd.ticks.map((t) => axisSigned(t).length)) * 6.4 + 10;
    const m = { l: Math.max(34, labelW) + 14, r: 12, t: 12, b: 44 };
    const pw = width - m.l - m.r, ph = H - m.t - m.b;
    const X = (v) => m.l + ((v - xd.lo) / (xd.hi - xd.lo)) * pw;
    const Y = (v) => m.t + ((yd.hi - v) / (yd.hi - yd.lo)) * ph;
    const crisp = (v) => Math.round(v) + 0.5;
    const svg = s("svg", { viewBox: `0 0 ${width} ${H}`, height: H, role: "group",
      "aria-label": "Momentum map: gradient against acceleration for every region" });

    const x0 = X(0), yUp = Y(eps), yDn = Y(-eps);
    const L = m.l, R = width - m.r, T = m.t, B = m.t + ph;
    const quads = [
      { phase: "Rising", x: x0, y: T, w: R - x0, h: yDn - T, lx: R - 8, ly: T + 16, anchor: "end" },
      { phase: "Top forming", x: x0, y: yDn, w: R - x0, h: B - yDn, lx: R - 8, ly: B - 10, anchor: "end" },
      { phase: "Falling", x: L, y: yUp, w: x0 - L, h: B - yUp, lx: L + 8, ly: B - 10, anchor: "start" },
      { phase: "Bottom forming", x: L, y: T, w: x0 - L, h: yUp - T, lx: L + 8, ly: T + 16, anchor: "start" },
    ];
    for (const q of quads) {
      if (q.w > 0 && q.h > 0) svg.append(s("rect", { class: "wash " + PHASE_CLS[q.phase], x: q.x, y: q.y, width: q.w, height: q.h }));
    }
    const axis = s("g", { class: "axis" });
    for (const t of yd.ticks) {
      axis.append(s("line", { class: "gridline", x1: L, x2: R, y1: crisp(Y(t)), y2: crisp(Y(t)) }));
      axis.append(s("text", { class: "tick-label", x: L - 8, y: Y(t) + 4, "text-anchor": "end", text: axisSigned(t) }));
    }
    for (const t of xd.ticks) {
      axis.append(s("line", { class: "gridline", x1: crisp(X(t)), x2: crisp(X(t)), y1: T, y2: B }));
      axis.append(s("text", { class: "tick-label", x: X(t), y: B + 16, "text-anchor": "middle", text: axisSigned(t) }));
    }
    axis.append(s("text", { class: "tick-label", x: L + pw / 2, y: H - 6, "text-anchor": "middle", text: "Gradient, % a month" }));
    axis.append(s("text", { class: "tick-label", x: 12, y: T + ph / 2, "text-anchor": "middle", transform: `rotate(-90 12 ${T + ph / 2})`, text: "Acceleration, pts a month" }));
    svg.append(axis);
    svg.append(s("line", { class: "baseline", x1: crisp(x0), x2: crisp(x0), y1: T, y2: B }));
    svg.append(s("line", { class: "baseline", x1: L, x2: R, y1: crisp(Y(0)), y2: crisp(Y(0)) }));
    svg.append(s("line", { class: "guide", x1: L, x2: x0, y1: yUp, y2: yUp }));
    svg.append(s("line", { class: "guide", x1: x0, x2: R, y1: yDn, y2: yDn }));
    for (const q of quads) {
      const g = s("g");
      const textX = q.anchor === "end" ? q.lx : q.lx + 14;
      const label = s("text", { class: "map-quadrant", x: textX, y: q.ly, "text-anchor": q.anchor, text: q.phase });
      g.append(label);
      const dotX = q.anchor === "end" ? q.lx - q.phase.length * 7 - 10 : q.lx + 4;
      g.append(s("circle", { class: "fill " + PHASE_CLS[q.phase], cx: dotX, cy: q.ly - 4, r: 4 }));
      svg.append(g);
    }

    const selected = spec.points.find((p) => p.code === spec.selected);
    if (selected && spec.trail.length) {
      const path = [...spec.trail, selected].map((p) => [X(p.x), Y(p.y)]);
      svg.append(s("path", { class: "trail", d: linePath(path) }));
      for (const p of spec.trail) svg.append(s("circle", { class: "trail-dot", cx: X(p.x), cy: Y(p.y), r: 3.5 }));
      const first = spec.trail[0];
      svg.append(s("text", { class: "map-label", x: X(first.x) + 7, y: Y(first.y) + 12, text: monthShort(first.month) }));
    }

    // points, biggest last so they sit on top; selected on top of all
    const ordered = [...spec.points].sort((a, b) => (a.code === spec.selected) - (b.code === spec.selected) || (b.group === "Regional") - (a.group === "Regional"));
    const boxes = spec.points.map((p) => ({ x0: X(p.x) - 6, y0: Y(p.y) - 6, x1: X(p.x) + 6, y1: Y(p.y) + 6 }));
    const placed = [];
    const labels = s("g");
    const dots = s("g");
    const targets = [];
    for (const p of ordered) {
      const cx = X(p.x), cy = Y(p.y);
      const r = p.group === "Regional" ? 4.5 : 6.5;
      const isSel = p.code === spec.selected;
      const g = s("g", { tabindex: 0, role: "button", "aria-label": `${p.name}: ${p.phase}, gradient ${signed(p.x, 2)}, acceleration ${signed(p.y, 2)}` });
      g.append(s("circle", { cx, cy, r: 14, fill: "transparent" }));
      if (isSel) g.append(s("circle", { class: "selected-ring", cx, cy, r: r + 4 }));
      g.append(s("circle", { class: "fill mark-ring " + (PHASE_CLS[p.phase] || "c-na"), cx, cy, r }));
      const tipFor = () => {
        const rect = svg.getBoundingClientRect();
        const k = rect.width / width;
        showTip(rect.left + cx * k, rect.top + cy * k, p.name, [
          { key: "Phase", cls: PHASE_CLS[p.phase], value: p.phase },
          { key: "Gradient", value: signed(p.x, 2) + "% a month" },
          { key: "Acceleration", value: signed(p.y, 2) + " pts" },
          { key: "Latest month", value: signed(p.growth, 2) + "%" },
        ]);
      };
      g.addEventListener("focus", tipFor);
      g.addEventListener("blur", hideTip);
      g.addEventListener("click", () => spec.onSelect(p.code === spec.selected ? null : p.code));
      g.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); spec.onSelect(p.code === spec.selected ? null : p.code); }
      });
      targets.push({ p, cx, cy, tipFor });
      dots.append(g);

      const tw = p.code.length * 6.8 + 2, th = 12;
      const gap = r + (isSel ? 8 : 4);  // clear the selection ring
      const options = [
        [cx + gap, cy + 4, "start"], [cx - gap, cy + 4, "end"],
        [cx - tw / 2, cy - gap - 1, "start"], [cx - tw / 2, cy + gap + 9, "start"],
      ];
      // The selected region's trail leaves sideways, so try above it first.
      if (isSel) options.unshift(options.splice(2, 1)[0]);
      let choice = options[0];
      for (const opt of options) {
        const [lx, ly, anchor] = opt;
        const bx0 = anchor === "end" ? lx - tw : lx;
        const box = { x0: bx0, y0: ly - th + 2, x1: bx0 + tw, y1: ly + 2 };
        const inside = box.x0 >= L && box.x1 <= R && box.y0 >= T && box.y1 <= B;
        const self = boxes[spec.points.indexOf(p)];
        const others = [...placed, ...boxes.filter((b) => b !== self)];
        if (inside && !others.some((o) => box.x0 < o.x1 && box.x1 > o.x0 && box.y0 < o.y1 && box.y1 > o.y0)) { choice = opt; break; }
      }
      const [lx, ly, anchor] = choice;
      const bx0 = anchor === "end" ? lx - tw : lx;
      placed.push({ x0: bx0, y0: ly - th + 2, x1: bx0 + tw, y1: ly + 2 });
      labels.append(s("text", { class: "map-label" + (isSel ? " selected" : ""), x: lx, y: ly, "text-anchor": anchor, text: p.code }));
    }
    svg.append(labels, dots);

    // nearest-point hover so the pointer never has to land on a small dot
    const nearest = (e) => {
      const rect = svg.getBoundingClientRect();
      const k = width / rect.width;
      const px = (e.clientX - rect.left) * k, py = (e.clientY - rect.top) * k;
      let best = null, bestD = 28 * 28;
      for (const t of targets) {
        const d = (t.cx - px) ** 2 + (t.cy - py) ** 2;
        if (d < bestD) { best = t; bestD = d; }
      }
      return best;
    };
    svg.addEventListener("pointermove", (e) => {
      const best = nearest(e);
      svg.style.cursor = best ? "pointer" : "";
      if (best) best.tipFor(); else hideTip();
    });
    svg.addEventListener("pointerleave", hideTip);
    svg.addEventListener("click", (e) => {
      if (e.target.closest && e.target.closest("g[role=button]")) return;  // handled by the dot itself
      const best = nearest(e);
      if (best) spec.onSelect(best.p.code === spec.selected ? null : best.p.code);
    });
    return svg;
  }

  // ------------------------------------------------------------------ shared view pieces

  function typeControl(type, onChange) {
    return h("div", { class: "control" }, h("span", { text: "Property type" }),
      h("div", { class: "segmented", role: "group", "aria-label": "Property type" },
        TYPES.map((t) => h("button", { type: "button", "aria-pressed": String(t === type), text: TYPE_LABEL[t], onclick: () => onChange(t) }))));
  }

  function regionSelect(value, onChange, emptyLabel, label = "Region") {
    const sel = h("select", { "aria-label": "Region", onchange: (e) => onChange(e.target.value || null) });
    if (emptyLabel) sel.append(h("option", { value: "", text: emptyLabel }));
    let group = null, og = null;
    const regions = [...S.status.regions].sort((a, b) => GROUP_ORDER[a.group] - GROUP_ORDER[b.group]);
    for (const r of regions) {
      if (r.group !== group) { og = h("optgroup", { label: GROUP_LABEL[r.group] }); sel.append(og); group = r.group; }
      og.append(h("option", { value: r.code, text: r.name, selected: r.code === value }));
    }
    return h("div", { class: "control" }, h("span", { text: label }), sel);
  }

  function pageHead(title) {
    return h("div", { class: "page-head" }, h("div", {}, h("h1", { text: title })));
  }

  function tile(label, value, note, cls) {
    return h("div", { class: "tile" }, h("div", { class: "label", text: label }),
      value instanceof Node ? h("div", { class: "value" }, value) : h("div", { class: "value " + (cls || ""), text: value }),
      h("div", { class: "note", text: note || " " }));
  }

  function td(text, cls, title) { return h("td", { class: cls || null, text, title: title || null }); }

  // ------------------------------------------------------------------ overview

  function overview(r) {
    const an = S.analysis[r.type];
    const signals = [...an.signals].sort((a, b) => GROUP_ORDER[a.group] - GROUP_ORDER[b.group]);
    const byRegion = {};
    for (const p of an.series) (byRegion[p.region] ||= []).push(p);
    const nat = signals.find((sg) => sg.region === "AUS") || signals[0];
    const frag = [
      pageHead("Market overview"),
      h("div", { class: "controls" }, typeControl(r.type, (t) => go({ type: t }))),
    ];
    if (!signals.length) {
      frag.push(h("div", { class: "card" }, h("p", { class: "muted", text: `No ${r.type} figures in this data.` })));
      return frag;
    }
    if (nat) {
      frag.push(h("div", { class: "tiles" },
        tile(nat.name, phaseEl(nat.phase, true), `for ${nat.phase_months} month${nat.phase_months === 1 ? "" : "s"}`),
        tile("Latest month", signed(nat.growth, 2, "%"), monthLong(nat.month), dir(nat.growth)),
        tile("Gradient, % a month", signed(nat.gradient, 2), "Trend rate of change"),
        tile("Acceleration, pts a month", signed(nat.accel, 2), "Change in the gradient"),
        tile("From series high", signed(nat.from_high, 1, "%"), nat.months_to_turn === null ? "No turn projected" : `Turn in ~${nat.months_to_turn.toFixed(1)} months`, dir(nat.from_high))));
    }
    const cols = [
      ["Region", null, "left"], ["Phase", "Gradient and acceleration together. See the map.", "left"],
      ["Mths", "Months in the current phase"], ["Month %", "Latest revised monthly change"],
      ["Gradient", "Trend rate of change, % a month (slope of a 6-month quadratic)"],
      ["Accel.", "Change in the gradient each month, percentage points"],
      ["Turn in", "Months until the gradient reaches zero at today's curvature"],
      ["Further %", "How far values move before that turn"],
      ["Surprise σ", "Latest month against what last month's trend implied, in standard deviations"],
      ["Rev. 3m", "Average revision to the last three first prints, % points"],
      ["From high", "Latest index level against the highest in the series"],
      ["Trend", "Index level over the series", "left"],
    ];
    const table = h("table", { class: "data" },
      h("thead", {}, h("tr", {}, cols.map(([name, title, align]) => h("th", { text: name, title, class: align || null })))));
    const body = h("tbody");
    let group = null;
    for (const sg of signals) {
      if (sg.group !== group) {
        group = sg.group;
        body.append(h("tr", { class: "group-label" }, h("td", { colspan: cols.length, text: GROUP_LABEL[group] })));
      }
      const mtt = sg.months_to_turn;
      const z = sg.surprise_z;
      const rev = sg.revision_3m;
      const idx = (byRegion[sg.region] || []).map((p) => p.index).slice(-24);
      const open = () => go({ view: "city", region: sg.region });
      const row = h("tr", { class: "clickable", tabindex: 0, onclick: open, onkeydown: (e) => { if (e.key === "Enter") open(); } },
        h("td", {}, h("span", { class: "region-name" + (sg.group === "Regional" ? " regional" : ""), text: sg.name })),
        h("td", { class: "left" }, phaseEl(sg.phase)),
        td(String(sg.phase_months)),
        td(signed(sg.growth, 2), dir(sg.growth)),
        td(signed(sg.gradient, 2), dir(sg.gradient)),
        td(signed(sg.accel, 2), dir(sg.accel)),
        td(mtt === null ? "—" : mtt.toFixed(1), mtt === null ? "muted" : mtt <= 6 ? "soon" : ""),
        td(signed(sg.change_to_turn, 1), dir(sg.change_to_turn)),
        td(signed(z, 2), z !== null && Math.abs(z) >= 2 ? "alert" : dir(z)),
        td(signed(rev, 2), rev !== null && rev <= -0.4 ? "down strong" : dir(rev)),
        td(signed(sg.from_high, 1, "%"), dir(sg.from_high)),
        h("td", { class: "left" }, sparkline(idx, PHASE_CLS[sg.phase] || "c-na")));
      body.append(row);
    }
    table.append(body);
    frag.push(h("section", { class: "card" },
      h("div", { class: "card-head" }, h("h2", { text: "Every region" }), h("span", { class: "unit", text: "Select a row for detail" })),
      h("div", { class: "table-wrap" }, table)));
    return frag;
  }

  // ------------------------------------------------------------------ city

  function city(r) {
    const code = (r.region && S.status.regions.some((x) => x.code === r.region)) ? r.region : "SYD";
    const name = regionName(code);
    const an = S.analysis[r.type];
    const pts = an.series.filter((p) => p.region === code);
    const sg = an.signals.find((x) => x.region === code);
    const frag = [
      pageHead(name),
      h("div", { class: "controls" },
        regionSelect(code, (c) => go({ region: c || "SYD" })),
        typeControl(r.type, (t) => go({ type: t }))),
    ];
    if (!pts.length || !sg) {
      frag.push(h("div", { class: "card" }, h("p", { class: "muted", text: `No ${r.type} figures for ${name} in this data.` })));
      return frag;
    }
    const prev = pts.length > 1 ? pts[pts.length - 2] : pts[pts.length - 1];
    const peak = pts.reduce((a, b) => (b.index > a.index ? b : a));
    const months = pts.map((p) => p.month);
    const latestWarn = pts[pts.length - 1].warning;

    frag.push(h("div", { class: "status-line" }, phaseEl(sg.phase, true),
      h("span", { text: `for ${sg.phase_months} month${sg.phase_months === 1 ? "" : "s"}` }),
      latestWarn ? h("span", { class: "strong", text: `· ${latestWarn.toLowerCase()} warning this month (second month in a forming phase)` }) : null));

    let turnValue = "None", turnNote = "No turn projected";
    if (sg.months_to_turn !== null) {
      turnValue = "~" + sg.months_to_turn.toFixed(1) + " months";
      turnNote = (sg.gradient < 0 ? "Bottom " : "Top ") + signed(sg.change_to_turn, 1) + "% from here";
    }
    frag.push(h("div", { class: "tiles" },
      tile("Latest month", signed(sg.growth, 2, "%"), monthLong(sg.month), dir(sg.growth)),
      tile("Gradient, % a month", signed(sg.gradient, 2), "Prior month " + signed(prev.gradient, 2)),
      tile("Acceleration, pts a month", signed(sg.accel, 2), "Prior month " + signed(prev.accel, 2)),
      tile("Months to turn", turnValue, turnNote, sg.months_to_turn !== null ? "soon" : ""),
      tile("From series high", signed(sg.from_high, 1, "%"), "Peak " + monthLong(peak.month), dir(sg.from_high))));

    const turns = an.turns.filter((t) => t.region === code && months.includes(t.month));
    const markers = turns.map((t) => ({ i: months.indexOf(t.month), y: t.index, shape: "dot", cls: "c-ink" }));
    pts.forEach((p, i) => {
      if (p.warning === "Top") markers.push({ i, y: p.index, shape: "down", cls: "c-top" });
      if (p.warning === "Bottom") markers.push({ i, y: p.index, shape: "up", cls: "c-bottom" });
    });
    const indexSpec = {
      label: `${name} index level`, months, height: 260, zeroLine: false, yFormat: (v) => String(+v.toFixed(2)),
      series: [{ kind: "phaseLine", name: "Index", values: pts.map((p) => p.index), phases: pts.map((p) => p.phase), fmt: (v) => v.toFixed(2) }],
      markers,
      tableColumns: [
        { name: "Index", values: pts.map((p) => p.index), fmt: (v) => v.toFixed(2) },
        { name: "Phase", values: pts.map((p) => p.phase), fmt: (v) => v },
        { name: "Turning point", values: months.map((mo) => (turns.find((t) => t.month === mo) || {}).kind || null), fmt: (v) => v },
        { name: "Warning", values: pts.map((p) => p.warning ? p.warning + (p.warning_outcome ? " · " + p.warning_outcome.toLowerCase() : "") : null), fmt: (v) => v },
      ],
      tooltip: (i) => {
        const p = pts[i];
        const rows = [
          { key: "Index", value: p.index.toFixed(2) },
          { key: "Phase", cls: PHASE_CLS[p.phase], value: p.phase },
          { key: "Monthly change", value: signed(p.growth, 2, "%") },
        ];
        const t = turns.find((x) => x.month === p.month);
        if (t) rows.push({ key: "Turning point", value: t.kind + (t.lead_months !== null ? ` (warned ${t.lead_months} mths ahead)` : "") });
        if (p.warning) rows.push({ key: p.warning + " warning", value: p.warning_outcome || "" });
        return { title: monthLong(p.month), rows };
      },
    };
    frag.push(chartCard({
      title: "Index level", unit: `Index, ${monthLong(monthBefore(months[0]))} = 100. Warnings here use revised history. See Replay for publication-time signals.`, spec: indexSpec,
      keys: [...PHASES.map((ph) => ({ label: ph, cls: PHASE_CLS[ph] })),
        { label: "Turning point", cls: "c-ink", kind: "dot" },
        { label: "Top warning", cls: "c-top", glyph: "▼" }, { label: "Bottom warning", cls: "c-bottom", glyph: "▲" }],
    }));

    const gradSpec = {
      label: `${name} gradient`, months, height: 220,
      series: [
        { kind: "bars", name: "Revised change", values: pts.map((p) => p.growth), cls: "c-muted", fmt: (v) => signed(v, 2, "%") },
        { kind: "ticks", name: "First print", values: pts.map((p) => p.first_print), cls: "c-ink", fmt: (v) => signed(v, 1, "%") },
        { kind: "line", name: "Gradient", values: pts.map((p) => p.gradient), cls: "c-houses", fmt: (v) => signed(v, 2, "%") },
      ],
    };
    const accSpec = {
      label: `${name} acceleration`, months, height: 220, include: [S.status.eps, -S.status.eps],
      guides: [{ y: S.status.eps }, { y: -S.status.eps }],
      series: [{ kind: "bars", name: "Acceleration", values: pts.map((p) => p.accel), cls: pts.map((p) => PHASE_CLS[p.phase] || "c-na"), fmt: (v) => signed(v, 3) }],
      tooltip: (i) => ({ title: monthLong(months[i]), rows: [
        { key: "Acceleration", cls: PHASE_CLS[pts[i].phase], value: signed(pts[i].accel, 3) },
        { key: "Phase", value: pts[i].phase }] }),
    };
    frag.push(h("div", { class: "grid two" },
      chartCard({ title: "Gradient (1st derivative)", unit: "% a month", spec: gradSpec,
        keys: [{ label: "Revised change", cls: "c-muted", kind: "bar" }, { label: "First print", cls: "c-ink", kind: "tick" }, { label: "Gradient", cls: "c-houses" }] }),
      chartCard({ title: "Acceleration (2nd derivative)", unit: "Change in the gradient, pts a month. Bars are coloured by phase.", spec: accSpec,
        keys: [{ label: `±${S.status.eps.toFixed(2)} dead-band`, cls: "c-ref", kind: "dash" }] })));

    const surSpec = {
      label: `${name} momentum surprise`, months, height: 200, include: [2.2, -2.2], ticks: [-2, 0, 2],
      guides: [{ y: 2, cls: "guide critical" }, { y: -2, cls: "guide critical" }],
      series: [{ kind: "bars", name: "Surprise", values: pts.map((p) => p.surprise_z), cls: pts.map((p) => (p.surprise_z !== null && Math.abs(p.surprise_z) >= 2 ? "c-critical" : "c-ref")), fmt: (v) => signed(v, 2, "σ") }],
    };
    const revSpec = {
      label: `${name} revisions`, months, height: 200, include: [0.5, -0.5],
      series: [{ kind: "bars", name: "Revision", values: pts.map((p) => p.revision), cls: pts.map((p) => ((p.revision || 0) < 0 ? "c-down" : "c-up")), fmt: (v) => signed(v, 2, " pts") }],
    };
    frag.push(h("div", { class: "grid two" },
      chartCard({ title: "Momentum surprise", unit: "Standard deviations from what last month's trend implied", spec: surSpec,
        keys: [{ label: "Beyond ±2σ", cls: "c-critical", kind: "bar" }, { label: "Within", cls: "c-ref", kind: "bar" }] }),
      chartCard({ title: "Revisions to first prints", unit: "Revised minus first print, % points", spec: revSpec,
        keys: [{ label: "Revised up", cls: "c-up", kind: "bar" }, { label: "Revised down", cls: "c-down", kind: "bar" }] })));

    frag.push(...pricesAndRents(code));
    frag.push(recentTable(pts, turns));
    return frag;
  }

  function pricesAndRents(code) {
    const v = (S.valuation || []).find((x) => x.region === code);
    const pr = S.prices && S.prices[code];
    if (!v || !pr) return [];
    const reviews = S.status.data.rents;
    const newest = reviews.length ? reviews[reviews.length - 1].as_at : null;
    const covers = S.status.data.sqm.covers;
    const weekly = v.rent_src === "sqm";
    let rentNote = covers.rents.includes(code) ? "Not fetched yet" : "Not covered";
    if (v.rent !== null) {
      rentNote = (weekly || v.rent_at === newest) && v.rent_a !== null ? signed(v.rent_a, 1) + "% in 12m" : rentWhen(v.rent_at, v.rent_src);
    }
    let vacNote = covers.vacancy.includes(code) ? "Not fetched yet" : "Not covered";
    if (v.vac !== null) vacNote = vacancyWhen(v.vac_at, v.vac_src) + (v.vac_chg !== null ? `, ${signed(v.vac_chg, 1)} pts in 12m` : "");
    const out = [h("h2", { class: "section-title", text: "Prices and rents" })];
    out.push(h("div", { class: "tiles" },
      tile("Median house", money(v.H_med), signed(v.H_a, 1) + "% in 12m"),
      tile("Median unit", money(v.U_med), signed(v.U_a, 1) + "% in 12m"),
      tile("Median dwelling", money(v.D_med), signed(v.D_a, 1) + "% in 12m"),
      tile("Weekly rent", v.rent === null ? "—" : "$" + Math.round(v.rent), rentNote),
      tile("Gross yield", plain(v.D_y, 1, "%"), signed(v.yield_chg, 1) + " pts in 12m"),
      tile("Rental vacancy", plain(v.vac, 1, "%"), vacNote)));

    const order = ["houses", "units", "dwellings"];
    const lineSpec = (key, label, fmt, axisFmt) => {
      const maps = Object.fromEntries(order.map((t) => [t, new Map(pr[key][t])]));
      const months = [...new Set(order.flatMap((t) => [...maps[t].keys()]))].sort();
      return {
        label, months, height: 200, zeroLine: false, yFormat: axisFmt,
        series: order.map((t) => ({ kind: "line", name: TYPE_LABEL[t], cls: TYPE_CLS[t], values: months.map((mo) => maps[t].get(mo) ?? null), fmt })),
      };
    };
    const typeKeys = order.map((t) => ({ label: TYPE_LABEL[t], cls: TYPE_CLS[t] }));
    const medSpec = lineSpec("median", "Median values", money, moneyAxis);
    const ySpec = lineSpec("yield", "Gross rental yields", (x) => plain(x, 1, "%"), (x) => +x.toFixed(2) + "%");
    const rentTitle = weekly ? "Weekly asking rents" : "Median weekly rent";
    const rentSpec = lineSpec("rent", rentTitle, (x) => "$" + Math.round(x), (x) => "$" + Math.round(x));
    if (weekly) Object.assign(rentSpec, { period: "Week", long: dayLong });
    const rentCard = rentSpec.months.length
      ? chartCard({ title: rentTitle, spec: rentSpec, keys: typeKeys,
        unit: weekly ? `$ a week, SQM Research. Latest: week ending ${dayLong(v.rent_at)}.` : "$ a week, quarterly, from your rental review files" })
      : chartCard({ title: rentTitle, unit: "$ a week", body: h("div", { class: "empty-chart" },
        h("p", { text: covers.rents.includes(code)
          ? "Weekly rents come from SQM Research and arrive with the next check."
          : "SQM Research's weekly rents cover the capital cities, the capital city average and Australia, not this region. You can add Cotality's quarterly rental review by hand." }),
        h("a", { href: "#/data", text: covers.rents.includes(code) ? "Check now" : "How to add rental figures" })) });
    out.push(h("div", { class: "grid three" },
      medSpec.months.length ? chartCard({ title: "Median values", unit: "$", spec: medSpec, keys: typeKeys }) : null,
      ySpec.months.length ? chartCard({ title: "Gross rental yields", unit: "%", spec: ySpec, keys: typeKeys }) : null,
      rentCard));
    return out;
  }

  function recentTable(pts, turns) {
    const rows = pts.slice(-12).reverse();
    const table = h("table", { class: "data" },
      h("thead", {}, h("tr", {}, ["Month", "Revised %", "First print", "Revision", "Gradient", "Accel.", "Phase", "Surprise σ", "Warning"].map((c, i) =>
        h("th", { text: c, class: i === 6 || i === 8 ? "left" : null })))),
      h("tbody", {}, rows.map((p) => {
        const t = turns.find((x) => x.month === p.month);
        let note = p.warning ? p.warning + (p.warning_outcome ? " · " + p.warning_outcome.toLowerCase() : "") : "";
        if (t) note = (note ? note + " · " : "") + t.kind.toLowerCase() + " turning point";
        return h("tr", {},
          td(monthLong(p.month)), td(signed(p.growth, 2), dir(p.growth)), td(signed(p.first_print, 1), "muted"),
          td(signed(p.revision, 2), dir(p.revision)), td(signed(p.gradient, 2), dir(p.gradient)), td(signed(p.accel, 2), dir(p.accel)),
          h("td", { class: "left" }, phaseEl(p.phase)), td(signed(p.surprise_z, 2), p.surprise_z !== null && Math.abs(p.surprise_z) >= 2 ? "alert" : ""),
          td(note, "left muted"));
      })));
    return h("section", { class: "card section" }, h("div", { class: "card-head" }, h("h2", { text: "Recent months" })), h("div", { class: "table-wrap" }, table));
  }

  // ------------------------------------------------------------------ replay

  function replayView(r) {
    const data = S.replay[r.type];
    const code = S.status.regions.some((x) => x.code === r.region) ? r.region : null;
    const stats = code ? data.by_region[code] : data.summary;
    const rows = data.rows.filter((p) => (!code || p.region === code) && (r.all || p.warning)).reverse();
    const leads = Object.entries(stats.lead_histogram).map(([m, n]) => m + " mo × " + n).join("   ·   ");
    const frag = [
      pageHead("Signal replay"),
      h("div", { class: "controls" },
        regionSelect(code, (region) => go({ region }), "All regions"),
        typeControl(r.type, (type) => go({ type }))),
      h("div", { class: "tiles" },
        tile("Hit rate", stats.judged ? plain(100 * stats.hit_rate, 1, "%") : "—", `${stats.hits} of ${stats.judged} judged`),
        tile("False alarms", stats.false_alarms, `${stats.censored} censored`),
        tile("Median lead", plain(stats.median_lead, 1, " mo"), "From publication"),
        tile("Turns covered", stats.turns ? plain(100 * stats.turn_coverage, 1, "%") : "—", `${stats.hits} of ${stats.turns} observable`),
        tile("Publication dates", data.vintages, data.first ? monthShort(data.first) + " – " + monthShort(data.last) : "No dated files"),
        tile("Eligible signals", `${stats.eligible} / ${stats.opportunities}`, `${stats.mature_signals} mature`)),
      h("section", { class: "card" },
        h("div", { class: "card-head" }, h("h2", { text: "Hits by lead time" }),
          h("span", { class: "unit", text: `${stats.warnings} warnings · ${stats.hits} hits` })),
        h("p", { text: leads || "No confirmed hits in this sample." }),
        data.estimated ? h("p", { class: "note", text: `Demo assumption for ${data.estimated} releases · publication on the first of the following month.` }) : null,
        data.excluded ? h("p", { class: "alert", text: "Excluded for missing or invalid publication dates · " + data.excluded_months.join(", ") }) : null,
        h("p", { class: "note", text: `Each signal uses only releases available that day and needs ${data.history} consecutive monthly prints. “As at” is the reference month. A hit needs a same-kind revised turn 1–${data.horizon} months after publication. Each turn counts once, oldest warning first.` }),
        h("p", { class: "note", text: `Turns require a local extreme and a 1% reversal within ${data.confirmation} months. Gaps or incomplete follow-up through month +${data.horizon + data.confirmation} exclude the window. Turn coverage counts turns inside mature windows. Later revisions can change scores. Regions overlap and samples can be small.` })),
    ];
    const cols = ["Published", "As at", "Region", "Warning", "Outcome", "Turn", "Lead", "Phase", "Gradient", "Accel.", "Surprise σ"];
    const table = h("table", { class: "data" },
      h("thead", {}, h("tr", {}, cols.map((text) => h("th", { text })))),
      h("tbody", {}, rows.map((p) => h("tr", {},
        td(dayLong(p.published)), td(monthShort(p.month)), td(p.name),
        td(p.warning || "—", p.warning ? "strong" : "muted"),
        td(p.outcome || "—", p.outcome === "Hit" ? "up" : p.outcome === "False alarm" ? "down" : "muted",
          "Requires observations through " + monthLong(p.required_through)),
        td(p.turn_month ? monthShort(p.turn_month) : "—"), td(plain(p.lead_months, 0, " mo")),
        h("td", {}, phaseEl(p.phase)), td(signed(p.gradient)), td(signed(p.accel)), td(signed(p.surprise_z))))));
    frag.push(h("section", { class: "card" },
      h("div", { class: "card-head" }, h("h2", { text: r.all ? "All eligible signals" : "Original warnings" }),
        h("button", { type: "button", class: "link-button", text: r.all ? "Warnings only" : "All signals", onclick: () => go({ all: !r.all }) })),
      rows.length ? h("div", { class: "table-wrap" }, table) :
        h("p", { class: "muted", text: stats.eligible ? "No warnings in this sample." : "No eligible signals for this selection." })));
    return frag;
  }

  // ------------------------------------------------------------------ map

  function momentumMap(r) {
    const an = S.analysis[r.type];
    const selected = r.region && an.signals.some((x) => x.region === r.region) ? r.region : null;
    const points = an.signals.filter((x) => x.gradient !== null && x.accel !== null)
      .map((x) => ({ code: x.region, name: x.name, group: x.group, x: x.gradient, y: x.accel, phase: x.phase, growth: x.growth }));
    let trail = [];
    if (selected) {
      trail = an.series.filter((p) => p.region === selected && p.gradient !== null && p.accel !== null)
        .slice(-7, -1).map((p) => ({ x: p.gradient, y: p.accel, month: p.month }));
    }
    const spec = { points, trail, selected, eps: S.status.eps, onSelect: (code) => go({ region: code }) };
    const keys = [...PHASES.map((ph) => ({ label: ph, cls: PHASE_CLS[ph], kind: "dot" }))];
    const tableRows = [...points].sort((a, b) => GROUP_ORDER[a.group] - GROUP_ORDER[b.group]);
    const tableBox = h("div", { class: "table-wrap", hidden: true }, h("table", { class: "data" },
      h("thead", {}, h("tr", {}, ["Region", "Phase", "Gradient", "Acceleration"].map((c, i) => h("th", { text: c, class: i === 1 ? "left" : null })))),
      h("tbody", {}, tableRows.map((p) => h("tr", {}, td(p.name), h("td", { class: "left" }, phaseEl(p.phase)), td(signed(p.x, 2), dir(p.x)), td(signed(p.y, 2), dir(p.y)))))));
    const btn = h("button", { class: "link-button", type: "button", "aria-expanded": "false", text: "Show table" });
    btn.addEventListener("click", () => {
      tableBox.hidden = !tableBox.hidden;
      btn.setAttribute("aria-expanded", String(!tableBox.hidden));
      btn.textContent = tableBox.hidden ? "Show table" : "Hide table";
    });
    return [
      pageHead("Momentum map"),
      h("div", { class: "controls" }, typeControl(r.type, (t) => go({ type: t })), regionSelect(selected, (c) => go({ region: c }), "None", "Trail for")),
      h("section", { class: "card" },
        h("div", { class: "card-head" }, h("h2", { text: "Gradient against acceleration" }), btn),
        h("p", { class: "note", text: "Large dots are capitals and combined indices, small dots are the rest of each state. Pick a region to draw its last six months. Markets tend to move clockwise: rising, top forming, falling, bottom forming." }),
        mapChart(spec),
        legend([...keys, { label: `±${S.status.eps.toFixed(2)} dead-band`, cls: "c-ref", kind: "dash" },
          ...(selected && trail.length ? [{ label: `${regionName(selected)}, previous ${trail.length} months`, cls: "c-ref", kind: "dot" }] : [])]),
        tableBox),
    ];
  }

  // ------------------------------------------------------------------ valuation

  function valuationView() {
    const rows = [...S.valuation].sort((a, b) => GROUP_ORDER[a.group] - GROUP_ORDER[b.group]);
    const rents = S.status.data.rents;
    const sqm = S.status.data.sqm;
    const newest = rents.length ? rents[rents.length - 1].as_at : null;
    // Marks a rental review figure older than the newest review. SQM Research's figures are all current.
    const stale = (at, src) => (src === "review" && at && at !== newest ? ` (${quarter(at).slice(0, 3)})` : "");
    const cols = [
      ["Region", null], ["Yield %", "Latest gross rental yield for dwellings"],
      ["Yield Δ 12m", "Change in the gross yield over twelve releases. Yields rise when values fall against rents."],
      ["Rent growth %", "Annual change in the weekly rent for all dwellings: SQM Research's asking rents where they cover the region, else your latest rental review"],
      ["Value − rent", "Annual value growth minus annual rent growth, % points"],
      ["House − unit grad.", "House gradient minus unit gradient: which segment is leading"],
      ["Unit/house vs avg", "Median unit value as a share of the median house value, against its own average"],
      ["Vacancy %", "Latest rental vacancy rate: SQM Research's monthly rate where it covers the region, else your latest rental review"],
      ["Vacancy Δ 12m", "Change in the vacancy rate over twelve months, % points"],
    ];
    const body = h("tbody");
    let group = null;
    for (const r of rows) {
      if (r.group !== group) { group = r.group; body.append(h("tr", { class: "group-label" }, h("td", { colspan: cols.length, text: GROUP_LABEL[group] }))); }
      const gapCls = r.gap === null ? "muted" : r.gap <= -8 ? "soon" : r.gap >= 8 ? "down strong" : "";
      body.append(h("tr", {},
        h("td", {}, h("span", { class: "region-name" + (r.group === "Regional" ? " regional" : ""), text: r.name })),
        td(plain(r.D_y, 1)),
        td(signed(r.yield_chg, 1), r.yield_chg !== null && r.yield_chg >= 0.3 ? "soon" : ""),
        td(r.rent_a === null ? "—" : signed(r.rent_a, 1) + stale(r.rent_a_at, r.rent_src), r.rent_a === null ? "muted" : "",
          r.rent_a === null ? null : rentWhen(r.rent_a_at, r.rent_src)),
        td(signed(r.gap, 1), gapCls),
        td(signed(r.hu_spread, 2), r.hu_spread !== null && Math.abs(r.hu_spread) >= 0.5 ? "down strong" : ""),
        td(signed(r.ratio_dev, 1, "%"), r.ratio_dev !== null && Math.abs(r.ratio_dev) >= 3 ? "strong" : ""),
        td(r.vac === null ? "—" : plain(r.vac, 1) + stale(r.vac_at, r.vac_src), r.vac === null ? "muted" : "",
          r.vac === null ? null : vacancyWhen(r.vac_at, r.vac_src)),
        td(signed(r.vac_chg, 1), r.vac_chg !== null && r.vac_chg >= 0.5 ? "down strong" : "")));
    }
    const out = [pageHead("Valuation")];
    if (!rents.length && !sqm.rents && !sqm.vacancy) {
      out.push(h("div", { class: "banner warn" }, "Rent growth, value − rent and vacancy come from SQM Research's weekly rents and vacancy rates, which arrive with the next check. ",
        h("a", { href: "#/data", text: "Check now" })));
    }
    const sources = [];
    if (sqm.rents) sources.push(`weekly asking rents to the week ending ${dayLong(sqm.rents.as_at)} (capitals, combined capitals, national)`);
    if (sqm.vacancy) sources.push(`vacancy rates to ${monthLong(sqm.vacancy.as_at)} (capitals, national)`);
    out.push(h("section", { class: "card section" },
      h("div", { class: "card-head" }, h("h2", { text: "Yields, rents and spreads" }), h("span", { class: "unit", text: "Hover a column heading for its definition" })),
      sources.length ? h("p", { class: "note", text: `From SQM Research: ${sources.join(" and ")}. Other rows use your rental review files, if any.` }) : null,
      h("div", { class: "table-wrap" }, h("table", { class: "data" },
        h("thead", {}, h("tr", {}, cols.map(([n, t]) => h("th", { text: n, title: t })))), body))));
    return out;
  }

  // ------------------------------------------------------------------ data

  const PDF_STATUS = {
    saved: ["Saved", "c-rising"],
    duplicate: ["Same month as another PDF", "c-ref"],
    kept: ["Kept your hand-entered file", "c-ref"],
    unreadable: ["No text layer: enter by hand", "c-top"],
    unparsed: ["Could not read", "c-falling"],
    error: ["Download failed: will retry", "c-falling"],
  };

  function dataView() {
    const st = S.status;
    const d = st.data, f = st.fetch;
    const out = [pageHead("Data")];

    const fetchKv = h("dl", { class: "kv" });
    const kv = (dl, k, v) => append(dl, [h("dt", { text: k }), h("dd", {}, v)]);
    if (!f.enabled) {
      kv(fetchKv, "Status", "Automatic fetching is off (started with --no-fetch).");
    } else {
      kv(fetchKv, "Status", f.running ? h("span", {}, h("span", { class: "status-dot c-bottom" }), f.stage || "Checking") :
        f.last_error ? h("span", {}, h("span", { class: "status-dot c-falling" }), "Last check failed") :
          h("span", {}, h("span", { class: "status-dot c-rising" }), "Idle"));
      kv(fetchKv, "Last check", when(f.last_check));
      kv(fetchKv, "Result", f.last_error || f.last_result || "—");
      kv(fetchKv, "Next check", f.running ? "after this one" : when(f.next_check));
      kv(fetchKv, "Schedule", `${f.schedule} Checks only run while the app is running; Cotality publishes on the first working day of each month.`);
    }
    const checkBtn = h("button", { class: "button primary", type: "button", disabled: !f.enabled || f.running, text: f.running ? "Checking…" : "Check for new figures now" });
    checkBtn.addEventListener("click", async () => {
      checkBtn.disabled = true;
      checkBtn.textContent = "Starting…";
      try { await api("/api/refresh", { method: "POST", headers: { "X-Requested-With": "aht" } }); } catch (e) { showBanner("error", "Could not start a check: " + e.message); }
      poll(0);
    });
    out.push(h("section", { class: "card" },
      h("div", { class: "card-head" }, h("h2", { text: "Automatic updates" })),
      h("p", { class: "note", text: "The app reads Cotality's site map, opens new articles, and parses each Home Value Index PDF it finds into a release file. Each month keeps the figures as first published, so later revisions show up as revisions. Rents and vacancy rates are checked separately; see below." }),
      fetchKv, h("div", { class: "fetch-actions" }, checkBtn)));

    const dataKv = h("dl", { class: "kv" });
    kv(dataKv, "Folder", h("code", { text: d.location }));
    kv(dataKv, "Showing", d.demo ? h("span", { class: "alert", text: d.waiting_for_first_fetch ? "Synthetic demo data until the first fetch finishes" : "Synthetic demo data" }) : h("span", { class: "up", text: "Your data" }));
    kv(dataKv, "Releases", d.releases.length ? `${d.releases.length} · ${monthLong(d.releases[0].as_at)} to ${monthLong(d.latest)}` : "None");
    kv(dataKv, "Missing months", d.gaps.length ? d.gaps.map(monthLong).join(", ") : "None");
    kv(dataKv, "Rental reviews", d.rents.length ? `${d.rents.length} · ${quarter(d.rents[0].as_at)} to ${quarter(d.rents[d.rents.length - 1].as_at)}` : "None");
    if (d.error) kv(dataKv, "Problem", h("span", { class: "alert", text: d.error }));
    out.push(h("section", { class: "card" }, h("div", { class: "card-head" }, h("h2", { text: "Data folder" })), dataKv));

    if (f.pdfs.length) {
      out.push(h("section", { class: "card" },
        h("div", { class: "card-head" }, h("h2", { text: "Release PDFs found" }), h("span", { class: "unit", text: `${f.articles_known} articles indexed` })),
        h("div", { class: "table-wrap" }, h("table", { class: "data" },
          h("thead", {}, h("tr", {}, ["Published", "File", "Status", "As at", "Note"].map((c) => h("th", { class: "left", text: c })))),
          h("tbody", {}, f.pdfs.map((p) => {
            const [label, cls] = PDF_STATUS[p.status] || [p.status || "Pending", "c-ref"];
            let note = p.message || "";
            if (p.status === "unreadable") {
              const guess = p.published ? monthBefore(p.published.slice(0, 7)) : "YYYY-MM";
              note = `Fill in by hand: aht data template ${guess} > releases/${guess}.json`;
            }
            return h("tr", {},
              td(p.published || "—", "left"),
              h("td", { class: "left" }, h("a", { href: p.url, target: "_blank", rel: "noopener noreferrer", text: p.name })),
              h("td", { class: "left" }, h("span", { class: "status-dot " + cls }), label),
              td(p.as_at ? monthLong(p.as_at) : "—", "left"),
              td(note, "left wrap muted"));
          }))))));
    }

    if (d.releases.length) {
      out.push(h("section", { class: "card" },
        h("div", { class: "card-head" }, h("h2", { text: "Release files" })),
        h("div", { class: "table-wrap" }, h("table", { class: "data" },
          h("thead", {}, h("tr", {}, ["As at", "Source", "From"].map((c) => h("th", { class: "left", text: c })))),
          h("tbody", {}, [...d.releases].reverse().map((r) => h("tr", {},
            td(monthLong(r.as_at), "left"), td(r.source || "—", "left wrap"),
            h("td", { class: "left" }, r.auto
              ? [h("a", { href: r.pdf, target: "_blank", rel: "noopener noreferrer", text: "PDF" }), " · ",
                h("a", { href: r.article, target: "_blank", rel: "noopener noreferrer", text: "article" })]
              : (d.demo ? "Demo" : "Entered by hand")))))))));
    }

    const rf = f.rents;
    const rentsKv = h("dl", { class: "kv" });
    kv(rentsKv, "Weekly rents", d.sqm.rents
      ? `To the week ending ${dayLong(d.sqm.rents.as_at)} · ${d.sqm.rents.regions.length} regions · from ${dayLong(d.sqm.rents.first)}`
      : "None yet");
    kv(rentsKv, "Vacancy rates", d.sqm.vacancy
      ? `To ${monthLong(d.sqm.vacancy.as_at)} · ${d.sqm.vacancy.regions.length} regions · from ${monthLong(d.sqm.vacancy.first)}`
      : "None yet");
    if (rf.enabled || rf.last_check) {
      kv(rentsKv, "Last check", when(rf.last_check));
      kv(rentsKv, "Result", rf.last_error ? h("span", { class: "alert", text: rf.last_error }) : rf.last_result || "—");
    }
    if (rf.enabled) kv(rentsKv, "Next check", f.running ? "after this one" : rf.next_check ? when(rf.next_check) : "with the next check");
    kv(rentsKv, "Rental reviews", d.rents.length ? `${d.rents.length} · ${quarter(d.rents[0].as_at)} to ${quarter(d.rents[d.rents.length - 1].as_at)}` : "None");
    out.push(h("section", { class: "card" },
      h("div", { class: "card-head" }, h("h2", { text: "Rents and vacancy" })),
      h("p", { class: "note" }, "Weekly asking rents and monthly vacancy rates come from ",
        h("a", { href: "https://sqmresearch.com.au/property/weekly-rents", target: "_blank", rel: "noopener noreferrer", text: "SQM Research" }),
        `. While the app is running it checks every ${rf.every_hours} hours: SQM adds a rents reading each week and a vacancy rate each month. Rents are the median advertised rent for all houses, all units and all dwellings in each capital, the capital city average and Australia. Vacancy is the share of rental stock advertised for three weeks or more, for each capital and Australia.`),
      rentsKv,
      h("p", { class: "note", text: "SQM does not cover the rest of each state. For those regions you can add Cotality's quarterly rental review by hand, one file per quarter; where SQM covers a region its figures are used instead." }),
      h("p", {}, h("code", { text: `aht data template 2026-12 --rents > "${d.location}/rents/2026-12.json"` })),
      h("p", { class: "note", text: "Then fill in the figures and run aht data validate. The schema is in docs/data-format.md." })));
    return out;
  }

  // ------------------------------------------------------------------ chrome: chip + banner

  function showBanner(kind, ...content) {
    const b = $("#banner");
    b.className = "banner " + kind;
    b.replaceChildren(...content);
    b.hidden = false;
  }

  function updateChrome() {
    const st = S.status;
    const chip = $("#data-chip");
    chip.replaceChildren();
    if (st.fetch.running) chip.append(h("span", { class: "spinner", "aria-hidden": "true" }));
    if (st.data.demo) chip.append(h("span", { class: "badge-demo", text: "DEMO DATA" }));
    const text = st.fetch.running ? (st.fetch.stage || "Checking for new releases") :
      st.data.demo ? "synthetic figures" : `Cotality HVI · ${monthLong(st.data.latest)}`;
    chip.append(h("span", { class: "chip-text", text }));
    chip.title = st.fetch.running ? "Checking Cotality for new releases" : `${st.data.releases.length} releases on file. Last check: ${when(st.fetch.last_check)}`;

    const b = $("#banner");
    b.hidden = true;
    if (st.data.error) {
      showBanner("error", "A data file could not be read: ", h("code", { text: st.data.error }), ". Showing the last data that loaded.");
    } else if (st.data.waiting_for_first_fetch && st.fetch.running) {
      showBanner("warn", h("strong", { text: "Fetching Cotality's releases for the first time. " }), "This takes a minute or two. You are looking at synthetic demo data until it finishes.");
    } else if (st.data.waiting_for_first_fetch && !st.fetch.enabled) {
      showBanner("warn", "No release files yet and automatic fetching is off. You are looking at synthetic demo data.");
    } else if (st.data.waiting_for_first_fetch && st.fetch.last_error) {
      showBanner("error", "The first fetch failed: " + st.fetch.last_error + ". You are looking at synthetic demo data. ", h("a", { href: "#/data", text: "Try again" }));
    } else if (st.fetch.last_error && !st.fetch.running) {
      showBanner("warn", "The last check for new releases failed (" + st.fetch.last_error + "). The figures shown are from the files already saved. ", h("a", { href: "#/data", text: "Details" }));
    } else if (st.fetch.rents.last_error && !st.fetch.running) {
      showBanner("warn", "The last check of SQM Research's rents and vacancy rates failed (" + st.fetch.rents.last_error + "). The rents shown are from the files already saved. ", h("a", { href: "#/data", text: "Details" }));
    }
  }

  // ------------------------------------------------------------------ render loop

  let renderToken = 0;
  async function render() {
    const r = route();
    for (const a of document.querySelectorAll(".tabs a")) {
      if (a.dataset.route === r.view) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
    }
    const main = $("#main");
    const token = ++renderToken;
    const needs = { overview: [`analysis:${r.type}`], city: [`analysis:${r.type}`, "valuation", "prices"], map: [`analysis:${r.type}`], valuation: ["valuation"], replay: [`replay:${r.type}`], data: [] }[r.view];
    if (r.view === "replay" && !S.replay[r.type]) {
      main.replaceChildren(h("p", { class: "loading", role: "status", text: "Rebuilding signals from each publication…" }));
    }
    main.style.opacity = main.childElementCount ? "0.55" : "";
    try {
      await ensure(needs);
    } catch (e) {
      if (token !== renderToken) return;
      main.style.opacity = "";
      main.replaceChildren(h("div", { class: "card" }, h("p", { class: "alert", text: "Could not load the data: " + e.message })));
      return;
    }
    if (token !== renderToken) return;
    hideTip();
    const scroll = window.scrollY;
    const sameView = main.dataset.view === r.view + "|" + (r.region || "");
    const content = { overview, city, map: momentumMap, valuation: valuationView, replay: replayView, data: dataView }[r.view](r);
    main.replaceChildren(...content);
    main.dataset.view = r.view + "|" + (r.region || "");
    main.style.opacity = "";
    document.title = { overview: "Overview", city: regionName(r.region || "SYD"), map: "Momentum map", valuation: "Valuation", replay: "Signal replay", data: "Data" }[r.view] + " · Aus Housing Terminal";
    window.scrollTo(0, sameView ? scroll : 0);
  }

  async function poll(delay) {
    clearTimeout(S.pollTimer);
    S.pollTimer = setTimeout(async () => {
      try {
        const status = await api("/api/status");
        const key = dataKey(status);
        const changed = key !== S.dataKey;
        const runningChanged = status.fetch.running !== S.wasRunning;
        S.status = status;
        S.wasRunning = status.fetch.running;
        updateChrome();
        if (changed) {
          S.dataKey = key;
          S.analysis = {}; S.replay = {}; S.valuation = null; S.prices = null;
          render();
        } else if (route().view === "data" && (runningChanged || status.fetch.running)) {
          render();
        }
      } catch (e) {
        showBanner("error", "Lost contact with the local server (" + e.message + "). Is aht serve still running?");
      }
      poll(S.status && S.status.fetch.running ? 2000 : 60000);
    }, delay);
  }

  async function start() {
    initTheme();
    try {
      S.status = await api("/api/status");
    } catch (e) {
      $("#main").replaceChildren(h("div", { class: "card" }, h("p", { class: "alert", text: "Could not reach the local server: " + e.message })));
      return;
    }
    S.dataKey = dataKey(S.status);
    S.wasRunning = S.status.fetch.running;
    updateChrome();
    window.addEventListener("hashchange", render);
    window.addEventListener("scroll", hideTip, { passive: true });
    await render();
    poll(S.status.fetch.running ? 2000 : 60000);
  }

  start();
})();
