// Packs /solare/demo into one HTML file that opens with a double click and
// needs no internet: for showing it in a meeting room whose wifi is not ours.
//
//   node scripts/build-solar-demo.mjs out.html [brand.json] [brand.css]
//
// brand.json is merged over CONFIG (name, colours, prices), brand.css is added
// at the end. Keep files that carry a real company's identity or prices out of
// this repository: it is public.

import { build } from "esbuild";
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";

const [out, brandFile, cssFile] = process.argv.slice(2);
if (!out) throw new Error("usage: node scripts/build-solar-demo.mjs out.html [brand.json] [brand.css]");
const root = resolve("public");
const page = (p) => join(root, "solare", p);
const brand = brandFile ? JSON.parse(readFileSync(brandFile, "utf8")) : {};

const withBrand = {
  name: "brand",
  setup: (b) =>
    b.onLoad({ filter: /solare[\\/]config\.js$/ }, ({ path }) => ({
      loader: "js",
      contents: `${readFileSync(path, "utf8").replace("export const CONFIG =", "const BASE =")}
const plain = (x) => x && typeof x === "object" && !Array.isArray(x);
const merge = (a, b) => (plain(a) && plain(b) ? { ...a, ...Object.fromEntries(Object.entries(b).map(([k, v]) => [k, merge(a[k], v)])) } : b);
export const CONFIG = merge(BASE, ${JSON.stringify(brand)});`,
    })),
};

async function script(entry) {
  const r = await build({ entryPoints: [page(entry)], bundle: true, minify: true, format: "iife", target: "es2022", write: false, plugins: [withBrand] });
  return r.outputFiles[0].text;
}

const MIME = { woff2: "font/woff2", svg: "image/svg+xml", png: "image/png" };
const data = (file) => `data:${MIME[file.split(".").pop()]};base64,${readFileSync(file).toString("base64")}`;
function style(file) {
  return readFileSync(file, "utf8").replace(/url\("((?:\/|\.\/)[^"]+)"\)/g, (_, u) =>
    `url("${data(u.startsWith("/") ? join(root, u) : join(dirname(file), u))}")`);
}
const extra = cssFile ? style(resolve(cssFile)) : "";

// Everything a page links to goes inside it. </script> cannot appear in the
// middle of a script, so it is broken up.
const inert = (js) => js.replace(/<\/script/gi, "<\\/script");
async function pack(html, entry, sheets) {
  let doc = readFileSync(page(html), "utf8")
    .replace(/<link rel="(?:stylesheet|icon)"[^>]*>\s*/g, "")
    .replace(/<script type="module" src="[^"]*"><\/script>\s*/, "");
  const css = sheets.map((s) => style(page(s))).join("\n") + extra;
  doc = doc.replace("</head>", () => `<style>${css}</style></head>`);
  if (entry) {
    const js = await script(entry);
    doc = doc.replace("</body>", () => `<script>window.__SOLAR_DEMO__=true;</script><script>${inert(js)}</script></body>`);
  }
  return doc;
}

const cliente = (await pack("index.html", "app.js", ["style.css"])).replace(
  /<a href="\.\/privacy\/"[^>]*>/,
  `<a href="#" onclick="parent.postMessage({type:'solar-privacy'},'*');return false">`
);
const ufficio = await pack("pannello/index.html", "pannello/pannello.js", ["style.css", "pannello/pannello.css"]);

// The notice fills itself in from config.js; here that is done once, now.
const { CALLBACK_TEXT, CONFIG } = await import(join(root, "solare/config.js"));
const legal = { ...CONFIG.legal, ...brand.legal, callback: CALLBACK_TEXT };
const privacy = (await pack("privacy/index.html", null, ["style.css"]))
  .replace(/<script type="module">[\s\S]*?<\/script>/, "")
  .replace(/(data-v="(\w+)">)[^<]*/g, (_, tag, k) => tag + String(legal[k]).replace(/&/g, "&amp;").replace(/</g, "&lt;"))
  .replace(/<p><a href="\.\.\/">.*?<\/p>/, "");

const pages = JSON.stringify({ cliente, ufficio, privacy }).replace(/</g, "\\u003c");
const shell = (await pack("demo/index.html", null, ["style.css", "demo/demo.css"])).replace(
  "</body>",
  () => `<script>window.__PAGES__=${pages};</script></body>`
);
const js = await script("demo/demo.js");
writeFileSync(out, shell.replace("</body>", () => `<script>${inert(js)}</script></body>`));
console.log(`${out}  ${(readFileSync(out).length / 1024).toFixed(0)} KB`);
