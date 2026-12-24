/* Green-bar kit: theme switch and small charts. No dependencies.
   Source of truth: https://github.com/akbknight/akbknight.github.io/tree/main/kit */
(function () {
  "use strict";
  const root = document.documentElement;
  const KEY = "ak-theme"; // shared with the home page
  const store = {
    get() { try { return localStorage.getItem(KEY); } catch { return null; } },
    set(v) { try { localStorage.setItem(KEY, v); } catch { /* private window, fine */ } },
  };

  function initTheme() {
    const buttons = document.querySelectorAll("[data-theme-button]");
    const label = () => buttons.forEach((b) => (b.textContent = root.dataset.theme === "dark" ? "Switch to light" : "Switch to dark"));
    label();
    buttons.forEach((b) => b.addEventListener("click", () => {
      root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
      store.set(root.dataset.theme);
      label();
    }));
  }

  const el = (tag, cls, html) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (html !== undefined) n.innerHTML = html;
    return n;
  };
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  /* Line chart on green bars.
     o.x       labels, one per position (used in the tooltip and the table)
     o.series  [{ name, values, color, width, dash, dots, hide }]  null = gap
     o.bands   [{ lo, hi, color }]
     o.y       { min, max, step, fmt, every }   one bar = one step
     o.ticks   [{ i, label }]
     o.split   index where the future starts
     o.marks   [{ i, v, color, label }]
     o.height, o.label (for screen readers), o.tip(i) -> html, o.onPick(i) */
  function lineChart(host, o) {
    const n = o.x.length, { min, max, step } = o.y, fmt = o.y.fmt || ((v) => v), every = o.y.every || 1;
    const X = (i) => (n === 1 ? 500 : (i / (n - 1)) * 1000), Y = (v) => ((max - v) / (max - min)) * 1000;
    const steps = (max - min) / step, h = o.height || 360, bar = h / steps;
    host.textContent = "";
    host.classList.add("gb");
    const plot = el("div", "gb-plot");
    plot.style.height = h + "px";
    const stripes = el("div", "gb-stripes");
    stripes.style.background = `repeating-linear-gradient(to bottom, var(--bar) 0 ${bar}px, transparent ${bar}px ${bar * 2}px)`;
    plot.append(stripes);

    const path = (vals) => {
      let d = "", pen = false;
      vals.forEach((v, i) => {
        if (v === null || v === undefined || Number.isNaN(v)) { pen = false; return; }
        d += (pen ? "L" : "M") + X(i).toFixed(2) + " " + Y(v).toFixed(2) + (pen ? "" : "l0 0"); // the empty step makes a single point show as a dot
        pen = true;
      });
      return d;
    };
    let svg = '<svg viewBox="0 0 1000 1000" preserveAspectRatio="none" aria-hidden="true">';
    (o.bands || []).forEach((b) => {
      const idx = b.lo.map((v, i) => i).filter((i) => b.lo[i] !== null && b.lo[i] !== undefined);
      const c = (v) => Y(clamp(v, min, max)).toFixed(2);
      svg += `<path style="fill:${b.color || "var(--band)"};stroke:none" d="M${idx.map((i) => X(i).toFixed(2) + " " + c(b.hi[i])).join("L")}L${idx.slice().reverse().map((i) => X(i).toFixed(2) + " " + c(b.lo[i])).join("L")}Z"/>`;
    });
    o.series.filter((s) => !s.hide).forEach((s) => {
      svg += `<path d="${path(s.values)}" stroke="${s.color}" stroke-width="${s.width || 3}"${s.dash ? ` stroke-dasharray="${s.dash}"` : ""}${s.fade ? ` opacity="${s.fade}"` : ""}/>`;
    });
    plot.insertAdjacentHTML("beforeend", svg + "</svg>");

    for (let k = 1; k <= steps; k += 1) {
      if ((steps - k) % every) continue;
      const v = max - k * step, t = el("span", "gb-y", fmt(v));
      t.style.top = (k / steps) * 100 + "%";
      if (k < steps || o.y.zero) plot.append(t);
    }
    if (o.split !== undefined) { const s = el("i", "gb-split"); s.style.left = X(o.split) / 10 + "%"; plot.append(s); }
    (o.marks || []).forEach((m) => {
      const d = el("i", "gb-dot"); d.style.cssText = `left:${X(m.i) / 10}%;top:${Y(m.v) / 10}%;background:${m.color || "var(--red)"}`; plot.append(d);
      if (m.label) { const t = el("span", "gb-tag", esc(m.label)); const right = m.i > n * 0.7; t.style.cssText = `top:calc(${Y(m.v) / 10}% + ${m.dy ?? -30}px);${right ? `right:${100 - X(m.i) / 10}%` : `left:${X(m.i) / 10}%`}`; plot.append(t); }
    });
    (o.series || []).forEach((s) => { if (s.dots && !s.hide) s.values.forEach((v, i) => { if (v === null || v === undefined) return; const d = el("i", "gb-dot"); d.style.cssText = `left:${X(i) / 10}%;top:${Y(v) / 10}%;background:${s.color}`; plot.append(d); }); });
    host.append(plot);
    if (o.ticks) {
      const x = el("div", "gb-x");
      o.ticks.forEach((t) => { const s = el("span", t.i === 0 || t.i === n - 1 ? "edge" : "", esc(t.label)); s.style.left = X(t.i) / 10 + "%"; x.append(s); });
      host.append(x);
    }

    // Pointer and arrow keys read the values out.
    const hair = el("i", "gb-line"), tip = el("div", "gb-tip"), say = el("span", "sr");
    hair.hidden = tip.hidden = true;
    say.setAttribute("aria-live", "polite");
    plot.append(hair, tip, say);
    plot.tabIndex = 0;
    plot.setAttribute("role", "img");
    plot.setAttribute("aria-label", (o.label || "Chart") + ". Use the left and right arrow keys to read the values.");
    let at = null;
    const html = o.tip || ((i) => `<b>${esc(o.x[i])}</b>` + o.series.filter((s) => !s.hide && s.name && s.values[i] !== null && s.values[i] !== undefined).map((s) => `<br>${esc(s.name)} ${fmt(s.values[i])}`).join(""));
    const show = (i, speak) => {
      at = clamp(i, 0, n - 1);
      hair.hidden = tip.hidden = false;
      const p = X(at) / 10;
      hair.style.left = p + "%";
      tip.innerHTML = html(at);
      tip.style.left = p < 60 ? `calc(${p}% + 12px)` : "auto";
      tip.style.right = p < 60 ? "auto" : `calc(${100 - p}% + 12px)`;
      if (speak) say.textContent = tip.innerText.replace(/\n/g, ", ");
    };
    const hide = () => { hair.hidden = tip.hidden = true; };
    const from = (e) => { const r = plot.getBoundingClientRect(); return Math.round(clamp((e.clientX - r.left) / r.width, 0, 1) * (n - 1)); };
    plot.addEventListener("pointermove", (e) => show(from(e)));
    plot.addEventListener("pointerdown", (e) => { show(from(e)); if (o.onPick) o.onPick(at); });
    plot.addEventListener("pointerleave", hide);
    plot.addEventListener("blur", hide);
    plot.addEventListener("keydown", (e) => {
      const d = { ArrowRight: 1, ArrowLeft: -1, PageUp: 12, PageDown: -12 }[e.key];
      if (d) { e.preventDefault(); show(at === null ? (d > 0 ? 0 : n - 1) : at + d, true); }
      if (e.key === "Escape") hide();
    });
  }

  /* Ranked bars that start at zero. rows: [{ name, v, win, color }] */
  function barList(host, rows, o = {}) {
    const top = o.max || Math.max(...rows.map((r) => r.v)), fmt = o.fmt || ((v) => v);
    host.className = "bars";
    host.innerHTML = "<tbody>" + rows.map((r) => `<tr class="${r.win ? "win" : ""}"><th scope="row">${esc(r.name)}</th><td><span class="b" style="width:${clamp((r.v / top) * 100, 0, 100)}%${r.color ? `;background:${r.color}` : ""}"></span></td><td class="v">${fmt(r.v)}</td></tr>`).join("") + "</tbody>";
  }

  /* Plain table. cols: [{ name, right, fmt }], rows: arrays */
  function table(host, cols, rows, o = {}) {
    host.className = "sheet";
    host.innerHTML = (o.caption ? `<caption>${esc(o.caption)}</caption>` : "") + "<thead><tr>" + cols.map((c) => `<th scope="col" class="${c.right ? "r" : ""}">${esc(c.name)}</th>`).join("") + "</tr></thead><tbody>" +
      rows.map((r) => `<tr>${r.map((v, i) => { const c = cols[i], t = v === null || v === undefined ? "" : c.fmt ? c.fmt(v) : esc(v); return i === 0 ? `<th scope="row" class="${c.right ? "r" : ""}">${t}</th>` : `<td class="${c.right ? "r" : ""}">${t}</td>`; }).join("")}</tr>`).join("") + "</tbody>";
  }

  /* Range input that fills its track and shows its value. */
  function range(input, out, fmt, fn) {
    const paint = () => {
      input.style.setProperty("--at", ((input.value - input.min) / (input.max - input.min)) * 100 + "%");
      const t = fmt(Number(input.value));
      if (out) out.textContent = t;
      input.setAttribute("aria-valuetext", t);
    };
    input.addEventListener("input", () => { paint(); fn(Number(input.value)); });
    paint();
    return paint;
  }

  /* A row of buttons where one is pressed. */
  function segment(host, options, value, fn) {
    host.className = "seg";
    host.innerHTML = "";
    options.forEach(([v, label]) => {
      const b = el("button", "", esc(label));
      b.type = "button";
      b.setAttribute("aria-pressed", String(v === value));
      b.addEventListener("click", () => {
        host.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
        fn(v);
      });
      host.append(b);
    });
  }

  function download(name, text, type = "text/csv") {
    const a = el("a");
    a.href = URL.createObjectURL(new Blob([text], { type }));
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  window.GB = { lineChart, barList, table, range, segment, download, esc, el };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", initTheme);
  else initTheme();
})();
