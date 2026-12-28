// Made-up requests for showing the panel without a database. The people do not
// exist and the numbers cannot be dialled, but the sizes, prices, scores and
// call notes come out of the same code a real request goes through.

import { CALLBACK_TEXT, CONFIG } from "../config.js";
import { estimate } from "../engine.js";
import { cleanAnswers, cleanContact, scoreLead, slim } from "./lead.js";

// What api/solar-lead.js would have written. null when it would have refused.
export function rowFrom(raw, at = new Date(), extra = {}) {
  const answers = cleanAnswers(raw.answers);
  const contact = cleanContact(raw.contact);
  if (!answers || !contact.nome || !contact.telefono || !contact.richiamata) return null;
  const result = estimate(answers, CONFIG);
  return {
    id: raw.id, created_at: at.toISOString(), updated_at: at.toISOString(), first_contact_at: null,
    status: "nuovo", note: "", name: contact.nome, company: contact.azienda || null,
    phone: contact.telefono, email: contact.email || null, callback: contact.richiamata, marketing: contact.marketing,
    consent_text: CALLBACK_TEXT, consent_version: CONFIG.legal.consentVersion, consent_at: at.toISOString(),
    ...scoreLead(answers, result), answers, result: slim(result), source: raw.source ?? {}, ...extra,
  };
}

const home = (o) => ({
  tipo: "casa", cap: "43121", tetto: "falde", orientamento: "S", ombra: "nessuna", spazio: "l", presenza: "misto",
  extra: [], batteria: "consiglia", primaCasa: "si", proprieta: "proprietario", quando: "trimestre", bolletta: 130, ...o,
});
const firm = (o) => ({
  tipo: "azienda", cap: "43122", tetto: "piano", orientamento: "nonso", ombra: "nessuna", turni: "giorno", mq: 900,
  proprieta: "proprietario", quando: "trimestre", bolletta: 2200, ...o,
});

// [minutes ago, name, company, call me, answers, minutes to first call, status, note]
const SAMPLES = [
  [4, "Marta Esempio", "", "subito", home({ bolletta: 185, extra: ["auto"], quando: "subito" })],
  [26, "Paolo Esempio", "", "subito", home({ cap: "42121", orientamento: "SE", bolletta: 115, extra: ["clima"] })],
  [51, "Irene Esempio", "", "whatsapp", home({ cap: "43036", orientamento: "nonso", spazio: "nonso", ombra: "poca", quando: "info", bolletta: 70 })],
  [190, "Sergio Esempio", "Falegnameria Esempio", "mattina", firm({ quando: "subito" }), 9, "appuntamento", "Sopralluogo fissato. Mandare prima un messaggio."],
  [1500, "Luca Esempio", "", "sera", home({ cap: "29121", orientamento: "O", bolletta: 95, proprieta: "condominio", quando: "anno" }), 22, "non_risponde", ""],
  [2900, "Elena Esempio", "", "pomeriggio", home({ cap: "41121", bolletta: 160, batteria: "si" }), 6, "preventivo", "Preventivo mandato, risentire."],
  [7400, "Dario Esempio", "Officina Esempio", "subito", firm({ cap: "43015", mq: 420, bolletta: 1100 }), 14, "vinto", ""],
  [9100, "Anna Esempio", "", "mattina", home({ cap: "46100", proprieta: "affitto", quando: "info", bolletta: 60 }), 65, "perso", "Il proprietario non è d'accordo."],
];

export function demoRows(now = Date.now()) {
  return SAMPLES.map(([ago, nome, azienda, richiamata, answers, waited, status, note], i) => {
    const at = new Date(now - ago * 60000);
    return rowFrom(
      { id: `demo-${i}`, answers, contact: { nome, azienda, telefono: `+39 0000 00000${i}`, richiamata } },
      at,
      waited ? { status, note, first_contact_at: new Date(at.getTime() + waited * 60000).toISOString() } : {}
    );
  });
}
