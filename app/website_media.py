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
"""Website CMS media processing pipeline.

Phase 2 of the Website CMS. Turns an uploaded raster image into the two
WebP renditions the landing renderer consumes (``src800`` / ``src1600``),
with explicit, fail-fast validation so an untrusted upload can never reach
the object store un-analysed:

* ``is_decodable_image`` (Pillow actually decodes the pixels) -- rejects
  corrupt, truncated, or disguised-to-look-like-an-image payloads.
* ``MAX_IMAGE_PIXELS`` -- decompression-bomb guard (40M pixels by default;
  Pillow 12 enforces this itself, raising ``Image.DecompressionBombError``).
* EXIF orientation is applied during decode so stored renditions are always
  upright.

Only raster images are accepted. SVG is deliberately rejected: sanitising an
SVG payload to a level that is safe to serve inline is its own whole problem
(the classic `<script>`, `<foreignObject>`, event-handler, and external
reference surface) and no landing asset currently requires it. Logos and
favicons are encoded as WebP, which every evergreen browser renders fine.
"""

from __future__ import annotations

import hashlib
import io
from typing import TypedDict

from PIL import Image, ImageOps

from app.exif import image_media_type, is_decodable_image

# Landing cards are rendered at a maximum width of 1600px (see the shared
# ``src800``/``src1600`` convention in ``app/website_schema.py``); anything
# larger is downscaled, anything smaller is kept verbatim (logos/favicons are
# small and must never be upscaled).
_SRC1600_WIDTH = 1600
_SRC800_WIDTH = 800
_WEBP_QUALITY = 82
_MAX_IMAGE_PIXELS = 40_000_000


class WebsiteMediaTooLarge(Exception):
    """Raised when the uploaded source exceeds ``MEDIA_MAX_BYTES``."""

    def __init__(self, max_bytes: int) -> None:
        super().__init__(f"image exceeds the {max_bytes:,}-byte limit")
        self.max_bytes = max_bytes


class WebsiteMediaInvalid(Exception):
    """Raised when the uploaded bytes are not a decodable raster image."""


class _StoredRenditions(TypedDict):
    """Result of a successful store: everything the ``website_media`` row needs."""

    mime_type: str
    byte_size: int
    sha256: str
    width: int
    height: int
    renditions: dict[str, str]


def _open_raster(data: bytes) -> Image.Image:
    """Decode + normalise an image, raising on anything we cannot serve.

    * Verifies decodability before Pillow is asked to open (cheap, uniform).
    * Sets ``Image.MAX_IMAGE_PIXELS`` so Pillow itself raises on a
      decompression bomb.
    * Applies EXIF orientation (iOS/Safari rotate tags) and normalises the
      mode to RGBA (alpha preserved) or RGB (no alpha).
    """
    if not is_decodable_image(data):
        raise WebsiteMediaInvalid("bytes are not a decodable image")

    Image.MAX_IMAGE_PIXELS = _MAX_IMAGE_PIXELS
    try:
        image = Image.open(io.BytesIO(data))
        image = ImageOps.exif_transpose(image)
    except Image.DecompressionBombError as exc:
        raise WebsiteMediaInvalid("image exceeds the pixel safety limit") from exc
    except Exception as exc:  # Pillow raises a wide family of decoder errors
        raise WebsiteMediaInvalid("image could not be decoded") from exc

    # Never keep palette mode ("P"): transparency lives in a hacky table and
    # converting it to WebP misreads it. Normalise early.
    if image.mode in ("RGBA", "LA", "P"):
        image = image.convert("RGBA")
    else:
        image = image.convert("RGB")
    return image


def _webp_rendition(image: Image.Image, max_width: int) -> bytes:
    """Render ``image`` to WebP, never upscaling past ``max_width``.

    Decodes a fresh (rescaled) copy so the source image is not mutated and
    the ``src1600`` pass always starts from the full-resolution pixels.
    """
    width, height = image.size
    to_save = image
    if width > max_width:
        height = max(1, round(height * (max_width / width)))
        to_save = image.resize((max_width, height), Image.LANCZOS)

    buffer = io.BytesIO()
    to_save.save(buffer, format="WEBP", quality=_WEBP_QUALITY, method=4)
    return buffer.getvalue()


async def store_website_image(
    media_storage,
    *,
    company_id: str,
    media_id: str,
    data: bytes,
    max_bytes: int,
) -> _StoredRenditions:
    """Validate + render + persist a website image, returning row metadata.

    ``media_storage`` is the shared ``MediaStorage`` singleton (the same
    object-store adapter used by sighting photos). Rendition keys are
    deterministic (``{media_id}.src800`` / ``{media_id}.src1600``) so the
    serving route can reconstruct them from the media row alone.
    """
    if len(data) > max_bytes:
        raise WebsiteMediaTooLarge(max_bytes)

    image = _open_raster(data)
    width, height = image.size

    src800 = _webp_rendition(image, _SRC800_WIDTH)
    src1600 = _webp_rendition(image, _SRC1600_WIDTH)
    sha256 = hashlib.sha256(data).hexdigest()
    mime_type = image_media_type(data) or "image/jpeg"
    case_id = f"website/{company_id}"
    renditions = {
        "src800": f"{media_id}.src800",
        "src1600": f"{media_id}.src1600",
    }

    await media_storage.put(case_id, renditions["src800"], src800, "image/webp")
    await media_storage.put(case_id, renditions["src1600"], src1600, "image/webp")

    return {
        "mime_type": mime_type,
        "byte_size": len(data),
        "sha256": sha256,
        "width": width,
        "height": height,
        "renditions": renditions,
    }


__all__ = [
    "WebsiteMediaInvalid",
    "WebsiteMediaTooLarge",
    "store_website_image",
]
