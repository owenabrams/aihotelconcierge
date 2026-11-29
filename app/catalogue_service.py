"""Transactional service for the curator → moderator → publisher catalogue workflow."""

from __future__ import annotations

import copy
import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog_models import (
    CatalogAuditORM,
    CatalogEventORM,
    CatalogMediaLinkORM,
    CatalogNoticeORM,
    CatalogPoiORM,
    CatalogRevisionORM,
    MediaObjectORM,
    MediaRenditionORM,
    ParkGeofenceVersionORM,
    ParkORM,
)
from app.vocabulary import NOTICE_URGENCIES, POI_CATEGORY_SLUGS, PRECISION, PROVENANCE, SPECIES_SLUGS, TAGS

Entity = CatalogPoiORM | CatalogEventORM | CatalogNoticeORM
EntityKind = Literal["poi", "event", "notice"]

_ENTITY_CLASSES: dict[str, type[Entity]] = {
    "poi": CatalogPoiORM,
    "event": CatalogEventORM,
    "notice": CatalogNoticeORM,
}


def _entity_cls(kind: EntityKind) -> type[Entity]:
    """Resolve a catalogue entity kind to its ORM class."""
    try:
        return _ENTITY_CLASSES[kind]
    except KeyError as exc:  # pragma: no cover - guarded by route dispatch
        raise LookupError(f"unknown catalogue entity kind: {kind}") from exc


class CatalogueValidationError(ValueError):
    """Input violates an authored catalogue invariant."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def normalize_name(value: str) -> str:
    return " ".join(value.casefold().split())


def _as_utc(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _validate_geojson(geometry: dict[str, Any]) -> None:
    if geometry.get("type") not in {"Polygon", "MultiPolygon"}:
        raise CatalogueValidationError("geofence geometry must be a GeoJSON Polygon or MultiPolygon")
    coordinates = geometry.get("coordinates")
    if not isinstance(coordinates, list) or not coordinates:
        raise CatalogueValidationError("geofence geometry must contain coordinates")


def _ring_contains(point: tuple[float, float], ring: list[list[float]]) -> bool:
    x, y = point
    inside = False
    for index, current in enumerate(ring):
        previous = ring[index - 1]
        x1, y1 = float(previous[0]), float(previous[1])
        x2, y2 = float(current[0]), float(current[1])
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def _point_in_geometry(location: dict[str, Any], geometry: dict[str, Any]) -> bool:
    if location.get("type") != "Point" or not isinstance(location.get("coordinates"), list):
        raise CatalogueValidationError("location must be a GeoJSON Point")
    coords = location["coordinates"]
    if len(coords) != 2 or not all(isinstance(value, (int, float)) for value in coords):
        raise CatalogueValidationError("location Point must contain longitude and latitude")
    point = (float(coords[0]), float(coords[1]))
    polygons = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
    return any(polygon and _ring_contains(point, polygon[0]) for polygon in polygons)


def _validate_fields(data: dict[str, Any], *, kind: EntityKind) -> None:
    is_event = kind == "event"
    is_notice = kind == "notice"
    allowed_categories = set(POI_CATEGORY_SLUGS)
    if is_event:
        allowed_categories |= {"event"}
    if is_notice:
        allowed_categories |= {"notice"}
    category = data.get("category_slug")
    if is_notice and category is None:
        category = "notice"
    if category not in allowed_categories:
        raise CatalogueValidationError("category_slug is not in the approved vocabulary")
    if data.get("location_precision", "exact") not in PRECISION:
        raise CatalogueValidationError("location_precision is not in the approved vocabulary")
    if data.get("provenance", "operator") not in PROVENANCE:
        raise CatalogueValidationError("provenance is not in the approved vocabulary")
    if data.get("is_sensitive") and data.get("location_precision", "exact") == "exact":
        raise CatalogueValidationError("sensitive entries require approximate, area, or withheld location precision")
    if data.get("safety_radius_m") is not None and float(data["safety_radius_m"]) < 0:
        raise CatalogueValidationError("safety_radius_m cannot be negative")
    unknown_tags = set(data.get("tags", [])) - set(TAGS)
    unknown_species = set(data.get("species_slugs", [])) - set(SPECIES_SLUGS)
    if unknown_tags or unknown_species:
        raise CatalogueValidationError("tags or species_slugs contain values outside the approved vocabulary")
    if is_notice:
        urgency = data.get("urgency", "info")
        if urgency not in NOTICE_URGENCIES:
            raise CatalogueValidationError("urgency must be one of: info, warning, danger")
    if is_event:
        starts_at, ends_at = _as_utc(data.get("starts_at")), _as_utc(data.get("ends_at"))
        if starts_at is None or ends_at is None or starts_at >= ends_at:
            raise CatalogueValidationError("event ends_at must be after starts_at")


class CatalogueService:
    def __init__(self, session: AsyncSession, company_id: str, actor_id: str) -> None:
        self.session = session
        self.company_id = company_id
        self.actor_id = actor_id

    async def _audit(self, entity_type: str, entity_id: str, action: str, detail: dict | None = None) -> None:
        self.session.add(CatalogAuditORM(
            id=uuid.uuid4().hex, company_id=self.company_id, entity_type=entity_type,
            entity_id=entity_id, action=action, actor_id=self.actor_id, detail=detail or {},
        ))

    async def _revision(self, entity_type: str, entity: Entity, action: str) -> None:
        sequence = (await self.session.scalar(
            select(func.coalesce(func.max(CatalogRevisionORM.sequence), 0)).where(
                CatalogRevisionORM.entity_type == entity_type, CatalogRevisionORM.entity_id == entity.id
            )
        ) or 0) + 1
        entity_snapshot = {column.name: copy.deepcopy(getattr(entity, column.name)) for column in entity.__table__.columns}
        links = (await self.session.execute(
            select(CatalogMediaLinkORM, MediaObjectORM)
            .join(MediaObjectORM, MediaObjectORM.id == CatalogMediaLinkORM.media_object_id)
            .where(CatalogMediaLinkORM.company_id == self.company_id, CatalogMediaLinkORM.entity_type == entity_type, CatalogMediaLinkORM.entity_id == entity.id)
            .order_by(CatalogMediaLinkORM.sort_order, CatalogMediaLinkORM.id)
        )).all()
        snapshot = json.loads(json.dumps(
            {"entity": entity_snapshot, "media_links": [
                {"id": link.id, "media_id": media.id, "source_media_asset_id": media.source_media_asset_id,
                 "is_primary": link.is_primary, "sort_order": link.sort_order, "focal_point": link.focal_point,
                 "crop": link.crop, "alt_text": link.alt_text, "caption": link.caption}
                for link, media in links
            ]},
            default=lambda value: value.isoformat() if isinstance(value, datetime) else str(value),
        ))
        self.session.add(CatalogRevisionORM(
            id=uuid.uuid4().hex, company_id=self.company_id, entity_type=entity_type,
            entity_id=entity.id, sequence=sequence, action=action, snapshot=snapshot, created_by=self.actor_id,
        ))

    async def create_park(self, name: str, slug: str, country: str | None = None) -> ParkORM:
        park = ParkORM(id=uuid.uuid4().hex, company_id=self.company_id, name=name, slug=slug, country=country)
        self.session.add(park)
        await self._audit("park", park.id, "created")
        await self.session.commit()
        return park

    async def add_geofence(self, park_id: str, geometry: dict[str, Any]) -> ParkGeofenceVersionORM:
        _validate_geojson(geometry)
        park = await self.session.get(ParkORM, park_id)
        if park is None or park.company_id != self.company_id:
            raise LookupError("park not found")
        version = (await self.session.scalar(select(func.coalesce(func.max(ParkGeofenceVersionORM.version), 0)).where(ParkGeofenceVersionORM.park_id == park_id)) or 0) + 1
        row = ParkGeofenceVersionORM(id=uuid.uuid4().hex, company_id=self.company_id, park_id=park_id, version=version, geometry=geometry, created_by=self.actor_id)
        self.session.add(row)
        await self._audit("geofence", row.id, "created", {"park_id": park_id, "version": version})
        await self.session.commit()
        return row

    async def create(self, entity_type: EntityKind, data: dict[str, Any]) -> Entity:
        _validate_fields(data, kind=entity_type)
        await self._validate_location(data)
        await self._reject_duplicate(entity_type, data)
        entity = _entity_cls(entity_type)(
            id=uuid.uuid4().hex, company_id=self.company_id, created_by=self.actor_id,
            normalized_name=normalize_name(data["name"]), **data,
        )
        self.session.add(entity)
        await self.session.flush()
        await self._revision(entity_type, entity, "created")
        await self._audit(entity_type, entity.id, "created")
        await self.session.commit()
        return entity

    async def update_draft(self, entity_type: EntityKind, entity_id: str, data: dict[str, Any]) -> Entity:
        entity = await self.get(entity_type, entity_id)
        if entity.status not in {"draft", "rejected"}:
            raise CatalogueValidationError("only draft or rejected catalogue entries may be edited")
        proposed = {column.name: getattr(entity, column.name) for column in entity.__table__.columns}
        proposed.update(data)
        _validate_fields(proposed, kind=entity_type)
        await self._validate_location(proposed)
        if "name" in data:
            data["normalized_name"] = normalize_name(str(data["name"]))
        for key, value in data.items():
            setattr(entity, key, value)
        entity.status = "draft"
        await self._revision(entity_type, entity, "edited")
        await self._audit(entity_type, entity.id, "edited")
        await self.session.commit()
        return entity

    async def transition(self, entity_type: EntityKind, entity_id: str, action: str, schedule_for: datetime | None = None) -> Entity:
        entity = await self.get(entity_type, entity_id)
        transitions = {
            "revise": ({"published"}, "draft"),
            "submit": ({"draft", "rejected"}, "pending"),
            "approve": ({"pending"}, "approved"),
            "reject": ({"pending"}, "rejected"),
            "publish": ({"approved"}, "published"),
            "archive": ({"published", "approved", "rejected"}, "archived"),
        }
        if action not in transitions:
            raise CatalogueValidationError("unknown catalogue workflow action")
        sources, target = transitions[action]
        if entity.status not in sources:
            raise CatalogueValidationError(f"cannot {action} an entry in {entity.status} state")
        if action == "revise":
            # A new mutable draft is required before media/content can change;
            # the already-published revision remains immutable in the audit log.
            entity.published_at = None
        if action == "publish" and schedule_for is not None and _as_utc(schedule_for) > _utcnow():
            entity.scheduled_for = _as_utc(schedule_for)
            target = "scheduled"
        elif action == "publish":
            entity.published_at, entity.scheduled_for = _utcnow(), None
        elif action == "archive":
            entity.archived_at = _utcnow()
        entity.status = target
        await self._revision(entity_type, entity, action)
        await self._audit(entity_type, entity.id, action, {"scheduled_for": entity.scheduled_for.isoformat() if entity.scheduled_for else None})
        await self.session.commit()
        return entity

    async def publish_due(self) -> int:
        now = _utcnow()
        count = 0
        for kind, cls in (("poi", CatalogPoiORM), ("event", CatalogEventORM), ("notice", CatalogNoticeORM)):
            rows = (await self.session.execute(select(cls).where(cls.company_id == self.company_id, cls.status == "scheduled", cls.scheduled_for <= now))).scalars()
            for entity in rows:
                entity.status, entity.published_at, entity.scheduled_for = "published", now, None
                await self._revision(kind, entity, "published")
                await self._audit(kind, entity.id, "published")
                count += 1
        # Auto-archive published notices whose optional expiry has passed so
        # expired safety alerts stop reaching clients without a manual action.
        expired = (await self.session.execute(
            select(CatalogNoticeORM).where(
                CatalogNoticeORM.company_id == self.company_id,
                CatalogNoticeORM.status == "published",
                CatalogNoticeORM.expires_at.isnot(None),
                CatalogNoticeORM.expires_at <= now,
            )
        )).scalars()
        for entity in expired:
            entity.status, entity.archived_at = "archived", now
            await self._revision("notice", entity, "archive")
            await self._audit("notice", entity.id, "archive", {"expired": True})
            count += 1
        await self.session.commit()
        return count

    async def get(self, entity_type: EntityKind, entity_id: str) -> Entity:
        entity = await self.session.get(_entity_cls(entity_type), entity_id)
        if entity is None or entity.company_id != self.company_id:
            raise LookupError("catalogue entry not found")
        return entity

    async def list(self, entity_type: EntityKind, *, status: str | None, park_id: str | None, limit: int, offset: int) -> tuple[list[Entity], int]:
        cls = _entity_cls(entity_type)
        clauses = [cls.company_id == self.company_id]
        if status:
            clauses.append(cls.status == status)
        if park_id:
            clauses.append(cls.park_id == park_id)
        rows = (await self.session.execute(select(cls).where(*clauses).order_by(cls.updated_at.desc()).limit(limit).offset(offset))).scalars().all()
        total = await self.session.scalar(select(func.count()).select_from(cls).where(*clauses)) or 0
        return rows, total

    async def attach_media(self, entity_type: EntityKind, entity_id: str, media_id: str, *, primary: bool, sort_order: int, focal_point: dict | None, crop: dict | None, alt_text: str | None, caption: str | None) -> CatalogMediaLinkORM:
        entity = await self.get(entity_type, entity_id)
        if entity.status not in {"draft", "rejected"}:
            raise CatalogueValidationError("media links may only change on a draft or rejected entry")
        media = await self.session.get(MediaObjectORM, media_id)
        if media is None or media.company_id != self.company_id or media.moderation_status != "approved":
            raise CatalogueValidationError("only approved tenant media may be linked")
        rendition_exists = await self.session.scalar(
            select(MediaRenditionORM.id).where(MediaRenditionORM.media_object_id == media_id).limit(1)
        )
        if rendition_exists is None:
            raise CatalogueValidationError("catalogue media requires at least one retrievable rendition")
        if primary:
            await self.session.execute(update(CatalogMediaLinkORM).where(CatalogMediaLinkORM.company_id == self.company_id, CatalogMediaLinkORM.entity_type == entity_type, CatalogMediaLinkORM.entity_id == entity_id).values(is_primary=False))
        row = CatalogMediaLinkORM(id=uuid.uuid4().hex, company_id=self.company_id, entity_type=entity_type, entity_id=entity_id, media_object_id=media_id, is_primary=primary, sort_order=sort_order, focal_point=focal_point, crop=crop, alt_text=alt_text, caption=caption)
        self.session.add(row)
        await self.session.flush()
        await self._revision(entity_type, entity, "media_linked")
        await self._audit(entity_type, entity_id, "media_linked", {"media_id": media_id, "primary": primary})
        await self.session.commit()
        return row

    async def reorder_media(self, entity_type: EntityKind, entity_id: str, links: list[dict[str, Any]]) -> None:
        entity = await self.get(entity_type, entity_id)
        if entity.status not in {"draft", "rejected"}:
            raise CatalogueValidationError("media links may only change on a draft or rejected entry")
        ids = [item["id"] for item in links]
        rows = (await self.session.execute(select(CatalogMediaLinkORM).where(CatalogMediaLinkORM.company_id == self.company_id, CatalogMediaLinkORM.entity_type == entity_type, CatalogMediaLinkORM.entity_id == entity_id, CatalogMediaLinkORM.id.in_(ids)))).scalars().all()
        if len(rows) != len(set(ids)) or len(set(ids)) != len(ids):
            raise CatalogueValidationError("media reorder must name each owned link once")
        by_id = {row.id: row for row in rows}
        for item in links:
            by_id[item["id"]].sort_order = int(item["sort_order"])
        await self._revision(entity_type, entity, "media_reordered")
        await self._audit(entity_type, entity_id, "media_reordered")
        await self.session.commit()

    async def _validate_location(self, data: dict[str, Any]) -> None:
        geofence_id, location = data.get("geofence_version_id"), data.get("location")
        if not geofence_id or location is None:
            return
        geofence = await self.session.get(ParkGeofenceVersionORM, geofence_id)
        if geofence is None or geofence.company_id != self.company_id or geofence.park_id != data.get("park_id"):
            raise CatalogueValidationError("geofence must belong to the selected tenant park")
        if not _point_in_geometry(location, geofence.geometry):
            raise CatalogueValidationError("location must be inside its selected park geofence")

    async def _reject_duplicate(self, entity_type: EntityKind, data: dict[str, Any]) -> None:
        cls = _entity_cls(entity_type)
        duplicate = await self.session.scalar(select(cls.id).where(cls.company_id == self.company_id, cls.park_id == data.get("park_id"), cls.normalized_name == normalize_name(data["name"]), cls.status != "archived").limit(1))
        if duplicate:
            raise CatalogueValidationError("a non-archived entry with this name already exists in the park")


def media_checksum(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def safe_media_metadata(media: MediaObjectORM, link: CatalogMediaLinkORM, renditions: list[MediaRenditionORM]) -> dict[str, Any]:
    """Public metadata exposes only the authorized rendition route references."""
    return {
        "id": media.id, "source": media.source, "creator": media.creator, "license": media.license,
        "credit": media.credit, "alt_text": link.alt_text, "caption": link.caption,
        "focal_point": link.focal_point, "crop": link.crop, "is_primary": link.is_primary,
        "sort_order": link.sort_order,
        "renditions": [
            {"id": item.id, "kind": item.kind, "width": item.width, "height": item.height,
             "url": f"/api/catalogue/media/renditions/{item.id}"}
            for item in renditions
        ],
    }
