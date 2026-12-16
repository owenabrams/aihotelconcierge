# Copyright 2026 Safari Client Onboarding
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Async SQLAlchemy engine/session factory + `CaseRepository`.

`CaseRepository` is the only object that talks to the `cases` / `case_events`
/ `webhook_events` tables. `app/resume_handler.py` (Task 2) is the only
caller that is allowed to change `SafariCase.current_step` — this module
just persists whatever `SafariCase` it is given and enforces optimistic
concurrency on `save()`.
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import delete, event, func, select, text, update
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

# Import normalized proposal ORM models so create_all_tables includes the additive aggregate.
import app.proposal_models  # noqa: F401
import app.catalog_models  # noqa: F401
import app.website_models  # noqa: F401
import app.hotel_models  # noqa: F401
from app.admin_models import (
    CampfirePromptDefinitionORM,
    CompanyFaqORM,
    CompanyFaqSeedStateORM,
    CompanyORM,
    LodgeORM,
    MediaAssetORM,
    PackageItineraryDayORM,
    PackageLodgeORM,
    PointOfInterestORM,
    TourPackageORM,
)
from app.settings import get_settings
from app.state_schema import (
    Base,
    CampfirePromptORM,
    CaseEmbeddingORM,
    CaseEvent,
    CaseEventORM,
    CaseORM,
    SafariCase,
    SafariJourneyStep,
    WebhookEventORM,
    _new_id,
)
from app.tools.geo import country_for_park, country_for_parks


logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    """Timezone-aware UTC now."""
    return datetime.now(timezone.utc)


# libpq-style query params (`sslmode`, `channel_binding`, ...) that managed
# Postgres providers (Neon, Supabase, RDS, Cloud SQL Auth Proxy URLs, etc.)
# commonly append to the connection string they hand out. `asyncpg` --
# the async driver this app uses -- does not understand these as query
# params (it raises `TypeError: connect() got an unexpected keyword
# argument 'sslmode'`), even though the exact same URL works fine with a
# sync psycopg2 driver. This is a real trap: pasting a provider-issued
# `DATABASE_URL` straight into `.env` looks correct and fails only once the
# app actually tries to open a connection.
_ASYNCPG_UNSUPPORTED_QUERY_PARAMS = ("sslmode", "channel_binding")

# Engine kwargs applied to every Postgres `AsyncEngine` (see `get_engine` and
# `ephemeral_session_scope`) so pooled connections survive managed serverless
# Postgres providers (Neon, Supabase, RDS Proxy) that silently close idle
# backend connections. `pool_pre_ping` validates a connection with a cheap
# round trip before use and transparently reconnects if it's dead; the
# `pool_recycle` ceiling (seconds) additionally forces a connection to be
# discarded and replaced before it gets old enough for a provider to have
# dropped it server-side, so pre-ping's `SELECT 1` almost never has to
# actually catch a stale connection in the first place. Not used for SQLite,
# which has no server-side idle-connection concept.
_POSTGRES_POOL_KWARGS: dict = {"pool_pre_ping": True, "pool_recycle": 300}


def _normalize_database_url(raw_url: str) -> tuple[str, dict]:
    """Rewrite a libpq-style Postgres URL for asyncpg; pass everything else through.

    Returns `(url, connect_args)`. For non-Postgres URLs (e.g. the local
    `sqlite+aiosqlite://` default) this is a no-op returning `(raw_url, {})`.

    For a bare `postgresql://` / `postgres://` URL (what most managed
    Postgres providers issue, including Neon/Supabase/RDS): rewrites the
    scheme to `postgresql+asyncpg://` if no driver was specified, strips
    `sslmode` / `channel_binding` query params `asyncpg` cannot parse, and
    translates a `require`/`verify-ca`/`verify-full` `sslmode` into the
    `ssl=True` `connect_args` asyncpg actually expects (TLS is Postgres'
    default on port 5432 for these managed providers regardless, but this
    keeps the app honoring an explicit `sslmode=disable` too). A URL that
    already specifies `+asyncpg` still has its `sslmode` / `channel_binding`
    query params stripped/translated the same way.
    """
    parts = urlsplit(raw_url)
    scheme = parts.scheme
    if scheme not in ("postgresql", "postgres", "postgresql+asyncpg"):
        return raw_url, {}

    query_pairs = parse_qsl(parts.query, keep_blank_values=True)
    sslmode = None
    kept_pairs = []
    for key, value in query_pairs:
        if key == "sslmode":
            sslmode = value
        elif key in _ASYNCPG_UNSUPPORTED_QUERY_PARAMS:
            continue
        else:
            kept_pairs.append((key, value))

    normalized = urlunsplit(
        (
            "postgresql+asyncpg",
            parts.netloc,
            parts.path,
            urlencode(kept_pairs),
            parts.fragment,
        )
    )
    connect_args: dict = {}
    if sslmode in ("require", "verify-ca", "verify-full"):
        connect_args["ssl"] = True
    elif sslmode == "disable":
        connect_args["ssl"] = False
    hostname = (parts.hostname or "").lower()
    if "-pooler" in hostname:
        # PgBouncer / Neon pooled endpoints in transaction mode do not support prepared statement caching.
        connect_args["statement_cache_size"] = 0
    return normalized, connect_args


@lru_cache
def get_engine(database_url: str | None = None) -> AsyncEngine:
    """Return a process-wide cached async SQLAlchemy engine for `database_url`.

    Defaults to `settings.DATABASE_URL` (sqlite+aiosqlite locally,
    postgresql+asyncpg in prod against Cloud SQL / any managed Postgres
    provider). See `_normalize_database_url` for why a raw provider-issued
    `postgresql://...?sslmode=require` URL needs rewriting before asyncpg
    can use it.

    Postgres engines get `pool_pre_ping=True` + a conservative `pool_recycle`
    (see `_POSTGRES_POOL_KWARGS`): managed serverless Postgres (Neon/Supabase/
    RDS Proxy) silently closes idle backend connections server-side after a
    short quiescent period. Without pre-ping, the *first* request after any
    idle gap reuses a pool-cached connection that looks fine to SQLAlchemy
    but is already dead at the network layer, and fails with
    `asyncpg.exceptions.InterfaceError: connection is closed` — this has
    reproduced live multiple times (case creation, company rename, memoir
    generation) and a raw retry-by-hand always succeeds, confirming it's a
    stale-connection issue, not a real app bug. `pool_pre_ping` issues a
    cheap `SELECT 1` before handing out a pooled connection and transparently
    reconnects if it's dead, so callers never see the error. SQLite
    (`aiosqlite`, file-based, no server-side idle timeout) does not need
    this and it is skipped for that scheme.
    """
    url = database_url or get_settings().DATABASE_URL
    url, connect_args = _normalize_database_url(url)
    engine_kwargs: dict = {}
    if url.startswith("postgresql"):
        engine_kwargs.update(_POSTGRES_POOL_KWARGS)
        if connect_args.get("ssl") is True:
            try:
                import certifi
                import ssl

                connect_args = dict(connect_args)
                connect_args["ssl"] = ssl.create_default_context(cafile=certifi.where())
            except Exception:
                pass
    engine = create_async_engine(url, future=True, connect_args=connect_args, **engine_kwargs)
    if url.startswith("sqlite"):
        @event.listens_for(engine.sync_engine, "connect")
        def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()
    return engine


def get_session_factory(database_url: str | None = None) -> async_sessionmaker[AsyncSession]:
    """Return a session factory bound to `get_engine(database_url)`."""
    return async_sessionmaker(get_engine(database_url), expire_on_commit=False)


async def create_all_tables(database_url: str | None = None) -> None:
    """Create all ORM tables if they do not exist yet (startup helper, no Alembic in MVP)."""
    # Avoid importing models during app package initialization: the coordinator
    # imports this module while it is being constructed.
    import app.hotel_models  # noqa: F401
    import app.edge_ai_evidence  # noqa: F401
    import app.map_models  # noqa: F401
    import app.presence.models  # noqa: F401
    import app.story_models  # noqa: F401

    engine = get_engine(database_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_add_missing_columns)
        await conn.run_sync(_widen_postgres_text_columns)
        await conn.run_sync(_create_additive_indexes)
    await _backfill_country_columns(engine)
    await _backfill_itinerary_columns(engine)


# (table_name, column_name, DDL type) for columns added to the ORM models
# *after* their table may already exist in a long-lived deployment's database.
# `Base.metadata.create_all` only creates missing *tables*, never adds columns
# to a table that already exists — so a nullable column added to an ORM class
# needs a one-time `ALTER TABLE ... ADD COLUMN` here or it silently never
# appears in an existing database file/instance. Safe to run on every startup:
# `_add_missing_columns` only issues the ALTER when the column is not already
# present. Keep every entry nullable (no server-side default/NOT NULL) so the
# ALTER is valid on both SQLite and Postgres with no backfill required before
# existing rows are queryable again.
_ADDED_COLUMNS: list[tuple[str, str, str]] = [
    ("tour_packages", "country", "VARCHAR(64)"),
    ("tour_packages", "itinerary_status", "VARCHAR(32)"),
    ("tour_packages", "itinerary_revision", "INTEGER"),
    ("tour_packages", "published_at", "TIMESTAMP WITH TIME ZONE"),
    ("lodges", "country", "VARCHAR(64)"),
    ("media_assets", "case_id", "VARCHAR(64)"),
    ("media_assets", "usage", "VARCHAR(32)"),
    ("media_assets", "media_kind", "VARCHAR(16)"),
    ("media_assets", "duration_seconds", "FLOAT"),
    ("media_assets", "processing_status", "VARCHAR(32)"),
    ("tenant_controls", "story_experience_enabled", "BOOLEAN"),
    ("tenant_controls", "memoir_jobs_enabled", "BOOLEAN"),
    ("tenant_controls", "updated_by", "VARCHAR(255)"),
    ("tenant_controls", "live_community_enabled", "BOOLEAN"),
    ("tenant_controls", "scene_publishing_enabled", "BOOLEAN"),
    ("tenant_controls", "video_processing_enabled", "BOOLEAN"),
    ("map_provider_configs", "last_probe_status", "VARCHAR(32)"),
    ("map_provider_configs", "last_probe_detail", "VARCHAR(500)"),
    ("map_provider_configs", "last_probe_at", "TIMESTAMP WITH TIME ZONE"),
    ("points_of_interest", "thing_kind", "VARCHAR(32)"),
    ("points_of_interest", "category_slug", "VARCHAR(64)"),
    ("points_of_interest", "species_slugs", "JSON"),
    ("points_of_interest", "tags", "JSON"),
    ("points_of_interest", "provenance", "VARCHAR(32)"),
    ("points_of_interest", "observed_at", "TIMESTAMP WITH TIME ZONE"),
    ("points_of_interest", "location_precision", "VARCHAR(32)"),
    ("points_of_interest", "safety_radius_m", "FLOAT"),
    ("points_of_interest", "moderation_status", "VARCHAR(32)"),
    ("points_of_interest", "vocabulary_version", "VARCHAR(32)"),
    ("hotel_room_types", "view_type", "VARCHAR(64)"),
    ("hotel_room_types", "price_single_usd", "FLOAT"),
    ("hotel_room_types", "price_double_usd", "FLOAT"),
    ("hotel_room_types", "seasonal_rates_json", "TEXT"),
    ("hotel_room_types", "amenities_json", "TEXT"),
    ("hotel_room_types", "images_json", "TEXT"),
    ("hotel_guest_service_requests", "is_rushed", "BOOLEAN"),
    ("hotel_property_configs", "default_sla_minutes", "INTEGER"),
    ("hotel_property_configs", "sage2_api_key", "VARCHAR(255)"),
    ("hotel_property_configs", "jev_api_key", "VARCHAR(255)"),
    ("hotel_property_configs", "resend_api_key", "VARCHAR(255)"),
    ("hotel_property_configs", "payment_gateway_vendor", "VARCHAR(64)"),
    ("hotel_property_configs", "payment_gateway_link", "VARCHAR(512)"),
    ("hotel_property_configs", "payment_gateway_merchant_id", "VARCHAR(128)"),
    ("hotel_property_configs", "payment_gateway_api_key", "VARCHAR(255)"),
    ("hotel_property_configs", "flutterwave_public_key", "VARCHAR(255)"),
    ("hotel_property_configs", "flutterwave_secret_key", "VARCHAR(255)"),
    ("hotel_property_configs", "flutterwave_encryption_key", "VARCHAR(255)"),
    ("hotel_property_configs", "flutterwave_merchant_id", "VARCHAR(128)"),
    ("hotel_property_configs", "flutterwave_webhook_hash", "VARCHAR(255)"),
    ("hotel_property_configs", "stripe_publishable_key", "VARCHAR(255)"),
    ("hotel_property_configs", "stripe_secret_key", "VARCHAR(255)"),
    ("hotel_property_configs", "stripe_webhook_secret", "VARCHAR(255)"),
    ("hotel_property_configs", "pesapal_consumer_key", "VARCHAR(255)"),
    ("hotel_property_configs", "pesapal_consumer_secret", "VARCHAR(255)"),
    ("hotel_property_configs", "pesapal_ipn_id", "VARCHAR(255)"),
    ("hotel_property_configs", "flexipay_client_id", "VARCHAR(255)"),
    ("hotel_property_configs", "flexipay_client_secret", "VARCHAR(255)"),
    ("hotel_property_configs", "flexipay_merchant_code", "VARCHAR(128)"),
    ("hotel_property_configs", "guest_background_url", "VARCHAR(1024)"),
    ("hotel_property_configs", "bank_wire_details", "TEXT"),
    ("hotel_operational_policies", "usd_to_ugx_rate", "FLOAT"),
    ("hotel_operational_policies", "momo_merchant_code", "VARCHAR(64)"),
    ("hotel_operational_policies", "airtel_merchant_code", "VARCHAR(64)"),
    ("hotel_operational_policies", "absa_pos_terminal_id", "VARCHAR(64)"),
    ("hotel_operational_policies", "equity_pos_terminal_id", "VARCHAR(64)"),
    ("hotel_operational_policies", "stk_push_enabled", "BOOLEAN"),
    ("hotel_operational_policies", "allow_pay_on_arrival", "BOOLEAN"),
    ("hotel_staff", "pin_code", "VARCHAR(32)"),
    ("hotel_folio_charges", "verified_by_staff_id", "VARCHAR(64)"),
    ("hotel_folio_charges", "cashier_pin_verified", "BOOLEAN"),
    ("hotel_shift_handovers", "outgoing_staff_id", "VARCHAR(64)"),
    ("hotel_shift_handovers", "incoming_staff_id", "VARCHAR(64)"),
    ("hotel_shift_handovers", "handover_status", "VARCHAR(32)"),
    ("hotel_shift_handovers", "outgoing_pin_verified", "BOOLEAN"),
    ("hotel_shift_handovers", "incoming_pin_verified", "BOOLEAN"),
    ("hotel_shift_handovers", "outgoing_signed_at", "TIMESTAMP WITH TIME ZONE"),
    ("hotel_shift_handovers", "incoming_signed_at", "TIMESTAMP WITH TIME ZONE"),
    ("hotel_shift_handovers", "sales_usd", "FLOAT"),
    ("hotel_shift_handovers", "sales_ugx", "FLOAT"),
    ("hotel_shift_handovers", "card_collected_usd", "FLOAT"),
    ("hotel_shift_handovers", "card_collected_ugx", "FLOAT"),
    ("hotel_shift_handovers", "pre_auth_deposited_usd", "FLOAT"),
    ("hotel_shift_handovers", "pre_auth_deposited_ugx", "FLOAT"),
    ("hotel_shift_handovers", "pre_auth_deducted_usd", "FLOAT"),
    ("hotel_shift_handovers", "pre_auth_deducted_ugx", "FLOAT"),
    ("hotel_shift_handovers", "pre_auth_balance_usd", "FLOAT"),
    ("hotel_shift_handovers", "pre_auth_balance_ugx", "FLOAT"),
    ("hotel_shift_handovers", "float_variance_ugx", "FLOAT"),
    ("hotel_shift_handovers", "room_keys_counted", "INTEGER"),
    ("hotel_shift_handovers", "room_keys_expected", "INTEGER"),
    ("hotel_shift_handovers", "segmented_notes_json", "TEXT"),
    ("hotel_ota_booking_logs", "guest_id_type", "VARCHAR(32)"),
    ("hotel_ota_booking_logs", "guest_id_masked", "VARCHAR(64)"),
    ("hotel_ota_booking_logs", "id_document_disposed", "BOOLEAN"),
    ("hotel_ota_booking_logs", "complimentary_airport_pickup", "BOOLEAN"),
    ("hotel_ota_booking_logs", "billing_instructions_json", "TEXT"),
    ("hotel_ota_booking_logs", "rate_suppressed", "BOOLEAN"),
    ("hotel_ota_booking_logs", "tour_operator_voucher", "VARCHAR(128)"),
    ("hotel_ota_booking_logs", "is_non_resident_delegate", "BOOLEAN"),
    ("hotel_folio_charges", "billing_category", "VARCHAR(64)"),
    ("hotel_folio_charges", "rate_suppressed", "BOOLEAN"),
    ("hotel_folio_charges", "is_non_resident", "BOOLEAN"),
    ("hotel_folio_charges", "itemized_breakdown_json", "TEXT"),
    ("hotel_room_housekeeping_status", "floor", "INTEGER"),
    ("hotel_room_housekeeping_status", "bed_configuration", "VARCHAR(64)"),
    ("hotel_room_housekeeping_status", "amenities_summary", "VARCHAR(255)"),
    ("hotel_property_configs", "room_image_url", "VARCHAR(1024)"),
    ("hotel_property_configs", "dining_image_url", "VARCHAR(1024)"),
    ("hotel_property_configs", "chauffeur_image_url", "VARCHAR(1024)"),
    ("runtime_settings", "subq_enabled", "BOOLEAN"),
    ("runtime_settings", "subq_api_key", "VARCHAR(512)"),
    ("runtime_settings", "subq_base_url", "VARCHAR(512)"),
    ("runtime_settings", "subq_model", "VARCHAR(255)"),
    ("runtime_settings", "local_vision_pwa_enabled", "BOOLEAN"),
    ("runtime_settings", "local_vision_model_id", "VARCHAR(255)"),
    ("runtime_settings", "local_vision_endpoint", "VARCHAR(512)"),
    ("runtime_settings", "local_vision_api_key", "VARCHAR(512)"),
    ("hotel_staff_notifications", "dedup_key", "VARCHAR(255)"),
    ("hotel_staff_notifications", "occurrence_count", "INTEGER DEFAULT 1"),
    ("hotel_staff_notifications", "last_seen_at", "TIMESTAMP"),
    ("hotel_staff_notifications", "snapshot_json", "TEXT"),
]

_ADDITIVE_INDEXES: tuple[tuple[str, str], ...] = (
    ("ix_media_assets_case_id", "media_assets (case_id)"),
    ("ix_media_assets_usage", "media_assets (usage)"),
    ("ix_points_of_interest_thing_kind", "points_of_interest (thing_kind)"),
    ("ix_points_of_interest_category_slug", "points_of_interest (category_slug)"),
    ("ix_points_of_interest_moderation_status", "points_of_interest (moderation_status)"),
    (
        "ix_package_itinerary_days_package_sort_order",
        "package_itinerary_days (package_id, sort_order)",
    ),
    ("ix_hotel_notif_prop_dedup", "hotel_staff_notifications (property_id, dedup_key)"),
)


def _add_missing_columns(conn) -> None:
    """Sync helper (run via `AsyncConnection.run_sync`): add any column in
    `_ADDED_COLUMNS` that isn't already present on its table.

    Uses `sqlalchemy.inspect` to read the live schema rather than trusting the
    ORM metadata (which always has the column, whether or not it exists in the
    actual database file yet) — this is what makes the check idempotent across
    every startup, on both a brand-new database (table doesn't exist yet, so
    nothing to add — `create_all` already created it with the column) and a
    pre-existing one (table exists without the column, so the ALTER runs
    exactly once).
    """
    inspector = sa_inspect(conn)
    existing_tables = set(inspector.get_table_names())
    for table_name, column_name, ddl_type in _ADDED_COLUMNS:
        if table_name not in existing_tables:
            continue  # create_all already created it with every current column.
        existing_columns = {col["name"] for col in inspector.get_columns(table_name)}
        if column_name in existing_columns:
            continue
        conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {ddl_type}"))


_POSTGRES_TEXT_WIDENINGS: tuple[tuple[str, str], ...] = (
    ("hotel_room_types", "description"),
    ("hotel_facility_packages", "description"),
    ("hotel_approval_requests", "notes"),
    ("hotel_scheduled_actions", "last_error"),
    ("hotel_ota_booking_logs", "raw_email_subject"),
    ("hotel_ota_booking_logs", "raw_email_snippet"),
    ("hotel_guest_service_requests", "requested_items"),
    ("hotel_flight_arrival_tracking", "notes"),
    ("hotel_room_housekeeping_status", "notes"),
    ("hotel_folio_charges", "description"),
    ("hotel_stk_push_transactions", "prompt_message"),
    ("hotel_stk_push_transactions", "error_reason"),
)


def _widen_postgres_text_columns(conn) -> None:
    """Widen legacy VARCHAR(N) columns on PostgreSQL to unbounded TEXT (idempotent)."""
    if conn.dialect.name != "postgresql":
        return
    inspector = sa_inspect(conn)
    existing_tables = set(inspector.get_table_names())
    for table_name, column_name in _POSTGRES_TEXT_WIDENINGS:
        if table_name not in existing_tables:
            continue
        cols_by_name = {col["name"]: col for col in inspector.get_columns(table_name)}
        col = cols_by_name.get(column_name)
        if col is None:
            continue
        if getattr(col.get("type"), "length", None) is not None:
            conn.execute(text(f"ALTER TABLE {table_name} ALTER COLUMN {column_name} TYPE TEXT"))


def _create_additive_indexes(conn) -> None:
    """Create query indexes absent from a pre-existing deployment, idempotently."""
    inspector = sa_inspect(conn)
    tables = set(inspector.get_table_names())
    for index_name, target in _ADDITIVE_INDEXES:
        table_name = target.split(" (", 1)[0]
        if table_name in tables:
            conn.execute(text(f"CREATE INDEX IF NOT EXISTS {index_name} ON {target}"))


async def _backfill_country_columns(engine) -> None:
    """One-time-per-row backfill of `country` on pre-existing catalogue rows.

    `_add_missing_columns` only adds the *column* — any row inserted before
    the column existed (e.g. a long-lived deployment's already-seeded
    catalogue) keeps `country IS NULL` forever, since `create_all` never
    re-runs `seed_catalogue_from_json()` once a table is non-empty. This
    fills in `country` for exactly those legacy rows using the same
    `app/tools/geo.py` park-name lookup the seeder uses for new rows, so an
    existing deployment gets the fix without any manual SQL. Idempotent and
    cheap: only rows with `country IS NULL` are touched, and it's a no-op
    once every row has been backfilled once. Rows whose park(s) aren't in
    the lookup table stay NULL (same as a newly-seeded row would).
    """
    async with engine.begin() as conn:
        result = await conn.execute(
            text("SELECT id, parks FROM tour_packages WHERE country IS NULL")
        )
        for pkg_id, parks_raw in result.all():
            parks = json.loads(parks_raw) if isinstance(parks_raw, str) else list(parks_raw or [])
            country = country_for_parks(parks)
            if country:
                await conn.execute(
                    text("UPDATE tour_packages SET country = :country WHERE id = :id"),
                    {"country": country, "id": pkg_id},
                )

        result = await conn.execute(
            text("SELECT id, park FROM lodges WHERE country IS NULL")
        )
        for lodge_id, park in result.all():
            country = country_for_park(park)
            if country:
                await conn.execute(
                    text("UPDATE lodges SET country = :country WHERE id = :id"),
                    {"country": country, "id": lodge_id},
                )


async def _backfill_itinerary_columns(engine) -> None:
    """Mark legacy packages as ``needs_review`` without changing visibility.

    Existing packages lack operator-authored exact day records, so they cannot
    be published. This single idempotent update intentionally does *not* add a
    catalogue filter: visibility gating arrives atomically with the future
    itinerary editor and publishing workflow.
    """
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE tour_packages SET itinerary_status = 'needs_review' "
                "WHERE itinerary_status IS NULL"
            )
        )


@asynccontextmanager
async def session_scope(database_url: str | None = None) -> AsyncIterator[AsyncSession]:
    """Async context manager yielding a session, committing on success."""
    factory = get_session_factory(database_url)
    async with factory() as session:
        yield session


@asynccontextmanager
async def ephemeral_session_scope(database_url: str | None = None) -> AsyncIterator[AsyncSession]:
    """Like `session_scope`, but never touches the process-wide `get_engine()` cache.

    Use this (never `session_scope`/`get_engine`) for best-effort DB reads that
    happen at module-*import* time or on a throwaway `asyncio.run_until_complete()`
    loop — e.g. `app/agent_models.py::get_effective_reasoning_model_id()` and
    `app/tools/maps_tools.py::get_maps_toolset()`, both of which opportunistically
    check `RuntimeSettingsORM` before the app's real event loop exists.

    Why this matters with Postgres: `get_engine()` is `@lru_cache`d so every
    caller shares one `AsyncEngine` and its `asyncpg` connection pool for the
    life of the process. `asyncpg` connections are bound to the event loop
    that opened them. If the *first* caller to ever touch `get_engine()` runs
    on a short-lived loop (e.g. `asyncio.get_event_loop().run_until_complete(...)`
    at import time, before uvicorn's own loop/lifespan exists), the cached
    engine's pool gets bound to that now-dead loop. The first real request on
    uvicorn's actual loop (e.g. the lifespan's `create_all_tables()` call)
    then reuses the *same* cached engine and fails with
    `RuntimeError: ... got Future ... attached to a different loop` — this
    does not reproduce on the local SQLite default because `aiosqlite`
    connections are not loop-bound the same way.

    Building a fresh, uncached engine here and disposing it before returning
    keeps these opportunistic reads fully isolated from whatever loop the
    shared singleton ends up bound to. This is a bit more expensive per call
    (a new connection is opened and torn down each time) but these call sites
    are import-time-only / best-effort and not on any request hot path.
    """
    url = database_url or get_settings().DATABASE_URL
    url, connect_args = _normalize_database_url(url)
    engine = create_async_engine(url, future=True, connect_args=connect_args)
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            yield session
    finally:
        await engine.dispose()


async def ensure_default_company(session: AsyncSession) -> CompanyORM:
    """Ensure the default company row exists and return it (idempotent).

    Queries for the row whose id matches ``Settings.DEFAULT_COMPANY_ID``
    (``"default"`` by default); creates the seeded *Big Ten Safaris* tenant if
    it is absent. Pre-migration cases have no ``company_id`` — this default
    company is the tenant that owns the catalogue and future cases. Wired into
    the FastAPI lifespan after ``create_all_tables()`` and re-used by the
    catalogue seed script (Task 9).
    """
    settings = get_settings()
    company = await session.get(CompanyORM, settings.DEFAULT_COMPANY_ID)
    if company is not None:
        return company
    company = CompanyORM(
        id=settings.DEFAULT_COMPANY_ID,
        name="Big Ten Safaris",
        slug="bigtensafaris",
        brand_color="#4A235A",
        support_email=settings.SALESPERSON_EMAIL,
        sender_email=settings.RESEND_FROM_EMAIL,
        is_active=True,
    )
    session.add(company)
    await session.commit()
    return company


# Fixed ordering of the original 5 hardcoded campfire "kinds", oldest import-time
# precedent for `app.campfire.SCHEDULE` / `CAMPFIRE_PROMPTS` — used only to seed
# a brand-new company's first `campfire_prompt_definitions` row set below so an
# existing deployment's editable table starts from today's 5 prompts instead of
# empty. Deliberately imported lazily (inside the function) to avoid a module
# import cycle risk with `app.campfire` at `app.db` import time.
_DEFAULT_CAMPFIRE_KIND_ORDER: tuple[str, ...] = ("2h", "24h", "3d", "7d", "30d")


async def seed_campfire_prompt_definitions_for_company(
    session: AsyncSession, company_id: str
) -> int:
    """Seed *company_id*'s editable campfire prompt schedule, once, if empty.

    Mirrors `_backfill_country_columns`'s "only touch rows that need it"
    idempotency: probes for any existing `CampfirePromptDefinitionORM` row for
    this company and returns 0 immediately if one is found (whether seeded by
    this function before, or hand-created/edited by an admin since) — so this
    is always safe to call on every startup for every company, including
    ones an admin has already customised down to zero rows on purpose (an
    admin who deletes all 5 prompts to disable the feature for their company
    would otherwise have them silently reappear on the next restart).

    Reads today's fixed `app.campfire.SCHEDULE` / `CAMPFIRE_PROMPTS` dict
    constants and materialises them as ordinary, fully-editable rows —
    `sort_order` 0..4 in the original 2h/24h/3d/7d/30d sequence, `delay_hours`
    computed from each `timedelta`. From this point on, `schedule_kind` is
    purely a display label on those rows; the delay and delivery chain are
    driven entirely by `delay_hours` + `sort_order`, so an admin can add,
    remove, reorder, or reword freely with no further code change.
    """
    from app.campfire import CAMPFIRE_PROMPTS, SCHEDULE

    existing = await session.execute(
        select(CampfirePromptDefinitionORM.id)
        .where(CampfirePromptDefinitionORM.company_id == company_id)
        .limit(1)
    )
    if existing.scalar_one_or_none() is not None:
        return 0

    created = 0
    for sort_order, kind in enumerate(_DEFAULT_CAMPFIRE_KIND_ORDER):
        delay, _next_kind = SCHEDULE[kind]
        prompt_text = CAMPFIRE_PROMPTS[kind]
        session.add(
            CampfirePromptDefinitionORM(
                id=uuid.uuid4().hex,
                company_id=company_id,
                schedule_kind=kind,
                delay_hours=delay.total_seconds() / 3600.0,
                prompt_text=prompt_text,
                sort_order=sort_order,
                is_active=True,
            )
        )
        created += 1
    await session.commit()
    return created


# Starter FAQ question list, seeded once per company as the starting
# `company_faqs` set (Item D). Most answers below are
# honest, generic, non-fabricated safari-industry answers safe to show as-is.
# Two are deliberately generic **placeholders** the outfitter should
# customise — they are marked `[EDIT ME]` inline in the answer text itself
# (in addition to being called out in the setup report) because they ask
# about facts genuinely specific to an outfitter (pricing, differentiation)
# that cannot be answered truthfully without outfitter input: "How much does
# a safari cost" and "What makes your safaris different". The last question,
# "What do previous clients say", is written to explain that real client
# feedback supplements this answer over time — and
# `app.tools.faq_tools.get_outfitter_faq` makes that literally true by
# pulling real `rating_submitted` testimonials alongside this seeded text.
_DEFAULT_COMPANY_FAQS: tuple[tuple[str, str], ...] = (
    (
        "Why should I travel with us",
        "We plan every safari around you — your budget, fitness, interests, and "
        "travel dates — rather than selling a fixed package off a shelf. A "
        "dedicated specialist stays with you from your first enquiry through "
        "booking, the trip itself, and a post-trip follow-up, and every "
        "itinerary is backed by vetted local lodges and guides.",
    ),
    (
        "Why should I visit Uganda, Kenya, Tanzania or Namibia",
        "Each offers something distinct: Uganda for gorilla and chimpanzee "
        "trekking in lush forest parks, Kenya and Tanzania for classic savannah "
        "game drives and the Great Migration, and Namibia for dramatic desert "
        "landscapes, dunes, and unique wildlife adapted to arid conditions. "
        "Many travelers combine two or more countries in a single trip.",
    ),
    (
        "What is the best country for a first African safari",
        "Kenya and Tanzania are the most popular first-safari choices — they "
        "have the highest concentration of easily accessible parks, reliable "
        "wildlife viewing year-round, and well-developed tourism infrastructure. "
        "Your specialist can recommend the best fit once they know your travel "
        "dates, budget, and interests.",
    ),
    (
        "Is Africa safe",
        "The parks and lodges we work with are established, well-run tourism "
        "destinations that host visitors year-round, and your specialist and "
        "in-country guides are with you throughout the trip. As with any "
        "international travel, we recommend standard precautions (travel "
        "insurance, following your guide's safety instructions, keeping copies "
        "of documents) — your specialist can walk you through specifics for "
        "your itinerary.",
    ),
    (
        "Will I definitely see the Big Five",
        "We can't promise specific sightings — these are wild animals in their "
        "natural habitat, not a zoo. That said, our itineraries are built "
        "around parks and seasons with strong historical sighting records, and "
        "experienced guides significantly improve your odds. Multi-day, "
        "multi-park itineraries generally offer the best overall chance.",
    ),
    (
        "What is the Big Five",
        "The \"Big Five\" — lion, leopard, elephant, buffalo, and rhino — is a "
        "term coined by big-game hunters for the five animals historically "
        "considered the most difficult and dangerous to hunt on foot. Today "
        "it's used as a shorthand checklist for photographic safaris.",
    ),
    (
        "How close do you get to the animals",
        "Distance varies by park rules, animal behavior, and guide judgment — "
        "guides always prioritize animal welfare and visitor safety over "
        "getting close for a photo. In some parks you may be quite near "
        "animals from the vehicle; in others (or with more sensitive species) "
        "you'll stay farther back. Your guide will explain the specific rules "
        "for each park you visit.",
    ),
    (
        "When is the best time to travel",
        "It depends on what you want to see: the dry season (roughly June-"
        "October in East Africa) generally offers the easiest wildlife "
        "viewing since animals cluster near water sources, while the wetter "
        "\"green season\" brings lush scenery, newborn animals, and fewer "
        "crowds. Gorilla trekking is possible year-round. Your specialist can "
        "match timing to your priorities.",
    ),
    (
        "Is the Great Migration always in the same place",
        "No — the Great Migration is a continuous, roughly circular movement "
        "of wildebeest and zebra through the Serengeti (Tanzania) and Maasai "
        "Mara (Kenya) ecosystem, following rainfall and grazing. Its exact "
        "location shifts through the year, so your specialist will recommend "
        "where to be based on your travel dates.",
    ),
    (
        "How fit do I need to be",
        "Most classic game-drive safaris require no special fitness — you're "
        "seated in a vehicle for most of the day. Activities like gorilla "
        "trekking, walking safaris, or certain hikes are more physically "
        "demanding and involve uneven terrain, sometimes at altitude. Tell "
        "your specialist about any mobility considerations so they can match "
        "the itinerary accordingly.",
    ),
    (
        "Is gorilla trekking difficult?",
        "It can be — trails are often steep, muddy, and at altitude, and a "
        "trek can take anywhere from under an hour to several hours each way "
        "depending on where the gorilla family is that day. Porters are "
        "available to carry your bag and help with the climb. Let your "
        "specialist know your fitness level so they can set expectations and "
        "recommend preparation.",
    ),
    (
        "Why are gorilla permits expensive",
        "Permit fees fund gorilla and habitat conservation, anti-poaching "
        "patrols, veterinary care for the gorilla population, and revenue-"
        "sharing programs with local communities living near the parks — they "
        "are a major reason mountain gorilla numbers have recovered from "
        "critically low levels. Availability is also strictly limited (only "
        "one small group is allowed to visit each habituated gorilla family "
        "per day), which supports the price.",
    ),
    (
        "How many people visit one gorilla family",
        "Park regulations typically cap each gorilla family visit at a small "
        "group of visitors (commonly up to 8) for a limited viewing window "
        "(commonly around one hour), to minimize stress on the gorillas. Exact "
        "limits are set by the park authority and can change, so your "
        "specialist will confirm current rules for your trip.",
    ),
    (
        "What vaccinations do I need",
        "Vaccination and malaria-prevention requirements vary by country and "
        "change over time, so we always recommend confirming current "
        "requirements with your doctor or a licensed travel clinic before you "
        "go, ideally several weeks in advance. Yellow fever vaccination is "
        "commonly required or recommended for parts of East Africa — your "
        "specialist can point you to official sources for your specific "
        "itinerary.",
    ),
    (
        "Can children go on safari",
        "Yes, many of our lodges and itineraries welcome children, though some "
        "activities (gorilla trekking in particular) have minimum age "
        "requirements set by park authorities, and some lodges have their own "
        "age policies. Tell your specialist the ages of everyone traveling and "
        "they'll build an itinerary around what's actually available to your "
        "group.",
    ),
    (
        "What should I pack",
        "Lightweight, neutral-colored (khaki/olive/brown) clothing that layers "
        "well, a warm layer for early-morning game drives, comfortable closed "
        "shoes, a hat, sunscreen, insect repellent, binoculars, and a "
        "camera/phone charger are the essentials most guests bring. Your "
        "specialist can send a more detailed packing list tailored to your "
        "specific itinerary and season.",
    ),
    (
        "Will I have internet",
        "Most lodges and camps offer some form of Wi-Fi, though speed and "
        "reliability vary widely and remote camps may have limited or no "
        "connectivity, especially during game drives. We recommend not "
        "relying on constant connectivity and letting people know you may be "
        "harder to reach during parts of your trip.",
    ),
    (
        "What accommodation can I expect",
        "Options range from comfortable tented camps to full-service lodges "
        "and luxury properties, depending on the tier of package you choose. "
        "All accommodation we book meets our standards for cleanliness, "
        "safety, and service. Your specialist will share specific "
        "property details and photos before you book.",
    ),
    (
        "Is the food safe",
        "Yes — the lodges and camps we work with cater to international "
        "travelers daily and follow food safety practices accordingly. As "
        "with any travel, we recommend drinking bottled or treated water "
        "rather than tap water. Let your specialist know about any dietary "
        "restrictions or allergies in advance.",
    ),
    (
        "Can vegetarians or people with allergies be accommodated",
        "Yes — lodges and camps regularly cater to vegetarian, vegan, and "
        "allergy-specific diets, but they need advance notice to prepare "
        "properly. Please tell your specialist about any dietary needs as "
        "early as possible so they can be flagged to every property on your "
        "itinerary.",
    ),
    (
        "How much spending money should I bring",
        "This varies by trip length and personal spending habits (souvenirs, "
        "tips, drinks not included in your package, optional extra "
        "activities). Your specialist can give you a rough estimate based on "
        "your specific itinerary; we generally suggest bringing a mix of "
        "cash (US dollars are widely accepted) and a card as backup.",
    ),
    (
        "Are safaris suitable for older travelers",
        "Yes — classic game-drive safaris are comfortable for most older "
        "travelers since most time is spent seated in a vehicle, and many "
        "lodges offer easy-access rooms. More physically demanding add-ons "
        "like gorilla trekking or long hikes may need extra planning. Tell "
        "your specialist about any mobility or health considerations so they "
        "can tailor the itinerary and pace.",
    ),
    (
        "How much does a safari cost",
        "[EDIT ME] Pricing depends heavily on the countries, lodges/tier, "
        "trip length, party size, and season you choose, so there isn't one "
        "single number — ask your specialist for a quote tailored to your "
        "preferences, or browse our packages for indicative starting prices. "
        "(Outfitter: replace this with your own pricing guidance, e.g. a "
        "typical per-person range by tier, before publishing.)",
    ),
    (
        "What makes your safaris different",
        "[EDIT ME] We tailor every itinerary to the traveler rather than "
        "sell one fixed package, and a dedicated specialist supports you "
        "from enquiry through your return home. (Outfitter: replace this "
        "with what genuinely sets your company apart — years in business, "
        "specific guide expertise, exclusive lodge partnerships, conservation "
        "commitments, etc. — before publishing.)",
    ),
    (
        "What do previous clients say",
        "We're proud of the feedback we get from travelers after their trip. "
        "Real client ratings and comments, collected after each trip, "
        "supplement this answer over time as more guests return home — ask "
        "your specialist and they can share recent feedback from travelers on "
        "similar itineraries.",
    ),
)


async def seed_company_faq_for_company(session: AsyncSession, company_id: str) -> int:
    """Seed a company's editable starter FAQs exactly once.

    A durable seed-state row distinguishes a new tenant from one whose operator
    deliberately deleted every starter row. Existing operator-created rows are
    likewise never changed or supplemented.
    """
    state = await session.get(CompanyFaqSeedStateORM, company_id)
    if state is not None:
        return 0

    existing = await session.execute(
        select(CompanyFaqORM.id).where(CompanyFaqORM.company_id == company_id).limit(1)
    )
    if existing.scalar_one_or_none() is not None:
        session.add(CompanyFaqSeedStateORM(company_id=company_id))
        await session.commit()
        return 0

    for sort_order, (question, answer) in enumerate(_DEFAULT_COMPANY_FAQS):
        session.add(
            CompanyFaqORM(
                id=uuid.uuid4().hex,
                company_id=company_id,
                question=question,
                answer=answer,
                sort_order=sort_order,
                is_active=True,
                source="admin",
            )
        )
    session.add(CompanyFaqSeedStateORM(company_id=company_id))
    await session.commit()
    return len(_DEFAULT_COMPANY_FAQS)


_WEBSITE_LANDING_SEED_PATH = Path(__file__).resolve().parent / "profiles" / "website_landing_seed.json"


def _website_landing_seed_content() -> dict[str, Any]:
    """Load (and cache) the day-one website landing content JSON."""
    return json.loads(_WEBSITE_LANDING_SEED_PATH.read_text(encoding="utf-8"))


async def seed_website_landing_for_company(session: AsyncSession, company_id: str) -> int:
    """Seed a company's editable website landing content exactly once.

    Inserts a single `published` revision (version 1) plus a companion `draft`
    (version 2) derived from the same content so admins can edit immediately,
    then returns 0 on every later call (idempotent). The JSON is a direct
    export of `frontend/client-portal/src/landing/landingContent.ts`.
    """
    from app.website_models import WebsiteLandingRevisionORM
    from app.website_schema import LandingContent

    existing = await session.execute(
        select(WebsiteLandingRevisionORM.id)
        .where(WebsiteLandingRevisionORM.company_id == company_id)
        .limit(1)
    )
    if existing.scalar_one_or_none() is not None:
        return 0

    # Canonicalise through the schema so stored content always matches what
    # `WebsiteService.save_draft`/`publish` write (e.g. omitted-optional fields
    # become explicit `null`/`[]`, keeping ETag and diff hashes stable).
    content = LandingContent.model_validate(_website_landing_seed_content()).model_dump(mode="json")
    session.add(
        WebsiteLandingRevisionORM(
            id=uuid.uuid4().hex,
            company_id=company_id,
            version=1,
            status="published",
            content=content,
            row_version=0,
            change_note="Initial seed from landingContent.ts",
            created_by="seed",
            published_at=_utcnow(),
            published_by="seed",
        )
    )
    session.add(
        WebsiteLandingRevisionORM(
            id=uuid.uuid4().hex,
            company_id=company_id,
            version=2,
            status="draft",
            content=content,
            row_version=0,
            change_note="Derived from published content",
            created_by="seed",
        )
    )
    await session.commit()
    return 1


# Default location of the static catalogue the seed script reads from. Resolved
# relative to this module so it is correct regardless of the process CWD (tests
# chdir into a tmp dir; the FastAPI app may run from the repo root or a deploy
# container working directory).
_DEFAULT_CATALOGUE_PATH = Path(__file__).resolve().parent / "profiles" / "tour_catalogue.json"
_DEFAULT_CANONICAL_ITINERARIES_PATH = (
    Path(__file__).resolve().parent / "profiles" / "canonical_itineraries.json"
)


async def seed_structured_map_examples(session: AsyncSession, company_id: str) -> int:
    """Seed the approved lion, elephant, and migration map examples once."""
    examples = (
        {
            "id": "map-example-lion-pride",
            "name": "Ranger lion pride observation",
            "category": "wildlife",
            "park": "Serengeti NP",
            "thing_kind": "wildlife",
            "category_slug": "waterhole",
            "species_slugs": ["lion"],
            "tags": ["big_five", "conservation"],
            "provenance": "guide",
            "location_lat": -2.333,
            "location_lng": 34.833,
            "location_precision": "area",
            "safety_radius_m": 3000,
        },
        {
            "id": "map-example-elephant-herd",
            "name": "Elephant herd observation",
            "category": "wildlife",
            "park": "Serengeti NP",
            "thing_kind": "wildlife",
            "category_slug": "waterhole",
            "species_slugs": ["african-elephant"],
            "tags": ["big_five", "conservation"],
            "provenance": "operator",
            "location_lat": -2.427,
            "location_lng": 34.881,
            "location_precision": "area",
            "safety_radius_m": 2500,
        },
        {
            "id": "map-example-migration-corridor",
            "name": "Great migration corridor",
            "category": "event",
            "park": "Serengeti NP",
            "thing_kind": "event",
            "category_slug": "event",
            "species_slugs": ["wildebeest"],
            "tags": ["migration", "seasonal"],
            "provenance": "operator",
            "location_lat": -2.255,
            "location_lng": 34.773,
            "location_precision": "area",
            "safety_radius_m": 5000,
        },
    )
    inserted = 0
    for example in examples:
        existing = await session.get(PointOfInterestORM, example["id"])
        if existing is not None:
            continue
        session.add(PointOfInterestORM(
            **example,
            company_id=company_id,
            moderation_status="approved",
            vocabulary_version="2026-08-01",
        ))
        inserted += 1
    if inserted:
        await session.commit()
    return inserted


_CURATED_LODGE_HERO_OVERRIDES: dict[str, str] = {
    "lm-public-campsite": "/client/landing/zebra-plains-800.webp",
    "serengeti-public-campsite": "/client/landing/migration-crossing-800.webp",
    "ngorongoro-simba-campsite": "/client/landing/summit-clouds-800.webp",
    "tarangire-safari-lodge": "/client/landing/desert-elephants-800.webp",
    "ngorongoro-serena": "/client/landing/crater-lake-800.webp",
    "serengeti-serena": "/client/landing/cheetah-family-800.webp",
    "manyara-tree-lodge": "/client/landing/uganda-poster-800.webp",
    "tarangire-treetops": "/client/landing/desert-elephants-800.webp",
    "ngorongoro-crater-lodge": "/client/landing/summit-clouds-800.webp",
    "singita-sasakwa": "/client/landing/balloon-canopy-800.webp",
    "arusha-coffee-lodge": "/client/landing/crater-lake-800.webp",
    "highlands-ngorongoro": "/client/landing/summit-clouds-800.webp",
    "four-seasons-serengeti": "/client/landing/lion-pride-800.webp",
    "sayari-camp-mara": "/client/landing/balloon-sky-800.webp",
    "naivasha-sopa": "/client/landing/jinja-nile-calm-kayak-800.webp",
    "mara-serena": "/client/landing/lion-pride-800.webp",
    "mara-angama": "/client/landing/balloon-canopy-800.webp",
    "amboseli-tortilis": "/client/landing/desert-elephants-800.webp",
    "mburo-eagle-nest": "/client/landing/lodge-mihingo-kopje-800.webp",
    "mweya-safari-lodge": "/client/landing/kazinga-hippos-800.webp",
    "bwindi-gorilla-safari-lodge": "/client/landing/lodge-bwindi-forest-villa-800.webp",
    "birdnest-resort-bunyonyi": "/client/landing/lake-bunyonyi-800.webp",
    "bisate-lodge": "/client/landing/volcanoes-virunga-bisate-800.webp",
    "zanzibar-white-sand-villa": "/client/landing/zanzibar-beach-800.webp",
    "lodge-explorers-river-camp": "/client/landing/jinja-bujagali-camp-800.webp",
    "lodge-the-haven-jinja": "/client/landing/jinja-bungee-gorge-800.webp",
    "lodge-wildwaters-island": "/client/landing/jinja-source-nile-boat-800.webp",
    "rwenzori-nyakalengija": "/client/landing/rwenzori-trail-sun-800.webp",
    "rwenzori-nyabitaba-hut": "/client/landing/rwenzori-boardwalk-800.webp",
    "rwenzori-john-matte-hut": "/client/landing/rwenzori-giant-lobelia-800.webp",
    "rwenzori-bujuku-hut": "/client/landing/rwenzori-lake-800.webp",
    "rwenzori-elena-hut": "/client/landing/rwenzori-glacier-800.webp",
    "elgon-mbale-gateway": "/client/landing/mbale-wanale-ridge-800.webp",
    "elgon-sipi-falls-lodge": "/client/landing/elgon-sipi-lodge-800.webp",
    "elgon-kapkwai-camp": "/client/landing/uganda-poster-800.webp",
    "elgon-mude-cave-camp": "/client/landing/summit-group-800.webp",
}

_CURATED_POI_HERO_OVERRIDES: dict[str, str] = {
    "map-example-lion-pride": "/client/landing/lion-pride-800.webp",
    "map-example-elephant-herd": "/client/landing/desert-elephants-800.webp",
    "map-example-migration-corridor": "/client/landing/migration-crossing-800.webp",
    "poi-seronera-balloon": "/client/landing/balloon-canopy-800.webp",
    "poi-mara-river-crossing-4": "/client/landing/migration-crossing-800.webp",
    "poi-ngorongoro-caldera-floor": "/client/landing/crater-lake-800.webp",
    "poi-tarangire-baobab-river": "/client/landing/desert-elephants-800.webp",
    "poi-manyara-groundwater": "/client/landing/zebra-plains-800.webp",
    "poi-zanzibar-mnemba-atoll": "/client/landing/zanzibar-beach-800.webp",
    "poi-masai-mara-talek": "/client/landing/cheetah-family-800.webp",
    "poi-amboseli-kilimanjaro-marsh": "/client/landing/desert-elephants-800.webp",
    "poi-naivasha-crescent": "/client/landing/zebra-plains-800.webp",
    "poi-volcanoes-kinigi": "/client/landing/volcanoes-virunga-bisate-800.webp",
    "poi-mburo-kopjes": "/client/landing/lodge-mihingo-kopje-800.webp",
    "poi-kazinga-hippos": "/client/landing/kazinga-hippos-800.webp",
    "poi-bwindi-rushaga-gorillas": "/client/landing/gorilla-silverback-800.webp",
    "poi-bunyonyi-cranes": "/client/landing/lake-bunyonyi-800.webp",
    "poi-nile-itanda-bad-place": "/client/landing/jinja-itanda-falls-800.webp",
    "poi-nile-overtime-rapid": "/client/landing/nile-rafting-800.webp",
    "poi-rwenzori-bigo-bog": "/client/landing/rwenzori-giant-lobelia-800.webp",
    "poi-rwenzori-margherita-peak": "/client/landing/rwenzori-glacier-800.webp",
    "poi-elgon-sipi-falls": "/client/landing/sipi-falls-cascade-800.webp",
    "poi-elgon-wagagai-peak": "/client/landing/summit-group-800.webp",
}


def _curated_media_id(prefix: str, entity_id: str) -> str:
    raw = f"media_seed_{prefix}_{entity_id}"
    if len(raw) <= 64:
        return raw
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
    return f"media_seed_{prefix}_{entity_id[:36]}_{digest}"[:64]


async def ensure_curated_catalogue_media(session: AsyncSession, company_id: str) -> int:
    """Seed curated hero `MediaAssetORM` rows for packages, lodges, and POIs lacking any media.

    Respects soft-deleted assets (checks all rows regardless of `is_active`) so
    intentional operator deletions are never resurrected on restart.
    """
    from app.tools.safari_media import curated_lodge_photo_url, curated_package_photo_url

    existing_rows = (
        await session.execute(
            select(MediaAssetORM.entity_type, MediaAssetORM.entity_id).where(
                MediaAssetORM.entity_type.in_(("package", "lodge", "point_of_interest")),
            )
        )
    ).all()
    existing_pairs = {(etype, eid) for etype, eid in existing_rows}

    inserted = 0

    packages = (
        await session.execute(select(TourPackageORM).where(TourPackageORM.company_id == company_id))
    ).scalars().all()
    for pkg in packages:
        if ("package", pkg.id) in existing_pairs:
            continue
        media_id = _curated_media_id("pkg", pkg.id)
        if await session.get(MediaAssetORM, media_id) is not None:
            continue
        hero_url = curated_package_photo_url(
            package_id=pkg.id,
            name=pkg.name,
            parks=list(pkg.parks or []),
            country=pkg.country or "",
        )
        session.add(
            MediaAssetORM(
                id=media_id,
                company_id=company_id,
                entity_type="package",
                entity_id=pkg.id,
                asset_kind="hero",
                usage="package_hero",
                storage_url=hero_url,
                alt_text=pkg.name,
                sort_order=0,
                is_active=True,
            )
        )
        existing_pairs.add(("package", pkg.id))
        inserted += 1

    lodges = (
        await session.execute(select(LodgeORM).where(LodgeORM.company_id == company_id))
    ).scalars().all()
    for idx, lodge in enumerate(lodges):
        if ("lodge", lodge.id) in existing_pairs:
            continue
        media_id = _curated_media_id("lodge", lodge.id)
        if await session.get(MediaAssetORM, media_id) is not None:
            continue
        hero_url = _CURATED_LODGE_HERO_OVERRIDES.get(lodge.id) or curated_lodge_photo_url(
            lodge.name,
            lodge.park or "",
            index=idx,
        )
        session.add(
            MediaAssetORM(
                id=media_id,
                company_id=company_id,
                entity_type="lodge",
                entity_id=lodge.id,
                asset_kind="hero",
                usage="lodge_hero",
                storage_url=hero_url,
                alt_text=lodge.name,
                sort_order=0,
                is_active=True,
            )
        )
        existing_pairs.add(("lodge", lodge.id))
        inserted += 1

    pois = (
        await session.execute(select(PointOfInterestORM).where(PointOfInterestORM.company_id == company_id))
    ).scalars().all()
    for poi in pois:
        if ("point_of_interest", poi.id) in existing_pairs:
            continue
        media_id = _curated_media_id("poi", poi.id)
        if await session.get(MediaAssetORM, media_id) is not None:
            continue
        haystack = f"{poi.id} {poi.name} {poi.park or ''}".lower()
        hero_url = _CURATED_POI_HERO_OVERRIDES.get(poi.id)
        if not hero_url:
            if "bwindi" in haystack or "gorilla" in haystack:
                hero_url = "/client/landing/gorilla-silverback-800.webp"
            elif "entebbe" in haystack or "victoria" in haystack or "kampala" in haystack:
                hero_url = "/client/landing/lake-bunyonyi-800.webp"
            elif "serengeti" in haystack or "lion" in haystack:
                hero_url = "/client/landing/lion-pride-800.webp"
            else:
                hero_url = curated_package_photo_url(name=poi.name, parks=[poi.park or ""])
        session.add(
            MediaAssetORM(
                id=media_id,
                company_id=company_id,
                entity_type="point_of_interest",
                entity_id=poi.id,
                asset_kind="hero",
                usage="poi_primary",
                storage_url=hero_url,
                alt_text=poi.name,
                sort_order=0,
                is_active=True,
            )
        )
        existing_pairs.add(("point_of_interest", poi.id))
        inserted += 1

    if inserted:
        await session.commit()
    return inserted


async def seed_catalogue_from_json(
    session: AsyncSession,
    catalogue_path: Path | None = None,
) -> int:
    """Seed ``TourPackage`` + ``Lodge`` + ``PackageLodge`` rows from
    ``tour_catalogue.json`` on first run (idempotent).

    Only runs if the ``tour_packages`` table is empty — a single
    ``select(TourPackageORM).limit(1)`` probe returns early (``0``) when any
    package already exists, so this is safe to call on every startup and in
    tests. Uses ``Settings.DEFAULT_COMPANY_ID`` as the ``company_id`` for every
    seeded row; the caller is expected to have run ``ensure_default_company``
    first (the FastAPI lifespan does, immediately before this) so the
    ``company_id`` foreign key is satisfiable.

    Package ids are taken verbatim from the JSON (e.g.
    ``"tz-serengeti-budget-camping-6d"``) so existing proposals that reference
    these ids by string still resolve via ``catalogue_db.get_package_from_db``.

    Lodges are upserted by id (created if absent, left untouched if present) so
    a lodge referenced by more than one package is not duplicated.
    ``PackageLodgeORM`` join rows are created with ``sort_order`` set to the
    lodge's array position in ``package["lodges"]``. Everything is committed
    once at the end.

    Returns the number of packages seeded (``0`` when the table was already
    populated).
    """
    existing = (await session.execute(select(TourPackageORM).limit(1))).scalar_one_or_none()
    if existing is not None:
        return 0

    path = catalogue_path or _DEFAULT_CATALOGUE_PATH
    catalogue = json.loads(path.read_text(encoding="utf-8"))
    packages = catalogue.get("packages", [])
    company_id = get_settings().DEFAULT_COMPANY_ID

    seen_lodge_ids: set[str] = set()
    for package in packages:
        parks = list(package.get("parks", []))
        session.add(
            TourPackageORM(
                id=package["id"],
                company_id=company_id,
                name=package["name"],
                tier=package["tier"],
                duration_days=package["duration_days"],
                parks=parks,
                country=country_for_parks(parks),
                price_usd=package["price_usd"],
                price_basis=package.get("price_basis", "per_person_sharing"),
                seasonal_multipliers=dict(package.get("seasonal_multipliers", {})),
                includes=list(package.get("includes", [])),
                excludes=list(package.get("excludes", [])),
                best_months=list(package.get("best_months", [])),
                maps_places=package.get("maps_places"),
                pre_departure_checklist_extras=list(
                    package.get("pre_departure_checklist_extras", [])
                ),
                default_slots_per_month=(
                    package.get("availability", {}).get("default_slots_per_month", 4)
                ),
                # JSON catalogue content is legacy material. Keep it readable
                # but require operators to author exact days before publishing.
                itinerary_status="needs_review",
            )
        )
        for sort_order, lodge in enumerate(package.get("lodges", [])):
            lodge_id = lodge["id"]
            if lodge_id not in seen_lodge_ids:
                # Upsert by id: create the lodge only if no row exists yet. The
                # JSON catalogue prices at the package level (``price_usd``);
                # per-lodge nightly rates are admin-managed and not carried in
                # the JSON, so the seed leaves ``nightly_rate_usd`` at 0.0 for
                # an admin to fill in via the admin portal.
                if await session.get(LodgeORM, lodge_id) is None:
                    session.add(
                        LodgeORM(
                            id=lodge_id,
                            company_id=company_id,
                            name=lodge["name"],
                            park=lodge["park"],
                            country=country_for_park(lodge["park"]),
                            nightly_rate_usd=0.0,
                        )
                    )
                seen_lodge_ids.add(lodge_id)
            session.add(
                PackageLodgeORM(
                    package_id=package["id"],
                    lodge_id=lodge_id,
                    nights=lodge.get("nights", 1),
                    sort_order=sort_order,
                )
            )

    await session.commit()
    await ensure_canonical_package_itineraries(session)
    return len(packages)


async def ensure_canonical_package_itineraries(
    session: AsyncSession,
    itineraries_path: Path | None = None,
) -> int:
    """Ensure all catalogue packages have published, authored multi-day itineraries.

    Loads ``canonical_itineraries.json`` and verifies each package:
    - If a package has 0 days, has incomplete days (fewer days than expected duration),
      or placeholder draft days lacking headlines/content, it automatically populates
      the authored days, aligns duration_days, and sets itinerary_status to 'published'.
    - If an operator has already customized and published days, existing days are preserved.

    Returns the number of packages populated or updated.
    """
    path = itineraries_path or _DEFAULT_CANONICAL_ITINERARIES_PATH
    if not path.is_file():
        return 0
    try:
        canonical_map = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("Could not read canonical itineraries from %s: %s", path, exc)
        return 0

    updated = 0
    now = _utcnow()
    for package_id, pkg_info in canonical_map.items():
        package = await session.get(TourPackageORM, package_id)
        if package is None:
            continue

        existing_days = (
            await session.execute(
                select(PackageItineraryDayORM)
                .where(PackageItineraryDayORM.package_id == package_id)
                .order_by(PackageItineraryDayORM.day_number)
            )
        ).scalars().all()

        expected_duration = pkg_info.get("duration_days") or len(pkg_info.get("days", []))
        canonical_days = pkg_info.get("days", [])

        # Check if existing days are complete and have actual headlines/content
        needs_population = False
        if not existing_days or len(existing_days) != expected_duration:
            needs_population = True
        elif package.itinerary_status != "published":
            needs_population = True
        elif any(not day.headline or not day.description for day in existing_days):
            needs_population = True

        if needs_population and canonical_days:
            # Delete any existing incomplete/draft days for this package
            for d in existing_days:
                await session.delete(d)
            await session.flush()

            # Insert canonical days
            for idx, d_data in enumerate(canonical_days):
                day_num = d_data.get("day_number", idx + 1)
                session.add(
                    PackageItineraryDayORM(
                        package_id=package_id,
                        sort_order=day_num - 1,
                        day_number=day_num,
                        headline=d_data.get("headline"),
                        location=d_data.get("location"),
                        description=d_data.get("description"),
                        lodge_id=d_data.get("lodge_id"),
                        meals=d_data.get("meals"),
                    )
                )

            package.duration_days = expected_duration
            package.itinerary_status = "published"
            package.itinerary_revision = max(1, (package.itinerary_revision or 0) + 1)
            package.published_at = now
            updated += 1

    if updated:
        await session.commit()
    return updated


async def create_legacy_itinerary_drafts(session: AsyncSession) -> int:
    """Create day-numbered legacy drafts from lodge nights without inventing prose.

    Operators can use this optional migration helper to begin review. Every
    generated day intentionally has only a lodge/location reference; headline,
    meals, and description remain empty for operator authorship.
    """
    packages = (await session.execute(select(TourPackageORM))).scalars().all()
    created = 0
    for package in packages:
        existing = (
            await session.execute(
                select(PackageItineraryDayORM.id)
                .where(PackageItineraryDayORM.package_id == package.id)
                .limit(1)
            )
        ).scalar_one_or_none()
        if existing is not None:
            continue
        lodges = (await session.execute(
            select(PackageLodgeORM, LodgeORM)
            .join(LodgeORM, LodgeORM.id == PackageLodgeORM.lodge_id)
            .where(PackageLodgeORM.package_id == package.id)
            .order_by(PackageLodgeORM.sort_order)
        )).all()
        day_number = 1
        for assignment, lodge in lodges:
            for _ in range(max(0, assignment.nights)):
                session.add(PackageItineraryDayORM(
                    package_id=package.id,
                    sort_order=day_number - 1,
                    day_number=day_number,
                    location=lodge.park,
                    lodge_id=lodge.id,
                ))
                day_number += 1
                created += 1
        if not package.duration_days or package.duration_days < day_number - 1:
            package.duration_days = max(1, day_number - 1)
        package.itinerary_status = "needs_review"
    if created:
        await session.commit()
    return created


class CaseRepository:
    """CRUD + audit log + webhook dedupe for `SafariCase`, backed by SQLAlchemy async."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # -- cases ------------------------------------------------------------

    async def create(self, case: SafariCase) -> SafariCase:
        """Insert a brand-new case row. Raises if `case.id` already exists."""
        row = CaseORM(
            id=case.id,
            current_step=case.current_step.value,
            client_email=case.client.email,
            company_id=case.company_id,
            updated_at=case.updated_at,
            payload=case.model_dump(mode="json"),
        )
        self._session.add(row)
        await self._session.commit()
        return case

    async def get(self, case_id: str) -> SafariCase | None:
        """Load a case by id, or None if it does not exist.

        Rolls back any open transaction on this session first. Sqlite (and
        any DB running under repeatable-read/snapshot isolation) pins a
        session's read view to whatever was committed when its *first*
        statement ran and keeps returning that same snapshot on later reads
        until the session commits or rolls back -- a `get_repo()` session
        that did an earlier read-only fetch (e.g. `_load_case_or_404`) would
        otherwise keep seeing a stale row here even after another session
        committed a newer version, which is exactly what let two ADK tool
        calls racing on `save_with_retry` silently overwrite each other's
        writes without either ever seeing a conflict (confirmed via a
        stripped-down `aiosqlite` repro: a session's second `session.get()`
        returned the pre-commit snapshot even though another session had
        already committed in between). A read-only rollback here is always
        safe -- it only ever discards an already-flushed read transaction,
        never a caller's pending write (every write method in this class
        commits before returning).
        """
        await self._session.rollback()
        row = await self._session.get(CaseORM, case_id)
        if row is None:
            return None
        return SafariCase.model_validate(row.payload)

    async def list_sighting_media(
        self, case_id: str, sighting_ids: list[str]
    ) -> dict[str, list[MediaAssetORM]]:
        """Load active case-owned registry media for the requested sightings."""
        if not sighting_ids:
            return {}
        result = await self._session.execute(
            select(MediaAssetORM)
            .where(
                MediaAssetORM.case_id == case_id,
                MediaAssetORM.entity_type == "sighting",
                MediaAssetORM.entity_id.in_(sighting_ids),
                MediaAssetORM.is_active.is_(True),
            )
            .order_by(MediaAssetORM.entity_id, MediaAssetORM.sort_order, MediaAssetORM.id)
        )
        grouped: dict[str, list[MediaAssetORM]] = {}
        for row in result.scalars():
            grouped.setdefault(row.entity_id, []).append(row)
        return grouped

    async def get_by_session(self, session_id: str) -> SafariCase | None:
        """Load a case by ADK `session_id`.

        `session_id` is not a dedicated indexed column in the MVP schema
        (see plan §2.1); this scans `payload` in Python. Acceptable at MVP
        scale — revisit with a dedicated indexed column if the cases table
        grows large.
        """
        result = await self._session.execute(select(CaseORM))
        for row in result.scalars():
            if row.payload.get("session_id") == session_id:
                return SafariCase.model_validate(row.payload)
        return None

    async def get_by_email(self, email: str) -> SafariCase | None:
        """Load the most-recently-updated case whose `client_email` matches (case-insensitive).

        Unlike `get_by_session` (a Python-side scan — see that method's
        docstring), `client_email` IS a dedicated indexed column
        (`CaseORM.client_email`, see `app/state_schema.py`), kept in sync on
        every `save()`, so this queries it directly via `func.lower(...)`
        rather than scanning `payload` in Python — mirrors the query-building
        idiom used by `list()` below (`select(CaseORM).where(...)`).

        A client may have created more than one case over time (e.g. a
        second inquiry after their first trip); this returns the most
        recently updated one, matching what a "resume my journey" flow
        should resolve to. Returns `None` if no case has this email on file
        — callers (e.g. the `find_case_by_email` route) must never let a
        `None` vs. non-`None` result leak into a response distinguishable by
        the caller, since that would let anyone probe arbitrary emails to
        discover who has booked a safari (see `POST /api/auth/find-case`).
        """
        query = (
            select(CaseORM)
            .where(func.lower(CaseORM.client_email) == email.strip().lower())
            .order_by(CaseORM.updated_at.desc())
            .limit(1)
        )
        result = await self._session.execute(query)
        row = result.scalars().first()
        if row is None:
            return None
        return SafariCase.model_validate(row.payload)

    async def save(self, case: SafariCase) -> None:
        """Persist an updated case with optimistic concurrency.

        Compares against the previous `updated_at` on file; raises
        `ValueError` if another writer already moved the row on (lost
        update), so callers must reload and retry.

        Implemented as a single atomic conditional `UPDATE ... WHERE id = ?
        AND updated_at = ?` rather than a `SELECT` (compare in Python) then a
        separate mutate-and-commit: the previous two-step version had its
        own lost-update race -- two sessions could both `SELECT` and both
        see no conflict *before either had committed*, since neither's write
        was visible to the other until commit, so both would then commit and
        the second commit would silently clobber the first with no
        `ValueError` ever raised (reproduced directly with two concurrent
        aiosqlite sessions: both passed the conflict check, both committed,
        last-write-won). A single `UPDATE` statement's `WHERE` match against
        the current row is evaluated atomically by the DB itself, so exactly
        one of two concurrent conditional updates for the same
        `expected updated_at` can ever affect a row.
        """
        prev_updated_at = case.updated_at
        new_updated_at = _utcnow()

        updated_case = case.model_copy(update={"updated_at": new_updated_at})
        result = await self._session.execute(
            update(CaseORM)
            .where(CaseORM.id == case.id, CaseORM.updated_at == prev_updated_at)
            .values(
                current_step=updated_case.current_step.value,
                client_email=updated_case.client.email,
                company_id=updated_case.company_id,
                updated_at=updated_case.updated_at,
                payload=updated_case.model_dump(mode="json"),
            )
        )
        if result.rowcount == 0:
            # Either the case does not exist at all, or another writer's
            # commit already moved `updated_at` on since `case` was loaded
            # (lost-update conflict) -- distinguish the two so callers get an
            # accurate error message.
            exists_result = await self._session.execute(
                select(CaseORM.id).where(CaseORM.id == case.id)
            )
            case_exists = exists_result.scalar_one_or_none() is not None
            await self._session.rollback()
            if not case_exists:
                raise ValueError(f"case {case.id} does not exist")
            raise ValueError(
                f"optimistic concurrency conflict saving case {case.id}: "
                f"expected updated_at={prev_updated_at!r}, but the row on file has moved on"
            )
        await self._session.commit()

    async def save_with_retry(
        self,
        case_id: str,
        mutate: Callable[[SafariCase], SafariCase],
        *,
        max_attempts: int = 5,
    ) -> SafariCase:
        """Reload-mutate-save in a loop until `save()`'s optimistic-concurrency
        check succeeds, retrying on a lost-update conflict instead of letting it
        surface as an error.

        ADK dispatches every tool call the model requests in a single turn
        concurrently (`asyncio.gather` in `google.adk.flows.llm_flows.functions`),
        so it is routine — not an edge case — for two internal `/internal/*`
        routes (e.g. `capture_lead` + `add_to_wishlist`, both firing in the same
        turn) to read the same case row, compute their own update, and race to
        `repo.save()`. Whichever call loses the race previously raised
        `ValueError: optimistic concurrency conflict ...` straight out of `save()`,
        which an uncaught-`ValueError`-handling internal route turned into an
        unhandled 500 that crashed the whole agent turn (confirmed live: a
        `transfer_to_agent` -> `capture_lead` + `add_to_wishlist` pair failed this
        way in production). `mutate(case)` must be a pure function returning a new
        `SafariCase` reflecting the desired change applied to whatever the
        *latest* row currently holds — it may be called more than once if a
        conflict is hit, so it must not have side effects beyond deriving the
        returned case.

        Raises:
            ValueError: if `mutate` keeps losing the race past `max_attempts`
                (should only happen under truly pathological contention) or if
                the case does not exist.
        """
        case = await self.get(case_id)
        if case is None:
            raise ValueError(f"case {case_id} does not exist")

        for attempt in range(max_attempts):
            updated_case = mutate(case)
            try:
                await self.save(updated_case)
                fresh = await self.get(case_id)
                return fresh if fresh is not None else updated_case
            except ValueError:
                if attempt == max_attempts - 1:
                    raise
                case = await self.get(case_id)
                if case is None:
                    raise ValueError(f"case {case_id} does not exist") from None
        raise AssertionError("unreachable")  # pragma: no cover

    async def list(
        self,
        step: SafariJourneyStep | None = None,
        company_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
        exclude_hotel_internal: bool = False,
    ) -> list[SafariCase]:
        """List cases, optionally filtered by ``current_step`` and/or ``company_id``.

        Results are newest-updated first. ``company_id=None`` applies no
        company filter and returns all cases — the legacy / super-admin view,
        including pre-migration cases whose ``company_id`` row value is NULL.
        A set ``company_id`` scopes the listing to that company's cases only
        (pre-migration NULL rows are excluded, since they belong to no tenant).
        """
        query = select(CaseORM).order_by(CaseORM.updated_at.desc()).limit(limit).offset(offset)
        if step is not None:
            query = query.where(CaseORM.current_step == step.value)
        if company_id is not None:
            query = query.where(CaseORM.company_id == company_id)
        if exclude_hotel_internal:
            query = query.where(
                ~CaseORM.id.like("stay_%"),
                ~CaseORM.id.like("hcase_%"),
                ~CaseORM.id.like("NILE-%"),
            )
        result = await self._session.execute(query)
        return [SafariCase.model_validate(row.payload) for row in result.scalars()]

    # -- audit log ----------------------------------------------------------

    async def delete(self, case_id: str) -> bool:
        """Hard-delete a case and all rows that reference it.

        Used by the ops-portal "Delete pipeline" action (staff-only, see
        `DELETE /api/cases/{id}`) to let operators clean up test/demo cases
        that would otherwise pollute the pipeline board and skew
        `/api/metrics/conversion` (counts-by-step, deposit conversion rate)
        used on the finance-facing dashboards. There is no soft-delete /
        undo -- callers must confirm with the user before calling this.

        No FK constraints exist on `case_events`/`campfire_prompts`/
        `case_embeddings` (see `state_schema.py` -- they're plain indexed
        `case_id` columns, not `ForeignKey`s), so deleting `CaseORM` alone
        would silently orphan those rows forever. Delete them explicitly,
        in the same transaction as the case row, so a case and all its
        history disappear atomically. Returns False (no-op, no commit) if
        the case does not exist.
        """
        row = await self._session.get(CaseORM, case_id)
        if row is None:
            return False
        from app.proposal_models import ProposalDocumentORM
        from app.story_models import (
            CampfireMessageORM,
            CampfireTurnORM,
            CaseRatingORM,
            CaseStoryProgressORM,
            JourneyReplayORM,
            JourneyReplayShotORM,
            MemoirEditionORM,
            MemoirJobORM,
            StoryMediaJobORM,
            StoryMediaORM,
        )

        proposal_exists = (
            await self._session.execute(
                select(ProposalDocumentORM.id)
                .where(ProposalDocumentORM.case_id == case_id)
                .limit(1)
            )
        ).scalar_one_or_none()
        if proposal_exists is not None:
            raise ValueError("case has proposal history and cannot be deleted")
        await self._session.execute(delete(CaseEventORM).where(CaseEventORM.case_id == case_id))
        await self._session.execute(
            delete(CampfirePromptORM).where(CampfirePromptORM.case_id == case_id)
        )
        await self._session.execute(
            delete(CaseEmbeddingORM).where(CaseEmbeddingORM.case_id == case_id)
        )
        # Delete dependent durable story data before its case-owned records.
        replay_ids = select(JourneyReplayORM.id).where(JourneyReplayORM.case_id == case_id)
        await self._session.execute(
            delete(JourneyReplayShotORM).where(JourneyReplayShotORM.replay_id.in_(replay_ids))
        )
        await self._session.execute(
            delete(JourneyReplayORM).where(JourneyReplayORM.case_id == case_id)
        )
        await self._session.execute(
            delete(CaseStoryProgressORM).where(CaseStoryProgressORM.case_id == case_id)
        )
        await self._session.execute(delete(CaseRatingORM).where(CaseRatingORM.case_id == case_id))
        await self._session.execute(delete(MemoirJobORM).where(MemoirJobORM.case_id == case_id))
        await self._session.execute(
            delete(MemoirEditionORM).where(MemoirEditionORM.case_id == case_id)
        )
        # Media pipeline: jobs reference story_media (FK) which references the
        # case, so delete jobs first, then the source-media rows. Derivatives
        # live in CaseMediaVariantORM (deleted alongside the map block below).
        await self._session.execute(
            delete(StoryMediaJobORM).where(StoryMediaJobORM.case_id == case_id)
        )
        await self._session.execute(
            delete(StoryMediaORM).where(StoryMediaORM.case_id == case_id)
        )
        await self._session.execute(
            delete(CampfireMessageORM).where(CampfireMessageORM.case_id == case_id)
        )
        await self._session.execute(
            delete(CampfireTurnORM).where(CampfireTurnORM.case_id == case_id)
        )
        # Delete case-owned immersive-map control-plane rows (scenes/shots,
        # media jobs/variants, dedicated GPS samples/track segments). Consent
        # revocation and deletion must cancel jobs and revoke affected scenes;
        # tenant control-plane rows (provider configs, audit) intentionally
        # survive. Same transaction, same atomicity guarantees.
        from app.map_models import (
            CaseMediaVariantORM,
            JourneySceneORM,
            JourneySceneShotORM,
            JourneyTrackSegmentORM,
            LocationSampleORM,
            MediaProcessingJobORM,
        )

        scene_ids = select(JourneySceneORM.id).where(JourneySceneORM.case_id == case_id)
        await self._session.execute(
            delete(JourneySceneShotORM).where(JourneySceneShotORM.scene_id.in_(scene_ids))
        )
        await self._session.execute(
            delete(JourneySceneORM).where(JourneySceneORM.case_id == case_id)
        )
        await self._session.execute(
            delete(MediaProcessingJobORM).where(MediaProcessingJobORM.case_id == case_id)
        )
        await self._session.execute(
            delete(CaseMediaVariantORM).where(CaseMediaVariantORM.case_id == case_id)
        )
        await self._session.execute(
            delete(LocationSampleORM).where(LocationSampleORM.case_id == case_id)
        )
        await self._session.execute(
            delete(JourneyTrackSegmentORM).where(JourneyTrackSegmentORM.case_id == case_id)
        )
        await self._session.delete(row)
        await self._session.commit()
        return True

    async def append_event(self, case_id: str, event: CaseEvent) -> None:
        """Append one audit-log entry for `case_id`. Events are append-only, never edited."""
        row = CaseEventORM(
            id=event.id,
            case_id=case_id,
            ts=event.ts,
            actor=event.actor,
            kind=event.kind,
            payload=event.model_dump(mode="json"),
        )
        self._session.add(row)
        await self._session.commit()

    async def list_events(self, case_id: str) -> list[CaseEvent]:
        """List all audit-log events for `case_id`, oldest first."""
        result = await self._session.execute(
            select(CaseEventORM)
            .where(CaseEventORM.case_id == case_id)
            .order_by(CaseEventORM.ts.asc())
        )
        return [CaseEvent.model_validate(row.payload) for row in result.scalars()]

    # -- webhook dedupe -------------------------------------------------------

    async def was_webhook_processed(self, provider: str, event_id: str) -> bool:
        """Return True if `(provider, event_id)` has already been marked processed."""
        result = await self._session.execute(
            select(WebhookEventORM).where(
                WebhookEventORM.provider == provider, WebhookEventORM.event_id == event_id
            )
        )
        return result.scalar_one_or_none() is not None

    async def mark_webhook_processed(self, provider: str, event_id: str) -> bool:
        """Record `(provider, event_id)` as processed.

        Returns True the first time (row inserted), False on a duplicate
        delivery (row already existed) — dialect-aware
        `INSERT ... ON CONFLICT DO NOTHING` for sqlite/postgres, so this is
        safe under concurrent webhook deliveries.
        """
        dialect_name = self._session.bind.dialect.name if self._session.bind else "sqlite"
        now = _utcnow()

        if dialect_name == "postgresql":
            stmt = (
                pg_insert(WebhookEventORM)
                .values(provider=provider, event_id=event_id, processed_at=now)
                .on_conflict_do_nothing(index_elements=["provider", "event_id"])
            )
        else:
            stmt = (
                sqlite_insert(WebhookEventORM)
                .values(provider=provider, event_id=event_id, processed_at=now)
                .on_conflict_do_nothing(index_elements=["provider", "event_id"])
            )

        result = await self._session.execute(stmt)
        await self._session.commit()
        return result.rowcount > 0

    async def unmark_webhook_processed(self, provider: str, event_id: str) -> None:
        """Delete the dedupe row for `(provider, event_id)`.

        Rollback hook for the mark-then-act webhook pattern: callbacks mark
        the event processed *before* acting (so concurrent duplicate
        deliveries are dropped), but if the action then fails they must
        unmark it — otherwise the provider's retry of a genuinely-failed
        delivery would be misclassified as a duplicate and silently lost.
        """
        await self._session.execute(
            delete(WebhookEventORM).where(
                WebhookEventORM.provider == provider,
                WebhookEventORM.event_id == event_id,
            )
        )
        await self._session.commit()

    # -- campfire prompts & embeddings ---------------------------------------

    async def get_campfire_prompts(
        self, case_id: str, *, delivered: bool | None = None
    ) -> list[dict]:
        """Return campfire prompts for a case, optionally filtered by delivery status."""
        stmt = select(CampfirePromptORM).where(CampfirePromptORM.case_id == case_id)
        if delivered is True:
            stmt = stmt.where(CampfirePromptORM.delivered_at.isnot(None))
        elif delivered is False:
            stmt = stmt.where(CampfirePromptORM.delivered_at.is_(None))
        stmt = stmt.order_by(CampfirePromptORM.created_at)
        result = await self._session.execute(stmt)
        rows = result.scalars().all()
        return [{c.name: getattr(r, c.name) for c in r.__table__.columns} for r in rows]

    async def add_campfire_prompt(
        self,
        case_id: str,
        prompt_text: str,
        schedule_kind: str,
        definition_id: str | None = None,
    ) -> dict:
        """Create a campfire prompt, retaining its source definition identity."""
        prompt = CampfirePromptORM(
            id=_new_id(),
            case_id=case_id,
            prompt_text=prompt_text,
            schedule_kind=schedule_kind,
            definition_id=definition_id,
            created_at=_utcnow(),
        )
        self._session.add(prompt)
        await self._session.commit()
        return {c.name: getattr(prompt, c.name) for c in prompt.__table__.columns}

    async def get_embeddings(
        self, case_id: str, source_kind: str | None = None, limit: int = 100
    ) -> list[dict]:
        """Return embeddings for a case, optionally filtered by source_kind."""
        stmt = select(CaseEmbeddingORM).where(CaseEmbeddingORM.case_id == case_id)
        if source_kind:
            stmt = stmt.where(CaseEmbeddingORM.source_kind == source_kind)
        stmt = stmt.limit(limit)
        result = await self._session.execute(stmt)
        rows = result.scalars().all()
        return [{c.name: getattr(r, c.name) for c in r.__table__.columns} for r in rows]

    async def add_embedding(
        self, case_id: str, content: str, source_kind: str, source_id: str | None = None
    ) -> dict:
        """Insert a content chunk row (embedding populated later)."""
        emb = CaseEmbeddingORM(
            id=_new_id(),
            case_id=case_id,
            content=content,
            source_kind=source_kind,
            source_id=source_id,
            created_at=_utcnow(),
        )
        self._session.add(emb)
        await self._session.commit()
        return {c.name: getattr(emb, c.name) for c in emb.__table__.columns}


__all__ = [
    "CaseRepository",
    "create_all_tables",
    "ensure_curated_catalogue_media",
    "ensure_default_company",
    "ephemeral_session_scope",
    "get_engine",
    "get_session_factory",
    "seed_campfire_prompt_definitions_for_company",
    "seed_company_faq_for_company",
    "create_legacy_itinerary_drafts",
    "ensure_canonical_package_itineraries",
    "seed_catalogue_from_json",
    "seed_structured_map_examples",
    "session_scope",
]
