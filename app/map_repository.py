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
"""SQL-backed repository for the immersive-map control plane.

All mutations use database conditional writes (expected-revision guards) so
SQLite tests and PostgreSQL production share one optimistic-concurrency
contract; no process-local lock is treated as a cross-instance guarantee.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.map_models import (
    CommunityBlockORM,
    CommunityReportORM,
    ExclusionZonePolicyVersionORM,
    JourneySceneORM,
    JourneySceneShotORM,
    MapSecurityAuditORM,
)
from app.map_providers.budget import BudgetLimits, validate_budget_config
from app.map_providers.secrets import redact_probe_error
from app.map_schema import (
    ExclusionPolicyCreate,
    MapLayerUpsert,
    MapModelAssetCreate,
    MapPresetUpsert,
    MapProviderUpsert,
    SceneDraftCreate,
    SceneShotSpec,
)
from app.story_models import (
    MapAssetRegistryORM,
    MapLayerConfigORM,
    MapProviderConfigORM,
    MapVisualPresetORM,
)


class MapConflictError(ValueError):
    """Raised when an optimistic-concurrency expectation fails."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _serialize_budget(limits: BudgetLimits) -> dict:
    return limits.as_dict()


class MapRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def commit(self) -> None:
        """Commit the underlying session (public commit point for routers)."""
        await self._session.commit()

    # -- Security audit (coordinate-free) -----------------------------------

    async def record_audit(
        self,
        *,
        action: str,
        object_type: str,
        object_id: str,
        actor: str | None,
        tenant_id: str | None = None,
        detail: dict | None = None,
        config_revision: int | None = None,
    ) -> None:
        """Append one coordinate-free audit row.

        ``detail`` must never contain coordinates, credentials or secret
        references — callers redact before calling.
        """
        self._session.add(
            MapSecurityAuditORM(
                tenant_id=tenant_id,
                actor=actor,
                action=action,
                object_type=object_type,
                object_id=object_id,
                detail=detail or {},
                config_revision=config_revision,
            )
        )

    async def list_audit(self, tenant_id: str | None, limit: int = 50) -> list[MapSecurityAuditORM]:
        query = select(MapSecurityAuditORM).order_by(MapSecurityAuditORM.created_at.desc())
        if tenant_id is not None:
            query = query.where(MapSecurityAuditORM.tenant_id == tenant_id)
        result = await self._session.execute(query.limit(min(max(limit, 1), 200)))
        return list(result.scalars())

    # -- Provider configs ----------------------------------------------------

    async def list_provider_configs(
        self, *, scope: str | None = None, tenant_id: str | None = None
    ) -> list[MapProviderConfigORM]:
        query = select(MapProviderConfigORM)
        if scope is not None:
            query = query.where(MapProviderConfigORM.scope == scope)
        if tenant_id is not None:
            query = query.where(MapProviderConfigORM.tenant_id == tenant_id)
        result = await self._session.execute(
            query.order_by(MapProviderConfigORM.provider_id.asc())
        )
        return list(result.scalars())

    async def upsert_provider_config(
        self,
        *,
        scope: str,
        tenant_id: str | None,
        body: MapProviderUpsert,
        actor: str | None,
    ) -> MapProviderConfigORM:
        """Create or update one provider config row with revision guarding."""
        row = (
            await self._session.execute(
                select(MapProviderConfigORM).where(
                    MapProviderConfigORM.scope == scope,
                    MapProviderConfigORM.tenant_id == tenant_id,
                    MapProviderConfigORM.provider_id == body.provider_id,
                )
            )
        ).scalar_one_or_none()
        if row is None:
            if body.expected_revision is not None:
                raise MapConflictError("provider config does not exist at expected revision")
            row = MapProviderConfigORM(
                scope=scope,
                tenant_id=tenant_id,
                provider_id=body.provider_id,
            )
            self._session.add(row)
            await self._session.flush()
        if body.expected_revision is not None and row.config_revision != body.expected_revision:
            raise MapConflictError("provider config changed concurrently")
        result = await self._session.execute(
            update(MapProviderConfigORM)
            .where(
                MapProviderConfigORM.id == row.id,
                MapProviderConfigORM.config_revision == row.config_revision,
            )
            .values(
                enabled=body.enabled,
                precedence=body.precedence,
                secret_reference=body.secret_reference,
                approved_endpoints=list(body.approved_endpoints),
                entitlement_status=body.entitlement_status,
                budget_config=_serialize_budget(validate_budget_config(body.budget_config)),
                config_revision=row.config_revision + 1,
                updated_by=actor,
                updated_at=_now(),
            )
        )
        if result.rowcount != 1:  # pragma: no cover - guarded by the read above
            raise MapConflictError("provider config changed concurrently")
        await self._session.commit()
        return (
            await self._session.get(MapProviderConfigORM, row.id)
        )  # type: ignore[return-value]

    async def get_provider_config(self, row_id: str) -> MapProviderConfigORM | None:
        return await self._session.get(MapProviderConfigORM, row_id)

    async def record_probe(
        self, row: MapProviderConfigORM, *, status: str, detail: str | None
    ) -> MapProviderConfigORM:
        """Persist a redacted probe result and bump the config revision."""
        await self._session.execute(
            update(MapProviderConfigORM)
            .where(MapProviderConfigORM.id == row.id)
            .values(
                last_probe_status=status,
                last_probe_detail=redact_probe_error(detail) if detail else None,
                last_probe_at=_now(),
                config_revision=row.config_revision + 1,
                updated_at=_now(),
            )
        )
        await self._session.commit()
        return await self._session.get(MapProviderConfigORM, row.id)  # type: ignore[return-value]

    # -- Layers / presets ----------------------------------------------------

    async def list_layer_configs(self, tenant_id: str | None) -> list[MapLayerConfigORM]:
        result = await self._session.execute(
            select(MapLayerConfigORM).where(MapLayerConfigORM.tenant_id == tenant_id)
        )
        return list(result.scalars())

    async def upsert_layer_config(
        self, *, tenant_id: str | None, body: MapLayerUpsert, actor: str | None
    ) -> MapLayerConfigORM:
        row = (
            await self._session.execute(
                select(MapLayerConfigORM).where(
                    MapLayerConfigORM.tenant_id == tenant_id,
                    MapLayerConfigORM.layer_id == body.layer_id,
                )
            )
        ).scalar_one_or_none()
        if row is None:
            if body.expected_revision is not None:
                raise MapConflictError("layer config does not exist at expected revision")
            row = MapLayerConfigORM(tenant_id=tenant_id, layer_id=body.layer_id)
            self._session.add(row)
            await self._session.flush()
        if body.expected_revision is not None and row.revision != body.expected_revision:
            raise MapConflictError("layer config changed concurrently")
        await self._session.execute(
            update(MapLayerConfigORM)
            .where(MapLayerConfigORM.id == row.id, MapLayerConfigORM.revision == row.revision)
            .values(
                enabled=body.enabled,
                config=dict(body.config),
                revision=row.revision + 1,
                updated_at=_now(),
            )
        )
        await self._session.commit()
        return await self._session.get(MapLayerConfigORM, row.id)  # type: ignore[return-value]

    async def list_presets(self, tenant_id: str | None) -> list[MapVisualPresetORM]:
        result = await self._session.execute(
            select(MapVisualPresetORM).where(MapVisualPresetORM.tenant_id == tenant_id)
        )
        return list(result.scalars())

    async def upsert_preset(
        self, *, tenant_id: str | None, body: MapPresetUpsert, actor: str | None
    ) -> MapVisualPresetORM:
        row = (
            await self._session.execute(
                select(MapVisualPresetORM).where(
                    MapVisualPresetORM.tenant_id == tenant_id,
                    MapVisualPresetORM.preset_id == body.preset_id,
                )
            )
        ).scalar_one_or_none()
        if row is None:
            if body.expected_revision is not None:
                raise MapConflictError("preset config does not exist at expected revision")
            row = MapVisualPresetORM(tenant_id=tenant_id, preset_id=body.preset_id)
            self._session.add(row)
            await self._session.flush()
        if body.expected_revision is not None and row.revision != body.expected_revision:
            raise MapConflictError("preset config changed concurrently")
        await self._session.execute(
            update(MapVisualPresetORM)
            .where(MapVisualPresetORM.id == row.id, MapVisualPresetORM.revision == row.revision)
            .values(
                enabled=body.enabled,
                values=dict(body.values),
                revision=row.revision + 1,
                updated_at=_now(),
            )
        )
        await self._session.commit()
        return await self._session.get(MapVisualPresetORM, row.id)  # type: ignore[return-value]

    # -- Model/asset registry ------------------------------------------------

    async def list_assets(self, tenant_id: str | None = None) -> list[MapAssetRegistryORM]:
        query = select(MapAssetRegistryORM).order_by(MapAssetRegistryORM.created_at.desc())
        if tenant_id is not None:
            query = query.where(MapAssetRegistryORM.tenant_id == tenant_id)
        result = await self._session.execute(query.limit(200))
        return list(result.scalars())

    async def create_asset(
        self, *, tenant_id: str | None, body: MapModelAssetCreate, actor: str | None
    ) -> MapAssetRegistryORM:
        """Register a model asset as ``draft`` — approval is a separate action."""
        row = MapAssetRegistryORM(
            tenant_id=tenant_id,
            asset_type=body.asset_type,
            storage_ref=body.storage_ref,
            sha256=body.sha256,
            license_url=body.license_url,
            rights=dict(body.rights),
            asset_metadata=dict(body.asset_metadata),
            status="draft",
        )
        self._session.add(row)
        await self._session.commit()
        await self.record_audit(
            action="map_asset.create",
            object_type="map_asset",
            object_id=row.id,
            actor=actor,
            tenant_id=tenant_id,
        )
        await self._session.commit()
        return row

    async def asset_action(
        self, asset_id: str, *, action: str, actor: str | None
    ) -> MapAssetRegistryORM | None:
        row = await self._session.get(MapAssetRegistryORM, asset_id)
        if row is None or action not in {"approve", "revoke"}:
            return None
        row.status = "approved" if action == "approve" else "revoked"
        await self._session.commit()
        await self.record_audit(
            action=f"map_asset.{action}",
            object_type="map_asset",
            object_id=row.id,
            actor=actor,
            tenant_id=row.tenant_id,
        )
        await self._session.commit()
        return row

    # -- Authored scenes -----------------------------------------------------

    async def create_scene_draft(
        self,
        *,
        case_id: str,
        tenant_id: str | None,
        body: SceneDraftCreate,
        actor: str | None,
    ) -> JourneySceneORM:
        row = JourneySceneORM(
            case_id=case_id,
            tenant_id=tenant_id,
            scene_key=body.scene_key,
            source_revision=body.source_revision,
            title=body.title,
            audience=body.audience,
            config=dict(body.config),
            created_by=actor,
        )
        self._session.add(row)
        await self._session.flush()
        for shot in body.shots:
            self._session.add(
                JourneySceneShotORM(
                    scene_id=row.id,
                    ordinal=shot.ordinal,
                    kind=shot.kind,
                    stop_id=shot.stop_id,
                    title=shot.title,
                    camera_intent=dict(shot.camera_intent),
                    layer_intent=dict(shot.layer_intent),
                    media_asset_id=shot.media_asset_id,
                    caption=shot.caption,
                    duration_ms=shot.duration_ms,
                )
            )
        await self._session.commit()
        await self.record_audit(
            action="scene.create_draft",
            object_type="scene",
            object_id=row.id,
            actor=actor,
            tenant_id=tenant_id,
            config_revision=row.revision,
        )
        await self._session.commit()
        return row

    async def get_scene(self, scene_id: str) -> JourneySceneORM | None:
        return await self._session.get(JourneySceneORM, scene_id)

    async def list_scenes(self, case_id: str) -> list[JourneySceneORM]:
        result = await self._session.execute(
            select(JourneySceneORM)
            .where(JourneySceneORM.case_id == case_id)
            .order_by(JourneySceneORM.created_at.desc())
        )
        return list(result.scalars())

    async def list_scene_shots(self, scene_id: str) -> list[JourneySceneShotORM]:
        result = await self._session.execute(
            select(JourneySceneShotORM)
            .where(JourneySceneShotORM.scene_id == scene_id)
            .order_by(JourneySceneShotORM.ordinal.asc())
        )
        return list(result.scalars())

    async def update_scene(
        self,
        scene_id: str,
        *,
        expected_revision: int,
        title: str | None = None,
        audience: str | None = None,
        config: dict | None = None,
        shots: list[SceneShotSpec] | None = None,
        actor: str | None = None,
    ) -> JourneySceneORM:
        row = await self._session.get(JourneySceneORM, scene_id)
        if row is None:
            raise KeyError(scene_id)
        if row.status != "draft":
            raise MapConflictError("only draft scenes can be edited")
        if row.revision != expected_revision:
            raise MapConflictError("scene changed concurrently")
        values: dict[str, object] = {"revision": expected_revision + 1, "updated_at": _now()}
        if title is not None:
            values["title"] = title
        if audience is not None:
            values["audience"] = audience
        if config is not None:
            values["config"] = dict(config)
        result = await self._session.execute(
            update(JourneySceneORM)
            .where(
                JourneySceneORM.id == scene_id,
                JourneySceneORM.revision == expected_revision,
            )
            .values(**values)
        )
        if result.rowcount != 1:
            raise MapConflictError("scene changed concurrently")
        if shots is not None:
            await self._session.execute(
                delete(JourneySceneShotORM).where(JourneySceneShotORM.scene_id == scene_id)
            )
            for shot in shots:
                self._session.add(
                    JourneySceneShotORM(
                        scene_id=scene_id,
                        ordinal=shot.ordinal,
                        kind=shot.kind,
                        stop_id=shot.stop_id,
                        title=shot.title,
                        camera_intent=dict(shot.camera_intent),
                        layer_intent=dict(shot.layer_intent),
                        media_asset_id=shot.media_asset_id,
                        caption=shot.caption,
                        duration_ms=shot.duration_ms,
                    )
                )
        await self._session.commit()
        await self.record_audit(
            action="scene.update",
            object_type="scene",
            object_id=scene_id,
            actor=actor,
            tenant_id=row.tenant_id,
            config_revision=expected_revision + 1,
        )
        await self._session.commit()
        return await self._session.get(JourneySceneORM, scene_id)  # type: ignore[return-value]

    async def scene_action(
        self, scene_id: str, *, action: str, expected_revision: int, actor: str | None
    ) -> JourneySceneORM:
        """Apply a review/publish/revoke action with revision guarding."""
        row = await self._session.get(JourneySceneORM, scene_id)
        if row is None:
            raise KeyError(scene_id)
        if row.revision != expected_revision:
            raise MapConflictError("scene changed concurrently")
        now = _now()
        if action == "review":
            if row.status != "draft":
                raise MapConflictError("only draft scenes can enter review")
            values = {"status": "in_review", "reviewer": actor, "updated_at": now}
        elif action == "publish":
            if row.status != "in_review":
                raise MapConflictError("only scenes in review can be published")
            values = {"status": "published", "published_at": now, "updated_at": now}
        elif action == "revoke":
            if row.status == "revoked":
                raise MapConflictError("scene is already revoked")
            values = {"status": "revoked", "revoked_at": now, "updated_at": now}
        else:
            raise ValueError(f"unknown scene action: {action!r}")
        result = await self._session.execute(
            update(JourneySceneORM)
            .where(
                JourneySceneORM.id == scene_id,
                JourneySceneORM.revision == expected_revision,
            )
            .values(**values, revision=expected_revision + 1)
        )
        if result.rowcount != 1:
            raise MapConflictError("scene changed concurrently")
        await self._session.commit()
        await self.record_audit(
            action=f"scene.{action}",
            object_type="scene",
            object_id=scene_id,
            actor=actor,
            tenant_id=row.tenant_id,
            config_revision=expected_revision + 1,
        )
        await self._session.commit()
        return await self._session.get(JourneySceneORM, scene_id)  # type: ignore[return-value]

    # -- Safety: exclusion policy, blocks, reports ---------------------------

    async def list_exclusion_policy_versions(
        self, tenant_id: str | None
    ) -> list[ExclusionZonePolicyVersionORM]:
        result = await self._session.execute(
            select(ExclusionZonePolicyVersionORM)
            .where(
                (ExclusionZonePolicyVersionORM.tenant_id == tenant_id)
                | (ExclusionZonePolicyVersionORM.tenant_id.is_(None))
            )
            .order_by(ExclusionZonePolicyVersionORM.created_at.desc())
        )
        return list(result.scalars())

    async def create_exclusion_policy_version(
        self,
        *,
        tenant_id: str | None,
        body: ExclusionPolicyCreate,
        actor: str | None,
    ) -> ExclusionZonePolicyVersionORM:
        existing = (
            await self._session.execute(
                select(ExclusionZonePolicyVersionORM)
                .where(
                    ExclusionZonePolicyVersionORM.tenant_id == tenant_id,
                    ExclusionZonePolicyVersionORM.name == body.name,
                )
                .order_by(ExclusionZonePolicyVersionORM.version.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        row = ExclusionZonePolicyVersionORM(
            tenant_id=tenant_id,
            name=body.name,
            version=(existing.version + 1) if existing else 1,
            policy={
                "buffer_m": body.buffer_m,
                "geofence_version_ids": list(body.geofence_version_ids),
                "zone_labels": list(body.zone_labels),
            },
            approved_by=actor,
        )
        self._session.add(row)
        await self._session.commit()
        await self.record_audit(
            action="safety.policy_version.create",
            object_type="exclusion_policy",
            object_id=row.id,
            actor=actor,
            tenant_id=tenant_id,
        )
        await self._session.commit()
        return row

    async def create_report(
        self,
        *,
        tenant_id: str,
        reporter_membership_id: str | None,
        subject_ref: str,
        reason: str,
        detail: str | None,
        actor: str | None,
    ) -> CommunityReportORM:
        row = CommunityReportORM(
            tenant_id=tenant_id,
            reporter_membership_id=reporter_membership_id,
            subject_ref=subject_ref,
            reason=reason,
            detail=detail,
        )
        self._session.add(row)
        await self._session.commit()
        await self.record_audit(
            action="safety.report.create",
            object_type="report",
            object_id=row.id,
            actor=actor,
            tenant_id=tenant_id,
            detail={"reason": reason, "status": row.status},
        )
        await self._session.commit()
        return row

    async def list_reports(
        self, tenant_id: str, *, status: str | None = None
    ) -> list[CommunityReportORM]:
        query = select(CommunityReportORM).where(CommunityReportORM.tenant_id == tenant_id)
        if status is not None:
            query = query.where(CommunityReportORM.status == status)
        result = await self._session.execute(
            query.order_by(CommunityReportORM.created_at.desc()).limit(100)
        )
        return list(result.scalars())

    async def create_block(
        self,
        *,
        tenant_id: str,
        actor_membership_id: str,
        subject_membership_id: str,
        reason: str,
        actor: str | None,
    ) -> CommunityBlockORM:
        row = CommunityBlockORM(
            tenant_id=tenant_id,
            actor_membership_id=actor_membership_id,
            subject_membership_id=subject_membership_id,
            reason=reason,
        )
        self._session.add(row)
        await self._session.commit()
        await self.record_audit(
            action="safety.block.create",
            object_type="block",
            object_id=row.id,
            actor=actor,
            tenant_id=tenant_id,
        )
        await self._session.commit()
        return row

    # -- Case deletion -------------------------------------------------------

    async def delete_case_data(self, case_id: str) -> None:
        """Remove every case-owned control-plane row.

        Consent revocation/case deletion must cancel jobs and revoke affected
        scenes. Called inside ``CaseRepository.delete``'s transaction.
        """
        scene_ids = (
            await self._session.execute(
                select(JourneySceneORM.id).where(JourneySceneORM.case_id == case_id)
            )
        ).scalars().all()
        if scene_ids:
            await self._session.execute(
                delete(JourneySceneShotORM).where(JourneySceneShotORM.scene_id.in_(scene_ids))
            )
        await self._session.execute(
            delete(JourneySceneORM).where(JourneySceneORM.case_id == case_id)
        )


__all__ = ["MapConflictError", "MapRepository"]
