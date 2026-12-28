-- The table behind /solare and its sales panel. Run this in the SQL editor of
-- the Supabase project named by SUPABASE_URL. Safe to run again: every
-- statement is idempotent, and cron.schedule() updates a job of the same name.

create table if not exists public.solar_leads (
  id               uuid        primary key default gen_random_uuid(),
  -- Made up by the visitor's browser once per visit, so changing an answer
  -- updates the row instead of adding a second one.
  request_id       text        not null unique,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  first_contact_at timestamptz,
  status           text        not null default 'nuovo'
    check (status in ('nuovo', 'non_risponde', 'appuntamento', 'preventivo', 'vinto', 'perso')),
  note             text        not null default '',

  name             text        not null,
  company          text,
  phone            text        not null,
  email            text,
  callback         text        not null,

  -- Proof of what was asked for and when, in the words shown on the page.
  consent_text     text        not null,
  consent_version  text        not null,
  consent_at       timestamptz not null,
  marketing        boolean     not null default false,

  score            integer     not null,
  band             text        not null,
  reasons          jsonb       not null default '[]'::jsonb,
  answers          jsonb       not null,
  result           jsonb       not null,
  source           jsonb       not null default '{}'::jsonb
);

create index if not exists solar_leads_created_at_idx on public.solar_leads (created_at desc);

-- RLS on with no policies, as in site-events.sql: the service role key used by
-- the API gets through, and no other key has a way in. These rows are names
-- and phone numbers, so this line is the one that matters most in the file.
alter table public.solar_leads enable row level security;

-- Deletes requests after 12 months, which is what /solare/privacy/ promises.
-- If legal.retentionMonths changes in public/solare/config.js, change it here
-- too and run the file again.
create extension if not exists pg_cron;

select cron.schedule(
  'solar-leads-retention',
  '30 3 * * *',
  $$delete from public.solar_leads where created_at < now() - interval '12 months'$$
);

-- How quickly people get called, by priority:
-- select band, count(*) as leads,
--        percentile_cont(0.5) within group (order by first_contact_at - created_at) as median_wait
-- from public.solar_leads where first_contact_at is not null group by band;

-- Undo: select cron.unschedule('solar-leads-retention');
