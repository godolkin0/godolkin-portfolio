// The house that builds itself while you answer. One function: state in, SVG
// markup out. Every value drawn here comes from our own answers and numbers,
// never from text somebody typed.
//
// Drawn on a 640 square. A phone shows a horizontal band of it (y 150 to 490)
// and a tall desktop column a vertical one (x 90 to 550), so everything that
// matters sits inside both.

const lerp = (a, b, t) => a + (b - a) * t;
const pts = (list) => list.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");

const GROUND = 478;

// Half-width of the building for each roof size.
const HALF = { s: 122, m: 150, l: 182, xl: 206, nonso: 160 };

function plane(s) {
  const business = s.tipo === "azienda";
  const half = business ? 214 : HALF[s.spazio] ?? 160;
  const flat = s.tetto === "piano";
  const eave = business ? 352 : flat ? 338 : 356;
  const ridge = business ? (flat ? 306 : 286) : flat ? 288 : 252;
  const inset = flat ? 26 : business ? 20 : 34;
  const over = flat ? 0 : 12;
  return {
    half, flat, business, eave, ridge,
    // u runs left to right, v from the ridge down to the eave.
    at: (u, v) => {
      const left = lerp(320 - half + inset, 320 - half - over, v);
      const right = lerp(320 + half - inset, 320 + half + over, v);
      return [lerp(left, right, u), lerp(ridge, eave, v)];
    },
  };
}

// Where the sun stands when it hits this roof best, and how strong it is. East
// on the right, as on the compass the visitor has just tapped. The western side
// stays low because the logo sits in the top left corner on a phone.
const SUN = {
  S: [345, 186, 1], SE: [428, 196, 0.93], SO: [140, 268, 0.93],
  E: [512, 226, 0.8], O: [100, 288, 0.8],
  NE: [496, 214, 0.66], NO: [108, 280, 0.66], N: [345, 214, 0.58],
};

function panelsMarkup(p, count, glow) {
  if (!count) return "";
  const shown = p.business ? Math.min(60, Math.max(8, Math.round(count / 6))) : Math.min(44, count);
  const rows = p.business ? (shown <= 24 ? 2 : 3) : shown <= 5 ? 1 : shown <= 14 ? 2 : shown <= 27 ? 3 : 4;
  const cols = Math.ceil(shown / rows);
  // Room for the widest layout this roof takes, so panels keep a believable
  // shape instead of stretching to fill the roof.
  const slots = Math.max(cols, p.business ? 16 : [0, 6, 8, 9, 11][rows]);
  const usable = 0.9;
  const w = usable / slots;
  const top = p.flat ? 0.12 : 0.13;
  const h = (p.flat ? 0.78 : 0.76) / rows;
  const start = (1 - w * cols) / 2;
  let out = "";
  let n = 0;
  for (let r = 0; r < rows; r += 1) {
    for (let c = 0; c < cols; c += 1) {
      if (n >= shown) break;
      const u0 = start + c * w + w * 0.05;
      const u1 = start + (c + 1) * w - w * 0.05;
      const v0 = top + r * h + (p.flat ? h * 0.12 : h * 0.04);
      const v1 = top + (r + 1) * h - (p.flat ? h * 0.3 : h * 0.04);
      const a = p.at(u0, v0);
      const b = p.at(u1, v0);
      const d = p.at(u1, v1);
      const e = p.at(u0, v1);
      const mid = (x, y, t) => [lerp(x[0], y[0], t), lerp(x[1], y[1], t)];
      const lift = p.flat ? 7 : 0;
      const A = [a[0], a[1] - lift];
      const B = [b[0], b[1] - lift];
      out += `<g class="pv" style="--i:${n}">`;
      if (p.flat) out += `<polygon points="${pts([A, B, [b[0], b[1] + 5], [a[0], a[1] + 5]])}" class="pv-back"/>`;
      out += `<polygon points="${pts([A, B, d, e])}" class="pv-face"/>`;
      out += `<polygon points="${pts([A, mid(A, B, 0.62), mid(e, d, 0.28), e])}" class="pv-shine" style="opacity:${(0.05 + glow * 0.2).toFixed(2)}"/>`;
      out += `<path d="M${mid(A, B, 0.5).join(" ")}L${mid(e, d, 0.5).join(" ")}M${mid(A, e, 0.5).join(" ")}L${mid(B, d, 0.5).join(" ")}" class="pv-line"/>`;
      out += `</g>`;
      n += 1;
    }
  }
  return out;
}

function tree(x, y, k) {
  return `<g transform="translate(${x} ${y}) scale(${k})"><path d="M-5 0h10l-2-46h-6z" class="trunk"/><circle cx="0" cy="-74" r="38" class="leaf"/><circle cx="-24" cy="-54" r="26" class="leaf"/><circle cx="25" cy="-56" r="27" class="leaf-2"/></g>`;
}

export function drawScene(s) {
  const p = plane(s);
  const night = s.time === "night";
  const [sx, sy, strength] = SUN[s.orientamento] ?? [320, 192, 0.85];
  const power = p.flat ? 0.95 : strength;
  const L = 320 - p.half;
  const R = 320 + p.half;
  const wallTop = p.eave;
  const has = (x) => s.extra?.includes(x);
  const o = [];

  // Sky objects
  if (night) {
    o.push('<g class="stars">' + [[120, 190], [178, 160], [250, 205], [402, 172], [470, 214], [536, 178], [96, 262], [560, 262], [330, 158]]
      .map(([x, y], i) => `<circle cx="${x}" cy="${y}" r="${i % 3 ? 1.4 : 2.1}"/>`).join("") + "</g>");
    o.push('<path d="M462 178a24 24 0 1 0 22 34a19 19 0 0 1-22-34z" class="moon"/>');
  } else {
    const x = p.flat ? 345 : sx;
    const y = p.flat ? 186 : sy;
    o.push(`<g class="sun" style="transform:translate(${x}px,${y}px);opacity:${(0.45 + power * 0.55).toFixed(2)}"><circle r="46" class="sun-halo"/><circle r="25" class="sun-disc"/></g>`);
  }

  // Hills and ground
  o.push(`<path d="M-200 ${GROUND - 26}C-60 ${GROUND - 78} 60 ${GROUND - 62} 180 ${GROUND - 34}S460 ${GROUND - 84} 620 ${GROUND - 40}S800 ${GROUND - 60} 860 ${GROUND - 40}V900H-200Z" class="hill"/>`);
  o.push(`<rect x="-200" y="${GROUND}" width="1060" height="420" class="ground"/>`);

  // Grid pole, the thing you stop depending on
  o.push(`<g class="pole"><path d="M566 ${GROUND}V292M548 306H584M552 322H580"/><path d="M566 306C620 330 700 322 860 300M548 306C${R + 40} 344 ${R + 20} ${wallTop + 8} ${R} ${wallTop + 14}" class="wire"/></g>`);

  if (s.ombra === "poca") o.push(tree(L - 46, GROUND, 1));
  if (s.ombra === "molta") o.push(tree(L - 38, GROUND, 1.75));

  // Building
  if (p.business) {
    o.push(`<rect x="${L}" y="${wallTop}" width="${p.half * 2}" height="${GROUND - wallTop}" class="wall"/>`);
    let ribs = "";
    for (let x = L + 14; x < R; x += 14) ribs += `M${x} ${wallTop}V${GROUND}`;
    o.push(`<path d="${ribs}" class="ribs"/>`);
    o.push(`<rect x="${L + 22}" y="${wallTop + 22}" width="${p.half * 2 - 44}" height="16" class="glass ${night ? "lit" : ""}"/>`);
    for (const x of [L + 46, L + 142]) {
      o.push(`<rect x="${x}" y="${GROUND - 62}" width="74" height="62" class="gate"/><path d="M${x} ${GROUND - 46}h74M${x} ${GROUND - 31}h74M${x} ${GROUND - 16}h74" class="gate-line"/>`);
    }
    o.push(`<rect x="${R - 92}" y="${GROUND - 58}" width="26" height="58" class="door"/>`);
  } else {
    o.push(`<rect x="${L}" y="${wallTop}" width="${p.half * 2}" height="${GROUND - wallTop}" class="wall"/>`);
    o.push(`<rect x="${L}" y="${wallTop}" width="${p.half * 2}" height="10" class="wall-shade"/>`);
    const windows = p.half > 170 ? [L + 74, L + 134, R - 118] : p.half > 130 ? [L + 74, R - 108] : [L + 64];
    for (const x of windows) {
      o.push(`<rect x="${x}" y="${wallTop + 32}" width="40" height="42" class="glass ${night ? "lit" : ""}"/><path d="M${x + 20} ${wallTop + 32}v42M${x - 4} ${wallTop + 76}h48" class="frame"/>`);
    }
    o.push(`<rect x="${R - 56}" y="${GROUND - 78}" width="34" height="78" class="door"/><circle cx="${R - 28}" cy="${GROUND - 38}" r="2" class="knob"/>`);
  }

  // Roof
  const roof = [p.at(0, 0), p.at(1, 0), p.at(1, 1), p.at(0, 1)];
  const material = s.eternit ? "roof-eternit" : p.flat ? "roof-flat" : p.business ? "roof-metal" : "roof-tile";
  if (!p.flat && !p.business) o.push(`<rect x="${320 + p.half * 0.5}" y="${p.ridge - 22}" width="22" height="40" class="chimney"/>`);
  o.push(`<polygon points="${pts(roof)}" class="${material}"/>`);
  if (!p.flat) {
    let lines = "";
    const step = p.business || s.eternit ? 26 : 18;
    for (let i = 1; i < step; i += 1) {
      const a = p.at(i / step, 0);
      const b = p.at(i / step, 1);
      lines += `M${a[0].toFixed(1)} ${a[1].toFixed(1)}L${b[0].toFixed(1)} ${b[1].toFixed(1)}`;
    }
    if (!p.business && !s.eternit) {
      for (let j = 1; j < 6; j += 1) {
        const a = p.at(0, j / 6);
        const b = p.at(1, j / 6);
        lines += `M${a[0].toFixed(1)} ${a[1].toFixed(1)}L${b[0].toFixed(1)} ${b[1].toFixed(1)}`;
      }
    }
    o.push(`<path d="${lines}" class="roof-line"/>`);
  }
  const eaveL = p.at(0, 1);
  const eaveR = p.at(1, 1);
  o.push(`<path d="M${eaveL.join(" ")}L${eaveR.join(" ")}" class="eave"/>`);

  o.push(panelsMarkup(p, s.panels ?? 0, night ? 0 : power));

  // The tree's shadow, cut to the edge of the roof.
  if ((s.ombra === "poca" || s.ombra === "molta") && !night) {
    const big = s.ombra === "molta";
    const [cx, cy] = p.at(big ? 0.2 : 0.06, 0.72);
    const k = big ? 2.1 : 1;
    o.push(`<clipPath id="roof-cut"><polygon points="${pts(roof)}"/></clipPath>`);
    o.push(`<g clip-path="url(#roof-cut)"><path class="cast" d="M${cx - 62 * k} ${cy + 70}c-6 ${-52 * k} 14 ${-72 * k} ${38 * k} ${-70 * k}c${10 * k} ${-26 * k} ${46 * k} ${-24 * k} ${54 * k} ${2 * k}c${26 * k} ${2 * k} ${36 * k} ${34 * k} ${22 * k} ${68 * k + 20}z"/></g>`);
  }

  // Things on and around the house
  const bx = L + 18;
  const by = GROUND - 66;
  if (s.battery) {
    o.push(`<g class="battery"><rect x="${bx}" y="${by}" width="30" height="52" rx="3" class="box"/><rect x="${bx + 5}" y="${by + (night ? 14 : 8)}" width="20" height="${night ? 32 : 38}" rx="1.5" class="charge"/><path d="M${bx + 17} ${by + 15}l-7 13h5l-2 10 8-14h-5z" class="bolt"/></g>`);
  }
  if (has("clima")) o.push(`<g class="unit"><rect x="${320 - 16}" y="${wallTop + 40}" width="36" height="24" rx="2"/><circle cx="${320 + 2}" cy="${wallTop + 52}" r="8"/></g>`);
  if (has("pompa")) o.push(`<g class="unit"><rect x="${L - 44}" y="${GROUND - 42}" width="38" height="40" rx="3"/><circle cx="${L - 25}" cy="${GROUND - 22}" r="13"/><path d="M${L - 25} ${GROUND - 33}v22M${L - 36} ${GROUND - 22}h22"/></g>`);
  if (has("auto")) {
    const x = Math.min(R - 18, 452);
    o.push(`<g class="car" transform="translate(${x} ${GROUND + 6})"><path d="M0 0v-18c0-5 4-7 9-8l10-2 14-14c3-3 6-4 10-4h28c5 0 8 2 11 6l9 13 10 3c5 1 7 4 7 9V0z" class="car-body"/><path d="M27-30l10-10h15v10zM57-40h14c3 0 5 1 7 4l4 6H57z" class="car-glass"/><circle cx="24" cy="0" r="10" class="wheel"/><circle cx="84" cy="0" r="10" class="wheel"/></g>`);
  }

  // Energy on the move
  if (s.panels) {
    const down = p.at(0.12, 0.96);
    const lines = [];
    if (!night) {
      lines.push([`M${down[0].toFixed(0)} ${down[1].toFixed(0)}V${by - 2}`, "sunflow"]);
      if (!s.battery) lines.push([`M${bx + 15} ${by}V${GROUND - 24}H${R - 60}`, "sunflow"]);
      else lines.push([`M${bx + 32} ${by + 30}H${R - 60}`, "sunflow"]);
      lines.push([`M${R} ${wallTop + 14}C${R + 20} ${wallTop + 8} ${R + 40} 344 548 306`, "gridflow"]);
    } else if (s.battery) {
      lines.push([`M${bx + 32} ${by + 30}H${R - 60}`, "sunflow"]);
    } else {
      lines.push([`M548 306C${R + 40} 344 ${R + 20} ${wallTop + 8} ${R} ${wallTop + 14}`, "gridflow in"]);
    }
    o.push(lines.map(([d, c]) => `<path d="${d}" class="flow ${c}"/>`).join(""));
  }

  return o.join("");
}
