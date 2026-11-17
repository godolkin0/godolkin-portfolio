# GTA VI clips engine

Drop a gameplay recording in one folder. It finds the moments worth posting,
cuts each one to a 15-40 s vertical clip with the action kept in frame, adds
subtitles where someone speaks, writes an accurate caption, checks rights,
spoilers and music, and lands the clip in Buffer for TikTok: as a draft you
approve, or, with one setting flipped, scheduled and posted on its own.

The page itself (name, handles, bio, house rules) is in [PAGE.md](PAGE.md).

```
signal in   new file in inbox/ (only once it has stopped growing)
normalise   hash: exact duplicates collapse; probe; attribute to a source in sources.toml
classify    motion, motion spikes, cuts, audio hits, loudness, speech, music, cutscene bars
            -> highlight windows (setup before the payoff, never mid-sentence)
            -> near-duplicates of earlier clips dropped (overlapping console captures)
decide      ready | held (rights, pre-release, spoiler, music, in-game TV, low caption confidence)
            | skipped (weak) | test (synthetic samples, never published)
act         9:16 render, subtitles, caption, upload to R2, verify URL, Buffer draft or schedule,
            retries without duplicates, status sync, URL re-checked before it is due
notify      Telegram / webhook: holds, failures, publishes; n8n alerts if the worker dies
log         every decision, skips included: state/clips.db, shown on the review page
```

## What is verified, what waits for your accounts

**Verified in this build (on synthetic footage):**

- Highlight picking: finds the NPC encounter and the chase crash in the sample, ignores
  calm driving and the pause menu, and picks nothing from 30-minute noise-only recordings.
- Editing: 1080x1920 H.264/AAC, 21 s clips; the tracking crop follows an off-centre NPC,
  and it falls back to the whole frame when the action is too wide to crop.
- Subtitles with the current word highlighted, the profanity mask, and the rules-written
  caption quoting what was actually said.
- Gates: rights, pre-release, spoiler, music, in-game TV and caption confidence each
  hold a clip, and the music detector holds a clip with a music bed while sirens and
  engines alone pass.
- Publishing logic against a scripted Buffer: drafts by default, the auto switch,
  no double post after a timeout, after Buffer's DuplicateError, or on re-runs,
  retry backoff, permanent failures stop, pause, the release-date gate, the daily cap,
  status sync to published, and the manual-post kit.
- The URL check: rejects plain HTTP, redirects, wrong size, wrong type and wrong bytes.
- The review page and API: pause, resume, approve, and test clips refused; raw
  recordings are never served; the layout fits a phone.
- The n8n workflow imports into n8n 2.48.4, and its watchdog sends one alert per problem.
- Buffer's GraphQL schema checked live (`saveToDraft`, `schedulingType`,
  `thumbnailOffset`, post statuses, `DuplicateError`).

**Not verified (needs your accounts):** a real Buffer post, a real TikTok publish,
an R2 upload over the internet, Claude captions (the code path is written, but no live
call was made here), Telegram delivery, the Docker build, and anything on real GTA VI
footage. `python -m clipper doctor` checks each of these as soon as its key is in `.env`.

## Local test (about 10 minutes)

Needs Python 3.11+ and ffmpeg.

```powershell
# Windows (PowerShell), from this folder
winget install Gyan.FFmpeg
py -m venv .venv; .venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
python -m clipper sample --music      # two synthetic recordings into inbox\sample\
python -m clipper run --now           # clips land in out\clips\
python -m clipper serve               # review page: http://127.0.0.1:8787
```

```bash
# macOS / Linux
brew install ffmpeg   # or: sudo apt install ffmpeg
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
cp .env.example .env
python -m clipper sample --music && python -m clipper run --now && python -m clipper serve
```

Then put a real recording in `inbox/` and run `python -m clipper watch` (one pass a minute).

Tests: `python -m unittest discover -s tests -t .` (34 tests, ~2 s);
`CLIPPER_E2E=1 python -m unittest tests.test_e2e` (full pipeline, ~90 s).

## Daily use

| You want to | Do |
|---|---|
| Add footage | Drop the file in `inbox/` (yours) or `inbox/<creator>/` (theirs) |
| See what happened | Review page, or `python -m clipper status` |
| Approve a held clip | Approve on the review page, or `python -m clipper approve <id>` |
| Stop posting now | Pause on the review page, `python -m clipper pause`, or the n8n phone link |
| See what failed | Review page Failures section (Telegram tells you too) |
| Retry a failed post | `python -m clipper retry <id>` after fixing the cause |

**The one setting:** `config.toml` -> `[publishing] auto_publish = false`. While false,
every clip arrives in Buffer as a **draft** (Buffer -> Publish -> Drafts -> preview ->
Add to Queue). Set it to `true` once you trust the picks: clips then go into your Buffer
queue and post on their own. Pause still overrides it.

## Accounts checklist: the exact screens

Do them in this order. Each one is skippable: the engine runs with whatever is there.

1. **TikTok** (phone app): Sign up -> Profile -> Edit profile: name **Vice Witness**,
   username from [PAGE.md](PAGE.md), bio from PAGE.md. Keep it a personal account:
   business accounts lose most of TikTok's music library.
2. **Buffer** (buffer.com, Free plan):
   - Log in to TikTok in another browser tab first, then go to
     `publish.buffer.com/settings/channels` -> Connect TikTok -> Authorize on TikTok's screen.
   - Your TikTok channel -> ⚙ -> General: make sure **Enable Notifications by default** is OFF.
   - Get an API key: Buffer -> Settings -> API -> create a key. Put it in `.env` as
     `BUFFER_API_KEY`. Then run `python -m clipper doctor`: it must list your TikTok channel.
3. **Cloudflare R2** (dash.cloudflare.com -> R2 Object Storage). Cloudflare asks for a card
   to switch R2 on; usage under 10 GB bills 0.
   - Create bucket `vice-witness-clips` -> Settings -> Public access -> **R2.dev subdomain:
     Allow** -> copy the public URL into `config.toml` `hosting.public_base_url`, and set
     `hosting.backend = "r2"`.
   - R2 -> Manage API tokens -> Create token -> **Object Read & Write**, limited to that
     one bucket -> copy Access Key ID, Secret and your Account ID into `.env`.
   - `python -m clipper doctor` uploads a tiny test file, fetches it publicly over HTTPS,
     and deletes it.
4. **Claude captions (optional)**: console.anthropic.com -> API Keys -> create -> `.env`
   `ANTHROPIC_API_KEY`. Default model is Claude Opus 5.5 (about 3-4 cents a clip);
   `captions.model = "claude-haiku-5-5"` cuts that roughly 40x.
5. **Telegram alerts (optional)**: talk to @BotFather -> /newbot -> token into `.env`;
   send your bot a message, get your chat id from @userinfobot; set `notify.telegram = true`.
6. **n8n**: Workflows -> Import from file -> `n8n/gta-clips-orchestrator.json`. Create three
   credentials: **Header Auth** named "Clipper token" (Name `X-Clipper-Token`, Value = your
   `CLIPPER_TOKEN`), **Telegram**, **Basic Auth** named "Clips switch login". Replace the chat
   id, point the URLs at your worker, then Activate. The phone switch is
   `https://<your-n8n>/webhook/clips-switch?action=pause` (or `resume`).
7. **Console capture** (menu names move between firmware updates, so look for these words):
   capture format MP4/H.264 at 1080p (4K HEVC files are huge and slow to analyse);
   **party/voice chat audio OFF** in captures; your mic ON if you commentate; in GTA VI's
   audio settings, **radio/music volume 0**. Get files off the console with the PS App or
   Xbox app (captures -> download) into the cloud folder below.

## Always-on (runs while your laptop is off)

Simplest: one small server running the worker, n8n, and a sync that pulls new recordings
from a private cloud folder (phone -> Google Drive `GTA-Inbox` -> server).

```bash
# on the server, in this folder, with .env and config.toml filled in
docker compose -f deploy/docker-compose.yml --profile sync --profile n8n up -d --build
ssh -L 8787:localhost:8787 -L 5678:localhost:5678 you@server   # review page + n8n, privately
```

`deploy/docker-compose.yml` has the one-time rclone step. The sync **moves** files: once a
recording is on the server it leaves the Drive folder, so the folder never fills up.

| Option | Cost | Catch |
|---|---|---|
| Your laptop (`python -m clipper watch`) | 0 | Stops when the laptop sleeps |
| Oracle Cloud Always Free (ARM, 24 GB) | 0 | Card check at sign-up, frequent "out of capacity", and Oracle reclaims idle free instances |
| **Hetzner CX23 (2 vCPU / 4 GB)** | **~5.49 EUR/mo + ~0.50 IPv4** | Prices rose June 2026; cheap plans reported out of stock at times. Check the console |
| Raspberry Pi 5 8 GB at home | ~90 EUR once + power | You maintain it |

Everything else stays free: Buffer Free (3 channels, 10 queued posts per channel, about
1,000 API calls per channel per month, which the engine rations), R2 under 10 GB,
faster-whisper locally, self-hosted n8n. Optional: Claude captions at about 3-5 USD/month
on Opus 5.5 or about 0.15 USD/month on Haiku 5.5, at 3 clips a day. **Nothing paid is set
up by this repo.**

## Files

| Path | What |
|---|---|
| `config.toml` | every threshold and switch, commented |
| `sources.toml` | rights registry: who footage belongs to, what they agreed |
| `.env` | keys (copy `.env.example`); never committed |
| `clipper/` | the engine: `pipeline.py` runs the seven steps |
| `n8n/gta-clips-orchestrator.json` | scheduler, watchdog, phone pause switch |
| `deploy/` | Dockerfile + compose for the always-on box |
| `tests/` | the checks above |
| `inbox/ archive/ out/ state/` | runtime data, git-ignored; raw footage never leaves `archive/` |
