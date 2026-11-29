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
"""Append-only, versioned vocabulary for structured safari records.

Persisted records carry ``vocabulary_version`` so later vocabulary additions
remain interpretable. Domain models deliberately tolerate historical values;
request schemas validate values supplied by new writers.
"""

from __future__ import annotations

VOCABULARY_VERSION = "2026-08-01"

ITINERARY_STATUSES: frozenset[str] = frozenset({"needs_review", "draft", "published"})
"""Package itinerary workflow states; generic admin writes cannot set them yet."""
THING_KINDS: frozenset[str] = frozenset({"place", "wildlife", "event", "observation"})
POI_CATEGORY_SLUGS: frozenset[str] = frozenset(
    {"viewpoint", "waterhole", "ranger_post", "picnic_site", "lodge", "camp", "route", "event"}
)
SIGHTING_CATEGORY_SLUGS: frozenset[str] = frozenset(
    {"mammal", "bird", "reptile", "amphibian", "insect", "plant", "landscape", "other"}
)
SPECIES_DISPLAY_LABELS: dict[str, str] = {
    "african-buffalo": "African buffalo",
    "african-elephant": "African elephant",
    "baboon": "Baboon",
    "black-rhinoceros": "Black rhinoceros",
    "cheetah": "Cheetah",
    "chimpanzee": "Chimpanzee",
    "common-warthog": "Common warthog",
    "crocodile": "Crocodile",
    "giraffe": "Giraffe",
    "gorilla": "Gorilla",
    "hippopotamus": "Hippopotamus",
    "hyena": "Hyena",
    "leopard": "Leopard",
    "lion": "Lion",
    "ostrich": "Ostrich",
    "plains-zebra": "Plains zebra",
    "secretarybird": "Secretarybird",
    "wild-dog": "African wild dog",
    "wildebeest": "Wildebeest",
    "white-rhinoceros": "White rhinoceros",
}
SPECIES_SLUGS: frozenset[str] = frozenset(SPECIES_DISPLAY_LABELS)
TAGS: frozenset[str] = frozenset(
    {
        "big_five",
        "birding",
        "migration",
        "scenic",
        "cultural",
        "conservation",
        "family",
        "rare",
        "seasonal",
    }
)
PROVENANCE: frozenset[str] = frozenset({"operator", "guide", "client", "imported", "inferred"})
PRECISION: frozenset[str] = frozenset({"exact", "approximate", "area", "withheld"})
MODERATION_STATUSES: frozenset[str] = frozenset(
    {"draft", "pending", "approved", "rejected", "archived"}
)
# Urgency levels for operator-posted safety notices (info < warning < danger).
NOTICE_URGENCIES: frozenset[str] = frozenset({"info", "warning", "danger"})
# Kept as a compatibility export for request schemas. The closed source of
# truth lives in app.visual_surfaces, which also validates entity/surface use.
from app.visual_surfaces import IMAGE_CONFIGURABLE_SURFACES

MEDIA_USAGES: frozenset[str] = IMAGE_CONFIGURABLE_SURFACES


def validate_vocabulary_value(
    value: str | None, allowed: frozenset[str], field_name: str
) -> str | None:
    """Return a controlled value or raise a Pydantic-compatible ``ValueError``."""
    if value is not None and value not in allowed:
        raise ValueError(f"{field_name} must be one of: {', '.join(sorted(allowed))}")
    return value


def validate_vocabulary_values(
    values: list[str] | None, allowed: frozenset[str], field_name: str
) -> list[str] | None:
    """Validate a controlled string list without changing its order."""
    if values is not None:
        for value in values:
            validate_vocabulary_value(value, allowed, field_name)
    return values


__all__ = [
    "ITINERARY_STATUSES",
    "MEDIA_USAGES",
    "MODERATION_STATUSES",
    "NOTICE_URGENCIES",
    "POI_CATEGORY_SLUGS",
    "PRECISION",
    "PROVENANCE",
    "SIGHTING_CATEGORY_SLUGS",
    "SPECIES_DISPLAY_LABELS",
    "SPECIES_SLUGS",
    "TAGS",
    "THING_KINDS",
    "VOCABULARY_VERSION",
    "validate_vocabulary_value",
    "validate_vocabulary_values",
]
