"""Freeze the relational schema present at commit 57b4483.

Revision ID: 20260826_01
Revises:
Create Date: 2026-08-26

This revision is intentionally an explicit, one-way baseline. It does not
import application metadata, so later ORM changes cannot alter the schema of a
new database upgraded through this revision. Existing production databases must
be validated and stamped at this revision before later migrations are applied.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "20260826_01"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the schema frozen from the approved baseline."""
    op.create_table(
        "aggregated_trail_points",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("package_id", sa.String(length=64), nullable=False),
        sa.Column("park", sa.String(length=255), nullable=True),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lng", sa.Float(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_aggregated_trail_points_package_id",
        "aggregated_trail_points",
        ["package_id"],
        unique=False,
    )
    op.create_table(
        "campfire_prompts",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("case_id", sa.String(length=64), nullable=False),
        sa.Column("prompt_text", sa.String(length=2000), nullable=False),
        sa.Column("schedule_kind", sa.String(length=10), nullable=False),
        sa.Column("delivery_channel", sa.String(length=32), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_campfire_prompts_case_id"), "campfire_prompts", ["case_id"], unique=False
    )
    op.create_table(
        "case_embeddings",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("case_id", sa.String(length=64), nullable=False),
        sa.Column("content", sa.String(length=5000), nullable=False),
        sa.Column("embedding", sa.JSON(), nullable=True),
        sa.Column("source_kind", sa.String(length=32), nullable=False),
        sa.Column("source_id", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_case_embeddings_case_id"), "case_embeddings", ["case_id"], unique=False
    )
    op.create_table(
        "case_events",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("case_id", sa.String(length=64), nullable=False),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor", sa.String(length=32), nullable=False),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_case_events_case_id"), "case_events", ["case_id"], unique=False)
    op.create_index("ix_case_events_case_id_ts", "case_events", ["case_id", "ts"], unique=False)
    op.create_table(
        "cases",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("current_step", sa.String(length=32), nullable=False),
        sa.Column("client_email", sa.String(length=255), nullable=True),
        sa.Column("company_id", sa.String(length=64), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_cases_client_email"), "cases", ["client_email"], unique=False)
    op.create_index(op.f("ix_cases_company_id"), "cases", ["company_id"], unique=False)
    op.create_index(op.f("ix_cases_current_step"), "cases", ["current_step"], unique=False)
    op.create_index(op.f("ix_cases_updated_at"), "cases", ["updated_at"], unique=False)
    op.create_table(
        "companies",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("slug", sa.String(length=100), nullable=False),
        sa.Column("brand_color", sa.String(length=7), nullable=True),
        sa.Column("logo_artifact_id", sa.String(length=255), nullable=True),
        sa.Column("support_email", sa.String(length=255), nullable=True),
        sa.Column("sender_email", sa.String(length=255), nullable=True),
        sa.Column("booking_url", sa.String(length=1024), nullable=True),
        sa.Column("jitsi_enabled", sa.Boolean(), nullable=False),
        sa.Column("jitsi_domain", sa.String(length=255), nullable=True),
        sa.Column("jitsi_room_prefix", sa.String(length=64), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )
    op.create_table(
        "push_subscriptions",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("case_id", sa.String(length=64), nullable=False),
        sa.Column("endpoint", sa.String(length=1000), nullable=False),
        sa.Column("keys_p256dh", sa.String(length=255), nullable=False),
        sa.Column("keys_auth", sa.String(length=255), nullable=False),
        sa.Column("user_agent", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("endpoint", name="uq_push_subscriptions_endpoint"),
    )
    op.create_index(
        op.f("ix_push_subscriptions_case_id"), "push_subscriptions", ["case_id"], unique=False
    )
    op.create_table(
        "webhook_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("event_id", sa.String(length=255), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("provider", "event_id", name="uq_webhook_events_provider_event_id"),
    )
    op.create_table(
        "campfire_prompt_definitions",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("company_id", sa.String(length=64), nullable=False),
        sa.Column("schedule_kind", sa.String(length=20), nullable=False),
        sa.Column("delay_hours", sa.Float(), nullable=False),
        sa.Column("prompt_text", sa.String(length=2000), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_campfire_prompt_definitions_company_id"),
        "campfire_prompt_definitions",
        ["company_id"],
        unique=False,
    )
    op.create_table(
        "checklist_definitions",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("company_id", sa.String(length=64), nullable=False),
        sa.Column("key", sa.String(length=100), nullable=False),
        sa.Column("label", sa.String(length=512), nullable=False),
        sa.Column("required", sa.Boolean(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("applies_to_package_ids", sa.JSON(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_checklist_definitions_company_id"),
        "checklist_definitions",
        ["company_id"],
        unique=False,
    )
    op.create_table(
        "company_faqs",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("company_id", sa.String(length=64), nullable=False),
        sa.Column("question", sa.String(length=500), nullable=False),
        sa.Column("answer", sa.String(length=4000), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_company_faqs_company_id"), "company_faqs", ["company_id"], unique=False
    )
    op.create_table(
        "discounts",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("company_id", sa.String(length=64), nullable=False),
        sa.Column("code", sa.String(length=50), nullable=False),
        sa.Column("description", sa.String(length=512), nullable=True),
        sa.Column("pct", sa.Float(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("company_id", "code", name="uq_discounts_company_code"),
    )
    op.create_index(op.f("ix_discounts_company_id"), "discounts", ["company_id"], unique=False)
    op.create_table(
        "escalation_agents",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("company_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_escalation_agents_company_id"), "escalation_agents", ["company_id"], unique=False
    )
    op.create_table(
        "lodges",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("company_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("park", sa.String(length=255), nullable=False),
        sa.Column("country", sa.String(length=64), nullable=True),
        sa.Column("nightly_rate_usd", sa.Float(), nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=False),
        sa.Column("description", sa.String(length=2048), nullable=True),
        sa.Column("location_lat", sa.Float(), nullable=True),
        sa.Column("location_lng", sa.Float(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_lodges_company_id"), "lodges", ["company_id"], unique=False)
    op.create_table(
        "media_assets",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("company_id", sa.String(length=64), nullable=True),
        sa.Column("case_id", sa.String(length=64), nullable=True),
        sa.Column("entity_type", sa.String(length=32), nullable=False),
        sa.Column("entity_id", sa.String(length=64), nullable=False),
        sa.Column("asset_kind", sa.String(length=32), nullable=False),
        sa.Column("usage", sa.String(length=32), nullable=True),
        sa.Column("storage_url", sa.String(length=2048), nullable=False),
        sa.Column("alt_text", sa.String(length=512), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_media_assets_case_id"), "media_assets", ["case_id"], unique=False)
    op.create_index(
        op.f("ix_media_assets_company_id"), "media_assets", ["company_id"], unique=False
    )
    op.create_index(op.f("ix_media_assets_entity_id"), "media_assets", ["entity_id"], unique=False)
    op.create_index(op.f("ix_media_assets_usage"), "media_assets", ["usage"], unique=False)
    op.create_table(
        "points_of_interest",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("company_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("park", sa.String(length=255), nullable=False),
        sa.Column("thing_kind", sa.String(length=32), nullable=True),
        sa.Column("category_slug", sa.String(length=64), nullable=True),
        sa.Column("species_slugs", sa.JSON(), nullable=True),
        sa.Column("tags", sa.JSON(), nullable=True),
        sa.Column("provenance", sa.String(length=32), nullable=True),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("location_precision", sa.String(length=32), nullable=True),
        sa.Column("safety_radius_m", sa.Float(), nullable=True),
        sa.Column("moderation_status", sa.String(length=32), nullable=True),
        sa.Column("vocabulary_version", sa.String(length=32), nullable=True),
        sa.Column("description", sa.String(length=2048), nullable=True),
        sa.Column("location_lat", sa.Float(), nullable=True),
        sa.Column("location_lng", sa.Float(), nullable=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_points_of_interest_category_slug"),
        "points_of_interest",
        ["category_slug"],
        unique=False,
    )
    op.create_index(
        op.f("ix_points_of_interest_company_id"), "points_of_interest", ["company_id"], unique=False
    )
    op.create_index(
        op.f("ix_points_of_interest_moderation_status"),
        "points_of_interest",
        ["moderation_status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_points_of_interest_thing_kind"), "points_of_interest", ["thing_kind"], unique=False
    )
    op.create_table(
        "runtime_settings",
        sa.Column("company_id", sa.String(length=64), nullable=False),
        sa.Column("agent_engine_enabled", sa.Boolean(), nullable=False),
        sa.Column("agent_model_reasoning", sa.String(length=255), nullable=True),
        sa.Column("google_maps_api_key", sa.String(length=255), nullable=True),
        sa.Column("database_url", sa.String(length=2048), nullable=True),
        sa.Column("public_base_url", sa.String(length=2048), nullable=True),
        sa.Column("deposit_pct", sa.Integer(), nullable=True),
        sa.Column("max_discount_pct", sa.Integer(), nullable=True),
        sa.Column("agent_model_fast", sa.String(length=255), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("company_id"),
    )
    op.create_table(
        "tour_packages",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("company_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("tier", sa.String(length=32), nullable=False),
        sa.Column("duration_days", sa.Integer(), nullable=False),
        sa.Column("parks", sa.JSON(), nullable=False),
        sa.Column("country", sa.String(length=64), nullable=True),
        sa.Column("price_usd", sa.Float(), nullable=False),
        sa.Column("price_basis", sa.String(length=64), nullable=False),
        sa.Column("seasonal_multipliers", sa.JSON(), nullable=False),
        sa.Column("includes", sa.JSON(), nullable=False),
        sa.Column("excludes", sa.JSON(), nullable=False),
        sa.Column("best_months", sa.JSON(), nullable=False),
        sa.Column("maps_places", sa.JSON(), nullable=True),
        sa.Column("pre_departure_checklist_extras", sa.JSON(), nullable=False),
        sa.Column("default_slots_per_month", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("itinerary_status", sa.String(length=32), nullable=True),
        sa.Column("itinerary_revision", sa.Integer(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_tour_packages_company_id"), "tour_packages", ["company_id"], unique=False
    )
    op.create_table(
        "lodge_availability",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("lodge_id", sa.String(length=64), nullable=False),
        sa.Column("month", sa.String(length=3), nullable=False),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("available_slots", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["lodge_id"],
            ["lodges.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "lodge_id", "month", "year", name="uq_lodge_availability_lodge_month_year"
        ),
    )
    op.create_index(
        op.f("ix_lodge_availability_lodge_id"), "lodge_availability", ["lodge_id"], unique=False
    )
    op.create_table(
        "package_itinerary_days",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("package_id", sa.String(length=64), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("day_number", sa.Integer(), nullable=False),
        sa.Column("headline", sa.String(length=255), nullable=True),
        sa.Column("location", sa.String(length=255), nullable=True),
        sa.Column("description", sa.String(length=4000), nullable=True),
        sa.Column("lodge_id", sa.String(length=64), nullable=True),
        sa.Column("meals", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["lodge_id"],
            ["lodges.id"],
        ),
        sa.ForeignKeyConstraint(
            ["package_id"],
            ["tour_packages.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "package_id", "day_number", name="uq_package_itinerary_days_day_number"
        ),
    )
    op.create_index(
        op.f("ix_package_itinerary_days_package_id"),
        "package_itinerary_days",
        ["package_id"],
        unique=False,
    )
    op.create_index(
        "ix_package_itinerary_days_package_sort_order",
        "package_itinerary_days",
        ["package_id", "sort_order"],
        unique=False,
    )
    op.create_index(
        op.f("ix_package_itinerary_days_sort_order"),
        "package_itinerary_days",
        ["sort_order"],
        unique=False,
    )
    op.create_table(
        "package_lodges",
        sa.Column("package_id", sa.String(length=64), nullable=False),
        sa.Column("lodge_id", sa.String(length=64), nullable=False),
        sa.Column("nights", sa.Integer(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["lodge_id"],
            ["lodges.id"],
        ),
        sa.ForeignKeyConstraint(
            ["package_id"],
            ["tour_packages.id"],
        ),
        sa.PrimaryKeyConstraint("package_id", "lodge_id"),
    )
    op.create_table(
        "transport_legs",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("company_id", sa.String(length=64), nullable=True),
        sa.Column("from_lodge_id", sa.String(length=64), nullable=True),
        sa.Column("to_lodge_id", sa.String(length=64), nullable=True),
        sa.Column("from_park", sa.String(length=255), nullable=True),
        sa.Column("to_park", sa.String(length=255), nullable=True),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("duration_hours", sa.Float(), nullable=True),
        sa.Column("notes", sa.String(length=2048), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.ForeignKeyConstraint(
            ["from_lodge_id"],
            ["lodges.id"],
        ),
        sa.ForeignKeyConstraint(
            ["to_lodge_id"],
            ["lodges.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_transport_legs_company_id"), "transport_legs", ["company_id"], unique=False
    )
    op.create_table(
        "package_transports",
        sa.Column("package_id", sa.String(length=64), nullable=False),
        sa.Column("transport_leg_id", sa.String(length=64), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["package_id"],
            ["tour_packages.id"],
        ),
        sa.ForeignKeyConstraint(
            ["transport_leg_id"],
            ["transport_legs.id"],
        ),
        sa.PrimaryKeyConstraint("package_id", "transport_leg_id"),
    )
    # ### end Alembic commands ###


def downgrade() -> None:
    """Refuse a destructive downgrade of the foundational schema."""
    raise NotImplementedError(
        "The 20260826_01 baseline is forward-only; restore a backup to roll it back."
    )
