// What happens to a request once it is in: check it, score it, and turn it
// into something a salesperson can read in five seconds before dialling.
//
// Used by api/solar-lead.js and by the sales panel. The customer's page does
// not load it, so nobody sees their own score.

import { CONFIG } from "../config.js";
import { LABELS, dec, dec0, either, eur, label, normalizePhone, num, pct, range, years } from "../format.js";
import { zoneForCap } from "../sole.js";

const pick = (field, value) => (Object.hasOwn(LABELS[field], value) ? value : null);
const text = (value, max) =>
  typeof value === "string"
    ? value.replace(/[\u0000-\u001f\u007f]+/g, " ").replace(/\s+/g, " ").trim().slice(0, max)
    : "";
const between = (value, min, max) => {
  const n = Number(value);
  return Number.isFinite(n) && n >= min && n <= max ? n : null;
};

// Keeps the fields we know, with the values we know. Everything else a
// hand-made request might carry is dropped. Returns null when a figure the
// estimate cannot do without is missing.
export function cleanAnswers(raw) {
  const a = raw && typeof raw === "object" ? raw : {};
  const tipo = pick("tipo", a.tipo);
  const cap = text(a.cap, 5);
  if (!tipo || !zoneForCap(cap)) return null;
  const business = tipo === "azienda";
  const out = {
    tipo,
    cap,
    tetto: pick("tetto", a.tetto) ?? "falde",
    orientamento: pick("orientamento", a.orientamento) ?? "nonso",
    ombra: pick("ombra", a.ombra) ?? "nessuna",
    eternit: a.eternit === true,
    proprieta: pick("proprieta", a.proprieta) ?? "proprietario",
    quando: pick("quando", a.quando) ?? "info",
  };
  const kwh = between(a.kwhAnno, business ? 1000 : 300, business ? 20000000 : 60000);
  const bill = between(a.bolletta, business ? 50 : 15, business ? 500000 : 3000);
  if (kwh) out.kwhAnno = kwh;
  else if (bill) out.bolletta = bill;
  else return null;
  if (business) {
    out.turni = pick("turni", a.turni) ?? "giorno";
    out.mq = between(a.mq, 20, 200000);
  } else {
    out.spazio = pick("spazio", a.spazio) ?? "nonso";
    out.presenza = pick("presenza", a.presenza) ?? "misto";
    out.extra = (Array.isArray(a.extra) ? a.extra : []).filter((x, i, all) => pick("extra", x) && all.indexOf(x) === i);
    out.batteria = pick("batteria", a.batteria) ?? "consiglia";
    out.primaCasa = pick("primaCasa", a.primaCasa) ?? "no";
  }
  return out;
}

export function cleanContact(raw) {
  const c = raw && typeof raw === "object" ? raw : {};
  const email = text(c.email, 200);
  return {
    nome: text(c.nome, 120),
    azienda: text(c.azienda, 160),
    telefono: normalizePhone(c.telefono),
    email: /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) ? email : "",
    richiamata: pick("richiamata", c.richiamata),
    marketing: c.marketing === true,
  };
}

// 0 to 100, with the reasons spelled out. Rules, not a model: a salesperson who
// disagrees with a score can see why it is what it is, and change a number.
export function scoreLead(a, r) {
  const business = a.tipo === "azienda";
  const reasons = [];
  let score = 0;
  const add = (points, why) => {
    score += points;
    if (why) reasons.push({ good: points > 0, text: why });
  };

  if (a.quando === "subito") add(32, "Vuole partire appena possibile");
  else if (a.quando === "trimestre") add(24, "Vuole decidere entro 3 mesi");
  else if (a.quando === "anno") add(10);
  else add(0, "Per ora si sta informando");

  if (a.proprieta === "proprietario") add(20, "Decide in autonomia: l'edificio è di proprietà");
  else if (a.proprieta === "condominio") add(5, "Serve l'accordo del condominio");
  else add(-5, "È in affitto: serve il proprietario");

  const kwh = r.consumption;
  if (business) {
    if (kwh >= 50000) add(24, `Consumi alti: ${num(kwh / 1000)} MWh l'anno`);
    else if (kwh >= 15000) add(17);
    else add(8);
  } else if (kwh >= 4500) add(18, `Consumi alti: ${num(kwh)} kWh l'anno`);
  else if (kwh >= 2700) add(12);
  else add(3, "Consumi bassi: risparmio contenuto");

  if (r.roofQuality >= 0.85) add(12, "Tetto esposto bene");
  else if (r.roofQuality >= 0.7) add(7);
  else add(0, "Tetto poco esposto al sole");
  if (a.ombra === "molta") add(-8, "Tetto in ombra per buona parte del giorno");

  if (r.inArea === true) add(12, `Vicino: ${r.distance} km dalla sede`);
  else if (r.inArea === false) add(-12, `Fuori zona: ${r.distance} km dalla sede`);
  else add(6);

  const best = r.options[r.suggested];
  if (best.payback.mid !== null && best.payback.mid <= 8) add(6);

  score = Math.max(0, Math.min(100, score));
  return { score, band: score >= 65 ? "alta" : score >= 40 ? "media" : "bassa", reasons };
}

export function systemLine(o) {
  return `${num(o.panels)} pannelli, ${dec(o.kwp)} kWp${o.battery ? `, batteria da ${dec0(o.battery)} kWh` : ""}`;
}

// Which make to put forward, going by what the customer answered.
export function propose(a, systems = CONFIG.systems) {
  if (!systems.length) return [];
  const given = (field) => [a[field] ?? []].flat();
  const fits = systems.filter((s) => Object.entries(s.when ?? {}).some(([field, values]) => given(field).some((v) => values.includes(v))));
  if (fits.length) return fits.map((s) => `${s.name}: ${s.why}.`);
  const names = either(systems.map((s) => s.name));
  return [systems.length > 1 ? `${names}: dalle risposte non c'è una preferenza, si decide al sopralluogo.` : `${names}.`];
}

// What to have in front of you when the phone starts ringing.
export function callBrief(lead, systems = CONFIG.systems) {
  const { answers: a, result: r } = lead;
  const o = r.options[r.suggested];
  const who = lead.contact?.nome ? ` ${lead.contact.nome}` : "";
  const bill = a.bolletta
    ? `Spende circa ${eur(a.bolletta)} al mese di luce`
    : `Consuma ${num(a.kwhAnno)} kWh l'anno`;

  const points = [
    `Ha visto questa stima: ${systemLine(o)}, ${range(o.price.low, o.price.high)}.`,
    `${bill}. Risparmio stimato ${eur(o.saving)} l'anno, rientro ${years(o.payback)}.`,
  ];
  if (o.battery) points.push(`Con la batteria copre da solo il ${pct(o.selfSufficiency)} dei consumi, senza il ${pct(r.options.senza.selfSufficiency)}.`);
  if (a.extra?.length) points.push(`Pensa di aggiungere: ${a.extra.map((x) => label("extra", x).toLowerCase()).join(", ")}.`);
  if (o.rate) points.push(`Detrazione calcolata: ${pct(o.rate)}, circa ${eur(Math.round(o.deduction / 100) * 100)} in 10 anni.`);
  if (r.business && o.kwp > 200) points.push("Oltre 200 kWp: serve un progetto dedicato, la stima è solo un ordine di grandezza.");

  const ask = ["L'ultima bolletta, anche in foto."];
  if (a.orientamento === "nonso" && a.tetto === "falde") ask.push("Da che parte guarda il tetto: non lo sapeva, la stima è prudente.");
  if (a.spazio === "nonso" || (a.tipo === "azienda" && !a.mq)) ask.push("Quanto spazio libero c'è sul tetto.");
  if (a.eternit) ask.push("Il tetto è in eternit: va bonificato, e la stima non lo comprende.");
  if (!r.business) ask.push("Se il contatore è monofase o trifase: da lì dipendono inverter e batteria.");
  if (a.ombra !== "nessuna") ask.push("Cosa fa ombra: alberi, camini o edifici vicini.");
  if (a.proprieta === "condominio") ask.push("Se il tetto è comune e chi deve dare l'assenso.");
  if (a.proprieta === "affitto") ask.push("Se il proprietario è d'accordo, e un suo contatto.");
  if (o.limitedByRoof) ask.push("Se c'è un'altra falda o un garage: lo spazio indicato limita l'impianto.");
  ask.push("Un giorno per il sopralluogo.");

  return {
    opening: `Buongiorno${who}, la chiamo per la stima del fotovoltaico a ${r.zone.name} che ha chiesto sul nostro sito.`,
    points,
    propose: propose(a, systems),
    ask,
  };
}

// The estimate without its charts: what the panel and the database need.
export function slim(result) {
  const cut = (o) => {
    if (!o) return null;
    const { months, cash, ...rest } = o;
    return rest;
  };
  return { ...result, options: { senza: cut(result.options.senza), con: cut(result.options.con) } };
}

export const BANDS = { alta: "Priorità alta", media: "Priorità media", bassa: "Priorità bassa" };

// The push notification. No name and no number in it: it travels through a
// messaging service and shows up on a locked screen. Those stay in the panel.
export function alertLines(lead) {
  const { answers: a, result: r } = lead;
  const o = r.options[r.suggested];
  return [
    `${BANDS[lead.band]}: ${r.business ? "azienda" : "casa"}, zona ${r.zone.name}`,
    `${systemLine(o)}, ${range(o.price.low, o.price.high)}`,
    `Tempi: ${label("quando", a.quando).toLowerCase()}. Richiamare: ${label("richiamata", lead.contact.richiamata).toLowerCase()}.`,
  ];
}
