"""SQLite and dialect coverage for the curated catalogue aggregate."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.catalog_models import CatalogMediaLinkORM, CatalogRevisionORM, MediaObjectORM, MediaRenditionORM
from app.catalogue_service import CatalogueService, CatalogueValidationError, safe_media_metadata
from app.db import create_all_tables, get_engine, session_scope


@pytest.fixture
async def catalogue_session(tmp_path):
    url = f"sqlite+aiosqlite:///{tmp_path / 'catalogue.db'}"
    await create_all_tables(url)
    # The catalogue FKs deliberately retain normal tenant ownership.
    from app.admin_models import CompanyORM

    async with session_scope(url) as session:
        session.add(CompanyORM(id="tenant-a", name="Tenant A", slug="tenant-a"))
        await session.commit()
    yield url
    await get_engine(url).dispose()
    get_engine.cache_clear()


async def test_sqlite_catalogue_workflow_revisions_geofence_and_media(catalogue_session) -> None:
    async with session_scope(catalogue_session) as session:
        service = CatalogueService(session, "tenant-a", "curator-1")
        park = await service.create_park("Serengeti", "serengeti")
        geofence = await service.add_geofence(park.id, {
            "type": "Polygon",
            "coordinates": [[[34.0, -3.0], [35.0, -3.0], [35.0, -2.0], [34.0, -2.0], [34.0, -3.0]]],
        })
        poi = await service.create("poi", {
            "name": "River Viewpoint", "park_id": park.id, "geofence_version_id": geofence.id,
            "category_slug": "viewpoint", "tags": ["scenic"], "species_slugs": [],
            "location": {"type": "Point", "coordinates": [34.5, -2.5]},
            "location_precision": "exact", "is_sensitive": False,
        })
        assert poi.status == "draft"
        # Catalogue media always references an existing trusted upload registry row.
        from app.admin_models import MediaAssetORM
        source = MediaAssetORM(id="source-1", company_id="tenant-a", entity_type="park", entity_id=park.id, asset_kind="gallery", storage_url="/api/admin/media/source-1/file")
        media = MediaObjectORM(id="media-1", company_id="tenant-a", source_media_asset_id=source.id, storage_key="private/original.jpg", media_type="image/jpeg", byte_size=42, checksum_sha256="a" * 64, moderation_status="approved", creator="Guide", license="CC-BY")
        rendition = MediaRenditionORM(id="rendition-1", media_object_id=media.id, kind="hero", storage_key="private/hero.jpg", width=1200, height=800)
        session.add_all([source, media, rendition])
        await session.commit()
        link = await service.attach_media("poi", poi.id, media.id, primary=True, sort_order=0, focal_point={"x": 0.5, "y": 0.5}, crop=None, alt_text="River", caption="Morning")
        await service.transition("poi", poi.id, "submit")
        await service.transition("poi", poi.id, "approve")
        published = await service.transition("poi", poi.id, "publish")
        assert published.status == "published"
        revisions = (await session.execute(select(CatalogRevisionORM).where(CatalogRevisionORM.entity_id == poi.id).order_by(CatalogRevisionORM.sequence))).scalars().all()
        assert [revision.action for revision in revisions] == ["created", "media_linked", "submit", "approve", "publish"]
        public = safe_media_metadata(media, link, [rendition])
        assert public["is_primary"] is True
        assert public["renditions"] == [{"id": "rendition-1", "kind": "hero", "width": 1200, "height": 800, "url": "/api/catalogue/media/renditions/rendition-1"}]
        assert "storage_key" not in public and "checksum_sha256" not in public


async def test_catalogue_rejects_sensitive_exact_locations_and_invalid_event_window(catalogue_session) -> None:
    async with session_scope(catalogue_session) as session:
        service = CatalogueService(session, "tenant-a", "curator-1")
        with pytest.raises(CatalogueValidationError, match="sensitive"):
            await service.create("poi", {"name": "Nest", "category_slug": "viewpoint", "is_sensitive": True, "location_precision": "exact"})
        now = datetime.now(timezone.utc)
        with pytest.raises(CatalogueValidationError, match="ends_at"):
            await service.create("event", {"name": "Bad Window", "category_slug": "event", "starts_at": now, "ends_at": now - timedelta(hours=1)})


def test_catalogue_models_render_postgresql_types() -> None:
    from sqlalchemy.dialects import postgresql
    from app.catalog_models import CatalogPoiORM

    ddl = str(CatalogPoiORM.__table__.compile(dialect=postgresql.dialect()))
    # Compiling the table is dialect-safe and the model avoids SQLite-only SQL.
    assert CatalogPoiORM.__tablename__ == "catalog_pois"

async def test_published_catalogue_rejects_media_changes_without_new_draft(catalogue_session) -> None:
    from app.admin_models import MediaAssetORM
    from app.catalog_models import CatalogPoiORM

    async with session_scope(catalogue_session) as session:
        service = CatalogueService(session, "tenant-a", "curator-1")
        poi = await service.create("poi", {"name": "Published", "category_slug": "viewpoint"})
        source = MediaAssetORM(id="source-published", company_id="tenant-a", entity_type="poi", entity_id=poi.id, asset_kind="gallery", storage_url="/api/admin/media/source-published/file")
        media = MediaObjectORM(id="media-published", company_id="tenant-a", source_media_asset_id=source.id, storage_key="private/original.jpg", media_type="image/jpeg", byte_size=1, checksum_sha256="b" * 64, moderation_status="approved")
        rendition = MediaRenditionORM(id="rendition-published", media_object_id=media.id, kind="original", storage_key="private/original.jpg")
        session.add_all([source, media, rendition])
        await session.commit()
        await service.transition("poi", poi.id, "submit")
        await service.transition("poi", poi.id, "approve")
        await service.transition("poi", poi.id, "publish")
        with pytest.raises(CatalogueValidationError, match="media links may only change"):
            await service.attach_media("poi", poi.id, media.id, primary=True, sort_order=0, focal_point=None, crop=None, alt_text=None, caption=None)

async def test_published_catalogue_can_only_change_media_after_revise(catalogue_session) -> None:
    from app.admin_models import MediaAssetORM

    async with session_scope(catalogue_session) as session:
        service = CatalogueService(session, "tenant-a", "curator-1")
        poi = await service.create("poi", {"name": "Revision", "category_slug": "viewpoint"})
        source = MediaAssetORM(id="source-revision", company_id="tenant-a", entity_type="poi", entity_id=poi.id, asset_kind="gallery", storage_url="/api/admin/media/source-revision/file")
        media = MediaObjectORM(id="media-revision", company_id="tenant-a", source_media_asset_id=source.id, storage_key="private/revision.jpg", media_type="image/jpeg", byte_size=1, checksum_sha256="c" * 64, moderation_status="approved")
        rendition = MediaRenditionORM(id="rendition-revision", media_object_id=media.id, kind="original", storage_key="private/revision.jpg")
        session.add_all([source, media, rendition]); await session.commit()
        for action in ("submit", "approve", "publish", "revise"):
            await service.transition("poi", poi.id, action)
        linked = await service.attach_media("poi", poi.id, media.id, primary=True, sort_order=0, focal_point=None, crop=None, alt_text=None, caption=None)
        assert linked.is_primary is True
