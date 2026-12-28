// The sales panel's data: list the requests, move them along, delete one when
// somebody asks to be forgotten. Names and phone numbers come out of here, so
// it stays shut unless a key is set, and it never answers without it.
//
// Environment:
//   SOLAR_PANEL_KEY   at least 16 characters. Unset or shorter: always closed.
//   SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY

import { createHash, timingSafeEqual } from "node:crypto";
import { STATUSES } from "../public/solare/pannello/queue.js";
import { db, limiter } from "./_solar-db.js";
import { env } from "./_env.js";

const wrongKey = limiter(10, 10);
const digest = (s) => createHash("sha256").update(s).digest();

export default async function handler(req, res) {
  res.setHeader("Cache-Control", "no-store");
  const expected = env("SOLAR_PANEL_KEY");
  if (expected.length < 16) return res.status(503).json({ error: "not_configured" });

  const given = req.headers?.["x-panel-key"];
  // Hashed first so the comparison takes the same time whatever the length.
  if (typeof given !== "string" || !timingSafeEqual(digest(given), digest(expected))) {
    return res.status(wrongKey(req) ? 429 : 401).json({ error: "unauthorized" });
  }

  if (req.method === "GET") {
    const out = await db("GET", "?select=*&order=created_at.desc&limit=200", { prefer: "count=none" });
    return out.ok ? res.status(200).json({ leads: out.rows }) : res.status(502).json({ error: out.reason });
  }

  const body = typeof req.body === "string" ? safeParse(req.body) : req.body;
  const id = String(body?.id ?? "");
  if (!/^[0-9a-f-]{36}$/i.test(id)) return res.status(400).json({ error: "bad_id" });

  if (req.method === "PATCH") {
    const change = { updated_at: new Date().toISOString() };
    if (body.status !== undefined) {
      if (!Object.hasOwn(STATUSES, body.status)) return res.status(400).json({ error: "bad_status" });
      change.status = body.status;
    }
    if (body.note !== undefined) change.note = String(body.note).slice(0, 4000);
    const out = await db("PATCH", `?id=eq.${id}`, { body: change });
    if (!out.ok) return res.status(502).json({ error: out.reason });
    // How long the first call took is the number this whole thing is about, so
    // it is written once and never moved.
    if (change.status && change.status !== "nuovo") {
      await db("PATCH", `?id=eq.${id}&first_contact_at=is.null`, { body: { first_contact_at: change.updated_at } });
    }
    return res.status(200).json({ ok: true });
  }

  if (req.method === "DELETE") {
    const out = await db("DELETE", `?id=eq.${id}`);
    return out.ok ? res.status(200).json({ ok: true }) : res.status(502).json({ error: out.reason });
  }

  res.setHeader("Allow", "GET, PATCH, DELETE");
  return res.status(405).json({ error: "method_not_allowed" });
}

function safeParse(raw) {
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
}
