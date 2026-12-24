(async function () {
  "use strict";
  const S = window.Score, { lineChart, table, range } = window.GB, $ = (id) => document.getElementById(id);
  const d = await (await fetch("data/results.json")).json(), comma = new Intl.NumberFormat("en-US");
  const SAY = { "no amount": "the amount is missing", "no account": "the account is missing", "negative amount": "the amount is negative", "future date": "the date is after the file arrived", "unknown status": "nobody knows that status", "repeated id": "another row has the same id", "amount out of range": "the amount is zero or over $10 million" };
  const MISSED = d.kinds.indexOf("future date");
  const state = { feed: d.feeds.findIndex((f) => f.name === "FraudAlert_API"), checks: d.checks, rows: false };
  let cols = 0, wrong = new Map();

  $("feed").innerHTML = d.feeds.map((f, i) => `<option value="${i}">${f.name}</option>`).join("");
  $("feed").value = state.feed;
  const paint = range($("checks"), $("checks-out"), (v) => v, (v) => { state.checks = v; facts(); });

  /* Every cell is one row of the file, in order, left to right. */
  function sheet() {
    const f = d.feeds[state.feed], width = $("sheet").clientWidth, size = width < 500 ? 12 : 18;
    cols = Math.max(8, Math.floor(width / size));
    const lines = Math.ceil(f.rows / cols), cell = (i) => `M${(i % cols) + 0.12} ${Math.floor(i / cols) + 0.12}h.76v.76h-.76z`;
    wrong = new Map(f.broken);
    let good = "", bad = "", missed = "", bars = "";
    for (let i = 0; i < f.rows; i++) { if (!wrong.has(i)) good += cell(i); else if (wrong.get(i) === MISSED) missed += cell(i); else bad += cell(i); }
    for (let y = 0; y < lines; y += 2) bars += `M0 ${y}h${cols}v1h-${cols}z`;
    $("sheet").innerHTML = `<svg viewBox="0 0 ${cols} ${lines}" role="img" aria-label="${comma.format(f.rows)} rows of ${f.name}, ${wrong.size} of them broken"><path class="bars-bg" d="${bars}"/><path class="good" d="${good}"/><path class="bad" d="${bad}"/><path class="missed" d="${missed}"/></svg>`;
  }

  function facts() {
    const f = d.feeds[state.feed], broken = f.broken.length;
    const score = Math.round(10 * (state.rows ? S.goodRows(broken, f.rows) : S.checksPassed(f.found, f.rows, state.checks))) / 10;
    const grade = f.rows < 5 ? "too few rows" : S.grade(score);
    $("score").textContent = `${score.toFixed(1)}%`;
    $("score-is").textContent = state.rows ? "of the rows are good" : "of all checks passed";
    $("grade").textContent = grade[0].toUpperCase() + grade.slice(1);
    $("broken").textContent = comma.format(broken);
    $("broken-is").textContent = `of ${comma.format(f.rows)} rows are broken`;
    $("checks").disabled = state.rows;
    const count = d.kinds.map((k, i) => [k, f.broken.filter((b) => b[1] === i).length]).filter((x) => x[1]);
    $("kinds").innerHTML = count.map(([k, n]) => `<li><span>${k[0].toUpperCase()}${k.slice(1)}</span><b>${n}</b></li>`).join("");
    say(null);
  }

  function say(i) {
    const f = d.feeds[state.feed];
    if (i === null || i >= f.rows) { $("say").textContent = "Point at a cell to see what's wrong with that row."; return; }
    const k = wrong.has(i) ? d.kinds[wrong.get(i)] : null;
    $("say").textContent = `Row ${comma.format(i + 1)}: ${k ? SAY[k] : "nothing wrong"}.`;
  }

  $("sheet").addEventListener("pointermove", (e) => {
    const r = $("sheet").firstElementChild.getBoundingClientRect(), one = r.width / cols;
    say(Math.floor((e.clientY - r.top) / one) * cols + Math.min(cols - 1, Math.floor((e.clientX - r.left) / one)));
  });
  $("sheet").addEventListener("pointerleave", () => say(null));
  $("feed").addEventListener("change", () => { state.feed = Number($("feed").value); sheet(); facts(); });
  $("rows").addEventListener("change", () => { state.rows = $("rows").checked; facts(); });
  $("reset").addEventListener("click", () => {
    Object.assign(state, { feed: d.feeds.findIndex((f) => f.name === "FraudAlert_API"), checks: d.checks, rows: false });
    $("feed").value = state.feed; $("checks").value = d.checks; $("rows").checked = false; paint(); sheet(); facts();
  });
  let was = innerWidth;
  addEventListener("resize", () => { if (innerWidth !== was) { was = innerWidth; sheet(); } });
  sheet(); facts();

  const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"], long = (m) => `${MONTHS[Number(m.slice(5)) - 1]} ${m.slice(0, 4)}`;
  const m = d.future.months, at = (x) => m.indexOf(x), phone = $("dates").clientWidth < 460;
  const TICKS = phone ? { "2025-01": "2025", "2026-01": "2026", "2026-05": "Published" } : { "2025-01": "Jan 2025", "2025-07": "Jul 2025", "2026-01": "Jan 2026", "2026-05": "Published", "2026-12": "Dec 2026" };
  lineChart($("dates"), {
    x: m.map(long), height: 300, y: { min: 0, max: 250, step: 50, zero: true }, label: `Wrong dates found, by the month the check runs. ${d.future.caught[0]} in January 2025, none from January 2026.`,
    series: [{ name: "", values: d.future.caught, color: "var(--red)", width: 3 }], split: at("2026-05"),
    ticks: Object.entries(TICKS).map(([t, label]) => ({ i: at(t), label })),
    tip: (i) => `<b>Run in ${long(m[i])}</b><br>${d.future.caught[i]} of ${d.future.rows} found`,
  });
  const rang = d.feeds.filter((f) => ["warning", "critical"].includes(f.drift_before.alarm)).sort((a, b) => b.drift_before.psi - a.drift_before.psi);
  table($("drift"), [{ name: "Feed that rang" }, { name: "All rows", right: true }, { name: "Good rows only", right: true }, { name: "Did it change?" }],
    rang.map((f) => [f.name, f.drift_before.psi.toFixed(2), f.drift_after.psi.toFixed(2), f.changed ? "Yes" : "No"]));
  [...$("drift").querySelectorAll("tbody tr")].forEach((tr, i) => tr.classList.toggle("win", rang[i].changed));
})();
