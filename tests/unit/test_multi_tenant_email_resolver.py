import pytest
from unittest.mock import AsyncMock, MagicMock

from app.adapters.email import (
    EmailSenderResolver,
    TenantSenderIdentity,
    is_valid_sender_email,
)
from app.hotel_models import PropertyORM, HotelPropertyConfigORM
from app.admin_models import CompanyORM


@pytest.mark.asyncio
async def test_email_sender_resolver_hotel_with_property_override():
    mock_session = AsyncMock()

    mock_prop = PropertyORM(
        id="prop_serena_kampala",
        company_id="comp_safari_01",
        name="Kampala Serena Hotel",
        slug="serena-kampala",
    )

    mock_cfg = HotelPropertyConfigORM(
        id="cfg_serena_01",
        property_id="prop_serena_kampala",
        from_email="reservations@serenahotels.com",
        brand_color="#006699",
    )

    mock_session.get.return_value = mock_prop
    mock_result = MagicMock()
    mock_result.scalars.return_value.first.return_value = mock_cfg
    mock_session.execute.return_value = mock_result

    identity = await EmailSenderResolver.resolve_for_hotel(
        mock_session, "prop_serena_kampala"
    )

    assert isinstance(identity, TenantSenderIdentity)
    assert identity.brand_name == "Kampala Serena Hotel"
    assert identity.sender_email == "reservations@serenahotels.com"
    assert identity.from_header == "Kampala Serena Hotel <reservations@serenahotels.com>"
    assert identity.brand_color == "#006699"
    assert is_valid_sender_email(identity.from_header)


@pytest.mark.asyncio
async def test_email_sender_resolver_hotel_fallback_to_company():
    mock_session = AsyncMock()

    mock_prop = PropertyORM(
        id="prop_chobe",
        company_id="comp_bigten",
        name="Chobe Safari Lodge",
        slug="chobe-safari",
    )

    mock_cfg = HotelPropertyConfigORM(
        id="cfg_chobe_01",
        property_id="prop_chobe",
        from_email=None,
        brand_color="#E05638",
    )

    mock_comp = CompanyORM(
        id="comp_bigten",
        name="Big Ten Safaris",
        slug="big-ten-safaris",
        sender_email="concierge@bigtensafaris.com",
    )

    async def mock_get(model, pk):
        if model == PropertyORM:
            return mock_prop
        if model == CompanyORM:
            return mock_comp
        return None

    mock_session.get.side_effect = mock_get
    mock_result = MagicMock()
    mock_result.scalars.return_value.first.return_value = mock_cfg
    mock_session.execute.return_value = mock_result

    identity = await EmailSenderResolver.resolve_for_hotel(mock_session, "prop_chobe")

    assert identity.brand_name == "Chobe Safari Lodge"
    assert identity.sender_email == "concierge@bigtensafaris.com"
    assert identity.from_header == "Chobe Safari Lodge <concierge@bigtensafaris.com>"
    assert is_valid_sender_email(identity.from_header)


@pytest.mark.asyncio
async def test_email_sender_resolver_outfitter_custom_domain():
    mock_session = AsyncMock()

    mock_comp = CompanyORM(
        id="comp_bigten_02",
        name="Big Ten Safaris",
        slug="big-ten",
        sender_email="concierge@bigtensafaris.com",
        support_email="safari@bigtensafaris.com",
        brand_color="#D97706",
    )

    mock_session.get.return_value = mock_comp

    identity = await EmailSenderResolver.resolve_for_outfitter(
        mock_session, "comp_bigten_02"
    )

    assert identity.brand_name == "Big Ten Safaris"
    assert identity.sender_email == "concierge@bigtensafaris.com"
    assert identity.reply_to == "safari@bigtensafaris.com"
    assert identity.from_header == "Big Ten Safaris <concierge@bigtensafaris.com>"
    assert identity.brand_color == "#D97706"
    assert is_valid_sender_email(identity.from_header)


@pytest.mark.asyncio
async def test_email_sender_resolver_global_fallback():
    mock_session = AsyncMock()
    mock_session.get.return_value = None

    identity = await EmailSenderResolver.resolve_for_outfitter(mock_session, None)
    assert identity.brand_name == "Big Ten Safaris"
    assert is_valid_sender_email(identity.from_header)
