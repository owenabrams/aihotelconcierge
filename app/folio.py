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
"""Safari multi-installment payment & extra-costs folio ledger.

Provides a single deterministic source of truth for:
- backward-compatible payment normalization (`effective_payments`);
- package total, extra charges, paid-to-date, remaining balance, and status;
- automatic FIFO reconciliation of open extra charges against paid surplus;
- HTML + WeasyPrint PDF statement and receipt rendering.
"""

from __future__ import annotations

import os
import sys
from datetime import timedelta
from typing import Any

from app.settings import get_settings
from app.state_schema import ExtraChargeRecord, PaymentRecord, SafariCase, _utcnow

_FOLIO_TEMPLATE = "safari_folio.html.j2"

_CATEGORY_LABELS: dict[str, str] = {
    "upgrade": "Accommodation / Room Upgrade",
    "permit": "Park & Trekking Permit",
    "activity": "Excursion & Activity Add-On",
    "lodge_incidentals": "Lodge Incidentals & Dining",
    "transport": "Charter, Transfer & Logistics",
    "gear_porter": "Technical Gear & Porters",
    "other": "Additional Service",
}

_KIND_LABELS: dict[str, str] = {
    "deposit": "30% Deposit",
    "balance": "Balance Installment",
    "extra_settlement": "Extra Costs Settlement",
    "refund": "Refund / Credit",
}

_STATUS_LABELS: dict[str, str] = {
    "unpaid": "Awaiting Deposit",
    "deposit_paid": "Deposit Paid",
    "partially_paid": "Partially Paid",
    "paid_in_full": "Paid in Full",
    "balance_due_extras": "Extras Balance Due",
}


def effective_payments(case: SafariCase) -> list[PaymentRecord]:
    """Return the normalized chronological payment ledger for `case`.

    Falls back to `[case.payment]` when `case.payments` has not yet been
    populated on legacy cases so existing records integrate seamlessly.
    """
    if case.payments:
        return list(case.payments)
    if case.payment is not None:
        return [case.payment]
    return []


def package_total_cents_for_case(case: SafariCase) -> int:
    """Resolve the confirmed or latest proposed package total in cents."""
    if case.booking is not None and case.booking.price_usd > 0:
        return int(round(case.booking.price_usd * 100))
    if case.proposals:
        latest = case.proposals[-1]
        if latest.price_usd > 0:
            return int(round(latest.price_usd * 100))
    return 0


def _net_paid_cents(payments: list[PaymentRecord]) -> int:
    total = 0
    for pay in payments:
        if pay.status == "failed":
            continue
        if pay.kind == "refund":
            total -= int(pay.amount)
        else:
            total += int(pay.amount)
    return max(0, total)


def reconcile_extra_charges(
    case: SafariCase,
    *,
    latest_payment_id: str | None = None,
) -> list[ExtraChargeRecord]:
    """Mark open extra charges as settled when net paid exceeds package total.

    Processes non-voided extra charges in chronological order `(incurred_at, id)`
    and returns the full list in original order without modifying voided entries.
    """
    if not case.extra_charges:
        return []

    payments = effective_payments(case)
    package_total_cents = package_total_cents_for_case(case)
    paid_total_cents = _net_paid_cents(payments)
    surplus = max(0, paid_total_cents - package_total_cents)

    already_settled = sum(
        c.amount_cents
        for c in case.extra_charges
        if c.status == "settled"
    )
    remaining_surplus = max(0, surplus - already_settled)

    open_order = sorted(
        [c for c in case.extra_charges if c.status == "open"],
        key=lambda c: (c.incurred_at, c.id),
    )
    settled_ids: dict[str, str | None] = {}
    for charge in open_order:
        if remaining_surplus >= charge.amount_cents:
            remaining_surplus -= charge.amount_cents
            settled_ids[charge.id] = latest_payment_id or charge.settled_by_payment_id

    reconciled: list[ExtraChargeRecord] = []
    for charge in case.extra_charges:
        if charge.id in settled_ids:
            reconciled.append(
                charge.model_copy(
                    update={
                        "status": "settled",
                        "settled_by_payment_id": settled_ids[charge.id],
                    }
                )
            )
        else:
            reconciled.append(charge)
    return reconciled


def compute_safari_folio(
    case: SafariCase,
    *,
    deposit_pct: int | None = None,
) -> dict[str, Any]:
    """Compute the authoritative financial folio summary for `case`."""
    pct = deposit_pct if deposit_pct is not None else get_settings().DEPOSIT_PCT
    payments = effective_payments(case)
    package_total_cents = package_total_cents_for_case(case)
    deposit_expected_cents = int(round((package_total_cents / 100.0) * pct / 100.0)) * 100

    non_voided_extras = [c for c in case.extra_charges if c.status != "voided"]
    extras_total_cents = sum(int(c.amount_cents) for c in non_voided_extras)
    extras_open_cents = sum(int(c.amount_cents) for c in non_voided_extras if c.status == "open")
    extras_settled_cents = sum(
        int(c.amount_cents) for c in non_voided_extras if c.status == "settled"
    )

    grand_total_cents = package_total_cents + extras_total_cents
    paid_total_cents = _net_paid_cents(payments)
    balance_due_cents = max(0, grand_total_cents - paid_total_cents)
    overpaid_credit_cents = max(0, paid_total_cents - grand_total_cents)

    currency = "USD"
    for pay in payments:
        if pay.currency:
            currency = str(pay.currency).upper()
            break

    balance_due_date: str | None = None
    if case.preferences and case.preferences.travel_date:
        balance_due_date = (case.preferences.travel_date - timedelta(days=30)).isoformat()

    positive_payments = [p for p in payments if p.status != "failed" and p.kind != "refund"]
    if grand_total_cents <= 0 or paid_total_cents <= 0:
        status = "unpaid"
    elif balance_due_cents == 0:
        status = "paid_in_full"
    elif paid_total_cents >= package_total_cents and extras_open_cents > 0:
        status = "balance_due_extras"
    elif len(positive_payments) == 1 and positive_payments[0].kind == "deposit":
        status = "deposit_paid"
    else:
        status = "partially_paid"

    return {
        "currency": currency,
        "package_total_cents": package_total_cents,
        "deposit_expected_cents": deposit_expected_cents,
        "extras_total_cents": extras_total_cents,
        "extras_open_cents": extras_open_cents,
        "extras_settled_cents": extras_settled_cents,
        "grand_total_cents": grand_total_cents,
        "paid_total_cents": paid_total_cents,
        "balance_due_cents": balance_due_cents,
        "overpaid_credit_cents": overpaid_credit_cents,
        "balance_due_date": balance_due_date,
        "status": status,
        "installment_count": len(positive_payments),
        "payments": [p.model_dump(mode="json") for p in payments],
        "extra_charges": [c.model_dump(mode="json") for c in case.extra_charges],
    }


def _fmt_usd(cents: int) -> str:
    dollars = cents / 100.0
    if dollars.is_integer():
        return f"${int(dollars):,}.00"
    return f"${dollars:,.2f}"


def _fmt_method(method: str | None, provider: str | None) -> str:
    mapping = {
        "bank_transfer": "Bank Transfer / EFT",
        "mobile_money": "Mobile Money",
        "cash": "Cash / Office Desk",
        "other": "Out-of-Band Verification",
    }
    if method and method in mapping:
        return mapping[method]
    if provider == "stripe":
        return "Card / Stripe Checkout"
    if provider == "manual":
        return "Manual Ops Verification"
    return (method or provider or "Payment").replace("_", " ").title()


def render_safari_folio_html(
    case: SafariCase,
    *,
    company_name: str = "Big Ten Safaris",
    support_email: str | None = None,
    logo_url: str | None = None,
) -> str:
    """Render an autoescaped HTML statement & receipt for `case`."""
    from app.tools.proposal_generator import templates_env  # noqa: PLC0415

    folio = compute_safari_folio(case)
    package_name = "Custom East Africa Safari"
    duration_days = case.preferences.duration_days if case.preferences else None
    if case.booking and case.booking.package_name:
        package_name = case.booking.package_name
        duration_days = case.booking.duration_days or duration_days
    elif case.proposals:
        latest = case.proposals[-1]
        if latest.booking_snapshot and latest.booking_snapshot.package_name:
            package_name = latest.booking_snapshot.package_name
            duration_days = latest.booking_snapshot.duration_days or duration_days
        else:
            package_name = latest.package_id

    extra_rows = []
    for raw in folio["extra_charges"]:
        extra_rows.append(
            {
                **raw,
                "category_label": _CATEGORY_LABELS.get(raw.get("category", "other"), "Additional Service"),
                "amount_fmt": _fmt_usd(int(raw.get("amount_cents") or 0)),
                "date_fmt": str(raw.get("incurred_at") or "")[:10],
            }
        )

    payment_rows = []
    for raw in folio["payments"]:
        kind = raw.get("kind") or "deposit"
        payment_rows.append(
            {
                **raw,
                "kind_label": _KIND_LABELS.get(kind, kind.replace("_", " ").title()),
                "method_label": _fmt_method(raw.get("payment_method"), raw.get("provider")),
                "amount_fmt": _fmt_usd(int(raw.get("amount") or 0)),
                "date_fmt": str(raw.get("paid_at") or "")[:10],
            }
        )

    template = templates_env().get_template(_FOLIO_TEMPLATE)
    return template.render(
        company_name=company_name,
        support_email=support_email,
        logo_url=logo_url,
        case_id=case.id,
        booking_ref=f"SAFARI-{case.id[:8].upper()}",
        issued_at=_utcnow().strftime("%d %B %Y %H:%M UTC"),
        current_step=case.current_step.value,
        client_name=case.client.name or "Safari Guest",
        client_email=case.client.email or "",
        client_phone=case.client.phone or "",
        package_name=package_name,
        party_size=case.preferences.party_size if case.preferences else None,
        duration_days=duration_days,
        travel_date=case.preferences.travel_date.isoformat() if case.preferences and case.preferences.travel_date else None,
        balance_due_date=folio["balance_due_date"],
        folio=folio,
        status_label=_STATUS_LABELS.get(folio["status"], folio["status"].replace("_", " ").title()),
        package_total_fmt=_fmt_usd(folio["package_total_cents"]),
        extras_total_fmt=_fmt_usd(folio["extras_total_cents"]),
        grand_total_fmt=_fmt_usd(folio["grand_total_cents"]),
        paid_total_fmt=_fmt_usd(folio["paid_total_cents"]),
        balance_due_fmt=_fmt_usd(folio["balance_due_cents"]),
        extra_rows=extra_rows,
        payment_rows=payment_rows,
    )


def folio_html_to_pdf(html_content: str, base_url: str | None = None) -> bytes:
    """Convert rendered folio HTML to PDF bytes via WeasyPrint."""
    if sys.platform == "darwin":
        _paths = ["/opt/homebrew/lib", "/usr/local/lib"]
        _cur = os.environ.get("DYLD_FALLBACK_LIBRARY_PATH", "")
        _p_list = _cur.split(":") if _cur else []
        for _p in _paths:
            if os.path.isdir(_p) and _p not in _p_list:
                _p_list.append(_p)
        os.environ["DYLD_FALLBACK_LIBRARY_PATH"] = ":".join(_p_list)

    import weasyprint  # noqa: PLC0415
    from app.tools.proposal_generator import make_local_weasyprint_fetcher  # noqa: PLC0415

    resolved_base = base_url or get_settings().PUBLIC_BASE_URL or "http://127.0.0.1:8000"
    return weasyprint.HTML(
        string=html_content,
        base_url=resolved_base,
        url_fetcher=make_local_weasyprint_fetcher(),
    ).write_pdf()
