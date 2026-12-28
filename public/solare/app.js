// The customer's side: eight questions, a house that reacts, the result.
//
// The estimate is calculated here, so it appears even if the network does not
// answer. The same answers go to /api/solar-lead, which does the sums again on
// its own and alerts the installer.

import { CALLBACK_TEXT, CONFIG, MARKETING_TEXT } from "./config.js";
import { AREAS, estimate, yearlyKwh } from "./engine.js";
import { cashChart, monthsChart } from "./charts.js";
import { dec, dec0, either, eur, label, normalizePhone, num, pct, range, years } from "./format.js";
import { drawScene } from "./scene.js";
import { zoneForCap } from "./sole.js";

const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
const form = $("#form");
const query = new URLSearchParams(location.search);

// Demo mode never touches the network. Inside the split-screen demo the
// request is handed to the page around this one instead.
const DEMO = query.has("demo") || window.__SOLAR_DEMO__ === true;
const FRAMED = window.parent !== window;
const startedAt = Date.now();
const requestId = crypto.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`;

// --------------------------------------------------------------- brand ---

for (const [k, v] of Object.entries(CONFIG.theme)) document.documentElement.style.setProperty(k, v);
function brand() {
  const { name, logoUrl, phone, ribbon } = CONFIG.brand;
  const text = $("#brand span");
  text.textContent = name;
  if (CONFIG.brand.hideMark) $("#brand svg").remove();
  if (logoUrl) {
    const img = new Image();
    img.alt = name;
    // Swapped in only once it has loaded: no broken picture when offline.
    img.onload = () => $("#brand").replaceChildren(img);
    img.src = logoUrl;
  }
  if (phone) {
    const call = $("#call");
    call.href = `tel:${normalizePhone(phone)}`;
    call.textContent = phone;
    call.hidden = false;
  }
  const note = DEMO ? "Dimostrazione: prezzi indicativi, nessun dato viene inviato." : ribbon;
  if (note) {
    $("#ribbon").textContent = note;
    $("#ribbon").hidden = false;
  }
  $("#callback-text").textContent = `${CALLBACK_TEXT} Quando preferisci?`;
  $("#marketing-text").textContent = MARKETING_TEXT;
}
brand();

// --------------------------------------------------------------- state ---

const LOG = {
  mq: { min: 50, max: 10000, value: 800, step: (v) => (v < 1000 ? 10 : 100) },
  euroCasa: { min: 20, max: 600, value: 110, step: (v) => (v < 200 ? 5 : 10) },
  kwhCasa: { min: 600, max: 15000, value: 3400, step: () => 100 },
  euroAzienda: { min: 100, max: 30000, value: 1500, step: (v) => (v < 2000 ? 50 : 500) },
  kwhAzienda: { min: 3000, max: 2000000, value: 80000, step: (v) => (v < 100000 ? 1000 : 10000) },
};
const toPos = (r, v) => (100 * Math.log(v / r.min)) / Math.log(r.max / r.min);
const fromPos = (r, p) => {
  const v = r.min * (r.max / r.min) ** (p / 100);
  const s = r.step(v);
  return Math.min(r.max, Math.max(r.min, Math.round(v / s) * s));
};

const amount = { euroCasa: null, kwhCasa: null, euroAzienda: null, kwhAzienda: null };
let mq = LOG.mq.value;
let step = 0;
let sent = null; // null, "ok" or "failed"
let delivered = false; // once true, a new send is an update, not a new request

const value = (name) => form.elements[name]?.value ?? "";
const checked = (name) => $$(`input[name="${name}"]:checked`, form).map((i) => i.value);
const business = () => value("tipo") === "azienda";
const amountKey = () => (value("unita") === "kwh" ? "kwh" : "euro") + (business() ? "Azienda" : "Casa");
const amountNow = () => amount[amountKey()] ?? LOG[amountKey()].value;

function answers() {
  const a = {
    tipo: value("tipo") || "casa",
    cap: value("cap").trim(),
    tetto: value("tetto") || "falde",
    orientamento: value("orientamento") || "nonso",
    ombra: value("ombra") || "nessuna",
    eternit: checked("eternit").length > 0,
    proprieta: value("proprieta") || "proprietario",
    quando: value("quando") || "info",
  };
  if (value("unita") === "kwh") a.kwhAnno = amountNow();
  else a.bolletta = amountNow();
  if (business()) Object.assign(a, { turni: value("turni") || "giorno", mq });
  else {
    Object.assign(a, {
      spazio: value("spazio") || "nonso",
      presenza: value("presenza") || "misto",
      extra: checked("extra"),
      batteria: value("batteria") || "consiglia",
      primaCasa: a.proprieta === "affitto" ? "no" : value("primaCasa") || "si",
    });
  }
  return a;
}

const steps = () =>
  business()
    ? ["dove", "tetto", "spazio", "bolletta", "turni", "persona", "contatto"]
    : ["dove", "tetto", "spazio", "bolletta", "abitudini", "batteria", "persona", "contatto"];

// "tipo=casa&proprieta!=affitto"
function matches(rule) {
  return rule.split("&").every((r) => {
    const [, k, op, v] = r.match(/^(\w+)(!?=)(.+)$/);
    return op === "=" ? value(k) === v : value(k) !== v;
  });
}

// --------------------------------------------------------------- scene ---

let drawn = { panels: 0, key: "" };
function paint(override = {}) {
  const at = steps()[step];
  const past = steps().indexOf("bolletta") <= step;
  const a = answers();
  const r = past ? estimate(a, CONFIG) : null;
  const o = override.option ?? (r ? r.options[r.suggested] : null);
  const night = at === "batteria" && !override.option;
  const showBattery = override.option
    ? override.option.battery > 0
    : value("batteria") === "si" || (value("batteria") === "consiglia" && r?.suggested === "con");
  const state = {
    tipo: a.tipo, tetto: value("tetto") || "falde", orientamento: value("orientamento"),
    spazio: a.spazio, ombra: value("ombra"), eternit: a.eternit, extra: a.extra,
    panels: o?.panels ?? 0, battery: showBattery, time: night ? "night" : "day",
  };
  const key = JSON.stringify(state);
  if (key !== drawn.key) {
    const svg = $("#scene");
    svg.innerHTML = drawScene(state);
    $$(".pv", svg).forEach((g, i) => i >= drawn.panels && g.classList.add("new"));
    $(".stage").dataset.time = state.time;
    drawn = { panels: $$(".pv", svg).length, key };
  }

  const rows = [];
  const zone = zoneForCap(a.cap);
  if (zone) rows.push(["Zona", zone.name]);
  if (value("tetto")) {
    const side = value("orientamento");
    rows.push(["Tetto", value("tetto") === "piano" ? "Piano" : side && side !== "nonso" ? `A falde, ${label("orientamento", side).toLowerCase()}` : "A falde"]);
  }
  if (r) {
    rows.push(["Consumi", `${num(r.consumption)} kWh l'anno`]);
    rows.push(["Impianto", `${num(o.panels)} pannelli, ${dec(o.kwp)} kWp`]);
  }
  $("#sheet").replaceChildren(...rows.map(([k, v]) => {
    const div = document.createElement("div");
    const dt = document.createElement("dt");
    const dd = document.createElement("dd");
    dt.textContent = k;
    dd.textContent = v;
    div.append(dt, dd);
    return div;
  }));
}

// ---------------------------------------------------------------- form ---

function syncAmount(from) {
  const key = amountKey();
  const r = LOG[key];
  const v = amountNow();
  if (from !== "input") $("#bolletta").value = num(v);
  if (from !== "range") $("#bolletta-range").value = toPos(r, Math.min(r.max, Math.max(r.min, v)));
  $("#bolletta-range").style.setProperty("--fill", `${$("#bolletta-range").value}%`);
  const euro = key.startsWith("euro");
  $("#bolletta-unit").textContent = euro ? "€ al mese" : "kWh all'anno";
  $("#bolletta-min").textContent = euro ? eur(r.min) : num(r.min);
  $("#bolletta-max").textContent = euro ? eur(r.max) : num(r.max);
  $("#bolletta-note").textContent = euro
    ? `Sono circa ${num(Math.round(yearlyKwh(answers(), CONFIG) / 100) * 100)} kWh l'anno. Se la bolletta arriva ogni due mesi, dividi per due.`
    : "Lo trovi in bolletta alla voce \"consumo annuo\".";
}

function syncMq() {
  $("#mq-range").value = toPos(LOG.mq, mq);
  $("#mq-range").style.setProperty("--fill", `${$("#mq-range").value}%`);
  $("#mq-out").textContent = `${num(mq)} m²`;
}

function sync(from) {
  for (const node of $$("[data-if]", form)) node.hidden = !matches(node.dataset.if);
  const zone = zoneForCap(value("cap"));
  const note = $("#cap-note");
  note.classList.toggle("good", Boolean(zone));
  if (zone) {
    const top = estimate({ tipo: "casa", cap: value("cap"), tetto: "falde", orientamento: "S", bolletta: 100 }, CONFIG);
    note.textContent = `Zona di ${zone.name}: su un tetto a sud, qui ogni kWp di pannelli produce circa ${num(Math.round(top.yieldKwp / 10) * 10)} kWh l'anno.`;
  } else if (/^\d{5}$/.test(value("cap"))) note.textContent = "Questo CAP non lo troviamo. Controlla le cinque cifre.";
  else note.textContent = "Serve a sapere quanto sole arriva lì, mese per mese.";

  const turn = { S: 0, SO: 45, O: 90, NO: 135, N: 180, NE: 225, E: 270, SE: 315 }[value("orientamento")] ?? 0;
  $("#plan g").style.transform = `rotate(${turn}deg)`;
  syncAmount(from);
  syncMq();
  paint();
}

const NEEDS = {
  dove: [["tipo", "Scegli casa o azienda."], ["cap", "Scrivi il CAP dell'edificio, cinque cifre.", () => zoneForCap(value("cap"))]],
  tetto: [["tetto", "Scegli com'è il tetto."], ["orientamento", "Scegli una direzione, oppure \"Non lo so\"."]],
  spazio: [["spazio", "Scegli una misura, oppure \"Non lo so\"."], ["ombra", "Dicci se c'è ombra."]],
  bolletta: [["bolletta", "Scrivi una cifra.", () => amountNow() > 0]],
  abitudini: [["presenza", "Scegli quando c'è qualcuno in casa."]],
  turni: [["turni", "Scegli l'orario."]],
  batteria: [["batteria", "Scegli una delle tre."]],
  persona: [["proprieta", "Scegli una risposta."], ["primaCasa", "Scegli una risposta."], ["quando", "Scegli quando."]],
  contatto: [
    ["nome", "Scrivi nome e cognome.", () => value("nome").trim().length > 1],
    ["azienda", "Scrivi il nome dell'azienda.", () => value("azienda").trim().length > 1],
    ["telefono", "Controlla il numero: ci serve per richiamarti.", () => normalizePhone(value("telefono"))],
    ["email", "Controlla l'indirizzo, oppure lascia vuoto.", () => !value("email").trim() || /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value("email").trim())],
    ["richiamata", "Scegli quando preferisci essere chiamato."],
  ],
};

function clearError(box) {
  box.classList.remove("wrong");
  $(".error", box)?.remove();
}

function validate() {
  let first = null;
  for (const [field, message, test] of NEEDS[steps()[step]] ?? []) {
    const box = $(`[data-field="${field}"]`, form);
    if (box.closest("[hidden]")) continue;
    clearError(box);
    if (test ? test() : value(field)) continue;
    box.classList.add("wrong");
    const p = document.createElement("p");
    p.className = "error";
    p.setAttribute("role", "alert");
    p.textContent = message;
    box.append(p);
    first ??= box;
  }
  if (first) $("input", first)?.focus();
  return !first;
}

function show(to, { push = true, focus = true } = {}) {
  const list = steps();
  step = Math.max(0, Math.min(list.length - 1, to));
  for (const s of $$(".step", form)) s.hidden = s.dataset.step !== list[step];
  $("#count").textContent = `Domanda ${step + 1} di ${list.length}`;
  $("#progress i").style.transform = `scaleX(${(step + 1) / list.length})`;
  $("#progress").setAttribute("aria-valuenow", step + 1);
  $("#progress").setAttribute("aria-valuemax", list.length);
  $("#back").hidden = step === 0;
  $("#next").textContent = list[step] === "contatto" ? "Mostrami la stima" : "Avanti";
  form.hidden = false;
  $("#result").hidden = true;
  if (list[step] === "contatto") {
    const r = estimate(answers(), CONFIG);
    const o = r.options[r.suggested];
    $("#ready").textContent = `Per i tuoi consumi servono ${num(o.panels)} pannelli${o.battery ? " e una batteria" : ""}. Prezzo, risparmio e tempo di rientro compaiono appena confermi.`;
  }
  sync();
  if (push) remember({ step });
  if (focus) {
    window.scrollTo(0, 0);
    $(`[data-step="${list[step]}"] :is(h1, h2)`)?.focus({ preventScroll: true });
  }
}

// The phone's back button goes back one question instead of leaving the page.
function remember(state) {
  if (FRAMED) return;
  try {
    history.pushState(state, "");
  } catch { /* opened from a file: the page works without it */ }
}
addEventListener("popstate", (e) => {
  if (e.state?.result) return renderResult();
  show(e.state?.step ?? 0, { push: false });
});

form.addEventListener("input", (e) => {
  const t = e.target;
  if (t.id === "bolletta") {
    amount[amountKey()] = Number(t.value.replace(/\D/g, "")) || 0;
    return sync("input");
  }
  if (t.id === "bolletta-range") {
    amount[amountKey()] = fromPos(LOG[amountKey()], Number(t.value));
    return sync("range");
  }
  if (t.id === "mq-range") mq = fromPos(LOG.mq, Number(t.value));
  if (t.id === "cap") t.value = t.value.replace(/\D/g, "");
  const box = t.closest("[data-field]");
  if (box) clearError(box);
  if (["nome", "azienda", "telefono", "email", "sito"].includes(t.name)) return;
  sync();
});
$("#bolletta").addEventListener("blur", () => syncAmount());
$("#bolletta").addEventListener("focus", (e) => e.target.select());

form.addEventListener("submit", (e) => {
  e.preventDefault();
  if (!validate()) return;
  if (steps()[step] === "contatto") finish();
  else show(step + 1);
});
$("#back").addEventListener("click", () => (FRAMED || !history.state ? show(step - 1) : history.back()));

// -------------------------------------------------------------- sending ---

function payload() {
  const source = {};
  for (const k of ["utm_source", "utm_medium", "utm_campaign"]) if (query.get(k)) source[k] = query.get(k).slice(0, 80);
  return {
    id: requestId,
    answers: answers(),
    contact: {
      nome: value("nome"), azienda: business() ? value("azienda") : "", telefono: value("telefono"),
      email: value("email"), richiamata: value("richiamata"), marketing: checked("marketing").length > 0,
    },
    consent: { version: CONFIG.legal.consentVersion, text: CALLBACK_TEXT },
    seconds: Math.round((Date.now() - startedAt) / 1000),
    sito: value("sito"),
    repeat: delivered,
    source,
  };
}

async function send() {
  if (DEMO) {
    if (FRAMED) window.parent.postMessage({ type: "solar-lead", lead: payload() }, "*");
    return "ok";
  }
  try {
    const response = await fetch("/api/solar-lead", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload()),
      signal: AbortSignal.timeout(12000),
    });
    return response.ok ? "ok" : "failed";
  } catch {
    return "failed";
  }
}

async function finish() {
  const button = $("#next");
  if (button.getAttribute("aria-busy") === "true") return;
  button.setAttribute("aria-busy", "true");
  button.textContent = "Un attimo";
  sent = await send();
  delivered ||= sent === "ok";
  button.removeAttribute("aria-busy");
  chosen = null;
  remember({ result: true });
  renderResult();
}

// --------------------------------------------------------------- result ---

let chosen = null; // "con" or "senza" once the visitor has touched the switch

const html = (s) => {
  const t = document.createElement("template");
  t.innerHTML = s.trim();
  return t.content;
};

// "Marca A o Marca B", or "" when the installer names no make.
const MAKES = either(CONFIG.systems.map((s) => s.name));

function changes(a, r, o) {
  const list = ["Il sopralluogo: stato del tetto, passaggio dei cavi, quadro elettrico."];
  if (a.eternit) list.push("La rimozione dell'eternit, che qui non è compresa.");
  if (a.tetto === "falde" && a.orientamento === "nonso") list.push("L'orientamento: non lo sapevi, quindi abbiamo contato su est o ovest. Se guarda a sud, produce di più.");
  if (r.business ? !a.mq : !AREAS[a.spazio]) list.push("Lo spazio: non sapevi la misura, quindi controlliamo che i pannelli ci stiano tutti.");
  if (o.limitedByRoof) list.push("Lo spazio sul tetto: per coprire meglio i tuoi consumi servirebbero più pannelli di quanti ne entrano.");
  if (a.ombra !== "nessuna") list.push("L'ombra: nel prezzo ci sono già gli ottimizzatori, uno per pannello.");
  if (a.proprieta === "condominio") list.push("L'accordo con gli altri condomini sull'uso del tetto.");
  list.push("I ponteggi, se il tetto è alto o difficile da raggiungere.");
  list.push(MAKES ? `La marca dei pannelli, e il sistema che scegliamo insieme: ${MAKES}.` : "La marca di pannelli, inverter e batteria.");
  return list;
}

function renderResult() {
  const a = answers();
  const r = estimate(a, CONFIG);
  if (!r) return show(0);
  const which = chosen ?? r.suggested;
  const o = r.options[which];
  const { energy, tax, prices } = CONFIG;
  const box = $("#result");
  const step12 = o.saving > 12000 ? 100 : 5;
  const perMonth = Math.round(o.saving / 12 / step12) * step12;
  const other = which === "con" ? r.options.senza : r.options.con;

  const when = { subito: "appena possibile", mattina: "di mattina", pomeriggio: "di pomeriggio", sera: "dopo le 18" }[value("richiamata")];
  const promise = value("richiamata") === "whatsapp"
    ? "Ti scriviamo prima su WhatsApp al"
    : `Ti richiamiamo ${when} al`;

  box.replaceChildren(html(`
    <div class="notice" id="failed" role="alert" ${sent === "failed" ? "" : "hidden"}>
      La stima è qui sotto, ma la richiesta di richiamata non è partita.
      <br><button type="button" class="plain" id="retry">Riprova a inviarla</button>
    </div>
    <h2 tabindex="-1" id="hello"></h2>
    <p class="price"><span class="whole"><span>da</span> ${eur(o.price.low)}</span> <span class="whole"><span>a</span> ${eur(o.price.high)}</span></p>
    <p class="hint">Chiavi in mano, ${r.business ? "IVA esclusa" : "IVA al 10% compresa"}: ${num(o.panels)} pannelli, ${dec(o.kwp)} kWp${o.battery ? ` e batteria da circa ${dec0(o.battery)} kWh` : ""}. Progetto, montaggio e pratiche inclusi.</p>
    ${o.rate ? `<p class="after">Con la detrazione del ${pct(o.rate)} te ne tornano circa <b>${eur(Math.round(o.deduction / 100) * 100)}</b> in ${tax.years} anni. Il costo finale scende <b>tra ${eur(Math.round(o.net.low / 100) * 100)} e ${eur(Math.round(o.net.high / 100) * 100)}</b>.</p>` : ""}
    ${r.business ? `<p class="after">Gli incentivi per le imprese non sono nel calcolo: se ne avete diritto, il rientro è più rapido.${o.kwp > 200 ? " Oltre i 200 kWp serve un progetto dedicato: questa cifra è un ordine di grandezza." : ""}</p>` : ""}
    ${a.proprieta === "affitto" ? `<p class="after">Sei in affitto: serve l'accordo del proprietario. Non abbiamo contato la detrazione.</p>` : ""}
    ${r.options.con ? `<div class="choose"><div class="switch" role="radiogroup" aria-label="Confronta con e senza batteria">
      <label><input type="radio" name="vista" value="senza" ${which === "senza" ? "checked" : ""}><span>Solo pannelli</span></label>
      <label><input type="radio" name="vista" value="con" ${which === "con" ? "checked" : ""}><span>Con batteria</span></label></div>
      <p>${which === "con"
        ? `Senza batteria: ${range(other.price.low, other.price.high)}, risparmio ${eur(other.saving)} l'anno.`
        : `Con la batteria: ${range(other.price.low, other.price.high)}, risparmio ${eur(other.saving)} l'anno.`}</p></div>` : ""}
    <dl class="facts">
      <div><dt>Risparmio stimato</dt><dd>${eur(o.saving)} l'anno</dd><small>Circa ${eur(perMonth)} al mese</small></div>
      <div><dt>Si ripaga in</dt><dd>${years(o.payback, energy.years)}</dd><small>${o.rate ? "Detrazione compresa" : "Senza incentivi"}</small></div>
      <div><dt>Energia prodotta</dt><dd>${num(o.production)} kWh</dd><small>Ne consumi ${num(r.consumption)} l'anno</small></div>
      <div><dt>Consumi coperti dal sole</dt><dd>${pct(o.selfSufficiency)}</dd><div class="meter"><i style="width:${Math.min(100, o.selfSufficiency * 100).toFixed(0)}%"></i></div></div>
    </dl>
    <section class="callback" id="callback" ${sent === "ok" ? "" : "hidden"}>
      <h3>${promise} <span id="their-phone"></span></h3>
      <p>Tieni a portata di mano l'ultima bolletta: con quella la stima diventa un preventivo.${CONFIG.systems.length > 1 ? ` Ti diciamo anche quale sistema va meglio per te, ${MAKES}, e perché.` : ""}</p>
      <div class="row">
        ${CONFIG.brand.phone ? `<a class="go" href="tel:${normalizePhone(CONFIG.brand.phone)}">Chiama tu: ${CONFIG.brand.phone}</a>` : ""}
        <button type="button" class="plain" id="print">Stampa o salva in PDF</button>
      </div>
    </section>
    <section class="block">
      <h3>Quando rientra la spesa</h3>
      <p>Quanto hai speso e quanto è tornato indietro, anno dopo anno. Con il prezzo a metà della forbice.</p>
      <div class="chart" id="cash"></div>
      <details><summary>Vedi i numeri</summary><div id="cash-table"></div></details>
    </section>
    <section class="block">
      <h3>Mese per mese</h3>
      <p>D'estate produci più di quanto usi, d'inverno compri ancora un po' di energia.</p>
      <div class="legend-row"><span><i style="background:var(--series-make)"></i>Prodotta</span><span><i style="background:var(--series-use)"></i>Consumata</span></div>
      <div class="chart" id="months"></div>
      <details><summary>Vedi i numeri</summary><div id="months-table"></div></details>
    </section>
    <section class="block">
      <h3>Cosa può cambiare il prezzo</h3>
      <ul>${changes(a, r, o).map((x) => `<li>${x}</li>`).join("")}</ul>
    </section>
    <section class="block how">
      <h3>Come abbiamo fatto i conti</h3>
      <details><summary>Tutte le ipotesi</summary>
        <dl>
          <dt>Sole</dt><dd>Medie mensili NASA POWER 2001-2025 per la zona di ${r.zone.name}, tarate sui valori PVGIS della Commissione europea. Il tuo tetto riceve il ${pct(r.roofQuality)} del massimo possibile.</dd>
          <dt>Prezzi</dt><dd>Valori ${prices.status} di mercato, aggiornati a ${new Date(`${prices.updated}-15`).toLocaleDateString("it-IT", { month: "long", year: "numeric" })}.</dd>
          <dt>Energia non comprata</dt><dd>${(r.business ? energy.businessPrice : energy.homePrice).toFixed(2).replace(".", ",")} € per kWh, fermi per ${energy.years} anni. Se la luce aumenta, il risparmio cresce.</dd>
          <dt>Energia in più, venduta alla rete</dt><dd>${(energy.exportPrice * 100).toFixed(2).replace(".", ",")} centesimi per kWh, il minimo garantito dal GSE per il 2026.</dd>
          ${r.addedKwh ? `<dt>Consumi futuri</dt><dd>Ai tuoi ${num(r.currentKwh)} kWh ne abbiamo aggiunti ${num(r.addedKwh)} per quello che pensi di installare.</dd>` : ""}
          ${o.rate ? `<dt>Detrazione</dt><dd>${pct(o.rate)} in ${tax.years} rate annuali, su una spesa massima di ${eur(tax.cap)}. Vale se hai abbastanza imposte da cui scalarla. ${tax.status}.</dd>` : ""}
          <dt>Costi e usura</dt><dd>${eur(o.upkeep)} l'anno per controlli e pulizia, resa dei pannelli in calo dello 0,5% l'anno. Non è compresa l'eventuale sostituzione dell'inverter dopo 12-15 anni.</dd>
        </dl>
      </details>
      <p class="fine">Stima indicativa, da confermare con un sopralluogo. Non è un'offerta al pubblico ai sensi dell'art. 1336 del codice civile.</p>
    </section>
    <button type="button" class="plain redo" id="redo">Cambia le risposte</button>
  `));

  $("#hello").textContent = value("nome") ? `${value("nome").trim().split(/\s+/)[0]}, ecco la tua stima` : "Ecco la tua stima";
  $("#their-phone").textContent = value("telefono").trim();
  form.hidden = true;
  box.hidden = false;
  step = steps().length - 1;
  paint({ option: o });

  const draw = () => {
    cashChart($("#cash"), $("#cash-table"), o.cash, o.payback.mid);
    monthsChart($("#months"), $("#months-table"), o.months, ["Prodotta", "Consumata"]);
  };
  draw();
  redraw = draw;

  for (const i of $$('input[name="vista"]', box)) {
    i.addEventListener("change", () => {
      chosen = i.value;
      const y = scrollY;
      renderResult();
      window.scrollTo(0, y);
      $(`input[name="vista"][value="${chosen}"]`).focus({ preventScroll: true });
    });
  }
  $("#print").addEventListener("click", () => print());
  $("#redo").addEventListener("click", () => show(0));
  $("#retry").addEventListener("click", async (e) => {
    e.target.textContent = "Un attimo";
    sent = await send();
    delivered ||= sent === "ok";
    renderResult();
  });
  if (!chosen) {
    window.scrollTo(0, 0);
    $("#hello").focus({ preventScroll: true });
  }
}

let redraw = null;
let lastWidth = innerWidth;
addEventListener("resize", () => {
  if (innerWidth === lastWidth || $("#result").hidden) return;
  lastWidth = innerWidth;
  redraw?.();
});

// ---------------------------------------------------------------- start ---

if (!FRAMED) {
  try {
    history.replaceState({ step: 0 }, "");
  } catch { /* opened from a file */ }
}
show(0, { push: false, focus: false });
