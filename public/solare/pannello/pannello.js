// The sales panel. Shows who to call next and what to say to them.
//
// Every name, number and note on this screen was typed by a stranger into a
// public form, so nothing here goes through innerHTML: text is set as text.

import { CONFIG } from "../config.js";
import { dec, dec0, eur, label, normalizePhone, num, pct, range, showPhone, years } from "../format.js";
import { alertLines, BANDS, callBrief } from "./lead.js";
import { demoRows, rowFrom } from "./demo.js";
import { ago, dueNow, kpis, sortQueue, STATUSES, VIEWS, worth } from "./queue.js";

const $ = (s) => document.querySelector(s);
const query = new URLSearchParams(location.search);
const DEMO = query.has("demo") || window.__SOLAR_DEMO__ === true;
const KEY = "solare-pannello";
const EVERY = 30000;

let rows = [];
let view = "chiamare";
let open = null; // id of the request on the right
let fresh = new Set();

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k === "class") node.className = v;
    else node.setAttribute(k, v === true ? "" : v);
  }
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

// ---------------------------------------------------------------- brand ---

for (const [k, v] of Object.entries(CONFIG.theme)) document.documentElement.style.setProperty(k, v);
$("#who").textContent = CONFIG.brand.name;
if (DEMO) {
  $("#ribbon").textContent = "Dimostrazione: persone e numeri di esempio.";
  $("#ribbon").hidden = false;
  $("#leave").hidden = true;
}

// ----------------------------------------------------------------- data ---

const store = {
  get: () => { try { return localStorage.getItem(KEY) ?? ""; } catch { return ""; } },
  set: (v) => { try { v ? localStorage.setItem(KEY, v) : localStorage.removeItem(KEY); } catch { /* private window */ } },
};

async function api(method, body) {
  if (DEMO) return { ok: true, status: 200, body: { leads: rows } };
  try {
    const r = await fetch("/api/solar-leads", {
      method,
      headers: { "Content-Type": "application/json", "x-panel-key": store.get() },
      body: body ? JSON.stringify(body) : undefined,
      signal: AbortSignal.timeout(12000),
    });
    return { ok: r.ok, status: r.status, body: await r.json().catch(() => ({})) };
  } catch {
    return { ok: false, status: 0, body: {} };
  }
}

const TROUBLE = {
  0: "Connessione assente: l'elenco potrebbe non essere aggiornato.",
  502: "L'archivio non risponde. Le nuove richieste arrivano comunque per email.",
};

function trouble(status) {
  $("#trouble").textContent = status === null ? "" : TROUBLE[status] ?? "Qualcosa non ha funzionato. Riprova tra poco.";
  $("#trouble").hidden = status === null;
}

async function load({ first = false } = {}) {
  const r = await api("GET");
  if (r.status === 401 || r.status === 429 || r.status === 503) {
    return lock(first && !store.get() ? "" : {
      401: "La chiave non è giusta.",
      429: "Troppi tentativi. Riprova tra dieci minuti.",
      503: "Il pannello non è ancora attivo: manca la chiave sul server.",
    }[r.status]);
  }
  $("#lock").hidden = true;
  $("#desk").hidden = false;
  trouble(r.ok ? null : r.status);
  if (!r.ok) return;
  receive(r.body.leads, first);
}

function receive(next, first = false) {
  const known = new Set(rows.map((r) => r.id));
  const added = first ? [] : next.filter((r) => !known.has(r.id));
  rows = next;
  fresh = new Set(added.map((r) => r.id));
  // Side by side with the form, the alert above the panel already says it.
  if (added.length && parent === window) toast(added.length === 1 ? `Nuova richiesta: ${added[0].name}, ${added[0].result.zone.name}` : `${added.length} nuove richieste`);
  // Somebody may be mid-sentence in the notes: never rebuild that side for them.
  render({ detail: !$("#detail").contains(document.activeElement) });
}

async function change(row, patch) {
  const before = { ...row };
  Object.assign(row, patch);
  if (patch.status && patch.status !== "nuovo") row.first_contact_at ??= new Date().toISOString();
  render({ detail: !("note" in patch) });
  const r = await api("PATCH", { id: row.id, ...patch });
  if (!r.ok) {
    Object.assign(row, before);
    render();
    trouble(r.status);
  }
  return r.ok;
}

function lock(message) {
  $("#desk").hidden = true;
  $("#lock").hidden = false;
  $("#lock-error").textContent = message ?? "";
  $("#lock-error").hidden = !message;
  $("#key").focus();
}

$("#lock").addEventListener("submit", (e) => {
  e.preventDefault();
  store.set($("#key").value.trim());
  $("#key").value = "";
  load();
});
$("#leave").addEventListener("click", () => {
  store.set("");
  rows = [];
  open = null;
  $("#detail").replaceChildren();
  $("#list").replaceChildren();
  lock("");
});

let toastTimer;
function toast(text) {
  $("#toast").textContent = text;
  $("#toast").hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $("#toast").hidden = true; }, 6000);
}

// ----------------------------------------------------------------- list ---

const visible = () => sortQueue(rows.filter((r) => VIEWS[view].has.includes(r.status)));

function whenText(r) {
  if (r.callback === "whatsapp") return "Prima WhatsApp";
  if (r.callback === "subito") return "Appena possibile";
  return dueNow(r.callback) ? "Adesso va bene" : label("richiamata", r.callback);
}

function bandMark(r) {
  return el("span", { class: `band ${r.band}` }, el("i", { "aria-hidden": "true" }, el("u")), BANDS[r.band]);
}

function render({ detail = true } = {}) {
  const k = kpis(rows);
  const tile = (name, value, small) => el("div", {}, el("dt", {}, name), el("dd", {}, value, small ? el("small", {}, small) : null));
  $("#kpis").replaceChildren(
    tile("Da chiamare", num(k.toCall), k.toCall === 1 ? "richiesta nuova" : "richieste nuove"),
    tile("Prima chiamata dopo", k.wait === null ? "Nessuna ancora" : ago(k.wait), k.wait === null ? null : "tempo mediano"),
    tile("In corso", eur(k.open.worth), `${num(k.open.count)} tra appuntamenti e preventivi`),
    tile("Vinti", eur(k.won.worth), `${num(k.won.count)} ${k.won.count === 1 ? "lavoro" : "lavori"}, valore stimato`)
  );
  document.title = `${k.toCall ? `(${k.toCall}) ` : ""}Richieste fotovoltaico`;

  $("#tabs").replaceChildren(
    ...Object.entries(VIEWS).map(([id, v]) =>
      el("button", {
        type: "button", "aria-pressed": String(view === id),
        onclick: () => { view = id; open = wide() ? visible()[0]?.id ?? null : null; render(); },
      }, `${v.name} ${rows.filter((r) => v.has.includes(r.status)).length}`)
    )
  );

  const list = visible();
  if (!open && wide()) open = list[0]?.id ?? null;
  $("#list").replaceChildren(
    ...list.map((r) =>
      el("li", {},
        el("button", {
          type: "button", class: `card${fresh.has(r.id) ? " fresh" : ""}`, "aria-current": open === r.id ? "true" : null,
          onclick: () => show(r.id),
        },
          el("b", {}, r.company || r.name),
          el("span", { class: "age", "data-since": r.created_at }, ago(Date.now() - Date.parse(r.created_at))),
          el("span", {}, `${r.result.zone.name}, ${eur(worth(r))}`),
          el("span", { class: "when" }, r.status === "nuovo" ? whenText(r) : STATUSES[r.status]),
          bandMark(r)
        )
      )
    )
  );
  if (!list.length) $("#list").append(el("li", { class: "empty" }, view === "chiamare" ? "Nessuno in attesa. Le nuove richieste compaiono qui da sole." : "Ancora niente qui."));
  fresh = new Set();
  if (detail) renderDetail();
}

const wide = () => matchMedia("(min-width: 860px)").matches;

function show(id) {
  open = id;
  $("#desk").classList.add("open");
  render();
  if (!wide()) scrollTo(0, 0);
  $("#detail").focus({ preventScroll: true });
}

// --------------------------------------------------------------- detail ---

function renderDetail() {
  const box = $("#detail");
  const r = rows.find((x) => x.id === open);
  if (!r) {
    $("#desk").classList.remove("open");
    return box.replaceChildren(el("p", { class: "empty" }, "Scegli una richiesta dall'elenco."));
  }
  const a = r.answers;
  const o = r.result.options[r.result.suggested];
  const brief = callBrief({ answers: a, result: r.result, contact: { nome: r.name } });
  const phone = normalizePhone(r.phone);
  const fake = /^\+390000/.test(phone);
  const dead = (e) => {
    if (!fake) return;
    e.preventDefault();
    toast("Numero di esempio: non chiama nessuno.");
  };
  const mobile = /^\+(?!390)/.test(phone) || fake;
  const greeting = `${brief.opening.replace("la chiamo", "le scrivo")} Quando possiamo sentirci?`;

  const saved = el("p", { class: "saved", role: "status" });
  const note = el("textarea", {
    class: "note-box", id: "note", "aria-label": "Note", maxlength: "4000", placeholder: "Cosa vi siete detti",
    onchange: async () => { saved.textContent = (await change(r, { note: note.value })) ? "Salvato" : ""; },
  });
  note.value = r.note ?? "";

  const facts = [
    ["Telefono", showPhone(r.phone)], ["Email", r.email], ["CAP", `${a.cap}, ${r.result.zone.name}${r.result.distance ? ` (${r.result.distance} km)` : ""}`],
    ["Tetto", [label("tetto", a.tetto), a.tetto === "falde" ? label("orientamento", a.orientamento).toLowerCase() : ""].filter(Boolean).join(", ")],
    ["Spazio", a.mq ? `${num(a.mq)} m²` : label("spazio", a.spazio)], ["Ombra", label("ombra", a.ombra)], ["Eternit", a.eternit ? "Sì" : "No"],
    ["Consumi", `${num(r.result.consumption)} kWh l'anno${a.bolletta ? `, ${eur(a.bolletta)} al mese` : ""}`],
    ["Abitudini", label("presenza", a.presenza) || label("turni", a.turni)], ["Batteria", label("batteria", a.batteria)],
    ["Proprietà", label("proprieta", a.proprieta)], ["Tempi", label("quando", a.quando)],
    ["Impianto", `${num(o.panels)} pannelli, ${dec(o.kwp)} kWp${o.battery ? `, batteria ${dec0(o.battery)} kWh` : ""}`],
    ["Prezzo visto", range(o.price.low, o.price.high)], ["Risparmio", `${eur(o.saving)} l'anno, rientro ${years(o.payback)}`],
    ["Copertura", pct(o.selfSufficiency)],
    ["Offerte via email", r.marketing ? "Sì, consenso dato" : "No, non mandare"],
    ["Richiesta di chiamata", `${new Date(r.consent_at).toLocaleString("it-IT", { dateStyle: "long", timeStyle: "short" })}. "${r.consent_text}"`],
    ["Campagna", Object.values(r.source ?? {}).join(", ")],
  ].filter(([, v]) => v);

  const erase = el("button", {
    type: "button", class: "quiet erase",
    onclick: async () => {
      if (!erase.dataset.sure) {
        erase.dataset.sure = "1";
        erase.textContent = `Cancellare per sempre ${r.name}? Premi di nuovo per confermare`;
        return;
      }
      const done = await api("DELETE", { id: r.id });
      if (!done.ok) return trouble(done.status);
      rows = rows.filter((x) => x !== r);
      open = null;
      render();
    },
  }, "Cancella questa richiesta");

  box.replaceChildren(
    el("button", { type: "button", class: "quiet to-list", onclick: () => { open = null; $("#desk").classList.remove("open"); render(); } }, "Torna all'elenco"),
    bandMark(r),
    el("h2", {}, r.company ? `${r.company}` : r.name),
    el("p", { class: "sub" },
      r.company ? `${r.name}. ` : "",
      "Richiesta di ", el("span", { "data-since": r.created_at }, ago(Date.now() - Date.parse(r.created_at))), " fa. ",
      `Richiamare: ${label("richiamata", r.callback).toLowerCase()}.`
    ),
    el("div", { class: "actions" },
      el("a", { class: "go", href: fake ? "#" : `tel:${phone}`, onclick: dead }, `Chiama ${showPhone(r.phone)}`),
      mobile ? el("a", {
        class: "plain", href: fake ? "#" : `https://wa.me/${phone.slice(1)}?text=${encodeURIComponent(greeting)}`,
        target: fake ? null : "_blank", rel: "noopener noreferrer", onclick: dead,
      }, "WhatsApp") : null
    ),
    el("p", { class: "say" }, brief.opening),
    el("h3", {}, "Cosa sai già"), el("ul", {}, brief.points.map((x) => el("li", {}, x))),
    ...(brief.propose.length ? [el("h3", {}, "Cosa proporre"), el("ul", {}, brief.propose.map((x) => el("li", {}, x)))] : []),
    el("h3", {}, "Cosa chiedere"), el("ul", {}, brief.ask.map((x) => el("li", {}, x))),
    el("h3", {}, "Com'è andata"),
    el("div", { class: "states" }, Object.entries(STATUSES).map(([id, name]) =>
      el("button", { type: "button", "aria-pressed": String(r.status === id), onclick: () => r.status !== id && change(r, { status: id }) }, name)
    )),
    el("h3", {}, el("label", { for: "note" }, "Note")), note, saved,
    el("h3", {}, `Perché ${BANDS[r.band].toLowerCase()} (${r.score} su 100)`),
    el("ul", { class: "why" }, r.reasons.map((x) => el("li", { class: x.good ? null : "less" }, x.text))),
    el("details", {}, el("summary", {}, "Tutte le risposte"), el("dl", { class: "all" }, facts.flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, v)])), erase)
  );
}

// ---------------------------------------------------------------- clock ---

setInterval(() => {
  for (const n of document.querySelectorAll("[data-since]")) n.textContent = ago(Date.now() - Date.parse(n.dataset.since));
}, 15000);
if (!DEMO) {
  setInterval(() => { if (!document.hidden && !$("#desk").hidden) load(); }, EVERY);
  document.addEventListener("visibilitychange", () => { if (!document.hidden && !$("#desk").hidden) load(); });
}

// In the split-screen demo the form next door hands its request over directly.
addEventListener("message", (e) => {
  if (!DEMO || e.source !== parent || e.data?.type !== "solar-lead") return;
  const row = rowFrom(e.data.lead);
  if (!row) return;
  const old = rows.find((r) => r.id === row.id);
  if (old) Object.assign(row, { status: old.status, note: old.note, created_at: old.created_at, first_contact_at: old.first_contact_at });
  view = "chiamare";
  if (wide()) open = row.id;
  receive([row, ...rows.filter((r) => r.id !== row.id)]);
  parent.postMessage({ type: "solar-alert", lines: alertLines({ ...row, contact: { richiamata: row.callback } }) }, "*");
});

if (DEMO) {
  rows = demoRows();
  $("#desk").hidden = false;
  render();
} else if (store.get()) load({ first: true });
else lock("");
