# Implementation plan

Phases are executed in order. A phase is only considered done when the API imports
cleanly, the web app builds, and the tests for that phase pass.

## Phase 1 — Foundation ✅

* Repository layout (`apps/api`, `apps/web`, `packages/shared-types`, `migrations`,
  `docker`, `docs`).
* PostgreSQL schema + Alembic baseline migration, all indexes and constraints.
* Auth: login / logout / refresh / me, bcrypt hashing, JWT, refresh cookie rotation,
  RBAC dependencies, activity logging.
* Users, Events, Sessions CRUD with codes, statuses and audit trail.
* Web shell: dark broadcast-ops layout, navigation, auth guard, login, dashboard,
  events, event detail, session editor.

**Verification:** `python -m compileall app`, `pytest`, `npm run build`.

## Phase 2 — YouTube ✅

* `SocialConnector` contract + typed connector errors + shared retrying HTTP client.
* YouTube Live Chat connector (`liveChatMessages.list`, poll interval honoured,
  page-token checkpointing, deleted/banned message events).
* YouTube Comments connector (`commentThreads.list` + replies, `order=time`).
* Normalizer → validation → duplicate detection → batched insert with raw payload.
* Collector supervisor: leases, health checks, exponential backoff, per-source state.
* Live Monitor screen over WebSockets.

**Verification:** connector unit tests with stubbed HTTP transport (normalization,
pagination, dedup, rate-limit handling, recovery).

## Phase 3 — Analytics ✅

* Cleaning, multi-script language detection (English, Hindi, Telugu, Tamil, Kannada,
  Malayalam, Bengali, Hinglish, mixed), spam/duplicate scoring.
* Lexicon sentiment with label + confidence, esports slang and romanised Hindi.
* Keyword / hashtag / team / player / sponsor / broadcast-term extraction.
* Analytics snapshots, timelines, distributions, top users.
* Activity spike detection with baseline vs. peak rates.
* Session analytics screen with charts and click-to-filter.

**Verification:** analytics unit tests (rates, distributions, sentiment, spikes).

## Phase 4 — Instagram ✅

* Graph API connector for post comments, reel comments and live comments.
* Permission-aware: missing scopes surface as `AUTH_REQUIRED` / `NOT_SUPPORTED` on the
  source, never as a crash; other sources keep collecting.

## Phase 5 — AI ✅

* Embeddings (pluggable provider; deterministic local default, sentence-transformers
  optional), pgvector-backed storage when available.
* Topic clustering (mini-batch k-means) mapped onto a canonical taxonomy with room for
  dynamic topics.
* Claude-powered session and event summaries built from **aggregates**, not raw
  messages, with a deterministic offline fallback.

## Phase 6 — Search & Reports ✅

* Full-text search with every documented filter, keyset pagination.
* Semantic search path behind the pgvector capability flag.
* CSV / JSON exports of sessions, filtered searches and analytics, structured so a PDF
  renderer can be added as another exporter.

## Verification results

| Check | Result |
|---|---|
| `python -m compileall app` | clean |
| `python -m pytest` | **124 passed** |
| `alembic upgrade head` | applied, all 12 tables + `alembic_version` created |
| `npm run typecheck` (strict TS) | clean |
| `npm run build` | 16 routes, no errors |
| Chart palette validator (dark surface `#0F131A`) | all checks pass |

Docker was not installed on the build machine, so `docker compose up` was written but
not executed here; the API/worker/web images are built from the same verified sources.

### Bugs found and fixed during verification

* **Session never auto-completed.** Worker sessions run with `autoflush=False`, so the
  "is any source still collecting?" check read the pre-update row and a session stayed
  `LIVE` forever after its last source finished. Fixed with an explicit flush in
  `collector._maybe_complete_session` and `sessions.service.refresh_status_from_sources`;
  covered by `test_session_completes_when_the_last_source_finishes`.
* **`/api/messages/search` shadowed** by `/api/messages/{message_id}` — the search router
  is now registered first.
* **Overlapping topic vocabulary.** "lag"/"buffering" sat in both the broadcast and
  technical lexicons, so "the stream is lagging" tied between *Broadcast Production* and
  *Technical Issues*. The technical reading is the actionable one, so those terms now
  live only in `TECHNICAL_ISSUE_TERMS`.
* **Bare-domain spam missed.** Link spam rarely includes a scheme (`bit.ly/…`), which the
  URL cleaner skipped. Added a bare-domain pattern and made promotional signals compound.
* **Stale counters after ingest.** The atomic `UPDATE … SET messages_collected = … + n`
  left the identity-mapped row stale; ingest now re-syncs those columns.

## Phase 7 — Platform login (OAuth) ✅

Added after the initial build, once Docker and PostgreSQL were available.

* Google (YouTube) and Meta (Instagram) sign-in: `start` → provider → `callback`, with
  PKCE on Google and the long-lived-token exchange on Meta.
* Single-use `oauth_states` row per flow — bound to the initiating admin, 15-minute
  expiry, consumed before the token exchange so a replayed callback cannot mint a
  second connection.
* Access and refresh tokens encrypted at rest; automatic renewal inside the collector
  ahead of expiry; a revoked refresh token degrades the connection to `AUTH_REQUIRED`
  instead of raising.
* `YouTubeClient` now speaks either auth scheme — `key=` for an API key, a bearer header
  for an OAuth token — decided by inspecting the credential.
* Connections screen gained a **Platform login** tab beside **API keys**, showing
  connected accounts, granted scopes, token expiry and the exact redirect URI to
  register when a provider is not yet configured.

**Verification:** `0002_platform_oauth` applied and downgraded cleanly on PostgreSQL 18;
20 new tests; live endpoint check against a running API.

## Verification against real infrastructure

Re-run once PostgreSQL 18 was available (Docker Desktop turned out **not** to be
installed — only a leftover WSL data folder, no service, no CLI):

| Check | Result |
|---|---|
| `alembic upgrade head` on PostgreSQL 18 | both revisions applied |
| `alembic downgrade` / re-upgrade | clean round trip |
| Generated `search_vector` column | present, `is_generated = ALWAYS` |
| GIN / BRIN / partial indexes | all present as designed |
| pgvector | **not installed** — `message_embeddings` correctly skipped, `semantic_search: false` reported, full-text unaffected |
| `pytest` on PostgreSQL | **144 passed** |
| `pytest` on SQLite | **144 passed** |
| Live API smoke test | auth, RBAC, events, sessions, sources, search, analytics, CSV export, audit all 200 |

## Phase 8 — pgvector enabled ✅

pgvector 0.8.0 turned out to be installed into **PostgreSQL 16 on port 5432**, while the
app had been pointed at **PostgreSQL 18 on 5433**, which has none. Extensions are
major-version-specific, so the fix was to move the app to the instance that has it.

Semantic search is now live: `message_embeddings` with an HNSW cosine index, embeddings
written by the processing pipeline, and `/api/system/capabilities` reporting
`semantic_search: true`.

### Bugs this exposed

* **The baseline migration could not build a fresh database.** `0001` used
  `Base.metadata.create_all`, which always creates whatever the models look like *today* —
  so once `0002` added the OAuth columns to the models, `0001` started creating them too
  and `0002` then failed with "column already exists". Any new deployment would have hit
  this. Replaced with an explicit, autogenerated 400-line baseline pinned to the schema;
  `0002` folded into it (nothing was deployed, so there was no history worth preserving).
  The migration docstring now states why metadata-driven baselines are a trap.
* **Autogenerate emitted an unimportable migration.** Custom column types rendered as a
  bare `app.models.base.JSONBType()` with no matching import. Added a `render_item` hook
  in `migrations/env.py` so future autogenerations emit `JSONBType()` plus its import.
* **The test harness silently disabled semantic search.** `conftest` reset state with
  `DROP SCHEMA public CASCADE`, which also drops the `vector` extension — and the app
  role cannot re-create it, so `Capabilities.pgvector` was always False and the entire
  semantic path went untested while appearing to pass. Now drops only the app's own
  objects. Four semantic tests were added (embedding storage and dimensions,
  nearest-neighbour ordering, filter interaction, spam exclusion); they skip cleanly
  without pgvector.
* **`TEST_DATABASE_URL` in `.env` was ignored.** pydantic-settings reads that file but
  never exports it to the process environment, and `conftest` only read `os.environ` — so
  the documented setting silently ran the suite on SQLite. It now falls back to reading
  `.env`, and a non-PostgreSQL value means "use SQLite" instead of being fed to the engine.

### Enabling pgvector after the fact

`0003_enable_pgvector` exists precisely for this case — it re-runs the conditional
extension + table setup and is a no-op when they already exist:

```bash
alembic downgrade 0001_initial && alembic upgrade head
```

## Running the stack

Verified end to end on 2026-08-08 with all three processes live against PostgreSQL 18:
web on `:3000`, API on `:8000`, worker attached to the `tsi_events` NOTIFY channel.
Signed in through the browser, loaded the dashboard, and confirmed the
`/ws/system/status` WebSocket delivers frames.

### Bugs this surfaced — both invisible to the test suite

* **`CORS_ORIGINS` could not be set from `.env`.** pydantic-settings JSON-decodes any
  complex-typed field coming from a dotenv source *before* validators run, so the value
  documented in `.env.example` (`CORS_ORIGINS=http://localhost:3000`) raised a
  `SettingsError` at import. The field is now `Annotated[list[str], NoDecode]` so the
  existing comma-splitting validator gets the raw string. `tests/test_config.py` covers
  it. Nothing caught this earlier because every prior run happened to use the default.
* **Login bounced straight back to the login screen.** `signIn()` sets React state, but
  the page then called `router.replace("/dashboard")` in the same tick — so the app
  shell mounted while its `user` was still `null`, its guard fired, and it redirected
  back. Every real login would have hit this. Navigation is now driven by the effect
  keyed on `[ready, user]`, which runs after the state commits. The API-level tests
  never exercised the router, which is exactly why running the app mattered.

### Further bugs found and fixed

* **`python -m app.seed` crashed on Windows.** It ran the seed and the engine disposal in
  two separate `asyncio.run` calls; asyncpg connections are bound to the loop that opened
  them, so disposal blew up on the proactor transport. Now one loop.
* **Non-deterministic entity extraction.** `_phrase_hits` iterated a `set`, so with hash
  randomisation "soul" and "team soul" could come back in either order — and both were
  reported, double-counting one mention. Now sorted, longest-match-wins, with the shorter
  hit dropped when it is contained in a longer one.

## Deferred deliberately

* PDF reporting (export module is already exporter-pluggable).
* Twitch / X / Discord / Facebook connectors (registry is ready).
* Table partitioning by month on `messages` (indexes and BRIN carry V1 volumes).
