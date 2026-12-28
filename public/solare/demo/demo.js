// Two real pages side by side. When the form is sent it hands the request to
// this page, which passes it on to the panel. Nothing leaves the browser.
//
// scripts/build-solar-demo.mjs packs all of it into a single file; there the
// pages arrive as text in window.__PAGES__ instead of from their addresses.

import { CONFIG } from "../config.js";

const $ = (id) => document.getElementById(id);
const PAGES = window.__PAGES__;
for (const [k, v] of Object.entries(CONFIG.theme)) document.documentElement.style.setProperty(k, v);

function put(frame, page, url) {
  if (PAGES) frame.srcdoc = PAGES[page];
  else frame.src = url;
}
const start = () => put($("cliente"), "cliente", "../?demo=1");
start();
put($("ufficio"), "ufficio", "../pannello/?demo=1");

// Each page is laid out at the size it is meant for, then scaled to the room
// there is, so a projector and a small laptop show the same thing.
const small = matchMedia("(max-width: 899px)");
function fit() {
  const phone = $("phone");
  const screen = $("screen");
  if (small.matches) {
    phone.style.width = "";
    for (const f of [$("cliente"), $("ufficio")]) f.style.cssText = "width:100%;height:100%";
    return;
  }
  const h = phone.clientHeight;
  const k = Math.min(1, h / 780);
  phone.style.width = `${390 * k + 18}px`;
  $("cliente").style.cssText = `width:390px;height:${h / k}px;transform:scale(${k})`;
  const w = Math.max(1060, screen.clientWidth);
  const s = screen.clientWidth / w;
  $("ufficio").style.cssText = `width:${w}px;height:${screen.clientHeight / s}px;transform:scale(${s})`;
}
// Watches the boxes and not the window: headings change width when their font
// arrives, and that moves the columns too.
const room = new ResizeObserver(fit);
room.observe($("phone"));
room.observe($("screen"));

function side(to) {
  document.body.dataset.side = to;
  for (const b of document.querySelectorAll("[data-to]")) b.setAttribute("aria-pressed", String(b.dataset.to === to));
}
for (const b of document.querySelectorAll("[data-to]")) b.addEventListener("click", () => side(b.dataset.to));

addEventListener("message", (e) => {
  if (e.source === $("cliente").contentWindow && e.data?.type === "solar-lead") {
    $("ufficio").contentWindow.postMessage(e.data, "*");
  }
  if (e.source === $("cliente").contentWindow && e.data?.type === "solar-privacy") {
    put($("notice"), "privacy", "../privacy/");
    $("privacy").showModal();
  }
  if (e.source === $("ufficio").contentWindow && e.data?.type === "solar-alert") {
    $("alert-title").textContent = "Avviso sul telefono di chi chiama, adesso";
    $("alert-text").replaceChildren(...e.data.lines.map((line) => Object.assign(document.createElement("p"), { textContent: line })));
    $("alert").classList.remove("now");
    void $("alert").offsetWidth; // restarts the animation for a second request
    $("alert").classList.add("now");
  }
});
$("again").addEventListener("click", start);
$("privacy-close").addEventListener("click", () => $("privacy").close());
