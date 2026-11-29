"""Validated structured contracts for immutable proposal revisions.

The domain accepts renderer-neutral JSON only.  It deliberately has no raw HTML,
template, CSS, or arbitrary URL fields: the server owns presentation and all
rendering escapes this structured data contextually.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


PRESENTATION_KEYS = frozenset({"timeline", "editorial_cards", "compact"})
RICH_TEXT_NODES = frozenset({"paragraph", "heading", "bullet_list", "ordered_list", "list_item", "text", "link", "table", "table_row", "table_cell"})
RICH_TEXT_MARKS = frozenset({"em", "strong"})
SAFE_LINK_SCHEMES = frozenset({"https", "mailto"})


def _plain_text(value: str | None) -> str | None:
    """Reject markup from scalar text fields; rendering owns all HTML generation."""
    if value is None:
        return None
    if "<" in value or ">" in value:
        raise ValueError("raw HTML is not allowed in proposal contracts")
    return value


class RichTextNode(BaseModel):
    """Small AST allowlist used for rich proposal copy.

    Nodes are intentionally recursive and renderer-neutral.  The renderer must
    still escape each text value; this validation prevents users from smuggling
    HTML/CSS, event handlers, or arbitrary schemes into persisted revisions.
    """

    type: str
    text: str | None = Field(default=None, max_length=8_000)
    content: list["RichTextNode"] = Field(default_factory=list, max_length=200)
    marks: list[Literal["em", "strong"]] = Field(default_factory=list, max_length=8)
    attrs: dict[str, str] = Field(default_factory=dict, max_length=4)

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def validate_node(self) -> "RichTextNode":
        if self.type not in RICH_TEXT_NODES:
            raise ValueError("rich text node is not allowed")
        if any(mark not in RICH_TEXT_MARKS for mark in self.marks):
            raise ValueError("rich text mark is not allowed")
        if self.text is not None:
            _plain_text(self.text)
        if self.type == "link":
            href = self.attrs.get("href")
            if not href or set(self.attrs) != {"href"}:
                raise ValueError("links require only an href attribute")
            parsed = urlparse(href)
            if parsed.scheme.lower() not in SAFE_LINK_SCHEMES:
                raise ValueError("unsafe rich text link scheme")
        elif self.attrs:
            raise ValueError("rich text node attributes are not allowed")
        if self.type == "text" and (self.text is None or self.content):
            raise ValueError("text nodes require text and cannot have children")
        if self.type != "text" and self.text is not None:
            raise ValueError("only text nodes may contain text")
        return self


class ProposalTextBlock(BaseModel):
    """A renderer-neutral block of plain or allowlisted-rich proposal copy."""

    kind: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    text: str | None = Field(default=None, min_length=1, max_length=8_000)
    rich_text: list[RichTextNode] = Field(default_factory=list, max_length=100)

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def validate_body(self) -> "ProposalTextBlock":
        if bool(self.text) == bool(self.rich_text):
            raise ValueError("a text block requires exactly one of text or rich_text")
        if self.text:
            _plain_text(self.text)
        return self


class ProposalSection(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    heading: str = Field(min_length=1, max_length=255)
    blocks: list[ProposalTextBlock] = Field(default_factory=list, max_length=100)

    model_config = ConfigDict(extra="forbid")
    _validate_heading = field_validator("heading")(_plain_text)


class ProposalMediaPlacement(BaseModel):
    """An immutable media object reference, never a browser-supplied URL."""

    media_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    rendition_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    checksum: str = Field(pattern=r"^[a-f0-9]{64}$")
    alt: str = Field(min_length=1, max_length=500)
    placement: Literal["hero", "itinerary", "gallery", "cover"]

    model_config = ConfigDict(extra="forbid")
    _validate_alt = field_validator("alt")(_plain_text)


class ProposalItineraryDay(BaseModel):
    """One frozen or negotiated client-visible day in a proposal."""

    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    day_number: int = Field(ge=1, le=366)
    headline: str = Field(min_length=1, max_length=255)
    location: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1, max_length=4_000)
    lodge_id: str | None = Field(default=None, max_length=64)
    lodge_name: str | None = Field(default=None, max_length=255)
    meals: list[str] = Field(default_factory=list, max_length=12)
    media: list[ProposalMediaPlacement] = Field(default_factory=list, max_length=12)

    model_config = ConfigDict(extra="forbid")
    _validate_text = field_validator("headline", "location", "description", "lodge_name")(_plain_text)


class ProposalContentContract(BaseModel):
    """All client-visible content needed by a deterministic renderer."""

    title: str = Field(min_length=1, max_length=255)
    summary: str = Field(min_length=1, max_length=4_000)
    sections: list[ProposalSection] = Field(default_factory=list, max_length=100)
    itinerary: list[ProposalItineraryDay] = Field(default_factory=list, max_length=366)
    includes: list[str] = Field(default_factory=list, max_length=100)
    excludes: list[str] = Field(default_factory=list, max_length=100)
    terms: list[str] = Field(default_factory=list, max_length=100)
    validity: str | None = Field(default=None, max_length=255)
    media: list[ProposalMediaPlacement] = Field(default_factory=list, max_length=50)
    package_snapshot: dict[str, Any] = Field(default_factory=dict, max_length=50)

    model_config = ConfigDict(extra="forbid")
    _validate_title = field_validator("title")(_plain_text)
    _validate_summary = field_validator("summary")(_plain_text)
    _validate_scalar_lists = field_validator("includes", "excludes", "terms")(
        lambda values: [_plain_text(value) for value in values]
    )
    _validate_validity = field_validator("validity")(_plain_text)

    @model_validator(mode="after")
    def validate_itinerary(self) -> "ProposalContentContract":
        if self.itinerary:
            numbers = [day.day_number for day in self.itinerary]
            if numbers != list(range(1, len(numbers) + 1)) or len({day.id for day in self.itinerary}) != len(self.itinerary):
                raise ValueError("proposal itinerary days must have stable ids and contiguous day numbers")
        return self


class ProposalPriceItem(BaseModel):
    code: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    label: str = Field(min_length=1, max_length=255)
    amount_minor: int
    category: Literal["base", "fee", "tax", "discount", "adjustment"] = "base"
    reason: str | None = Field(default=None, max_length=500)

    model_config = ConfigDict(extra="forbid")
    _validate_label = field_validator("label", "reason")(_plain_text)


class ProposalPricingContract(BaseModel):
    """Server-calculated minor-unit result plus auditable operator inputs."""

    currency: str = Field(pattern=r"^[A-Z]{3}$")
    items: list[ProposalPriceItem] = Field(default_factory=list, max_length=100)
    total_minor: int = Field(ge=0)
    subtotal_minor: int | None = Field(default=None, ge=0)
    fees_minor: int = 0
    taxes_minor: int = 0
    discounts_minor: int = 0
    deposit_minor: int | None = Field(default=None, ge=0)
    deposit_pct: str | None = Field(default=None, pattern=r"^\d{1,3}(?:\.\d{1,2})?$")
    inputs: dict[str, Any] = Field(default_factory=dict, max_length=30)
    tax_included: bool = False

    model_config = ConfigDict(extra="forbid")


class ProposalPresentationContract(BaseModel):
    template_key: str = Field(default="timeline", pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    locale: str = Field(default="en", pattern=r"^[a-z]{2}(?:-[A-Z]{2})?$")
    section_order: list[str] = Field(default_factory=list, max_length=100)
    visible_sections: list[str] = Field(default_factory=list, max_length=100)

    model_config = ConfigDict(extra="forbid")

    @field_validator("template_key")
    @classmethod
    def validate_presentation(cls, value: str) -> str:
        # ``classic`` remains readable for aggregate rows created before the
        # presentation vocabulary was closed.
        if value not in PRESENTATION_KEYS and value != "classic":
            raise ValueError("presentation template is not allowed")
        return value

    @field_validator("section_order", "visible_sections")
    @classmethod
    def validate_section_keys(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("presentation section keys must be unique")
        for item in value:
            if not item.replace("_", "").replace("-", "").isalnum() or not item[:1].islower():
                raise ValueError("presentation must contain safe section keys")
        return value


class ProposalDraftPayload(BaseModel):
    content: ProposalContentContract
    pricing: ProposalPricingContract
    presentation: ProposalPresentationContract

    model_config = ConfigDict(extra="forbid")

    def as_json(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


def decimal_to_minor(value: Decimal | str | float | int, *, exponent: int = 2) -> int:
    """Convert a server-side decimal amount to integer minor units deterministically."""
    quantizer = Decimal(10) ** -exponent
    return int((Decimal(str(value)).quantize(quantizer, rounding=ROUND_HALF_UP) * (10**exponent)))


__all__ = [
    "ProposalContentContract", "ProposalDraftPayload", "ProposalItineraryDay", "ProposalMediaPlacement",
    "ProposalPresentationContract", "ProposalPriceItem", "ProposalPricingContract", "ProposalSection",
    "ProposalTextBlock", "RichTextNode", "decimal_to_minor",
]
