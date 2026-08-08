# Tesseract Social Intelligence

Internal audience-intelligence platform for **Tesseract Esports**. It collects, stores,
monitors, searches, analyses and summarises social-media chat and comments from esports
broadcasts, tournaments and campaigns.

```
Event  →  Session  →  Sources  →  Messages  →  Analytics
```

```
BGIS 2026
├── Day 1                 BGIS_2026_DAY_1
│   ├── YouTube Live      LIVE_CHAT
│   └── Instagram         COMMENTS
├── Day 2                 BGIS_2026_DAY_2
└── Grand Finals          BGIS_2026_GRAND_FINALS
```

Built as a **modular monolith**. No microservices, no Kafka, no Kubernetes.

---

## Repository layout

```
apps/
  api/                    FastAPI + SQLAlchemy + Pydantic
    app/
      core/               config, db, security, crypto, bus, middleware
      auth/ users/        authentication, RBAC, user administration
      events/ sessions/   catalogue + collection lifecycle
      sources/            per-source configuration and control
      connectors/         platform I/O — isolated from everything else
        base/             the SocialConnector contract + retrying HTTP client
        youtube/          live chat + video comments
        instagram/        post, reel and live comments
      messages/           normalisation, validation, dedup, batched ingest
      analytics/          cleaning → language → spam → sentiment → keywords
                          → embeddings → topics → snapshots → spikes
      ai/                 Claude-powered session & event summaries
      search/ exports/    full-text + semantic search, CSV/JSON export
      websocket/ audit/   live channels, audit trail
      worker/             collector supervisor, processor, scheduler
    tests/
  web/                    Next.js 15 + React 19 + TypeScript + Tailwind
    app/ components/ features/ hooks/ lib/ services/ types/
packages/shared-types/    API contract shared by both apps
migrations/               Alembic
docker/                   Dockerfiles
docs/                     architecture + implementation plan
```

---

## Quick start

### Docker (everything at once)

```bash
cp .env.example .env
docker compose up --build
```

Then, once: `docker compose exec api python -m app.seed` — it prints the admin password
once. Web app on <http://localhost:3000>, API docs on <http://localhost:8000/api/docs>.

### Local development

**Requirements:** PostgreSQL 14+ (the `pgvector/pgvector:pg16` image is recommended),
Python 3.11+, Node 20+.

Three processes, three terminals — API, worker, web. The worker is not optional: without
it nothing is collected and no analytics are produced.

> **Check your PostgreSQL port.** A stock Windows installer often lands on **5433** while
> most guides assume 5432. `SHOW port;` in psql, and put the real one in `DATABASE_URL`.

```bash
cp .env.example .env
python -c "import secrets;print(secrets.token_urlsafe(48))"                       # SECRET_KEY
python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"  # CREDENTIAL_ENCRYPTION_KEY
```

```bash
# API
cd apps/api
python -m venv .venv && .venv\Scripts\activate      # Windows
pip install -r requirements.txt
cd ../.. && alembic upgrade head
cd apps/api && python -m app.seed
uvicorn app.main:app --reload --port 8000

# Worker (second terminal)
cd apps/api && python -m app.worker

# Web (third terminal)
cd apps/web && npm install && npm run dev
```

---

## Architecture in one page

Two processes, one codebase, one database.

| Process | Command | Responsibility |
|---|---|---|
| API | `uvicorn app.main:app` | REST, WebSockets, auth, CRUD, search, exports |
| Worker | `python -m app.worker` | Collectors, message processing, snapshots, spikes |

They coordinate through PostgreSQL only:

* **Work claiming** — `SELECT … FOR UPDATE SKIP LOCKED` over `sources` (collection
  leases) and `messages` (processing queue). Multiple workers are safe.
* **Realtime** — PostgreSQL `LISTEN`/`NOTIFY`. The worker publishes; the API fans out to
  WebSocket clients. Falls back to in-process delivery for single-process dev.

**Ingestion is never blocked by analysis.** Raw messages are stored first and pushed to
the live feed immediately; enrichment happens in a separate loop driven by
`processing_status`. No AI work ever runs inside an HTTP request.

```
Connector ─ fetch (paginated, rate-limit aware, cursor checkpointed)
   ├─ normalize_message()   platform payload → NormalizedMessage
   ├─ validation            required fields, length caps, timestamp sanity
   ├─ duplicate detection   UNIQUE(source_id, external_message_id) + content hash
   └─ batch INSERT … ON CONFLICT DO NOTHING       ← raw_payload stored verbatim
              ├─ NOTIFY ────────────────────────► live monitor (immediate)
              └─ processing_status = PENDING
                        ▼  (worker, batched)
   clean → language → spam → sentiment → keywords → embeddings
                        ▼
   topic clustering → analytics snapshot → spike detection → NOTIFY analytics
```

Full detail: [`docs/architecture.md`](docs/architecture.md) ·
Phases and what was deferred: [`docs/implementation-plan.md`](docs/implementation-plan.md).

---

## Connectors

Every platform implements one contract (`apps/api/app/connectors/base/connector.py`):

```python
class SocialConnector(ABC):
    async def connect(self) -> None
    async def disconnect(self) -> None
    async def start_collection(self) -> None
    async def stop_collection(self) -> None
    async def fetch_messages(self) -> FetchResult          # batch + cursor + next poll
    def  normalize_message(self, raw: dict) -> NormalizedMessage | None
    async def health_check(self) -> HealthReport
```

| Platform | Source types | `external_source_id` | Credential |
|---|---|---|---|
| YouTube | `LIVE_CHAT`, `COMMENTS` | video ID or any watch/live/youtu.be URL | Platform login (Google) or Data API v3 key |
| Instagram | `COMMENTS`, `POST`, `REEL`, `LIVE` | IG media ID | Platform login (Facebook) |

Official APIs only — no HTML scraping. Adding Twitch/X/Discord/Facebook means one new
package plus one line in the registry; nothing else changes.

### Providing live credentials — Connections → Platform login

**Connections** has two tabs. **Platform login** is the one to use for live data:

* **Instagram cannot be done any other way.** A Graph API token is only issued through
  Facebook Login; there is nothing an operator can type by hand.
* **YouTube** works with a plain API key for public chat and comments, but reading a
  broadcast *on the channel's behalf* — members-only chat, your own unlisted streams —
  needs an OAuth token.

The flow: an admin clicks **Sign in with Google** / **Continue with Facebook**, authorises
at the provider, and lands back on Connections with the account connected. Sources then
pick that connection from a dropdown.

```
POST /api/connections/oauth/{platform}/start        admin → authorization URL
GET  /api/connections/oauth/callback/{provider}     provider → tokens → connection
POST /api/connections/oauth/{id}/refresh            manual renewal
```

Security properties, all covered by tests:

* The callback carries no Authorization header, so a **single-use `state` row** — bound
  to the admin who started it, PKCE-protected on Google, and expiring in 15 minutes — is
  what authorises it. A replayed callback is rejected and cannot mint a second connection.
* Access **and** refresh tokens are encrypted at rest with `CREDENTIAL_ENCRYPTION_KEY`.
  No endpoint ever returns them; the UI sees status, scopes, expiry and a masked hint.
* Tokens are **renewed automatically** just before expiry, inside the collector, so a
  tournament does not lose a source mid-broadcast. A revoked refresh token degrades the
  connection to `AUTH_REQUIRED` rather than crashing the worker.
* Re-signing in to the same account **updates** that connection instead of piling up
  duplicates.

**One-time setup** (per deployment, not per operator). Register the apps, then set
`GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` and `META_APP_ID` / `META_APP_SECRET`. The
exact redirect URI to paste into each provider console is shown in the UI, and is built
from `PUBLIC_API_URL`:

```
{PUBLIC_API_URL}/api/connections/oauth/callback/google
{PUBLIC_API_URL}/api/connections/oauth/callback/meta
```

Until those are set the tab stays visible and tells the operator exactly what is missing —
it does not silently hide the feature.

**Failure containment.** Connectors raise typed errors (`AuthError`, `RateLimitError`,
`TransientError`, `PermissionError_`, `NotSupportedError`, `ResourceGoneError`). The
supervisor maps each onto a source status and a retry policy with exponential backoff and
jitter. A source in `ERROR` never affects its siblings, its session, or the worker loop:

```
YouTube live chat   CONNECTED     collecting
Instagram comments  AUTH_REQUIRED parked, retryable by fixing the connection
```

---

## Analytics

Language coverage is built for the actual audience: **English, Hindi, Telugu, Tamil,
Kannada, Malayalam, Bengali, Hinglish and code-mixed** messages. Script detection handles
the Indic scripts; a romanised-Hindi lexicon separates Hinglish (`hi-Latn`) from English
and Hindi. Esports slang, abbreviations and player/team names are first-class vocabulary,
never treated as misspellings.

* **Sentiment** — explainable lexicon scoring with negation, intensifiers, emoji polarity
  and Hinglish vocabulary. Stores both the label and a confidence score.
* **Keywords & entities** — words, hashtags, teams, players, games, sponsors and
  broadcast terms. Session metadata (teams/players you enter) is merged into the
  gazetteer at runtime.
* **Topics** — a canonical taxonomy (Team Performance, Player Performance, Gameplay,
  Broadcast Production, Technical Issues, Game Updates, Memes, General Chat, Sponsors,
  Community Feedback) *plus* k-means clustering over embeddings that discovers topics the
  taxonomy never anticipated. The system does not depend on the fixed list.
* **Spikes** — a window whose rate exceeds the rolling median of the preceding windows is
  recorded with its baseline, peak, keywords and sample messages, then explained by the
  AI layer:

  ```
  21:42:16   chat activity +340%   (412 → 1,814 msgs/min)
             Likely cause: Player X won a 1v4 clutch (confidence: HIGH)
  ```

### AI summaries

Session- and event-level briefings covering audience reaction, main topics, trending
teams and players, positive reactions, negative feedback, broadcast feedback, technical
complaints, sponsor mentions, memes and important moments.

**Millions of raw messages are never sent to a model.** The context is built from
aggregates — topic shares, keyword counts, sentiment distribution, spikes — plus a small
stratified sample of representative messages. With no `ANTHROPIC_API_KEY` configured the
platform falls back to a deterministic, analytics-derived summary so the product still
works end to end.

---

## Search

PostgreSQL full-text search (`simple` configuration, so transliterated and code-mixed
text is not mangled by an English stemmer) across every documented filter: event,
session, platform, username, keyword, sentiment, language, source and time range.

Semantic search runs on **pgvector** when the extension is present. The schema and the
embedding pipeline are always in place; `/api/system/capabilities` reports whether it is
active, and a semantic query transparently degrades to full-text ranking when it is not —
and says so in the response rather than pretending.

Embeddings live in `message_embeddings` behind an HNSW cosine index, written by the
worker's processing loop. The default provider is a deterministic local hashing embedder
(no model download, stable across restarts, so stored vectors stay comparable); set
`EMBEDDING_PROVIDER=sentence_transformers` for a real sentence model.

**Installing pgvector after the first deploy** is supported — nothing needs rebuilding:

```bash
# as a superuser, once per database
psql -d tesseract_si -c "CREATE EXTENSION vector;"
# then re-run the conditional setup
alembic downgrade 0001_initial && alembic upgrade head
```

> Extensions are tied to a PostgreSQL **major version**. pgvector installed into
> PostgreSQL 16 is not visible to a PostgreSQL 18 server, even on the same machine —
> check `SELECT * FROM pg_available_extensions WHERE name = 'vector';` on the instance
> your `DATABASE_URL` actually points at.

---

## Scale and safety

* Indexes on `event_id`, `session_id`, `source_id`, `platform`, `timestamp`, `author_id`,
  `language`, `sentiment`, `external_message_id`, plus composite
  `(session_id, timestamp)` and BRIN indexes on the append-only time columns.
* `UNIQUE (source_id, external_message_id)` prevents duplicate imports.
* Every list endpoint is paginated; the message feed is keyset-paginated; exports stream
  in batches. Nothing loads a session's messages into memory or into the browser.
* Batched inserts, connection pooling, partial indexes for the processing queue.
* Bcrypt password hashing, JWT access tokens, rotating refresh tokens in `HttpOnly`
  cookies with replay detection, RBAC dependencies, per-IP rate limiting, security
  headers, strict CORS.
* Platform tokens are encrypted at rest with Fernet and **never** returned by any
  endpoint — the Connections screen shows status and a masked hint only.
* Audit log for logins, event/session/source changes, collection start/stop, connection
  changes, exports, summary generation and user administration.

---

## Roles

| Role | Can |
|---|---|
| `ADMIN` | Everything, plus users, connections and audit logs |
| `ANALYST` | Create events/sessions, configure sources, start/stop collection, generate summaries, export |
| `VIEWER` | Read dashboards, analytics, search and reports |

---

## Screens

Dashboard · Events · Event detail · Sessions · Session detail (editor + sources) ·
Session analytics · Live Monitor · Event analytics · Search · Reports (AI summaries) ·
Connections · Users · Audit Logs · Settings.

Dark broadcast-operations interface: dense tables, monospace identifiers, immediate
`LIVE / CONNECTED / DISCONNECTED / ERROR / PROCESSING / COMPLETED` status, and charts
whose palette is validated for colour-vision deficiency against the chart surface
(`apps/web/lib/viz.ts`).

---

## API

`GET /api/docs` for the full OpenAPI browser.

```
/api/auth/login  /api/auth/logout  /api/auth/refresh  /api/auth/me  /api/auth/password
/api/users  /api/users/{id}  /api/users/{id}/reset-password
/api/events  /api/events/{id}  /api/events/{id}/sessions
/api/events/{id}/analytics  /api/events/{id}/summary  /api/events/{id}/archive
/api/sessions  /api/sessions/{id}  /api/sessions/{id}/start  /api/sessions/{id}/stop
/api/sessions/{id}/sources  /api/sessions/{id}/analytics  /api/sessions/{id}/spikes
/api/sessions/{id}/summary  /api/sessions/{id}/archive
/api/sources/{id}  /api/sources/{id}/start  /api/sources/{id}/stop  /api/sources/{id}/health
/api/messages  /api/messages/search  /api/messages/{id}
/api/connections  /api/connections/platforms  /api/connections/{id}/test
/api/connections/oauth/providers  /api/connections/oauth/{platform}/start
/api/connections/oauth/callback/{provider}  /api/connections/oauth/{id}/refresh
/api/exports/messages  /api/exports/analytics  /api/exports/formats
/api/summaries  /api/dashboard  /api/audit  /api/system/capabilities
```

WebSockets (push only — the UI never polls the feed):

```
/ws/sessions/{session_id}/messages
/ws/sessions/{session_id}/analytics
/ws/system/status
```

---

## Tests

```bash
cd apps/api && python -m pytest
```

Covers authentication, RBAC, session lifecycle, message normalisation, duplicate
detection, connector failure handling and recovery, the collector → processing →
snapshot pipeline, platform sign-in (state reuse, expiry, token storage, refresh),
language detection, sentiment, spam, topics, analytics aggregation, search and exports.

By default the suite runs on in-memory SQLite so it needs no services. Point it at a
real database to exercise the PostgreSQL-only paths — `tsvector` search, `date_trunc`,
`ON CONFLICT`, `FOR UPDATE SKIP LOCKED`:

```bash
createdb tesseract_si_test
TEST_DATABASE_URL=postgresql+asyncpg://tesseract:tesseract@localhost:5432/tesseract_si_test \
  python -m pytest
```

```bash
cd apps/web && npm run typecheck && npm run build
```
