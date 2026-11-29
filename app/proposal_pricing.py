"""Deterministic server-side proposal pricing in decimal minor units."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Iterable

from app.proposal_schema import ProposalPriceItem, ProposalPricingContract, decimal_to_minor


class ProposalPricingError(ValueError):
    """Raised when server-side pricing inputs are malformed."""


def calculate_pricing(
    *,
    currency: str,
    base: Decimal | str | float | int,
    fees: Iterable[tuple[str, Decimal | str | float | int]] = (),
    taxes: Iterable[tuple[str, Decimal | str | float | int]] = (),
    discounts: Iterable[tuple[str, Decimal | str | float | int]] = (),
    deposit_pct: Decimal | str | float | int | None = None,
    inputs: dict | None = None,
) -> ProposalPricingContract:
    """Calculate a complete result without accepting client-provided totals.

    Every input becomes a signed, explicit minor-unit line.  Discounts are
    stored as negative values and cannot reduce the final total below zero.
    """
    if not currency or len(currency) != 3 or currency != currency.upper():
        raise ProposalPricingError("currency must be an ISO uppercase three-letter code")

    def lines(category: str, values: Iterable[tuple[str, Decimal | str | float | int]]) -> list[ProposalPriceItem]:
        result: list[ProposalPriceItem] = []
        for index, (label, amount) in enumerate(values):
            minor = decimal_to_minor(amount)
            if minor < 0:
                raise ProposalPricingError(f"{category} amounts must be non-negative")
            signed = -minor if category == "discount" else minor
            result.append(ProposalPriceItem(
                code=f"{category}_{index + 1}", label=label, amount_minor=signed, category=category,
            ))
        return result

    base_minor = decimal_to_minor(base)
    if base_minor < 0:
        raise ProposalPricingError("base amount must be non-negative")
    items = [ProposalPriceItem(code="base", label="Base journey", amount_minor=base_minor, category="base")]
    fee_items, tax_items, discount_items = lines("fee", fees), lines("tax", taxes), lines("discount", discounts)
    items.extend([*fee_items, *tax_items, *discount_items])
    subtotal = base_minor
    fees_minor = sum(item.amount_minor for item in fee_items)
    taxes_minor = sum(item.amount_minor for item in tax_items)
    discounts_minor = sum(item.amount_minor for item in discount_items)
    total = subtotal + fees_minor + taxes_minor + discounts_minor
    if total < 0:
        raise ProposalPricingError("discounts cannot exceed the proposed total")
    percentage = Decimal(str(deposit_pct)) if deposit_pct is not None else None
    if percentage is not None and not Decimal("0") <= percentage <= Decimal("100"):
        raise ProposalPricingError("deposit percentage must be between 0 and 100")
    deposit_minor = (
        int((Decimal(total) * percentage / Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        if percentage is not None else None
    )
    return ProposalPricingContract(
        currency=currency,
        items=items,
        total_minor=total,
        subtotal_minor=subtotal,
        fees_minor=fees_minor,
        taxes_minor=taxes_minor,
        discounts_minor=discounts_minor,
        deposit_minor=deposit_minor,
        deposit_pct=str(percentage) if percentage is not None else None,
        inputs=inputs or {},
    )


__all__ = ["ProposalPricingError", "calculate_pricing"]
