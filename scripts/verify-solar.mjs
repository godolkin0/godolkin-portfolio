// Checks for /solare: the estimate, what is done with a request, and the two
// routes. Part of `npm run verify`, so a price table typed wrong or a panel
// left open stops the deploy instead of reaching a customer.

import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

// Same reason as in verify-api.mjs: these run inside the Vercel build, where
// the real credentials are set, and must not mail anybody or write a row.
for (const key of [
  "SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID",
  "RESEND_API_KEY", "SOLAR_PANEL_KEY", "SOLAR_TO", "CONTACT_TO", "CONTACT_FROM",
]) delete process.env[key];

const { CONFIG, CALLBACK_TEXT } = await import("../public/solare/config.js");
const { annualYield, estimate, ORIENTATIONS, simulate } = await import("../public/solare/engine.js");
const { LABELS, normalizePhone, showPhone } = await import("../public/solare/format.js");
const { zoneForCap } = await import("../public/solare/sole.js");
const { alertLines, cleanAnswers, cleanContact, propose, scoreLead, slim } = await import("../public/solare/pannello/lead.js");
const { demoRows } = await import("../public/solare/pannello/demo.js");
const { dueNow, kpis, sortQueue, STATUSES } = await import("../public/solare/pannello/queue.js");
const { default: post, mailHtml } = await import("../api/solar-lead.js");
const { default: panel } = await import("../api/solar-leads.js");

let failures = 0;
function check(name, actual, expected = true) {
  const ok = JSON.stringify(actual) === JSON.stringify(expected);
  if (!ok) failures += 1;
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok ? "" : `  →  ${JSON.stringify(actual)} (expected ${JSON.stringify(expected)})`}`);
}
const near = (name, actual, wanted, tolerance) =>
  check(`${name}: ${actual.toFixed(tolerance < 1 ? 2 : 0)} against ${wanted}`, Math.abs(actual - wanted) <= tolerance);

console.log("— Sunshine, against figures published from PVGIS —");
// kWh a year per kWp, facing south at the best tilt, 14% losses. From
// myenergy.it, "Quanto produce un impianto fotovoltaico".
for (const [cap, tilt, wanted] of [
  ["43121", 38, 1362], ["10121", 40, 1360], ["20121", 39, 1370], ["40121", 38, 1360], ["00118", 37, 1500],
  ["80121", 35, 1530], ["70121", 35, 1480], ["90121", 33, 1530], ["09121", 35, 1590],
]) {
  const zone = zoneForCap(cap);
  near(zone.name, annualYield(zone, tilt, 0), wanted, wanted * 0.03);
}
// Treviso at 10, 20, 30 and 40 degrees, every direction. From darmaenergia.com.
{
  const published = {
    S: [1235, 1314, 1362, 1378], SE: [1198, 1248, 1272, 1270], SO: [1202, 1254, 1280, 1279], E: [1114, 1092, 1061, 1020],
    O: [1118, 1099, 1069, 1029], NE: [1026, 920, 819, 727], NO: [1029, 925, 823, 729], N: [989, 846, 718, 594],
  };
  const off = Object.entries(published).flatMap(([o, v]) => v.map((x, i) => Math.abs(annualYield(zoneForCap("31100"), (i + 1) * 10, ORIENTATIONS[o]) / x - 1)));
  check(`Treviso, 32 roofs: worst error ${(Math.max(...off) * 100).toFixed(1)}%`, Math.max(...off) < 0.03);
}
const parma = zoneForCap("43121");
check("south beats west beats north", annualYield(parma, 20, 0) > annualYield(parma, 20, 90) && annualYield(parma, 20, 90) > annualYield(parma, 20, 180));
check("every compass point is known", Object.keys(ORIENTATIONS).length >= 8);
check("an unknown CAP has no zone", [zoneForCap("99999"), zoneForCap("4312"), zoneForCap("")].every((z) => !z));
{
  const missing = [];
  for (const p of ["00118", "07100", "10121", "11100", "16121", "24121", "30121", "34121", "38122", "39100", "50121", "60121", "65121", "75100", "85100", "87100", "89121", "98121", "08100", "09170"]) if (!zoneForCap(p)) missing.push(p);
  check("provinces from Aosta to Messina are covered", missing, []);
}

console.log("\n— Self-sufficiency, against HTW Berlin (4 MWh a year) —");
// Berlin's sun, because that is where the study was done: under Parma's the
// same system covers more, and the comparison would prove nothing.
const berlin = { lat: 52.4, ghi: [0.65, 1.3, 2.6, 4.3, 5.3, 5.6, 5.4, 4.6, 3.2, 1.75, 0.8, 0.5] };
for (const [kwp, battery, wanted] of [[4, 0, 0.31], [4, 4, 0.56], [4, 8, 0.66], [8, 8, 0.755]]) {
  const of = (presenza) => {
    const r = simulate({ zone: berlin, tilt: 35, azimuth: 0, shade: 1, kwp, battery, answers: { tipo: "casa", presenza, extra: [] }, yearKwh: 4000 });
    return r.used / r.consumed;
  };
  near(`${kwp} kWp with ${battery} kWh`, (of("fuori") + of("misto")) / 2, wanted, 0.03);
}

console.log("\n— Estimates —");
const home = { tipo: "casa", cap: "43121", tetto: "falde", orientamento: "S", spazio: "l", ombra: "nessuna", eternit: false, bolletta: 110, presenza: "misto", extra: [], batteria: "consiglia", proprieta: "proprietario", primaCasa: "si", quando: "trimestre" };
const firm = { tipo: "azienda", cap: "43122", tetto: "piano", orientamento: "nonso", ombra: "nessuna", eternit: false, mq: 900, turni: "giorno", kwhAnno: 60000, proprieta: "proprietario", quando: "subito" };
const all = [];
for (const tetto of ["falde", "piano"]) for (const orientamento of ["S", "E", "N", "nonso"]) for (const spazio of ["s", "m", "xl", "nonso"]) for (const ombra of ["nessuna", "molta"])
  for (const bolletta of [25, 110, 600]) for (const extra of [[], ["auto", "pompa", "clima", "induzione"]]) all.push({ ...home, tetto, orientamento, spazio, ombra, bolletta, extra });
for (const turni of ["giorno", "sabato", "turni", "continuo"]) for (const mq of [50, 900, 20000]) for (const kwhAnno of [3000, 60000, 3000000]) all.push({ ...firm, turni, mq, kwhAnno });
const wrong = { broken: 0, order: 0, energy: 0, payback: 0 };
for (const a of all) {
  const r = estimate(a, CONFIG);
  for (const o of [r.options.senza, r.options.con].filter(Boolean)) {
    const n = [o.panels, o.kwp, o.price.low, o.price.high, o.saving, o.production, o.net.low, o.net.high, ...o.cash];
    if (!n.every(Number.isFinite) || o.panels < 1 || o.price.low <= 0) wrong.broken += 1;
    if (o.price.low >= o.price.high || o.net.low > o.price.low) wrong.order += 1;
    if (o.selfSufficiency < 0 || o.selfSufficiency > 1 || o.selfConsumption > 1.0001) wrong.energy += 1;
    if (o.payback.low !== null && o.payback.high !== null && o.payback.low > o.payback.high) wrong.payback += 1;
  }
}
check(`${all.length} combinations: no broken figure, range, share or payback`, wrong, { broken: 0, order: 0, energy: 0, payback: 0 });
{
  const r = estimate(home, CONFIG);
  const o = r.options.senza;
  check("a normal home lands between 2 and 7 kWp", o.kwp >= 2 && o.kwp <= 7);
  check("and pays for itself in 5 to 14 years", o.payback.mid > 5 && o.payback.mid < 14);
  check("main home gets the higher deduction", [o.rate, estimate({ ...home, primaCasa: "no" }, CONFIG).options.senza.rate], [CONFIG.tax.mainHome, CONFIG.tax.otherHome]);
  check("a tenant and a business get none", [estimate({ ...home, proprieta: "affitto", primaCasa: "no" }, CONFIG).options.senza.rate || 0, estimate(firm, CONFIG).options.senza.rate || 0], [0, 0]);
  check("saying no to the battery leaves it out of the suggestion", estimate({ ...home, batteria: "no" }, CONFIG).suggested, "senza");
}
for (const [name, table] of Object.entries(CONFIG.prices).filter(([, v]) => Array.isArray(v[0])))
  check(`price table "${name}" rises, low below high`, table.every(([s, lo, hi], i) => lo < hi && (!i || (s > table[i - 1][0] && lo > table[i - 1][1] && hi > table[i - 1][2]))));

console.log("\n— Requests —");
check("phone numbers people really type", ["333 1234567", "+39 333-123.4567", "0039 3331234567", "0521 775000", "393331234567"].map(normalizePhone), ["+393331234567", "+393331234567", "+393331234567", "+390521775000", "+393331234567"]);
check("and things that are not", ["", "12345", "333", "abc", "+39 111 2222222", null].map(normalizePhone), [null, null, null, null, null, null]);
check("a number is shown with spaces", showPhone("+393331234567"), "+39 333 123 4567");
check("answers outside the list are dropped", cleanAnswers({ ...home, tetto: "<b>", extra: ["auto", "auto", "razzo"], altro: 1 }), { ...cleanAnswers(home), tetto: "falde", extra: ["auto"] });
check("no bill, no CAP or no body means no estimate", [cleanAnswers({ ...home, bolletta: undefined }), cleanAnswers({ ...home, cap: "99999" }), cleanAnswers(null)], [null, null, null]);
check("marketing consent is only ever an explicit yes", [cleanContact({ marketing: "true" }).marketing, cleanContact({ marketing: 1 }).marketing, cleanContact({ marketing: true }).marketing], [false, false, true]);
const score = (a) => scoreLead(cleanAnswers(a), estimate(cleanAnswers(a), CONFIG));
check("ready owner outranks curious tenant", [score({ ...home, quando: "subito", bolletta: 180 }).band, score({ ...home, quando: "info", proprieta: "affitto", bolletta: 50 }).band], ["alta", "bassa"]);
{
  const lead = { answers: cleanAnswers(home), result: estimate(home, CONFIG), contact: { nome: "Zelda <img>", telefono: "+393331234567", richiamata: "sera", email: "", marketing: false }, ...score(home) };
  const alert = alertLines(lead).join(" ");
  check("the phone alert carries neither name nor number", /Zelda|333/.test(alert), false);
  check("the email escapes what was typed", mailHtml(lead).includes("<img>"), false);
  check("charts are not stored", "cash" in slim(lead.result).options.senza || "months" in slim(lead.result).options.senza, false);
}

{
  // Made-up makes: which ones an installer fits is their business, not this repository's.
  const makes = [
    { name: "Marca A", when: { ombra: ["poca", "molta"] }, why: "il tetto ha ombra" },
    { name: "Marca B", when: { extra: ["auto"] }, why: "pensa all'auto elettrica" },
  ];
  const of = (a) => propose(cleanAnswers({ ...home, ombra: "nessuna", extra: [], ...a }), makes).map((x) => x.split(":")[0]);
  check("the caller is told which make fits the answers", [of({ ombra: "poca" }), of({ extra: ["clima", "auto"] }), of({ ombra: "molta", extra: ["auto"] })], [["Marca A"], ["Marca B"], ["Marca A", "Marca B"]]);
  check("both are named when neither stands out, none when none is set", [of({}), propose(cleanAnswers(home), [])], [["Marca A o Marca B"], []]);
  check("every make in config.js answers to a real question", CONFIG.systems.every((s) => s.name && s.why && Object.entries(s.when).every(([f, vs]) => vs.every((v) => Object.hasOwn(LABELS[f] ?? {}, v)))));
}

console.log("\n— Who to call first —");
const at = (h) => new Date(Date.UTC(2027, 0, 11, h - 1)); // Rome is UTC+1 in January
check("the preferred time is respected", [dueNow("mattina", at(10)), dueNow("mattina", at(15)), dueNow("sera", at(19)), dueNow("subito", at(23))], [true, false, true, false]);
{
  const row = (id, band, callback, min, status = "nuovo") => ({ id, band, callback, status, created_at: new Date(at(10) - min * 60000).toISOString() });
  const q = [row("late", "alta", "sera", 5), row("tried", "alta", "subito", 3, "non_risponde"), row("low", "bassa", "subito", 1), row("old", "alta", "subito", 90), row("new", "alta", "mattina", 2)];
  check("reachable, then priority, then newest, then those already tried", sortQueue(q, at(10)).map((r) => r.id), ["new", "old", "low", "late", "tried"]);
  const rows = demoRows();
  check("sample requests are all valid", rows.every(Boolean) && rows.every((r) => r.status in STATUSES));
  check("sample numbers cannot be dialled", rows.every((r) => r.phone.startsWith("+390000")));
  check("the median ignores requests nobody called", kpis(rows).wait, 14 * 60000);
}

console.log("\n— Routes —");
function mockRes() {
  const r = { code: null, body: null, headers: {} };
  r.status = (c) => ((r.code = c), r);
  r.json = (b) => ((r.body = b), r);
  r.setHeader = (k, v) => void (r.headers[k] = v);
  return r;
}
const call = async (handler, method, body, headers = {}) => {
  const res = mockRes();
  await handler({ method, body, headers }, res);
  return res;
};
// Everything the handlers would send leaves through fetch, so replacing it
// shows exactly what goes where without anything going anywhere.
let sent = [];
let answer = () => new Response("[]", { status: 200 });
globalThis.fetch = async (url, init) => {
  sent.push({ url: String(url), method: init.method, body: init.body ? JSON.parse(init.body) : null });
  return answer(String(url));
};
const quiet = async (f) => {
  const { log, error } = console;
  console.log = console.error = () => {};
  try { return await f(); } finally { Object.assign(console, { log, error }); }
};
const good = { id: "11111111-2222-3333-4444-555555555555", answers: home, contact: { nome: "Prova", telefono: "333 1234567", richiamata: "subito" }, seconds: 60 };
const from = (ip) => ({ "x-forwarded-for": ip });

check("GET is refused", (await call(post, "GET")).code, 405);
check("garbage is refused", (await call(post, "POST", "nope", from("a"))).code, 400);
check("a request without a call-back choice is refused", (await call(post, "POST", { ...good, contact: { ...good.contact, richiamata: "" } }, from("a"))).code, 400);
check("a filled trap or an instant form is swallowed", [await quiet(() => call(post, "POST", { ...good, sito: "x" }, from("a"))), await quiet(() => call(post, "POST", { ...good, seconds: 1 }, from("a")))].map((r) => r.code), [200, 200]);
check("nothing has been sent so far", sent.length, 0);
check("with nowhere to deliver, the visitor is told", (await quiet(() => call(post, "POST", good, from("a")))).code, 502);

process.env.SUPABASE_URL = "https://db.test";
process.env.SUPABASE_SERVICE_ROLE_KEY = "sb_secret_test";
process.env.RESEND_API_KEY = "test";
process.env.TELEGRAM_BOT_TOKEN = "test";
process.env.TELEGRAM_CHAT_ID = "1";
check("a good request is accepted", (await call(post, "POST", { ...good, answers: { ...home, prezzo: 1 }, consent: { text: "altro" } }, from("b"))).code, 200);
{
  const [row, , alert] = [sent.find((s) => s.url.includes("db.test")), 0, sent.find((s) => s.url.includes("telegram"))];
  check("it reaches database, inbox and phone, the phone last", [sent.length, sent.at(-1) === alert], [3, true]);
  check("the stored consent is our wording, not the request's", [row.body.consent_text, row.body.consent_version], [CALLBACK_TEXT, CONFIG.legal.consentVersion]);
  check("the price is worked out here", row.body.result.options.senza.price, estimate(home, CONFIG).options.senza.price);
  check("an update cannot reset status or notes", "status" in row.body || "note" in row.body, false);
  check("the alert that really goes out has no name or number", /Prova|333/.test(alert.body.text), false);
}
answer = (url) => new Response("", { status: url.includes("db.test") ? 500 : 200 });
check("a dead database still leaves the email", (await quiet(() => call(post, "POST", good, from("c")))).code, 200);
answer = () => new Response("", { status: 500 });
check("both dead is a failure, not a shrug", (await quiet(() => call(post, "POST", good, from("d")))).code, 502);
answer = () => new Response("[]", { status: 200 });
{
  let last;
  for (let i = 0; i < 14; i += 1) last = await call(post, "POST", good, from("flood"));
  check("a flood from one address is slowed down", last.code, 429);
}

sent = [];
const KEY = "una-chiave-di-prova-lunga";
check("the panel is shut when no key is set", (await call(panel, "GET", null, { "x-panel-key": "" })).code, 503);
process.env.SOLAR_PANEL_KEY = "corta";
check("and when the key is too short, even if it matches", (await call(panel, "GET", null, { "x-panel-key": "corta" })).code, 503);
process.env.SOLAR_PANEL_KEY = KEY;
check("no key or the wrong one gets nothing", [(await call(panel, "GET", null, from("e"))).code, (await call(panel, "GET", null, { "x-panel-key": `${KEY}x`, ...from("e") })).code], [401, 401]);
check("and never touches the database", sent.length, 0);
{
  const h = { "x-panel-key": KEY };
  const list = await call(panel, "GET", null, h);
  check("the right one lists requests, uncached", [list.code, list.body, list.headers["Cache-Control"]], [200, { leads: [] }, "no-store"]);
  check("a made-up status or id is refused", [(await call(panel, "PATCH", { id: good.id, status: "boh" }, h)).code, (await call(panel, "PATCH", { id: "1 or 1=1", status: "vinto" }, h)).code, (await call(panel, "DELETE", {}, h)).code], [400, 400, 400]);
  sent = [];
  check("a status change goes through", (await call(panel, "PATCH", { id: good.id, status: "appuntamento", name: "x" }, h)).code, 200);
  check("only status is written, and the first call time only once", [Object.keys(sent[0].body), sent[1].url.includes("first_contact_at=is.null")], [["updated_at", "status"], true]);
}

console.log("\n— Words and files —");
const files = [];
(function walk(dir) {
  for (const f of readdirSync(dir)) statSync(join(dir, f)).isDirectory() ? walk(join(dir, f)) : files.push(join(dir, f));
})("public/solare");
check("no em-dash anywhere a visitor could read", files.filter((f) => /\u2014|&mdash;/.test(readFileSync(f, "utf8"))), []);
check("every page copes with a missing final slash", files.filter((f) => f.endsWith(".html") && !readFileSync(f, "utf8").includes("location.replace(location.pathname")), []);
{
  const notice = readFileSync("public/solare/privacy/index.html", "utf8");
  const sql = readFileSync("supabase/solar-leads.sql", "utf8");
  const months = CONFIG.legal.retentionMonths;
  check("privacy notice, settings and database agree on how long", [notice.includes(`retentionMonths">${months}<`), sql.includes(`interval '${months} months'`)], [true, true]);
  check("the database accepts exactly the statuses the panel sends", sql.match(/status in \(([^)]+)\)/)[1].replace(/'/g, "").split(", "), Object.keys(STATUSES));
  check("the table is closed to every public key", /enable row level security/.test(sql) && !/create policy/.test(sql));
  check("the marketing box starts empty", /name="marketing"[^>]*checked/.test(readFileSync("public/solare/index.html", "utf8")), false);
}

console.log(failures ? `\n${failures} check(s) failed.` : "\nAll checks passed.");
process.exit(failures ? 1 : 0);
