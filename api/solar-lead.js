// A finished estimate from /solare: check it, work it out again, keep it, and
// get somebody to pick up the phone.
//
// Nothing the browser says about prices or priority is believed. The answers
// come in, and the figures are recalculated here with the same engine.
//
// Environment, all optional on their own, but at least one of the first two
// has to work or the visitor is told the request did not go through:
//   SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY   keeps the lead (sales panel)
//   RESEND_API_KEY                             mails the lead
//   SOLAR_TO        where to mail it. Falls back to CONTACT_TO, then below.
//   CONTACT_FROM    verified sender. Resend's test sender only delivers to the
//                   account owner, so an installer's address needs this set.
//   TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID      alert on the phone

import { CALLBACK_TEXT, CONFIG } from "../public/solare/config.js";
import { estimate } from "../public/solare/engine.js";
import { dec, eur, label, num, range, showPhone, years } from "../public/solare/format.js";
import { alertLines, BANDS, callBrief, cleanAnswers, cleanContact, scoreLead, slim } from "../public/solare/pannello/lead.js";
import { db, limiter } from "./_solar-db.js";
import { env } from "./_env.js";
import { esc, notify } from "./_telegram.js";

const tooMany = limiter(12, 10);

export default async function handler(req, res) {
  if (req.method !== "POST") {
    res.setHeader("Allow", "POST");
    return res.status(405).json({ error: "method_not_allowed" });
  }
  const body = typeof req.body === "string" ? safeParse(req.body) : req.body;
  if (!body || typeof body !== "object") return res.status(400).json({ error: "bad_json" });

  // A hidden field only a script fills in, and eight questions answered in
  // under five seconds. Told "ok" so there is nothing to learn from the reply.
  if (body.sito || (typeof body.seconds === "number" && body.seconds < 5)) {
    console.log("[solar-lead] dropped as automated");
    return res.status(200).json({ ok: true });
  }
  if (tooMany(req)) return res.status(429).json({ error: "too_many" });

  const answers = cleanAnswers(body.answers);
  const contact = cleanContact(body.contact);
  if (!answers) return res.status(400).json({ error: "bad_answers" });
  // Without a chosen time there is no request to be called, so no lead.
  if (!contact.nome || !contact.telefono || !contact.richiamata) {
    return res.status(400).json({ error: "missing_fields" });
  }

  const result = estimate(answers, CONFIG);
  const { score, band, reasons } = scoreLead(answers, result);
  const lead = { answers, contact, result, score, band, reasons };
  const now = new Date().toISOString();

  const [stored, mailed] = await Promise.all([
    db("POST", "?on_conflict=request_id", {
      // The same visitor changing an answer updates their row instead of adding
      // a second one. Status and notes are not in the list, so they survive.
      prefer: "resolution=merge-duplicates,return=minimal",
      body: {
        request_id: /^[\w-]{8,64}$/.test(body.id) ? body.id : crypto.randomUUID(),
        updated_at: now,
        name: contact.nome,
        company: contact.azienda || null,
        phone: contact.telefono,
        email: contact.email || null,
        callback: contact.richiamata,
        marketing: contact.marketing,
        // The proof that the call was asked for: our own wording, not whatever
        // the request claims it said.
        consent_text: CALLBACK_TEXT,
        consent_version: CONFIG.legal.consentVersion,
        consent_at: now,
        score, band, reasons, answers,
        result: slim(result),
        source: cleanSource(body.source),
      },
    }),
    mail(lead),
  ]);

  if (!stored.ok && !mailed) {
    console.error("[solar-lead] not delivered: database", stored.reason, "and mail both failed");
    return res.status(502).json({ error: "delivery_failed" });
  }

  await notify(
    [
      `<b>${body.repeat === true ? "Stima aggiornata" : "Nuova stima fotovoltaico"}</b>`,
      ...alertLines(lead).map(esc),
      "",
      stored.ok ? esc(CONFIG.panelUrl) : "Nome e numero sono nell'email.",
    ].join("\n")
  );
  return res.status(200).json({ ok: true });
}

function cleanSource(raw) {
  const out = {};
  for (const k of ["utm_source", "utm_medium", "utm_campaign"]) {
    if (typeof raw?.[k] === "string") out[k] = raw[k].slice(0, 80);
  }
  return out;
}

async function mail(lead) {
  const apiKey = env("RESEND_API_KEY");
  if (!apiKey) return false;
  const { answers: a, contact, result } = lead;
  const o = result.options[result.suggested];
  try {
    const response = await fetch("https://api.resend.com/emails", {
      method: "POST",
      headers: { Authorization: `Bearer ${apiKey}`, "Content-Type": "application/json" },
      body: JSON.stringify({
        from: env("CONTACT_FROM") || "Godolkin site <onboarding@resend.dev>",
        to: [env("SOLAR_TO") || env("CONTACT_TO") || "godolkin0@gmail.com"],
        reply_to: contact.email || undefined,
        subject: `${BANDS[lead.band]}: ${contact.nome}, ${result.zone.name}, ${dec(o.kwp)} kWp`,
        html: mailHtml(lead),
        text: mailText(lead),
      }),
      signal: AbortSignal.timeout(8000),
    });
    if (!response.ok) console.error("[solar-lead] resend rejected:", response.status, (await response.text()).slice(0, 300));
    return response.ok;
  } catch (error) {
    console.error("[solar-lead] mail threw:", error?.name);
    return false;
  }

  function mailText(l) {
    const brief = callBrief(l);
    return [
      `${contact.nome}${contact.azienda ? ` (${contact.azienda})` : ""}`,
      `Telefono: ${showPhone(contact.telefono)}`,
      contact.email ? `Email: ${contact.email}` : null,
      `Richiamare: ${label("richiamata", contact.richiamata).toLowerCase()}`,
      "",
      ...brief.points,
      "",
      ...(brief.propose.length ? ["Da proporre:", ...brief.propose.map((x) => `- ${x}`), ""] : []),
      "Da chiedere:",
      ...brief.ask.map((x) => `- ${x}`),
      "",
      `CAP ${a.cap}. Tempi: ${label("quando", a.quando).toLowerCase()}. Punteggio ${l.score}/100.`,
    ].filter((x) => x !== null).join("\n");
  }
}

export function mailHtml(lead) {
  const { answers: a, contact, result } = lead;
  const o = result.options[result.suggested];
  const brief = callBrief(lead);
  const li = (x) => `<li style="margin:4px 0">${esc(x)}</li>`;
  const row = (k, v) => (v ? `<tr><td style="padding:4px 14px 4px 0;color:#53656e">${esc(k)}</td><td style="padding:4px 0">${esc(v)}</td></tr>` : "");
  return `<div style="font:16px/1.5 system-ui,sans-serif;color:#10212b;max-width:560px">
<p style="margin:0;color:#53656e">${esc(BANDS[lead.band])}, punteggio ${lead.score} su 100</p>
<h1 style="font-size:24px;margin:2px 0 4px">${esc(contact.nome)}${contact.azienda ? `, ${esc(contact.azienda)}` : ""}</h1>
<p style="margin:0 0 16px">Richiamare: <b>${esc(label("richiamata", contact.richiamata).toLowerCase())}</b></p>
<p><a href="tel:${esc(contact.telefono)}" style="display:inline-block;background:#10212b;color:#fff;text-decoration:none;font-weight:600;padding:13px 22px;border-radius:8px">Chiama ${esc(showPhone(contact.telefono))}</a></p>
<ul style="padding-left:18px">${brief.points.map(li).join("")}</ul>
${brief.propose.length ? `<p style="margin:18px 0 0;font-weight:600">Da proporre</p>
<ul style="padding-left:18px;margin-top:4px">${brief.propose.map(li).join("")}</ul>` : ""}
<p style="margin:18px 0 0;font-weight:600">Da chiedere al telefono</p>
<ul style="padding-left:18px;margin-top:4px">${brief.ask.map(li).join("")}</ul>
<table style="border-collapse:collapse;font-size:15px">
${row("CAP", `${a.cap}, ${result.zone.name}`)}${row("Tetto", [label("tetto", a.tetto), a.tetto === "falde" ? label("orientamento", a.orientamento).toLowerCase() : ""].filter(Boolean).join(", "))}
${row("Consumi", `${num(result.consumption)} kWh l'anno`)}${row("Prezzo visto", range(o.price.low, o.price.high))}${row("Risparmio", `${eur(o.saving)} l'anno, rientro ${years(o.payback)}`)}
${row("Tempi", label("quando", a.quando))}${row("Email", contact.email)}${row("Offerte via email", contact.marketing ? "Sì, ha dato il consenso" : "No")}
</table></div>`;
}

function safeParse(raw) {
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
}
