from __future__ import annotations

import os
import sys
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[1]
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

def _from_dotenv(key: str) -> str:
    """Read one key out of the repo `.env`.

    pydantic-settings reads that file for application settings but never exports it to
    the process environment, so a value set there would otherwise be invisible here —
    and `TEST_DATABASE_URL` is documented in `.env.example`.
    """
    dotenv = API_DIR.parents[1] / ".env"
    if not dotenv.exists():
        return ""
    for line in dotenv.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        if name.strip() == key:
            return value.strip().strip('"').strip("'")
    return ""


# Set `TEST_DATABASE_URL` (shell or .env) to run the suite against a real PostgreSQL
# database — that is the only way the dialect-specific paths (tsvector search,
# date_trunc, ON CONFLICT, FOR UPDATE SKIP LOCKED, pgvector) actually get exercised.
# Unset, the suite runs on in-memory SQLite so it stays runnable with no services.
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL") or _from_dotenv(
    "TEST_DATABASE_URL"
)
USING_POSTGRES = TEST_DATABASE_URL.startswith("postgresql")
if not USING_POSTGRES:
    # Anything that is not a PostgreSQL URL (blank, a placeholder, a typo) means
    # "run on SQLite" — never feed it to the engine as a database URL.
    TEST_DATABASE_URL = ""

os.environ.setdefault("DATABASE_URL", TEST_DATABASE_URL or "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-unit-tests-only-0123456789")
os.environ.setdefault("ENVIRONMENT", "development")
os.environ.setdefault("RATE_LIMIT_ENABLED", "false")
os.environ.setdefault("ANTHROPIC_API_KEY", "")

import asyncio  # noqa: E402
from collections.abc import AsyncIterator  # noqa: E402

import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.core.db import get_db  # noqa: E402
from app.core.enums import Role  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Base, User  # noqa: E402
from app.models.ddl import postgres_extras  # noqa: E402


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(scope="session")
def using_postgres() -> bool:
    return USING_POSTGRES


@pytest.fixture
def pgvector(engine) -> bool:
    """True when the test database can actually do semantic search."""
    from app.core.db import Capabilities

    return Capabilities.pgvector


@pytest_asyncio.fixture
async def engine() -> AsyncIterator:
    if USING_POSTGRES:
        test_engine = create_async_engine(TEST_DATABASE_URL, poolclass=StaticPool)
        async with test_engine.begin() as conn:
            # Drop the app's own objects, never the schema itself: `DROP SCHEMA public
            # CASCADE` also drops the `vector` extension, and the app role normally
            # cannot re-create it — so semantic search would silently be untested.
            await conn.execute(text("DROP TABLE IF EXISTS message_embeddings CASCADE"))
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
            for statement in postgres_extras():
                await conn.execute(text(statement))
    else:
        # StaticPool keeps every session on the same in-memory database.
        test_engine = create_async_engine(
            "sqlite+aiosqlite:///:memory:",
            poolclass=StaticPool,
            connect_args={"check_same_thread": False},
        )
        async with test_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    # Capability detection normally runs at startup; mirror it for the test process.
    from app.core.db import Capabilities

    Capabilities.postgres = USING_POSTGRES
    if USING_POSTGRES:
        async with test_engine.connect() as conn:
            found = await conn.execute(
                text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
            )
            Capabilities.pgvector = found.first() is not None
    else:
        Capabilities.pgvector = False

    yield test_engine
    await test_engine.dispose()


@pytest_asyncio.fixture
async def session_factory(engine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)


@pytest_asyncio.fixture
async def db(session_factory) -> AsyncIterator[AsyncSession]:
    async with session_factory() as session:
        yield session


@pytest_asyncio.fixture
async def app(session_factory):
    application = create_app()

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    application.dependency_overrides[get_db] = override_get_db
    return application


@pytest_asyncio.fixture
async def client(app) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


@pytest_asyncio.fixture
async def users(session_factory) -> dict[str, User]:
    created: dict[str, User] = {}
    async with session_factory() as session:
        for role in (Role.ADMIN, Role.ANALYST, Role.VIEWER):
            user = User(
                name=f"{role.value.title()} User",
                email=f"{role.value.lower()}@tesseract.gg",
                password_hash=hash_password("correct-horse-battery-staple"),
                role=role,
                is_active=True,
            )
            session.add(user)
            created[role.value] = user
        await session.commit()
    return created


@pytest_asyncio.fixture
async def auth_headers(client, users) -> dict[str, dict[str, str]]:
    headers: dict[str, dict[str, str]] = {}
    for role, user in users.items():
        response = await client.post(
            "/api/auth/login",
            json={"email": user.email, "password": "correct-horse-battery-staple"},
        )
        assert response.status_code == 200, response.text
        token = response.json()["access_token"]
        headers[role] = {"Authorization": f"Bearer {token}"}
    return headers
