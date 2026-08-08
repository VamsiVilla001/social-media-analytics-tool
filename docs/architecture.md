# Tesseract Social Intelligence — Architecture

## 0. Starting point

The repository was **empty** at the start of this build (no source, no git history, no
`package.json`, no Python package). There was therefore no existing architecture to
document, no reusable components to adapt, and nothing to preserve. Everything below is
built from scratch against the specification.

Missing dependencies that had to be introduced: FastAPI + Uvicorn, Pydantic v2,
SQLAlchemy 2.0 (async) + asyncpg, Alembic, python-jose, passlib/bcrypt, cryptography,
httpx, numpy, the Anthropic SDK, and on the web side Next.js, React, TypeScript,
Tailwind CSS and Recharts. `docker` and `psql` are **not** installed on the build
machine, so Docker Compose is provided but was not executed here; Python and Node were
used to verify compilation and the production build.

## 1. Shape

A **modular monolith**. Two processes, one codebase, one database.

| Process | Entry point | Responsibility |
|---|---|---|
| API | `apps/api/app/main.py` | REST, WebSockets, auth, CRUD, search, exports |
| Worker | `python -m app.worker` | Collectors, message processing pipeline, snapshot scheduler |

No Kafka, no Kubernetes, no Redis, no Celery. Coordination happens in PostgreSQL:

* **Work claiming** — `SELECT … FOR UPDATE SKIP LOCKED` over `sources` (collection leases)
  and `messages` (processing queue). Multiple workers are safe; one is enough for V1.
* **Realtime fan-out** — PostgreSQL `LISTEN`/`NOTIFY`. The worker publishes, the API
  process subscribes and pushes to WebSocket clients. An in-process fallback keeps a
  single-process dev setup working without a listener connection.

Every module is import-isolated: `connectors/` never imports `analytics/`, and
`analytics/` never imports `connectors/`. They meet only at the `messages` table.

## 2. Domain hierarchy

```
Event ──< Session ──< Source ──< Message ──< Analytics
                                    │
                                    ├── Topic
                                    ├── AnalyticsSnapshot
                                    ├── ActivitySpike
                                    └── Summary
```

`events.event_code` (`BGIS_2026`) and `sessions.session_code`
(`BGIS_2026_GRAND_FINAL_D1`) are human-readable unique business keys; UUIDs remain the
primary keys so codes can be corrected without cascading rewrites.

## 3. Ingestion vs. enrichment

Ingestion is never blocked by analysis.

```
Connector ─ fetch (paginated, rate-limit aware)
   │
   ├─ normalize_message()      platform payload → NormalizedMessage
   ├─ validation               required fields, length caps, timestamp sanity
   ├─ duplicate detection      UNIQUE(source_id, external_message_id) + content hash
   └─ batch INSERT … ON CONFLICT DO NOTHING     ← raw_payload stored here, verbatim
              │
              ├─ NOTIFY  ──────────────────────────► WebSocket live feed (immediate)
              └─ processing_status = PENDING
                          │
                 (worker, separate loop, batched)
                          ▼
        clean → language → spam → sentiment → keywords → embedding
                          ▼
        topic assignment → snapshot rollup → spike detection → NOTIFY analytics
```

The HTTP layer performs **no** AI work. Summary generation is an explicit, audited,
role-gated action that runs against pre-aggregated statistics — never against raw
message volume.

## 4. Connector contract

`app/connectors/base/connector.py` defines the only contract a platform may expose:

```python
class SocialConnector(Protocol):
    async def connect(self) -> None
    async def disconnect(self) -> None
    async def start_collection(self) -> None
    async def stop_collection(self) -> None
    async def fetch_messages(self) -> FetchResult      # batch + cursor + next poll delay
    def  normalize_message(self, raw: dict) -> NormalizedMessage
    async def health_check(self) -> HealthReport
```

Adding Twitch/X/Discord/Facebook = one new package under `app/connectors/` plus one
line in the registry. Nothing else in the application changes.

Failure containment: a connector raises typed errors (`AuthError`, `RateLimitError`,
`TransientError`, `PermanentError`, `NotSupportedError`). The supervisor maps each to a
source-level status and an exponential backoff. A source in `ERROR` never affects its
siblings, its session, or the worker loop.

## 5. Storage strategy for scale

* Composite index `(session_id, timestamp DESC)` powers every feed and timeline query.
* Single-column indexes on `event_id`, `session_id`, `source_id`, `platform`,
  `timestamp`, `author_id`, `language`, `sentiment`, `external_message_id`.
* BRIN index on `timestamp` — cheap and effective on append-only, time-ordered data.
* Partial index on `processing_status` for the queue scan.
* `search_vector` generated `tsvector` column + GIN index (configuration `simple`, so
  Hinglish and transliterated Indic text are not mangled by an English stemmer).
* `message_embeddings` is created **only** if the `vector` extension exists. Semantic
  search advertises itself through `/api/system/capabilities`; without pgvector the
  search endpoint transparently degrades to full-text ranking.
* Nothing ever loads a whole session: every list endpoint is keyset/limit paginated and
  exports stream.

## 6. Security

* Argon2-grade cost bcrypt password hashing, JWT access tokens (short TTL) and rotating
  refresh tokens delivered as `HttpOnly` cookies.
* RBAC enforced by dependency (`require_role(...)`), not by convention.
* Platform API tokens are encrypted at rest with Fernet
  (`CREDENTIAL_ENCRYPTION_KEY`) and are **never** returned by any endpoint — the
  Connections API returns status and a masked hint only.
* Per-IP + per-user sliding-window rate limiting on auth and write endpoints.
* Security headers, strict CORS allow-list, request-ID correlation, structured logs.
* Every state-changing action is written to `audit_logs` with before/after values.
