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
"""CRUD repository for the Platform Admin / multi-company catalogue.

``AdminRepository`` mirrors ``CaseRepository``'s shape — it takes an
``AsyncSession`` in ``__init__`` and each method commits independently with
``await self._session.commit()``. The difference is the ORM pattern: where
``CaseRepository`` round-trips a single ``SafariCase`` through a JSON
``payload`` column, admin entities use explicit mapped columns (see
``app/admin_models.py``), so every method reads/writes real columns via
``select()`` / ``scalar_one_or_none()`` rather than deserialising a blob.

``create`` methods generate a UUID4 hex id. ``update`` methods accept a
partial dict and only set the provided fields. ``delete`` is a soft delete
(``is_active = False``) for packages, lodges, and discounts, but a hard
delete for checklist definitions (small rows, never referenced by cases).
"""

from __future__ import annotations

import uuid

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin_models import (
    CampfirePromptDefinitionORM,
    ChecklistDefinitionORM,
    CompanyFaqORM,
    CompanyORM,
    DiscountORM,
    EscalationAgentORM,
    LodgeAvailabilityORM,
    LodgeORM,
    MediaAssetORM,
    PackageItineraryDayORM,
    PackageLodgeORM,
    PackageTransportORM,
    PointOfInterestORM,
    RuntimeSettingsORM,
    TenantControlsORM,
    TourPackageORM,
    TransportLegORM,
)
from app.state_schema import (  # noqa: F401  -- re-exported for symmetry with db.py / admin_models.py
    Base,
    CaseEventORM,
    CaseORM,
)


class AdminRepository:
    """CRUD for the admin catalogue entities, backed by SQLAlchemy async."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # -- companies ----------------------------------------------------------

    async def create_company(
        self,
        name: str,
        slug: str,
        brand_color: str | None = None,
        logo_artifact_id: str | None = None,
        support_email: str | None = None,
        sender_email: str | None = None,
        booking_url: str | None = None,
    ) -> CompanyORM:
        """Insert a brand-new company row with a generated UUID4 hex id."""
        row = CompanyORM(
            id=uuid.uuid4().hex,
            name=name,
            slug=slug,
            brand_color=brand_color,
            logo_artifact_id=logo_artifact_id,
            support_email=support_email,
            sender_email=sender_email,
            booking_url=booking_url,
        )
        self._session.add(row)
        await self._session.commit()
        return row

    async def get_company(self, company_id: str) -> CompanyORM | None:
        """Load a company by id, or None if it does not exist."""
        result = await self._session.execute(
            select(CompanyORM).where(CompanyORM.id == company_id)
        )
        return result.scalar_one_or_none()

    async def get_company_by_slug(self, slug: str) -> CompanyORM | None:
        """Load a company by its unique slug, or None if it does not exist."""
        result = await self._session.execute(
            select(CompanyORM).where(CompanyORM.slug == slug)
        )
        return result.scalar_one_or_none()

    async def update_company(self, company_id: str, **data: object) -> CompanyORM:
        """Partial update — only the provided fields are set. Raises if missing."""
        result = await self._session.execute(
            select(CompanyORM).where(CompanyORM.id == company_id)
        )
        row = result.scalar_one_or_none()
        if row is None:
            raise ValueError(f"company {company_id} does not exist")
        for key, value in data.items():
            setattr(row, key, value)
        await self._session.commit()
        return row

    async def list_companies(self, active_only: bool = True) -> list[CompanyORM]:
        """List companies, newest first; optionally limited to active rows."""
        query = select(CompanyORM).order_by(CompanyORM.created_at.desc())
        if active_only:
            query = query.where(CompanyORM.is_active.is_(True))
        result = await self._session.execute(query)
        return list(result.scalars())

    # -- tour packages ------------------------------------------------------

    async def create_package(
        self,
        company_id: str,
        name: str,
        tier: str,
        duration_days: int,
        parks: list,
        price_usd: float,
        **extra: object,
    ) -> TourPackageORM:
        """Insert a brand-new tour package row with a generated UUID4 hex id.

        ``**extra`` carries any optional column (``price_basis``,
        ``seasonal_multipliers``, ``includes``, ``excludes``, ``best_months``,
        ``maps_places``, ``pre_departure_checklist_extras``,
        ``default_slots_per_month``, ``is_active``).
        """
        row = TourPackageORM(
            id=uuid.uuid4().hex,
            company_id=company_id,
            name=name,
            tier=tier,
            duration_days=duration_days,
            parks=parks,
            price_usd=price_usd,
            **extra,
        )
        self._session.add(row)
        await self._session.commit()
        return row

    async def get_package(self, package_id: str) -> TourPackageORM | None:
        """Load a tour package by id, or None if it does not exist."""
        result = await self._session.execute(
            select(TourPackageORM).where(TourPackageORM.id == package_id)
        )
        return result.scalar_one_or_none()

    async def get_package_lodges(self, package_id: str) -> list[PackageLodgeORM]:
        """Return the join rows linking a package to its lodges, sorted by ``sort_order``."""
        result = await self._session.execute(
            select(PackageLodgeORM)
            .where(PackageLodgeORM.package_id == package_id)
            .order_by(PackageLodgeORM.sort_order)
        )
        return list(result.scalars())

    async def list_packages(
        self,
        company_id: str | None = None,
        active_only: bool = True,
    ) -> list[TourPackageORM]:
        """List tour packages, newest first; optionally scoped to a company."""
        query = select(TourPackageORM).order_by(TourPackageORM.created_at.desc())
        if company_id is not None:
            query = query.where(TourPackageORM.company_id == company_id)
        if active_only:
            query = query.where(TourPackageORM.is_active.is_(True))
        result = await self._session.execute(query)
        return list(result.scalars())

    async def update_package(self, package_id: str, **data: object) -> TourPackageORM:
        """Partial update — only the provided fields are set. Raises if missing."""
        result = await self._session.execute(
            select(TourPackageORM).where(TourPackageORM.id == package_id)
        )
        row = result.scalar_one_or_none()
        if row is None:
            raise ValueError(f"package {package_id} does not exist")
        for key, value in data.items():
            setattr(row, key, value)
        await self._session.commit()
        return row

    async def get_package_itinerary_days(self, package_id: str) -> list[PackageItineraryDayORM]:
        """Return exact authored days in their display order."""
        result = await self._session.execute(
            select(PackageItineraryDayORM)
            .where(PackageItineraryDayORM.package_id == package_id)
            .order_by(PackageItineraryDayORM.sort_order, PackageItineraryDayORM.id)
        )
        return list(result.scalars())

    async def replace_package_itinerary_days(
        self, package_id: str, days: list[dict[str, object]]
    ) -> list[PackageItineraryDayORM]:
        """Atomically replace a package's entire operator-authored day list.

        ``flush`` makes the delete/insert set visible to validation and the
        caller's eventual commit, but intentionally leaves committing to the
        service so day replacement, derived duration and status update share a
        single transaction.
        """
        await self._session.execute(
            delete(PackageItineraryDayORM).where(PackageItineraryDayORM.package_id == package_id)
        )
        rows = [
            PackageItineraryDayORM(
                package_id=package_id,
                sort_order=index,
                day_number=int(day["day_number"]),
                headline=day.get("headline"),
                location=day.get("location"),
                description=day.get("description"),
                lodge_id=day.get("lodge_id"),
                meals=day.get("meals"),
            )
            for index, day in enumerate(days)
        ]
        self._session.add_all(rows)
        await self._session.flush()
        return rows

    async def delete_package(self, package_id: str) -> None:
        """Soft delete — set ``is_active = False``. Raises if missing."""
        result = await self._session.execute(
            select(TourPackageORM).where(TourPackageORM.id == package_id)
        )
        row = result.scalar_one_or_none()
        if row is None:
            raise ValueError(f"package {package_id} does not exist")
        row.is_active = False
        await self._session.commit()

    # -- lodges -------------------------------------------------------------

    async def create_lodge(
        self,
        company_id: str,
        name: str,
        park: str,
        nightly_rate_usd: float,
        capacity: int = 20,
        **extra: object,
    ) -> LodgeORM:
        """Insert a brand-new lodge row with a generated UUID4 hex id.

        ``**extra`` carries any optional column (``description``,
        ``location_lat``, ``location_lng``, ``is_active``).
        """
        row = LodgeORM(
            id=uuid.uuid4().hex,
            company_id=company_id,
            name=name,
            park=park,
            nightly_rate_usd=nightly_rate_usd,
            capacity=capacity,
            **extra,
        )
        self._session.add(row)
        await self._session.commit()
        return row

    async def get_lodge(self, lodge_id: str) -> LodgeORM | None:
        """Load a lodge by id, or None if it does not exist."""
        result = await self._session.execute(
            select(LodgeORM).where(LodgeORM.id == lodge_id)
        )
        return result.scalar_one_or_none()

    async def list_lodges(
        self,
        company_id: str | None = None,
        active_only: bool = True,
    ) -> list[LodgeORM]:
        """List lodges, newest first; optionally scoped to a company."""
        query = select(LodgeORM).order_by(LodgeORM.created_at.desc())
        if company_id is not None:
            query = query.where(LodgeORM.company_id == company_id)
        if active_only:
            query = query.where(LodgeORM.is_active.is_(True))
        result = await self._session.execute(query)
        return list(result.scalars())

    async def update_lodge(self, lodge_id: str, **data: object) -> LodgeORM:
        """Partial update — only the provided fields are set. Raises if missing."""
        result = await self._session.execute(
            select(LodgeORM).where(LodgeORM.id == lodge_id)
        )
        row = result.scalar_one_or_none()
        if row is None:
            raise ValueError(f"lodge {lodge_id} does not exist")
        for key, value in data.items():
            setattr(row, key, value)
        await self._session.commit()
        return row

    async def delete_lodge(self, lodge_id: str) -> None:
        """Soft delete — set ``is_active = False``. Raises if missing."""
        result = await self._session.execute(
            select(LodgeORM).where(LodgeORM.id == lodge_id)
        )
        row = result.scalar_one_or_none()
        if row is None:
            raise ValueError(f"lodge {lodge_id} does not exist")
        row.is_active = False
        await self._session.commit()

    # -- points of interest ---------------------------------------------------

    async def create_point_of_interest(
        self,
        company_id: str,
        name: str,
        category: str,
        park: str,
        **extra: object,
    ) -> PointOfInterestORM:
        """Insert a brand-new point-of-interest row with a generated UUID4 hex id.

        ``**extra`` carries any optional column (``description``,
        ``location_lat``, ``location_lng``, ``starts_at``, ``ends_at``,
        ``is_active``).
        """
        row = PointOfInterestORM(
            id=uuid.uuid4().hex,
            company_id=company_id,
            name=name,
            category=category,
            park=park,
            **extra,
        )
        self._session.add(row)
        await self._session.commit()
        return row

    async def get_point_of_interest(self, poi_id: str) -> PointOfInterestORM | None:
        """Load a point of interest by id, or None if it does not exist."""
        result = await self._session.execute(
            select(PointOfInterestORM).where(PointOfInterestORM.id == poi_id)
        )
        return result.scalar_one_or_none()

    async def list_points_of_interest(
        self,
        company_id: str | None = None,
        active_only: bool = True,
    ) -> list[PointOfInterestORM]:
        """List points of interest, newest first; optionally scoped to a company."""
        query = select(PointOfInterestORM).order_by(
            PointOfInterestORM.created_at.desc()
        )
        if company_id is not None:
            query = query.where(PointOfInterestORM.company_id == company_id)
        if active_only:
            query = query.where(PointOfInterestORM.is_active.is_(True))
        result = await self._session.execute(query)
        return list(result.scalars())

    async def update_point_of_interest(
        self, poi_id: str, **data: object
    ) -> PointOfInterestORM:
        """Partial update — only the provided fields are set. Raises if missing."""
        result = await self._session.execute(
            select(PointOfInterestORM).where(PointOfInterestORM.id == poi_id)
        )
        row = result.scalar_one_or_none()
        if row is None:
            raise ValueError(f"point of interest {poi_id} does not exist")
        for key, value in data.items():
            setattr(row, key, value)
        await self._session.commit()
        return row

    async def delete_point_of_interest(self, poi_id: str) -> None:
        """Soft delete — set ``is_active = False``. Raises if missing."""
        result = await self._session.execute(
            select(PointOfInterestORM).where(PointOfInterestORM.id == poi_id)
        )
        row = result.scalar_one_or_none()
        if row is None:
            raise ValueError(f"point of interest {poi_id} does not exist")
        row.is_active = False
        await self._session.commit()

    # -- package lodges -----------------------------------------------------

    async def set_package_lodges(
        self,
        package_id: str,
        assignments: list[dict],
    ) -> None:
        """Replace all lodge assignments for a package atomically.

        ``assignments`` is a list of ``{"lodge_id", "nights", "sort_order"}``
        dicts. Existing rows for this package are deleted and the new set is
        inserted within a single commit, so the table is never observed with
        a partial assignment set.
        """
        await self._session.execute(
            delete(PackageLodgeORM).where(PackageLodgeORM.package_id == package_id)
        )
        for assignment in assignments:
            self._session.add(
                PackageLodgeORM(
                    package_id=package_id,
                    lodge_id=assignment["lodge_id"],
                    nights=assignment.get("nights", 1),
                    sort_order=assignment.get("sort_order", 0),
                )
            )
        await self._session.commit()

    # -- lodge availability -------------------------------------------------

    async def get_availability(
        self,
        lodge_id: str,
        month: str,
        year: int | None = None,
    ) -> LodgeAvailabilityORM | None:
        """Load availability for ``(lodge_id, month, year)``, or None.

        ``year`` may be None for the recurring/no-year slot row.
        """
        result = await self._session.execute(
            select(LodgeAvailabilityORM).where(
                LodgeAvailabilityORM.lodge_id == lodge_id,
                LodgeAvailabilityORM.month == month,
                LodgeAvailabilityORM.year == year,
            )
        )
        return result.scalar_one_or_none()

    async def set_availability(
        self,
        lodge_id: str,
        month: str,
        year: int | None,
        available_slots: int,
    ) -> LodgeAvailabilityORM:
        """Upsert availability for ``(lodge_id, month, year)``.

        Updates ``available_slots`` on the existing row if one matches the
        unique ``(lodge_id, month, year)`` key, otherwise inserts a new row.
        """
        result = await self._session.execute(
            select(LodgeAvailabilityORM).where(
                LodgeAvailabilityORM.lodge_id == lodge_id,
                LodgeAvailabilityORM.month == month,
                LodgeAvailabilityORM.year == year,
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            row = LodgeAvailabilityORM(
                lodge_id=lodge_id,
                month=month,
                year=year,
                available_slots=available_slots,
            )
            self._session.add(row)
        else:
            row.available_slots = available_slots
        await self._session.commit()
        return row

    async def list_availability(
        self,
        lodge_id: str,
        year: int | None = None,
    ) -> list[LodgeAvailabilityORM]:
        """List availability rows for a lodge; optionally scoped to a year."""
        query = select(LodgeAvailabilityORM).where(
            LodgeAvailabilityORM.lodge_id == lodge_id
        )
        if year is not None:
            query = query.where(LodgeAvailabilityORM.year == year)
        query = query.order_by(
            LodgeAvailabilityORM.year, LodgeAvailabilityORM.month
        )
        result = await self._session.execute(query)
        return list(result.scalars())

    # -- discounts ----------------------------------------------------------

    async def create_discount(
        self,
        company_id: str,
        code: str,
        pct: float,
        description: str | None = None,
        is_active: bool = True,
    ) -> DiscountORM:
        """Insert a brand-new discount code with a generated UUID4 hex id."""
        row = DiscountORM(
            id=uuid.uuid4().hex,
            company_id=company_id,
            code=code,
            pct=pct,
            description=description,
            is_active=is_active,
        )
        self._session.add(row)
        await self._session.commit()
        return row

    async def get_discount(self, discount_id: str) -> DiscountORM | None:
        """Load a discount by id, or None if it does not exist."""
        result = await self._session.execute(
            select(DiscountORM).where(DiscountORM.id == discount_id)
        )
        return result.scalar_one_or_none()

    async def list_discounts(
        self,
        company_id: str | None = None,
    ) -> list[DiscountORM]:
        """List discounts, newest first; optionally scoped to a company."""
        query = select(DiscountORM).order_by(DiscountORM.created_at.desc())
        if company_id is not None:
            query = query.where(DiscountORM.company_id == company_id)
        result = await self._session.execute(query)
        return list(result.scalars())

    async def update_discount(self, discount_id: str, **data: object) -> DiscountORM:
        """Partial update — only the provided fields are set. Raises if missing."""
        result = await self._session.execute(
            select(DiscountORM).where(DiscountORM.id == discount_id)
        )
        row = result.scalar_one_or_none()
        if row is None:
            raise ValueError(f"discount {discount_id} does not exist")
        for key, value in data.items():
            setattr(row, key, value)
        await self._session.commit()
        return row

    async def delete_discount(self, discount_id: str) -> None:
        """Soft delete — set ``is_active = False``. Raises if missing."""
        result = await self._session.execute(
            select(DiscountORM).where(DiscountORM.id == discount_id)
        )
        row = result.scalar_one_or_none()
        if row is None:
            raise ValueError(f"discount {discount_id} does not exist")
        row.is_active = False
        await self._session.commit()

    # -- checklist definitions ----------------------------------------------

    async def create_definition(
        self,
        company_id: str,
        key: str,
        label: str,
        required: bool = True,
        sort_order: int = 0,
        applies_to_package_ids: list[str] | None = None,
    ) -> ChecklistDefinitionORM:
        """Insert a brand-new checklist definition with a generated UUID4 hex id."""
        row = ChecklistDefinitionORM(
            id=uuid.uuid4().hex,
            company_id=company_id,
            key=key,
            label=label,
            required=required,
            sort_order=sort_order,
            applies_to_package_ids=applies_to_package_ids,
        )
        self._session.add(row)
        await self._session.commit()
        return row

    async def get_definition(self, definition_id: str) -> ChecklistDefinitionORM | None:
        """Load a checklist definition by id, or None if it does not exist."""
        result = await self._session.execute(
            select(ChecklistDefinitionORM).where(
                ChecklistDefinitionORM.id == definition_id
            )
        )
        return result.scalar_one_or_none()

    async def list_definitions(
        self,
        company_id: str | None = None,
        active_only: bool = True,
    ) -> list[ChecklistDefinitionORM]:
        """List checklist definitions in ``sort_order``; optionally scoped."""
        query = select(ChecklistDefinitionORM).order_by(
            ChecklistDefinitionORM.sort_order.asc(),
            ChecklistDefinitionORM.id,
        )
        if company_id is not None:
            query = query.where(ChecklistDefinitionORM.company_id == company_id)
        if active_only:
            query = query.where(ChecklistDefinitionORM.is_active.is_(True))
        result = await self._session.execute(query)
        return list(result.scalars())

    async def update_definition(
        self, definition_id: str, **data: object
    ) -> ChecklistDefinitionORM:
        """Partial update — only the provided fields are set. Raises if missing."""
        result = await self._session.execute(
            select(ChecklistDefinitionORM).where(
                ChecklistDefinitionORM.id == definition_id
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            raise ValueError(f"definition {definition_id} does not exist")
        for key, value in data.items():
            setattr(row, key, value)
        await self._session.commit()
        return row

    async def delete_definition(self, definition_id: str) -> None:
        """Hard delete — definitions are small and not referenced by cases."""
        await self._session.execute(
            delete(ChecklistDefinitionORM).where(
                ChecklistDefinitionORM.id == definition_id
            )
        )
        await self._session.commit()

    # -- campfire prompt definitions ------------------------------------------

    async def create_campfire_prompt_definition(
        self,
        company_id: str,
        schedule_kind: str,
        delay_hours: float,
        prompt_text: str,
        sort_order: int = 0,
    ) -> CampfirePromptDefinitionORM:
        """Insert a brand-new campfire prompt definition with a generated UUID4 hex id."""
        row = CampfirePromptDefinitionORM(
            id=uuid.uuid4().hex,
            company_id=company_id,
            schedule_kind=schedule_kind,
            delay_hours=delay_hours,
            prompt_text=prompt_text,
            sort_order=sort_order,
        )
        self._session.add(row)
        await self._session.commit()
        return row

    async def get_campfire_prompt_definition(
        self, definition_id: str
    ) -> CampfirePromptDefinitionORM | None:
        """Load a campfire prompt definition by id, or None if it does not exist."""
        result = await self._session.execute(
            select(CampfirePromptDefinitionORM).where(
                CampfirePromptDefinitionORM.id == definition_id
            )
        )
        return result.scalar_one_or_none()

    async def list_campfire_prompt_definitions(
        self,
        company_id: str | None = None,
        active_only: bool = True,
    ) -> list[CampfirePromptDefinitionORM]:
        """List campfire prompt definitions in ``sort_order``; optionally scoped."""
        query = select(CampfirePromptDefinitionORM).order_by(
            CampfirePromptDefinitionORM.sort_order.asc(),
            CampfirePromptDefinitionORM.id,
        )
        if company_id is not None:
            query = query.where(CampfirePromptDefinitionORM.company_id == company_id)
        if active_only:
            query = query.where(CampfirePromptDefinitionORM.is_active.is_(True))
        result = await self._session.execute(query)
        return list(result.scalars())

    async def update_campfire_prompt_definition(
        self, definition_id: str, **data: object
    ) -> CampfirePromptDefinitionORM:
        """Partial update — only the provided fields are set. Raises if missing."""
        result = await self._session.execute(
            select(CampfirePromptDefinitionORM).where(
                CampfirePromptDefinitionORM.id == definition_id
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            raise ValueError(f"campfire prompt definition {definition_id} does not exist")
        for key, value in data.items():
            setattr(row, key, value)
        await self._session.commit()
        return row

    async def delete_campfire_prompt_definition(self, definition_id: str) -> None:
        """Hard delete — definitions are small and not referenced by cases."""
        await self._session.execute(
            delete(CampfirePromptDefinitionORM).where(
                CampfirePromptDefinitionORM.id == definition_id
            )
        )
        await self._session.commit()

    # -- company FAQ / knowledge base ---------------------------------------

    async def create_company_faq(
        self,
        company_id: str,
        question: str,
        answer: str,
        sort_order: int = 0,
        source: str | None = "admin",
    ) -> CompanyFaqORM:
        """Insert a brand-new FAQ row with a generated UUID4 hex id."""
        row = CompanyFaqORM(
            id=uuid.uuid4().hex,
            company_id=company_id,
            question=question,
            answer=answer,
            sort_order=sort_order,
            source=source,
        )
        self._session.add(row)
        await self._session.commit()
        return row

    async def get_company_faq(self, faq_id: str) -> CompanyFaqORM | None:
        """Load a FAQ row by id, or None if it does not exist."""
        result = await self._session.execute(
            select(CompanyFaqORM).where(CompanyFaqORM.id == faq_id)
        )
        return result.scalar_one_or_none()

    async def list_company_faqs(
        self,
        company_id: str | None = None,
        active_only: bool = True,
    ) -> list[CompanyFaqORM]:
        """List FAQ rows in ``sort_order``; optionally scoped to a company."""
        query = select(CompanyFaqORM).order_by(
            CompanyFaqORM.sort_order.asc(), CompanyFaqORM.id
        )
        if company_id is not None:
            query = query.where(CompanyFaqORM.company_id == company_id)
        if active_only:
            query = query.where(CompanyFaqORM.is_active.is_(True))
        result = await self._session.execute(query)
        return list(result.scalars())

    async def update_company_faq(self, faq_id: str, **data: object) -> CompanyFaqORM:
        """Partial update — only the provided fields are set. Raises if missing."""
        result = await self._session.execute(
            select(CompanyFaqORM).where(CompanyFaqORM.id == faq_id)
        )
        row = result.scalar_one_or_none()
        if row is None:
            raise ValueError(f"company FAQ {faq_id} does not exist")
        for key, value in data.items():
            setattr(row, key, value)
        await self._session.commit()
        return row

    async def delete_company_faq(self, faq_id: str) -> None:
        """Hard delete — FAQ rows are small and not referenced by cases."""
        await self._session.execute(
            delete(CompanyFaqORM).where(CompanyFaqORM.id == faq_id)
        )
        await self._session.commit()

    async def list_recent_high_rated_testimonials(
        self,
        company_id: str,
        min_stars: int = 4,
        limit: int = 3,
    ) -> list[dict]:
        """Sample recent real client testimonials for a company.

        There is no dedicated testimonials table — the only real client-
        feedback data in the system is the `rating_submitted` `CaseEvent`
        rows appended by `POST /api/cases/{id}/rating` (one per case). The
        `CaseEventORM.payload` column stores the *entire* serialized
        `CaseEvent` (id, ts, actor, kind, detail, payload), so the rating's
        own `{"stars": 1-5, "comment": str | None}` lives nested one level
        down, under that row's `payload["payload"]` key. This joins
        `CaseEventORM` to `CaseORM.company_id` (events don't carry
        `company_id` themselves), pulls the most recent `rating_submitted`
        events for the company (newest first, capped well above `limit` to
        leave room for in-Python filtering — the JSON `payload` column is
        queried/filtered in Python rather than with a JSON-path expression
        so this works identically on SQLite (dev/tests) and Postgres
        (prod) without dialect-specific JSON operators), then keeps only
        events with `stars >= min_stars` AND a non-empty `comment` (a bare
        star rating with no text isn't a quotable testimonial), returning
        at most `limit` of them as
        ``[{"stars": int, "comment": str, "case_id": str}, ...]``. Never
        returns the client's name or email — callers (e.g.
        `app.tools.faq_tools.get_outfitter_faq`) can quote `comment`
        verbatim without a redaction step beyond that.
        """
        query = (
            select(CaseEventORM.payload, CaseEventORM.case_id)
            .join(CaseORM, CaseORM.id == CaseEventORM.case_id)
            .where(
                CaseORM.company_id == company_id,
                CaseEventORM.kind == "rating_submitted",
            )
            .order_by(CaseEventORM.ts.desc())
            .limit(max(limit * 10, 20))
        )
        result = await self._session.execute(query)
        out: list[dict] = []
        for event_payload, case_id in result.all():
            # `CaseEventORM.payload` is the *full* serialized `CaseEvent`
            # (id, ts, actor, kind, detail, payload), not just the rating's
            # own `{stars, comment}` — that lives nested under its own
            # `payload` key (see `CaseEvent.payload` in `app/state_schema.py`
            # and `submit_case_rating`'s `CaseEvent(..., payload={"stars":
            # ..., "comment": ...})` in `app/fast_api_app.py`).
            rating = (
                event_payload.get("payload") if isinstance(event_payload, dict) else None
            )
            stars = rating.get("stars") if isinstance(rating, dict) else None
            comment = rating.get("comment") if isinstance(rating, dict) else None
            if not isinstance(stars, int) or stars < min_stars:
                continue
            if not comment or not str(comment).strip():
                continue
            out.append({"stars": stars, "comment": str(comment).strip(), "case_id": case_id})
            if len(out) >= limit:
                break
        return out

    # -- escalation agents --------------------------------------------------

    async def create_escalation_agent(
        self,
        company_id: str,
        user_id: str,
        email: str,
        name: str,
    ) -> EscalationAgentORM:
        """Insert a brand-new escalation agent with a generated UUID4 hex id."""
        row = EscalationAgentORM(
            id=uuid.uuid4().hex,
            company_id=company_id,
            user_id=user_id,
            email=email,
            name=name,
        )
        self._session.add(row)
        await self._session.commit()
        return row

    async def list_escalation_agents(
        self,
        company_id: str | None = None,
        active_only: bool = True,
    ) -> list[EscalationAgentORM]:
        """List escalation agents, newest first; optionally scoped to a company."""
        query = select(EscalationAgentORM).order_by(
            EscalationAgentORM.created_at.desc()
        )
        if company_id is not None:
            query = query.where(EscalationAgentORM.company_id == company_id)
        if active_only:
            query = query.where(EscalationAgentORM.is_active.is_(True))
        result = await self._session.execute(query)
        return list(result.scalars())

    async def get_escalation_agent(self, agent_id: str) -> EscalationAgentORM | None:
        """Load an escalation agent by id, or None if it does not exist."""
        result = await self._session.execute(
            select(EscalationAgentORM).where(EscalationAgentORM.id == agent_id)
        )
        return result.scalar_one_or_none()

    async def delete_escalation_agent(self, agent_id: str) -> None:
        """Hard delete an escalation agent row. No-op if it does not exist.

        Agents are not referenced by cases (the fan-out reads them at notify
        time), so a hard delete is safe and keeps the company-settings list tidy.
        """
        await self._session.execute(
            delete(EscalationAgentORM).where(EscalationAgentORM.id == agent_id)
        )
        await self._session.commit()

    # -- transport legs -----------------------------------------------------

    async def create_transport_leg(self, data: dict) -> TransportLegORM:
        """Insert a brand-new transport leg with a generated UUID4 hex id.

        ``data`` carries the column values (``company_id``, ``from_lodge_id``,
        ``to_lodge_id``, ``from_park``, ``to_park``, ``type``,
        ``duration_hours``, ``notes``); unknown keys would raise on insert.
        """
        row = TransportLegORM(id=uuid.uuid4().hex, **data)
        self._session.add(row)
        await self._session.commit()
        return row

    async def get_transport_leg(self, leg_id: str) -> TransportLegORM | None:
        """Load a transport leg by id, or None if it does not exist."""
        result = await self._session.execute(
            select(TransportLegORM).where(TransportLegORM.id == leg_id)
        )
        return result.scalar_one_or_none()

    async def list_transport_legs(
        self,
        company_id: str,
        active_only: bool = True,
    ) -> list[TransportLegORM]:
        """List transport legs scoped to ``company_id``, newest first.

        ``company_id`` is required here (the admin routes always resolve a
        concrete tenant first); legs with a NULL ``company_id`` are not returned
        by a company-scoped list. Optionally limited to active rows.
        """
        query = select(TransportLegORM).where(TransportLegORM.company_id == company_id)
        if active_only:
            query = query.where(TransportLegORM.is_active.is_(True))
        query = query.order_by(TransportLegORM.created_at.desc())
        result = await self._session.execute(query)
        return list(result.scalars())

    async def update_transport_leg(self, leg_id: str, data: dict) -> TransportLegORM:
        """Partial update — only the provided keys are set. Raises if missing."""
        result = await self._session.execute(
            select(TransportLegORM).where(TransportLegORM.id == leg_id)
        )
        row = result.scalar_one_or_none()
        if row is None:
            raise ValueError(f"transport leg {leg_id} does not exist")
        for key, value in data.items():
            setattr(row, key, value)
        await self._session.commit()
        return row

    async def delete_transport_leg(self, leg_id: str) -> None:
        """Soft delete — set ``is_active = False``. Raises if missing."""
        result = await self._session.execute(
            select(TransportLegORM).where(TransportLegORM.id == leg_id)
        )
        row = result.scalar_one_or_none()
        if row is None:
            raise ValueError(f"transport leg {leg_id} does not exist")
        row.is_active = False
        await self._session.commit()

    # -- package transports -------------------------------------------------

    async def set_package_transports(
        self,
        package_id: str,
        leg_ids: list[dict],
    ) -> None:
        """Replace all transport leg assignments for a package atomically.

        ``leg_ids`` is a list of ``{"transport_leg_id", "sort_order"}`` dicts.
        Existing rows for this package are deleted and the new set is inserted
        within a single commit, so the table is never observed with a partial
        assignment set — mirroring ``set_package_lodges``.
        """
        await self._session.execute(
            delete(PackageTransportORM).where(
                PackageTransportORM.package_id == package_id
            )
        )
        for leg in leg_ids:
            self._session.add(
                PackageTransportORM(
                    package_id=package_id,
                    transport_leg_id=leg["transport_leg_id"],
                    sort_order=leg.get("sort_order", 0),
                )
            )
        await self._session.commit()


    # -- media assets -------------------------------------------------------

    async def create_media_asset(
        self,
        entity_type: str,
        entity_id: str,
        asset_kind: str,
        storage_url: str,
        company_id: str | None = None,
        case_id: str | None = None,
        alt_text: str | None = None,
        sort_order: int = 0,
        usage: str | None = None,
        media_id: str | None = None,
    ) -> MediaAssetORM:
        """Insert a brand-new media asset, generating a UUID4 hex id unless
        ``media_id`` is supplied.

        ``company_id`` is nullable: a media row attached to a company's logo is
        scoped to that company, while package/lodge media carries the owning
        company so cross-tenant listing can be prevented at the route layer.
        ``case_id`` is only supplied by the case-scoped sighting media API;
        admin catalogue routes leave it unset.

        ``media_id`` lets the file-upload route (``.../media/upload``) pick the
        id up front, before the row exists, so it can use the same id as the
        on-disk/``MediaStorage`` artifact key — the serving route then only
        needs the media id to fetch bytes back, with no separate mapping table.
        """
        row = MediaAssetORM(
            id=media_id or uuid.uuid4().hex,
            company_id=company_id,
            case_id=case_id,
            entity_type=entity_type,
            entity_id=entity_id,
            asset_kind=asset_kind,
            usage=usage,
            storage_url=storage_url,
            alt_text=alt_text,
            sort_order=sort_order,
        )
        self._session.add(row)
        await self._session.commit()
        return row

    async def get_media_asset(self, media_id: str) -> MediaAssetORM | None:
        """Load a media asset by id, or None if it does not exist."""
        result = await self._session.execute(
            select(MediaAssetORM).where(MediaAssetORM.id == media_id)
        )
        return result.scalar_one_or_none()

    async def list_media_assets(
        self,
        entity_type: str,
        entity_id: str,
        active_only: bool = True,
    ) -> list[MediaAssetORM]:
        """List media assets for ``(entity_type, entity_id)``, in ``sort_order``.

        Ordered by ``sort_order`` (then ``id`` as a stable tiebreaker) so the
        admin portal's gallery thumbnails read in the order the operator authored
        them — the same ordering contract as ``list_definitions``.
        """
        query = select(MediaAssetORM).where(
            MediaAssetORM.entity_type == entity_type,
            MediaAssetORM.entity_id == entity_id,
        )
        if active_only:
            query = query.where(MediaAssetORM.is_active.is_(True))
        query = query.order_by(MediaAssetORM.sort_order, MediaAssetORM.id)
        result = await self._session.execute(query)
        return list(result.scalars())

    async def update_media_asset(self, media_id: str, **data: object) -> MediaAssetORM:
        """Partial update — only the provided fields are set. Raises if missing."""
        result = await self._session.execute(
            select(MediaAssetORM).where(MediaAssetORM.id == media_id)
        )
        row = result.scalar_one_or_none()
        if row is None:
            raise ValueError(f"media asset {media_id} does not exist")
        for key, value in data.items():
            setattr(row, key, value)
        await self._session.commit()
        return row

    async def delete_media_asset(self, media_id: str) -> None:
        """Soft delete — set ``is_active = False``. Raises if missing."""
        result = await self._session.execute(
            select(MediaAssetORM).where(MediaAssetORM.id == media_id)
        )
        row = result.scalar_one_or_none()
        if row is None:
            raise ValueError(f"media asset {media_id} does not exist")
        row.is_active = False
        await self._session.commit()


    # -- runtime settings --------------------------------------------------

    async def _require_company(self, company_id: str) -> None:
        if await self._session.get(CompanyORM, company_id) is None:
            raise ValueError(f"company {company_id!r} does not exist")

    async def get_runtime_settings(self, company_id: str) -> RuntimeSettingsORM:
        """Return the runtime settings row for *company_id*, creating a default
        row if one does not exist yet (idempotent — every company gets a row
        on first read)."""
        result = await self._session.execute(
            select(RuntimeSettingsORM).where(
                RuntimeSettingsORM.company_id == company_id
            )
        )
        row = result.scalar_one_or_none()
        if row is not None:
            return row
        await self._require_company(company_id)
        row = RuntimeSettingsORM(company_id=company_id)
        self._session.add(row)
        await self._session.commit()
        return row

    async def get_tenant_controls(self, company_id: str) -> TenantControlsORM:
        """Return a tenant controls row, creating it on its first read."""
        result = await self._session.execute(
            select(TenantControlsORM).where(TenantControlsORM.company_id == company_id)
        )
        row = result.scalar_one_or_none()
        if row is not None:
            return row
        await self._require_company(company_id)
        row = TenantControlsORM(
            company_id=company_id,
            story_experience_enabled=True,
            memoir_jobs_enabled=True,
            map_3d_enabled=True,
            zaabu_post_trip_enabled=True,
            community_map_enabled=True,
            live_community_enabled=True,
            scene_publishing_enabled=True,
        )
        try:
            async with self._session.begin_nested():
                self._session.add(row)
                await self._session.flush()
        except IntegrityError:
            # Another request created the singleton controls row after our
            # read. Fetch it rather than exposing a unique-key failure.
            result = await self._session.execute(
                select(TenantControlsORM).where(TenantControlsORM.company_id == company_id)
            )
            row = result.scalar_one()
        else:
            await self._session.commit()
        return row

    async def update_tenant_controls(self, company_id: str, **data: object) -> TenantControlsORM:
        """Partially update tenant controls, creating a row as needed."""
        result = await self._session.execute(
            select(TenantControlsORM).where(TenantControlsORM.company_id == company_id)
        )
        row = result.scalar_one_or_none()
        if row is None:
            await self._require_company(company_id)
            row = TenantControlsORM(company_id=company_id)
            self._session.add(row)
        for key, value in data.items():
            setattr(row, key, value)
        await self._session.commit()
        return row

    async def update_runtime_settings(
        self, company_id: str, **data: object
    ) -> RuntimeSettingsORM:
        """Partial update of the runtime settings row (upsert — creates if
        the row does not exist yet). Returns the fresh row."""
        result = await self._session.execute(
            select(RuntimeSettingsORM).where(
                RuntimeSettingsORM.company_id == company_id
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            await self._require_company(company_id)
            row = RuntimeSettingsORM(company_id=company_id)
            self._session.add(row)
        for key, value in data.items():
            # Allow None to clear nullable string/int fields, but skip None for
            # booleans (agent_engine_enabled) — setting None on a non-nullable
            # Boolean column would error.
            if value is not None or key in (
                "agent_model_reasoning",
                "google_maps_api_key",
                "public_base_url",
                "agent_model_fast",
                "deposit_pct",
                "max_discount_pct",
                "proposal_mode",
                "spatial_map_reads_enabled",
                "community_map_enabled",
                "map_3d_enabled",
                "zaabu_post_trip_enabled",
                "subq_enabled",
                "subq_api_key",
                "subq_base_url",
                "subq_model",
                "local_vision_pwa_enabled",
                "local_vision_model_id",
                "local_vision_endpoint",
                "local_vision_api_key",
            ):
                setattr(row, key, value)
        await self._session.commit()
        return row


__all__ = ["AdminRepository"]
