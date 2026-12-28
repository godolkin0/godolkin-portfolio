// The estimate itself. Pure functions, no DOM, no network, no clock: the same
// file runs in the visitor's browser and in api/solar-lead.js, which recomputes
// every figure from the answers instead of trusting the numbers it was sent.
//
// Three stages, each checkable on its own:
//   1. sun      monthly irradiation -> hourly output of one kWp on this roof
//   2. use      that output against an hourly consumption profile, with and
//               without a battery, for typical days of every month
//   3. money    price range, tax deduction, yearly saving, payback
//
// Stage 1 is calibrated against published PVGIS 5.3 figures. The comparison
// lives in scripts/verify-solar.mjs and runs on every deploy.

import { zoneForCap } from "./sole.js";

const RAD = Math.PI / 180;
const DAYS = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
// Klein's average day of each month: the day whose sun stands in for the month.
const MID_DAY = [17, 47, 75, 105, 135, 162, 198, 228, 258, 288, 318, 344];
const HOURS = Array.from({ length: 24 }, (_, h) => h);

// Share of the module's rated output that reaches the meter, before the summer
// heat penalty. One number, fitted once to the PVGIS tables.
const SYSTEM = 0.862;
const HEAT = [0, 0, 0.012, 0.03, 0.05, 0.075, 0.087, 0.084, 0.055, 0.028, 0.006, 0];
const GROUND = 0.2;

// Degrees from south, east negative, the PVGIS convention.
export const ORIENTATIONS = {
  S: 0, SE: -45, SO: 45, E: -90, O: 90, NE: -135, NO: 135, N: 180,
};

// ---------------------------------------------------------------- 1. sun ---

// kWh per kWp for each hour of the average day of month `m`.
export function hourlyYield(zone, m, tilt, azimuth) {
  const lat = zone.lat * RAD;
  const decl = 23.45 * RAD * Math.sin((2 * Math.PI * (284 + MID_DAY[m])) / 365);
  const sunset = Math.acos(Math.max(-1, Math.min(1, -Math.tan(lat) * Math.tan(decl))));
  const h0 =
    (24 / Math.PI) * 1.367 * (1 + 0.033 * Math.cos((2 * Math.PI * MID_DAY[m]) / 365)) *
    (Math.cos(lat) * Math.cos(decl) * Math.sin(sunset) + sunset * Math.sin(lat) * Math.sin(decl));
  const ghi = zone.ghi[m];
  const kt = Math.min(0.8, Math.max(0.2, ghi / h0));

  // Erbs, Klein and Duffie: how much of the month's light is diffuse.
  const diffuseShare =
    sunset < 81.4 * RAD
      ? 1.391 - 3.56 * kt + 4.189 * kt ** 2 - 2.137 * kt ** 3
      : 1.311 - 3.022 * kt + 3.427 * kt ** 2 - 1.821 * kt ** 3;
  const diffuseDay = ghi * diffuseShare;

  const b = tilt * RAD;
  const g = azimuth * RAD;
  // Collares-Pereira and Rabl: spreading a daily total over its hours.
  const a1 = 0.409 + 0.5016 * Math.sin(sunset - 60 * RAD);
  const b1 = 0.6609 - 0.4767 * Math.sin(sunset - 60 * RAD);
  const span = Math.sin(sunset) - sunset * Math.cos(sunset);

  return HOURS.map((h) => {
    let sum = 0;
    // Four samples an hour, so the first and last light are not all or nothing.
    for (const q of [0.125, 0.375, 0.625, 0.875]) {
      const w = (h + q - 12) * 15 * RAD;
      if (Math.abs(w) >= sunset) continue;
      const rd = ((Math.PI / 24) * (Math.cos(w) - Math.cos(sunset))) / span;
      const rt = rd * (a1 + b1 * Math.cos(w));
      const total = Math.max(0, rt * ghi);
      const diffuse = Math.min(total, Math.max(0, rd * diffuseDay));
      const beam = total - diffuse;
      const cosZ = Math.cos(lat) * Math.cos(decl) * Math.cos(w) + Math.sin(lat) * Math.sin(decl);
      const cosI =
        Math.sin(decl) * Math.sin(lat) * Math.cos(b) -
        Math.sin(decl) * Math.cos(lat) * Math.sin(b) * Math.cos(g) +
        Math.cos(decl) * Math.cos(lat) * Math.cos(b) * Math.cos(w) +
        Math.cos(decl) * Math.sin(lat) * Math.sin(b) * Math.cos(g) * Math.cos(w) +
        Math.cos(decl) * Math.sin(b) * Math.sin(g) * Math.sin(w);
      const rb = Math.max(0, cosI) / Math.max(0.087, cosZ);
      // Hay and Davies: part of the diffuse light comes from around the sun.
      const ext = 1.367 * Math.max(0.087, cosZ);
      const ani = Math.min(1, beam / ext);
      const sky = diffuse * (ani * rb + ((1 - ani) * (1 + Math.cos(b))) / 2);
      sum += beam * rb + sky + (total * GROUND * (1 - Math.cos(b))) / 2;
    }
    return (sum / 4) * SYSTEM * (1 - HEAT[m]);
  });
}

export function monthlyYield(zone, tilt, azimuth) {
  return DAYS.map((d, m) => d * hourlyYield(zone, m, tilt, azimuth).reduce((a, x) => a + x, 0));
}

export function annualYield(zone, tilt, azimuth) {
  return monthlyYield(zone, tilt, azimuth).reduce((a, x) => a + x, 0);
}

// ---------------------------------------------------------------- 2. use ---

const norm = (a) => {
  const t = a.reduce((x, y) => x + y, 0);
  return a.map((x) => x / t);
};

// Hour by hour shape of a day's consumption. Only the shape counts: each one
// is scaled so its 24 hours add up to 1.
const DAY = {
  // hours:       0   1   2   3   4   5   6   7   8   9  10  11  12  13  14  15  16  17  18  19  20  21  22  23
  fuori: norm([2.4, 2.1, 2.0, 2.0, 2.0, 2.2, 3.6, 5.0, 3.6, 2.6, 2.5, 2.5, 2.7, 2.7, 2.5, 2.5, 2.8, 4.4, 7.0, 9.0, 9.4, 8.4, 6.4, 4.0]),
  misto: norm([2.3, 2.0, 1.9, 1.9, 1.9, 2.1, 3.3, 4.6, 4.3, 3.9, 3.9, 4.1, 4.8, 4.6, 3.9, 3.7, 3.9, 4.8, 6.4, 7.8, 8.0, 7.2, 5.5, 3.5]),
  casa: norm([2.2, 1.9, 1.8, 1.8, 1.8, 2.0, 3.0, 4.2, 4.9, 5.0, 5.0, 5.2, 6.0, 5.6, 4.9, 4.7, 4.7, 5.1, 5.9, 6.8, 6.8, 6.1, 4.7, 3.1]),
  autoNotte: norm([6, 6, 6, 5, 4, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 5, 6]),
  autoGiorno: norm([3, 3, 3, 2, 1, 0, 0, 0, 1, 3, 5, 6, 6, 6, 5, 3, 1, 0, 0, 0, 0, 0, 2, 3]),
  pompa: norm([3, 3, 3, 3, 3.2, 4, 5.4, 5.8, 5.2, 4.6, 4.2, 4, 3.8, 3.8, 3.8, 3.9, 4.2, 4.8, 5.4, 5.6, 5.2, 4.6, 3.8, 3.2]),
  clima: norm([2, 1, 1, 1, 1, 1, 1, 1, 1, 2, 3, 5, 7, 8, 9, 9, 8, 7, 6, 6, 7, 7, 6, 4]),
  turno1: norm([1, 1, 1, 1, 1, 1.4, 3, 6, 9, 10, 10, 10, 8, 9, 10, 10, 9, 6, 3, 1.6, 1.2, 1, 1, 1]),
  turni2: norm([1.2, 1.2, 1.2, 1.2, 1.4, 3, 7, 8, 8, 8, 8, 8, 8, 8, 8, 8, 8, 8, 8, 8, 7.5, 5, 1.8, 1.2]),
  h24: norm(Array(24).fill(1)),
};

// Share of the year's consumption that falls in each month.
const YEAR = {
  casa: norm([1.1, 0.98, 0.98, 0.93, 0.92, 0.98, 1.1, 1.0, 0.95, 0.97, 1.03, 1.1]),
  pompa: norm([21, 17, 13, 7, 2, 0, 0, 0, 1, 6, 14, 19]),
  clima: norm([0, 0, 0, 0, 4, 22, 34, 30, 10, 0, 0, 0]),
  piatto: norm(DAYS),
};

// What the household plans to add, in kWh a year.
export const EXTRAS = {
  auto: { label: "auto elettrica", kwh: 2000 },
  pompa: { label: "pompa di calore", kwh: 3000 },
  clima: { label: "climatizzatori", kwh: 600 },
  induzione: { label: "piano a induzione", kwh: 400 },
};

// Business hours. `week` is [share of days, share of a full day's consumption].
const SHIFTS = {
  giorno: { shape: "turno1", week: [[5 / 7, 1], [2 / 7, 0.25]] },
  sabato: { shape: "turno1", week: [[6 / 7, 1], [1 / 7, 0.25]] },
  turni: { shape: "turni2", week: [[5 / 7, 1], [2 / 7, 0.3]] },
  continuo: { shape: "h24", week: [[1, 1]] },
};

// Returns load(month) -> list of { share, hours[24] in kWh }.
function buildLoad(answers, yearKwh) {
  if (answers.tipo === "azienda") {
    const s = SHIFTS[answers.turni] ?? SHIFTS.giorno;
    const mean = s.week.reduce((a, [share, level]) => a + share * level, 0);
    return (m) => {
      const day = (yearKwh * YEAR.piatto[m]) / DAYS[m] / mean;
      return s.week.map(([share, level]) => {
        // On a closed day what is left running is flat: fridges, servers.
        const shape = level === 1 ? DAY[s.shape] : DAY.h24;
        return { share, hours: shape.map((x) => x * day * level) };
      });
    };
  }
  const extras = answers.extra ?? [];
  const parts = [[yearKwh, YEAR.casa, DAY[answers.presenza] ?? DAY.misto]];
  if (extras.includes("auto")) {
    parts.push([EXTRAS.auto.kwh, YEAR.piatto, answers.presenza === "casa" ? DAY.autoGiorno : DAY.autoNotte]);
  }
  if (extras.includes("pompa")) parts.push([EXTRAS.pompa.kwh, YEAR.pompa, DAY.pompa]);
  if (extras.includes("clima")) parts.push([EXTRAS.clima.kwh, YEAR.clima, DAY.clima]);
  if (extras.includes("induzione")) parts.push([EXTRAS.induzione.kwh, YEAR.casa, DAY.misto]);
  return (m) => [
    {
      share: 1,
      hours: HOURS.map((h) => parts.reduce((a, [k, y, d]) => a + (k * y[m] * d[h]) / DAYS[m], 0)),
    },
  ];
}

// An average day hides the point of a battery: sunny days overflow and cloudy
// ones fall short. Each month is split into three kinds of day that add back up
// to its average, further apart in winter than in summer.
function dayTypes(kt) {
  const v = Math.min(1, Math.max(0.5, 1 - (kt - 0.4) / 0.3));
  return [
    [0.38, 1 + 0.62 * v],
    [0.32, 1 - 0.06 * v],
    [0.3, 1 - (0.62 * 0.38 - 0.06 * 0.32) * (v / 0.3)],
  ];
}

// People switch things on and off within the hour, clouds pass. Hourly averages
// line the two up better than life does, so direct use is trimmed. A battery
// has the same problem in the evening, when the oven asks for more than it can
// give, and it never uses quite all of its nameplate.
const MATCH = 0.86;
const BATTERY_MATCH = 0.8;
const BATTERY_REAL = 0.9;
const ROUND_TRIP = 0.88;

// `zone` + roof + load -> a year of energy. Exported so the checks can hold it
// against published self-sufficiency figures.
export function simulate({ zone, tilt, azimuth, shade = 1, kwp, battery, answers, yearKwh }) {
  const perKwp = DAYS.map((_, m) => hourlyYield(zone, m, tilt, azimuth));
  return runYear({ perKwp, kwp, shade, load: buildLoad(answers, yearKwh), battery, kts: clearness(zone) });
}

// Share of the sunlight above the atmosphere that reaches the ground.
function clearness(zone) {
  const lat = zone.lat * RAD;
  return zone.ghi.map((g, m) => {
    const decl = 23.45 * RAD * Math.sin((2 * Math.PI * (284 + MID_DAY[m])) / 365);
    const ws = Math.acos(-Math.tan(lat) * Math.tan(decl));
    return g / ((24 / Math.PI) * 1.367 * (Math.cos(lat) * Math.cos(decl) * Math.sin(ws) + ws * Math.sin(lat) * Math.sin(decl)));
  });
}

function runYear({ perKwp, kwp, shade, load, battery, kts }) {
  const out = { produced: 0, used: 0, consumed: 0, exported: 0, months: [] };
  const room = battery * BATTERY_REAL;
  const power = Math.min(5, battery * 0.5);
  for (let m = 0; m < 12; m += 1) {
    const month = { produced: 0, consumed: 0, used: 0 };
    for (const { share: loadShare, hours } of load(m)) {
      for (const [sunShare, sun] of dayTypes(kts[m])) {
        const days = DAYS[m] * loadShare * sunShare;
        let stored = 0;
        let day;
        // Three passes, so the battery starts the day where a normal night
        // would have left it and not empty.
        for (let pass = 0; pass < 3; pass += 1) {
          day = { produced: 0, consumed: 0, used: 0 };
          for (let h = 0; h < 24; h += 1) {
            const make = perKwp[m][h] * kwp * shade * sun;
            const need = hours[h];
            const direct = Math.min(make, need) * MATCH;
            let spare = make - direct;
            let missing = need - direct;
            const charge = Math.min(spare, power, room - stored);
            stored += charge;
            spare -= charge;
            const discharge = Math.min(missing * BATTERY_MATCH, power, stored * ROUND_TRIP);
            stored -= discharge / ROUND_TRIP;
            missing -= discharge;
            day.produced += make;
            day.consumed += need;
            day.used += direct + discharge;
          }
        }
        month.produced += day.produced * days;
        month.consumed += day.consumed * days;
        month.used += day.used * days;
      }
    }
    out.months.push(month);
    out.produced += month.produced;
    out.consumed += month.consumed;
    out.used += month.used;
  }
  // Energy lost inside the battery is neither used nor sold.
  const throughBattery = battery > 0 ? out.used * (1 / ROUND_TRIP - 1) * 0.5 : 0;
  out.exported = Math.max(0, out.produced - out.used - throughBattery);
  return out;
}

// -------------------------------------------------------------- 3. money ---

// Straight line between the two rows on either side; past the ends, the unit
// price of the last row.
export function priceAt(table, size) {
  const rows = table;
  if (size <= rows[0][0]) {
    const k = size / rows[0][0];
    // Small jobs do not get proportionally cheaper: half the price is fixed.
    return [rows[0][1], rows[0][2]].map((p) => p * (0.5 + 0.5 * k));
  }
  for (let i = 1; i < rows.length; i += 1) {
    if (size <= rows[i][0]) {
      const [s0, l0, h0] = rows[i - 1];
      const [s1, l1, h1] = rows[i];
      const t = (size - s0) / (s1 - s0);
      return [l0 + t * (l1 - l0), h0 + t * (h1 - h0)];
    }
  }
  const [s, l, h] = rows[rows.length - 1];
  return [(l / s) * size, (h / s) * size];
}

const roundTo = (x, step) => Math.round(x / step) * step;

export function yearlyKwh(answers, config) {
  const e = config.energy;
  const business = answers.tipo === "azienda";
  if (Number(answers.kwhAnno) > 0) return Number(answers.kwhAnno);
  const euro = Number(answers.bolletta) * 12 - (business ? e.businessFixed : e.homeFixed);
  return Math.max(business ? 2000 : 900, euro / (business ? e.businessPrice : e.homePrice));
}

const SHADE = { nessuna: 1, poca: 0.9, molta: 0.75 };
// Free roof in square metres for each answer. "Non so" does not limit the size,
// it is flagged for the call instead.
export const AREAS = { s: 22, m: 38, l: 75, xl: 160 };

function tiltFor(answers) {
  if (answers.tetto === "piano") return { tilt: 10, azimuth: 0 };
  // Not sure which way it faces: count on east or west, never on south.
  const azimuth = ORIENTATIONS[answers.orientamento] ?? 90;
  return { tilt: answers.tipo === "azienda" ? 10 : 20, azimuth };
}

function cashflow(price, option, config) {
  const e = config.energy;
  const rows = [-price];
  for (let y = 1; y <= e.years; y += 1) {
    const keep = (1 - e.degradation) ** (y - 1);
    const back = y <= config.tax.years ? option.deduction / config.tax.years : 0;
    rows.push(rows[y - 1] + option.grossSaving * keep - option.upkeep + back);
  }
  return rows;
}

export function paybackYears(rows) {
  for (let y = 1; y < rows.length; y += 1) {
    if (rows[y] >= 0) return y - 1 + -rows[y - 1] / (rows[y] - rows[y - 1]);
  }
  return null;
}

function distanceKm(a, b) {
  const x = (b.lon - a.lon) * RAD * Math.cos(((a.lat + b.lat) / 2) * RAD);
  const y = (b.lat - a.lat) * RAD;
  return Math.round(Math.hypot(x, y) * 6371);
}

// answers -> everything the result page, the email and the sales panel show.
// Returns null when the postcode is not Italian.
export function estimate(answers, config) {
  const zone = zoneForCap(answers.cap);
  if (!zone) return null;

  const business = answers.tipo === "azienda";
  const { panel, limits, prices, energy } = config;
  const { tilt, azimuth } = tiltFor(answers);
  const shade = SHADE[answers.ombra] ?? 1;
  const perKwp = DAYS.map((_, m) => hourlyYield(zone, m, tilt, azimuth));
  const yieldKwp = perKwp.reduce((a, day, m) => a + DAYS[m] * day.reduce((x, y) => x + y, 0), 0) * shade;
  const best = annualYield(zone, 35, 0);
  const kts = clearness(zone);

  const current = yearlyKwh(answers, config);
  const extras = business ? [] : (answers.extra ?? []).filter((k) => EXTRAS[k]);
  const added = extras.reduce((a, k) => a + EXTRAS[k].kwh, 0);
  const consumption = current + added;
  const load = buildLoad({ ...answers, extra: extras }, current);

  const flat = answers.tetto === "piano";
  const perPanel = flat ? panel.m2Flat : panel.m2Pitched;
  const area = business ? Number(answers.mq) || null : AREAS[answers.spazio] ?? null;
  const byArea = area ? Math.floor(area / perPanel) : Infinity;
  const kwpMax = business ? limits.businessKwp : limits.homeKwp;

  function option(withBattery) {
    // How much of the year's need to produce. A battery makes room for more.
    const target = consumption * (business ? config.sizing.business : withBattery ? config.sizing.homeBattery : config.sizing.home);
    const wanted = Math.ceil((target / yieldKwp) * (1000 / panel.watt));
    const panels = Math.max(
      Math.min(limits.minPanels, byArea),
      Math.min(wanted, byArea, Math.floor((kwpMax * 1000) / panel.watt))
    );
    const kwp = (panels * panel.watt) / 1000;

    let battery = 0;
    if (withBattery) {
      // Enough for the evening and the night, never more than the sun can fill.
      const night = (consumption / 365) * 0.62;
      const spare = ((yieldKwp * kwp) / 365) * 0.75;
      const ideal = Math.min(night, spare);
      battery = config.batterySizes.reduce((a, b) => (Math.abs(b - ideal) < Math.abs(a - ideal) ? b : a));
    }

    const year = runYear({ perKwp, kwp, shade, load, battery, kts });

    let [low, high] = priceAt(business ? prices.business : prices.home, kwp);
    if (flat) [low, high] = [low * (1 + prices.flatRoof), high * (1 + prices.flatRoof)];
    if (shade < 1) [low, high] = [low + panels * prices.optimizer[0], high + panels * prices.optimizer[1]];
    if (battery) {
      const [bl, bh] = priceAt(prices.battery, battery);
      [low, high] = [low + bl, high + bh];
    }
    const step = business ? 500 : 100;
    low = roundTo(low, step);
    high = roundTo(high, step);
    const mid = (low + high) / 2;

    const rate = business || answers.proprieta === "affitto" ? 0
      : answers.primaCasa === "si" ? config.tax.mainHome : config.tax.otherHome;
    const deduction = Math.min(mid, config.tax.cap) * rate;

    const unit = business ? energy.businessPrice : energy.homePrice;
    const upkeep = business ? prices.upkeepBusinessPerKwp * kwp : prices.upkeepHome;
    const grossSaving = year.used * unit + year.exported * energy.exportPrice;

    const o = {
      panels, kwp, battery,
      production: roundTo(year.produced, 50),
      used: Math.round(year.used),
      exported: Math.round(year.exported),
      selfSufficiency: year.used / year.consumed,
      selfConsumption: year.used / year.produced,
      months: year.months.map((x) => ({ produced: Math.round(x.produced), consumed: Math.round(x.consumed) })),
      price: { low, high, mid },
      rate, deduction: Math.round(deduction),
      net: { low: Math.round(low * (1 - rate)), high: Math.round(high * (1 - rate)) },
      grossSaving, upkeep,
      saving: roundTo(grossSaving - upkeep, grossSaving > 10000 ? 100 : 10),
      limitedByRoof: wanted > byArea,
      limitedBySize: wanted > Math.floor((kwpMax * 1000) / panel.watt),
    };
    o.cash = cashflow(mid, o, config).map(Math.round);
    const atLow = paybackYears(cashflow(low, { ...o, deduction: low * rate }, config));
    const atHigh = paybackYears(cashflow(high, { ...o, deduction: high * rate }, config));
    o.payback = { low: atLow, high: atHigh, mid: paybackYears(o.cash) };
    return o;
  }

  const senza = option(false);
  const con = business ? null : option(true);
  let suggested = "senza";
  if (con) {
    const wants = answers.batteria;
    if (wants === "si") suggested = "con";
    else if (wants === "no") suggested = "senza";
    // "Consigliami": take the battery when it lifts independence a lot and
    // does not push the payback out by more than two years.
    else {
      const later = (con.payback.mid ?? 99) - (senza.payback.mid ?? 99);
      suggested = con.selfSufficiency - senza.selfSufficiency > 0.2 && later <= 2 ? "con" : "senza";
    }
  }

  const distance = config.base ? distanceKm(config.base, zone) : null;
  return {
    zone: { name: zone.name },
    distance,
    inArea: distance === null ? null : distance <= config.base.radiusKm,
    business,
    tilt,
    yieldKwp: Math.round(yieldKwp),
    roofQuality: yieldKwp / best,
    consumption: roundTo(consumption, 50),
    currentKwh: roundTo(current, 50),
    addedKwh: added,
    options: { senza, con },
    suggested,
  };
}
