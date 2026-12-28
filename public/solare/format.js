// Italian numbers and the wording of every answer, in one place, so the form,
// the email, the phone alert and the sales panel all say the same thing.

const nf = (o) => new Intl.NumberFormat("it-IT", { useGrouping: "always", ...o });
const whole = nf({ maximumFractionDigits: 0 });
const one = nf({ minimumFractionDigits: 1, maximumFractionDigits: 1 });
const upToOne = nf({ maximumFractionDigits: 1 });

export const num = (x) => whole.format(Math.round(x));
export const dec = (x) => one.format(x);
export const dec0 = (x) => upToOne.format(x);
export const eur = (x) => `${x < 0 ? "\u2212" : ""}${whole.format(Math.abs(Math.round(x)))}\u00a0€`;
export const pct = (x) => `${Math.round(x * 100)}%`;
export const range = (low, high) => `da ${eur(low)} a ${eur(high)}`;

// "7-9 anni", "circa 7 anni", or an honest "oltre 20 anni".
export function years(payback, horizon = 20) {
  if (payback.low === null) return `oltre ${horizon} anni`;
  const a = Math.max(1, Math.round(payback.low));
  if (payback.high === null) return `da ${a} a oltre ${horizon} anni`;
  const b = Math.max(1, Math.round(payback.high));
  return a === b ? `circa ${a} anni` : `${a}-${b} anni`;
}

// ["A", "B", "C"] -> "A, B o C"
export const either = (names) => names.join(", ").replace(/, ([^,]*)$/, " o $1");

export const LABELS = {
  tipo: { casa: "Casa", azienda: "Azienda" },
  tetto: { falde: "A falde", piano: "Piano" },
  orientamento: {
    S: "Sud", SE: "Sud-est", SO: "Sud-ovest", E: "Est", O: "Ovest",
    NE: "Nord-est", NO: "Nord-ovest", N: "Nord", nonso: "Non lo sa",
  },
  spazio: {
    s: "Meno di 25 m²", m: "Tra 25 e 50 m²", l: "Tra 50 e 100 m²", xl: "Oltre 100 m²", nonso: "Non lo sa",
  },
  ombra: { nessuna: "Nessuna", poca: "Qualche ora al giorno", molta: "Buona parte del giorno" },
  presenza: { fuori: "Fuori tutto il giorno", misto: "Mezza giornata in casa", casa: "In casa quasi sempre" },
  turni: {
    giorno: "Di giorno, lunedì-venerdì", sabato: "Di giorno, anche il sabato",
    turni: "Su due turni", continuo: "24 ore su 24",
  },
  extra: { auto: "Auto elettrica", pompa: "Pompa di calore", clima: "Climatizzatori", induzione: "Piano a induzione" },
  batteria: { si: "Sì", no: "No", consiglia: "Chiede consiglio" },
  proprieta: { proprietario: "Proprietario", condominio: "Tetto condominiale", affitto: "In affitto" },
  primaCasa: { si: "Abitazione principale", no: "Seconda casa" },
  quando: { subito: "Appena possibile", trimestre: "Entro 3 mesi", anno: "Entro un anno", info: "Si sta informando" },
  richiamata: {
    subito: "Appena possibile", mattina: "Di mattina", pomeriggio: "Di pomeriggio",
    sera: "Dopo le 18", whatsapp: "Prima un messaggio WhatsApp",
  },
};

export const label = (field, value) => LABELS[field]?.[value] ?? "";

// "+393331234567" -> "+39 333 123 4567", so it can be read out or dialled by hand.
export function showPhone(e164) {
  const m = String(e164 ?? "").match(/^\+39(3\d{2}|0\d{2,3})(\d{3})(\d+)$/);
  return m ? `+39 ${m[1]} ${m[2]} ${m[3]}` : String(e164 ?? "");
}

// "333 12 34 567" -> "+393331234567". null when it cannot be a phone number.
export function normalizePhone(raw) {
  let s = String(raw ?? "").replace(/[\s().\-/]/g, "");
  if (s.startsWith("00")) s = `+${s.slice(2)}`;
  if (/^39(3\d{8,9}|0\d{5,10})$/.test(s)) s = `+${s}`;
  if (!s.startsWith("+")) s = `+39${s}`;
  if (s.startsWith("+39")) return /^\+39(3\d{8,9}|0\d{5,10})$/.test(s) ? s : null;
  return /^\+[1-9]\d{7,14}$/.test(s) ? s : null;
}
