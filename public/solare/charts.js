// The two charts on the result page. Plain SVG drawn at the size it is shown,
// so text is never scaled, with a readout on hover, touch and keyboard, and a
// table underneath for anybody who would rather have the numbers.

import { eur, num } from "./format.js";

const NS = "http://www.w3.org/2000/svg";
const MONTHS = ["Gen", "Feb", "Mar", "Apr", "Mag", "Giu", "Lug", "Ago", "Set", "Ott", "Nov", "Dic"];
const MONTHS_FULL = ["Gennaio", "Febbraio", "Marzo", "Aprile", "Maggio", "Giugno", "Luglio", "Agosto", "Settembre", "Ottobre", "Novembre", "Dicembre"];

function el(name, attrs = {}, parent = null, textContent = null) {
  const node = document.createElementNS(NS, name);
  for (const k in attrs) node.setAttribute(k, attrs[k]);
  if (textContent !== null) node.textContent = textContent;
  parent?.append(node);
  return node;
}

const hundreds = (x) => Math.round(x / 100) * 100;

function niceStep(span, count) {
  const raw = span / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 2.5, 5, 10].map((k) => k * mag).find((s) => s >= raw);
}

function readout(box) {
  let tip = box.querySelector(".tip");
  if (!tip) {
    tip = document.createElement("div");
    tip.className = "tip";
    tip.hidden = true;
    box.append(tip);
  }
  return {
    show(x, title, rows) {
      tip.replaceChildren();
      const h = document.createElement("div");
      h.className = "tip-title";
      h.textContent = title;
      tip.append(h);
      for (const [value, name, key] of rows) {
        const row = document.createElement("div");
        row.className = "tip-row";
        if (key) {
          const k = document.createElement("i");
          k.style.background = `var(${key})`;
          row.append(k);
        }
        const b = document.createElement("b");
        b.textContent = value;
        const s = document.createElement("span");
        s.textContent = name;
        row.append(b, s);
        tip.append(row);
      }
      tip.hidden = false;
      const max = box.clientWidth - tip.offsetWidth;
      tip.style.left = `${Math.max(0, Math.min(max, x - tip.offsetWidth / 2))}px`;
    },
    hide() {
      tip.hidden = true;
    },
  };
}

function table(box, head, rows) {
  const t = document.createElement("table");
  const thead = t.createTHead().insertRow();
  for (const h of head) {
    const th = document.createElement("th");
    th.scope = "col";
    th.textContent = h;
    thead.append(th);
  }
  const body = t.createTBody();
  for (const r of rows) {
    const tr = body.insertRow();
    r.forEach((c, i) => {
      const cell = i ? tr.insertCell() : document.createElement("th");
      if (!i) {
        cell.scope = "row";
        tr.append(cell);
      }
      cell.textContent = c;
    });
  }
  box.replaceChildren(t);
}

// Shared pointer, touch and arrow-key handling: find the nearest step.
function interact(svg, count, xAt, show, hide) {
  let i = -1;
  const go = (k) => {
    i = Math.max(0, Math.min(count - 1, k));
    show(i);
  };
  svg.onpointermove = svg.onpointerdown = (e) => {
    const x = e.clientX - svg.getBoundingClientRect().left;
    let best = 0;
    for (let k = 1; k < count; k += 1) if (Math.abs(xAt(k) - x) < Math.abs(xAt(best) - x)) best = k;
    go(best);
  };
  svg.onpointerleave = (e) => {
    if (e.pointerType === "mouse") hide();
  };
  svg.onfocus = () => go(i < 0 ? 0 : i);
  svg.onblur = hide;
  svg.onkeydown = (e) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (!step) return;
    e.preventDefault();
    go(i + step);
  };
}

function frame(box, height, name) {
  const width = Math.max(260, box.clientWidth);
  box.querySelector("svg")?.remove();
  const svg = el("svg", { width, height, viewBox: `0 0 ${width} ${height}`, role: "img", tabindex: "0", "aria-label": name });
  box.prepend(svg);
  return { svg, width };
}

// Money spent and money back, year after year. One line, so no legend: the
// title says what it is and the crossing point carries its own label.
export function cashChart(box, tableBox, cash, payback) {
  const H = 270;
  // Room for the longest label: a home needs five figures, a factory seven.
  const wide = Math.max(...cash.map((v) => eur(hundreds(v)).length));
  const m = { t: 14, r: 14 + wide * 6.6, b: 30, l: 14 + wide * 6.6 };
  const { svg, width } = frame(box, H, `Saldo anno per anno: si parte da ${eur(cash[0])} e dopo 20 anni si arriva a ${eur(hundreds(cash.at(-1)))}.`);
  const lo = Math.min(...cash);
  const hi = Math.max(...cash, 0);
  const step = niceStep(hi - lo, 5);
  const y0 = Math.floor(lo / step) * step;
  const y1 = Math.ceil(hi / step) * step;
  const n = cash.length - 1;
  const X = (i) => m.l + ((width - m.l - m.r) * i) / n;
  const Y = (v) => m.t + ((H - m.t - m.b) * (y1 - v)) / (y1 - y0);

  for (let v = y0; v <= y1 + 1; v += step) {
    el("line", { x1: m.l, x2: width - m.r, y1: Y(v), y2: Y(v), class: Math.abs(v) < 1 ? "axis" : "grid" }, svg);
    el("text", { x: m.l - 8, y: Y(v) + 4, "text-anchor": "end", class: "tick" }, svg, eur(v));
  }
  for (const i of width - m.l - m.r < 230 ? [0, 10, 20] : [0, 5, 10, 15, 20]) {
    el("text", { x: X(i), y: H - 8, "text-anchor": "middle", class: "tick" }, svg, i ? `${i} anni` : "Oggi");
  }

  const line = cash.map((v, i) => `${i ? "L" : "M"}${X(i).toFixed(1)} ${Y(v).toFixed(1)}`).join("");
  el("path", { d: `${line}L${X(n)} ${Y(0)}L${X(0)} ${Y(0)}Z`, class: "area-energy" }, svg);
  el("path", { d: line, class: "line-energy" }, svg);

  if (payback !== null && payback <= n) {
    const x = X(payback);
    el("circle", { cx: x, cy: Y(0), r: 5, class: "dot-energy" }, svg);
    // Under the axis and to the right: the one corner the line never crosses.
    el("text", { x: x + 4, y: Y(0) + 21, class: "note" }, svg, "Qui sei in pari");
  }
  el("circle", { cx: X(n), cy: Y(cash[n]), r: 4.5, class: "dot-energy" }, svg);
  el("text", { x: X(n) + 9, y: Y(cash[n]) + 4, class: "note" }, svg, eur(hundreds(cash[n])));

  const cross = el("line", { y1: m.t, y2: H - m.b, class: "cross", visibility: "hidden" }, svg);
  const mark = el("circle", { r: 5, class: "dot-energy", visibility: "hidden" }, svg);
  const tip = readout(box);
  interact(svg, n + 1, X, (i) => {
    cross.setAttribute("x1", X(i));
    cross.setAttribute("x2", X(i));
    mark.setAttribute("cx", X(i));
    mark.setAttribute("cy", Y(cash[i]));
    cross.setAttribute("visibility", "visible");
    mark.setAttribute("visibility", "visible");
    tip.show(X(i), i ? `Dopo ${i} ${i === 1 ? "anno" : "anni"}` : "Il giorno dell'acquisto", [
      [eur(hundreds(cash[i])), cash[i] < 0 ? "ancora da recuperare" : "guadagnati", "--series-energy"],
    ]);
  }, () => {
    cross.setAttribute("visibility", "hidden");
    mark.setAttribute("visibility", "hidden");
    tip.hide();
  });

  table(tableBox, ["Anno", "Saldo"], cash.map((v, i) => [i ? String(i) : "Acquisto", eur(hundreds(v))]));
}

// Twelve pairs of columns: what the roof makes, what the home uses.
export function monthsChart(box, tableBox, months, names) {
  const H = 250;
  const m = { t: 14, r: 4, b: 28, l: 48 };
  const { svg, width } = frame(box, H, `${names[0]} e ${names[1]} in kWh, mese per mese.`);
  const hi = Math.max(...months.flatMap((x) => [x.produced, x.consumed]));
  const step = niceStep(hi, 4);
  const y1 = Math.ceil(hi / step) * step;
  const slot = (width - m.l - m.r) / 12;
  const bar = Math.min(18, Math.floor((slot - 6) / 2));
  const Y = (v) => m.t + ((H - m.t - m.b) * (y1 - v)) / y1;
  const X = (i) => m.l + slot * (i + 0.5);

  for (let v = 0; v <= y1; v += step) {
    el("line", { x1: m.l, x2: width - m.r, y1: Y(v), y2: Y(v), class: v ? "grid" : "axis" }, svg);
    el("text", { x: m.l - 8, y: Y(v) + 4, "text-anchor": "end", class: "tick" }, svg, num(v));
  }
  const groups = months.map((x, i) => {
    const g = el("g", { class: "pair" }, svg);
    [[x.produced, "bar-make", -bar - 1], [x.consumed, "bar-use", 1]].forEach(([v, c, dx]) => {
      const y = Y(v);
      const h = Math.max(1, Y(0) - y);
      const r = Math.min(4, bar / 2, h);
      const x0 = X(i) + dx;
      el("path", { d: `M${x0} ${y + h}V${y + r}q0 ${-r} ${r} ${-r}h${bar - 2 * r}q${r} 0 ${r} ${r}V${y + h}z`, class: c }, g);
    });
    el("text", { x: X(i), y: H - 9, "text-anchor": "middle", class: "tick" }, svg, slot < 30 ? MONTHS[i][0] : MONTHS[i]);
    return g;
  });
  const tip = readout(box);
  const lift = (k) => groups.forEach((g, i) => g.classList.toggle("dim", k >= 0 && i !== k));
  interact(svg, 12, X, (i) => {
    lift(i);
    tip.show(X(i), MONTHS_FULL[i], [
      [`${num(months[i].produced)} kWh`, names[0].toLowerCase(), "--series-make"],
      [`${num(months[i].consumed)} kWh`, names[1].toLowerCase(), "--series-use"],
    ]);
  }, () => {
    lift(-1);
    tip.hide();
  });

  table(tableBox, ["Mese", `${names[0]} (kWh)`, `${names[1]} (kWh)`], months.map((x, i) => [MONTHS_FULL[i], num(x.produced), num(x.consumed)]));
}
