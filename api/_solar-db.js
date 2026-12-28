// Reads and writes public.solar_leads. Not routed: Vercel treats api/_*.js as
// a module. Same two variables as api/_supabase.js, both optional: without
// them a request still reaches the inbox, only the sales panel stays empty.

import { headersForKey } from "./_supabase.js";
import { env } from "./_env.js";

// Returns { ok, rows } and never throws: every caller has something better to
// do with a database that is down than to fail.
export async function db(method, path, { body, prefer } = {}) {
  const url = env("SUPABASE_URL");
  const key = env("SUPABASE_SERVICE_ROLE_KEY");
  if (!url || !key) return { ok: false, reason: "not_configured" };
  try {
    const response = await fetch(`${url}/rest/v1/solar_leads${path}`, {
      method,
      headers: { ...headersForKey(key), Prefer: prefer ?? "return=minimal" },
      body: body ? JSON.stringify(body) : undefined,
      signal: AbortSignal.timeout(6000),
    });
    if (!response.ok) {
      console.error("[solar-db] rejected:", method, response.status, (await response.text()).slice(0, 300));
      return { ok: false, reason: "rejected" };
    }
    const text = await response.text();
    return { ok: true, rows: text ? JSON.parse(text) : [] };
  } catch (error) {
    console.error("[solar-db] threw:", method, error?.name);
    return { ok: false, reason: "failed" };
  }
}

// Counts recent calls per address in this instance's memory. It resets when
// the instance does and is not shared between instances, so it slows a script
// down rather than stopping it. Enough for a form; not a security boundary.
export function limiter(max, minutes) {
  const seen = new Map();
  return (req) => {
    const now = Date.now();
    const who = String(req.headers?.["x-forwarded-for"] ?? "").split(",")[0].trim() || "unknown";
    const recent = (seen.get(who) ?? []).filter((t) => now - t < minutes * 60000);
    recent.push(now);
    seen.set(who, recent);
    if (seen.size > 5000) seen.clear();
    return recent.length > max;
  };
}
