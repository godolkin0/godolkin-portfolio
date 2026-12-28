// The order in which people get called, and the four numbers above the list.
// Pure functions: scripts/verify-solar.mjs checks them with a fixed clock.

export const STATUSES = {
  nuovo: "Nuovo",
  non_risponde: "Non risponde",
  appuntamento: "Appuntamento",
  preventivo: "Preventivo inviato",
  vinto: "Vinto",
  perso: "Perso",
};

export const VIEWS = {
  chiamare: { name: "Da chiamare", has: ["nuovo", "non_risponde"] },
  corso: { name: "In corso", has: ["appuntamento", "preventivo"] },
  chiusi: { name: "Chiusi", has: ["vinto", "perso"] },
};

const romeHour = new Intl.DateTimeFormat("en-GB", { hour: "numeric", hourCycle: "h23", timeZone: "Europe/Rome" });

// Whether this is a moment the person said was fine. Asked on the form, so
// ringing somebody at nine who wrote "after six" throws the answer away.
export function dueNow(callback, now = new Date()) {
  const h = Number(romeHour.format(now));
  if (callback === "mattina") return h >= 8 && h < 13;
  if (callback === "pomeriggio") return h >= 13 && h < 18;
  if (callback === "sera") return h >= 18 && h < 21;
  return h >= 8 && h < 21;
}

const RANK = { alta: 0, media: 1, bassa: 2 };

// Reachable now, then priority, then the freshest: interest cools quickly.
// Somebody who did not pick up goes behind everyone not tried yet.
export function sortQueue(rows, now = new Date()) {
  const key = (r) => [
    r.status === "non_risponde" ? 1 : 0,
    dueNow(r.callback, now) ? 0 : 1,
    RANK[r.band] ?? 3,
    -Date.parse(r.created_at),
  ];
  return [...rows].sort((a, b) => {
    const x = key(a);
    const y = key(b);
    const i = x.findIndex((v, n) => v !== y[n]);
    return i < 0 ? 0 : x[i] - y[i];
  });
}

export const worth = (r) => r.result.options[r.result.suggested].price.mid;

export function kpis(rows) {
  const waits = rows
    .filter((r) => r.first_contact_at)
    .map((r) => Date.parse(r.first_contact_at) - Date.parse(r.created_at))
    .sort((a, b) => a - b);
  const mid = waits.length >> 1;
  const sum = (list) => list.reduce((t, r) => t + worth(r), 0);
  const open = rows.filter((r) => VIEWS.corso.has.includes(r.status));
  const won = rows.filter((r) => r.status === "vinto");
  return {
    toCall: rows.filter((r) => r.status === "nuovo").length,
    // The median, because one request left over a weekend would ruin a mean.
    wait: waits.length ? (waits.length % 2 ? waits[mid] : (waits[mid - 1] + waits[mid]) / 2) : null,
    open: { count: open.length, worth: sum(open) },
    won: { count: won.length, worth: sum(won) },
  };
}

export function ago(ms) {
  const min = Math.floor(ms / 60000);
  if (min < 1) return "meno di un minuto";
  if (min < 60) return `${min} min`;
  const h = Math.floor(min / 60);
  if (h < 24) return h === 1 ? "1 ora" : `${h} ore`;
  const d = Math.floor(h / 24);
  return d === 1 ? "1 giorno" : `${d} giorni`;
}
