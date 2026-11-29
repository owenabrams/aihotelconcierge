"""Media processing primitives (Task 17): ffmpeg/Pillow + fail-closed budgets.

Photo derivatives are generated with Pillow (still-image resize/WebP encode is
deterministic and does not need an external binary). Video transcoding and
poster-frame extraction run through ``ffmpeg`` (with ``ffprobe`` for the
duration budget check) and fail closed — ``MediaProcessingUnavailableError`` is
raised when the binaries are missing, and the durable job layer converts that
into a ``failed`` job with a ``ffmpeg_unavailable``/``ffprobe_unavailable``
failure code rather than crashing or fabricating output.

Nothing here performs network I/O. Every function that talks to an external
binary is synchronous and small so the worker can run it under
``asyncio.to_thread``.
"""

from __future__ import annotations

import hashlib
import io
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from PIL import Image, ImageOps

from app.settings import Settings

# Sized WebP variants for memoir/reflection surfaces (mirrors the website-media
# ``src800``/``src1600`` convention while adding a small card render).
PHOTO_VARIANT_WIDTHS: tuple[tuple[str, int], ...] = (
    ("src480", 480),
    ("src800", 800),
    ("src1600", 1600),
)

_WEBP_QUALITY = 82
_IMAGE_MAX_PIXELS = 40_000_000
_FFMPEG_TIMEOUT_SECONDS = 120

# Pillow 10 removed the ``Image.LANCZOS`` alias in favor of the ``Resampling``
# enum. Resolve once so derivatives work on both modern and older Pillow.
_LANCZOS = getattr(Image, "Resampling", Image).LANCZOS


class MediaProcessingUnavailableError(RuntimeError):
    """Raised when a required external binary/provider is not available."""


@dataclass(frozen=True, slots=True)
class ProcessingBudget:
    """Fail-closed bounds for one processing pass (never unbounded)."""

    max_source_bytes: int
    max_video_seconds: float | None
    max_variants: int
    max_output_bytes: int


def processing_budget_from_settings(settings: Settings) -> ProcessingBudget:
    return ProcessingBudget(
        max_source_bytes=settings.MEDIA_PROCESSING_MAX_SOURCE_BYTES,
        max_video_seconds=float(settings.MEDIA_PROCESSING_MAX_VIDEO_SECONDS)
        if settings.MEDIA_PROCESSING_MAX_VIDEO_SECONDS
        else None,
        max_variants=settings.MEDIA_PROCESSING_MAX_VARIANTS,
        max_output_bytes=settings.MEDIA_PROCESSING_MAX_OUTPUT_BYTES,
    )


def budget_reasons(
    budget: ProcessingBudget,
    *,
    source_bytes: int,
    video_seconds: float | None = None,
    variant_count: int = 0,
    output_bytes: int = 0,
) -> list[str]:
    """Return the exceeded dimensions (empty means within budget)."""

    reasons: list[str] = []
    if source_bytes > budget.max_source_bytes:
        reasons.append("source_bytes_over_budget")
    if (
        budget.max_video_seconds is not None
        and video_seconds is not None
        and video_seconds > budget.max_video_seconds
    ):
        reasons.append("video_duration_over_budget")
    if variant_count > budget.max_variants:
        reasons.append("variant_count_over_budget")
    if output_bytes > budget.max_output_bytes:
        reasons.append("output_bytes_over_budget")
    return reasons


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def ffprobe_available() -> bool:
    return shutil.which("ffprobe") is not None


def probe_video_duration(data: bytes, *, ffprobe_bin: str | None = None) -> float | None:
    """Return the source video duration in seconds, or ``None`` if unavailable."""

    binary = ffprobe_bin or shutil.which("ffprobe")
    if not binary:
        return None
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=True) as source:
        source.write(data)
        source.flush()
        result = subprocess.run(  # noqa: S603 - fixed arg vector, no shell
            [
                binary,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                source.name,
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    if result.returncode != 0:
        return None
    try:
        return float(result.stdout.strip())
    except ValueError:
        return None


def photo_derivatives(data: bytes) -> dict[str, bytes]:
    """Render the sized WebP variants for a photo source."""

    Image.MAX_IMAGE_PIXELS = _IMAGE_MAX_PIXELS
    try:
        source_image = Image.open(io.BytesIO(data))
        image: Image.Image = ImageOps.exif_transpose(source_image)
        image.load()
    except Exception as exc:  # Pillow raises a wide family of decoder errors
        raise MediaProcessingUnavailableError("photo source is not decodable") from exc
    if image.mode in ("RGBA", "LA", "P"):
        image = image.convert("RGBA")
    else:
        image = image.convert("RGB")

    variants: dict[str, bytes] = {}
    width, height = image.size
    for name, max_width in PHOTO_VARIANT_WIDTHS:
        to_save = image
        if width > max_width:
            target_height = max(1, round(height * (max_width / width)))
            to_save = image.resize((max_width, target_height), _LANCZOS)
        buffer = io.BytesIO()
        to_save.save(buffer, format="WEBP", quality=_WEBP_QUALITY, method=4)
        variants[name] = buffer.getvalue()
    return variants


def _run_ffmpeg(
    args: list[str],
    *,
    data: bytes,
    input_suffix: str,
    output_suffix: str,
    ffmpeg_bin: str | None = None,
) -> bytes:
    binary = ffmpeg_bin or shutil.which("ffmpeg")
    if not binary:
        raise MediaProcessingUnavailableError("ffmpeg_unavailable")
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        source_path = root / f"source{input_suffix}"
        output_path = root / f"output{output_suffix}"
        source_path.write_bytes(data)
        result = subprocess.run(  # noqa: S603 - fixed arg vector, no shell
            [binary, "-y", "-i", str(source_path), *args, str(output_path)],
            capture_output=True,
            timeout=_FFMPEG_TIMEOUT_SECONDS,
            check=False,
        )
        if result.returncode != 0 or not output_path.is_file():
            raise MediaProcessingUnavailableError(
                f"ffmpeg failed ({result.returncode}): "
                f"{result.stderr.decode('utf-8', 'replace')[:500]}"
            )
        return output_path.read_bytes()


def transcode_video(data: bytes, *, ffmpeg_bin: str | None = None) -> bytes:
    """Transcode a video source into an H.264 MP4 derivative."""

    return _run_ffmpeg(
        [
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "28",
            "-movflags",
            "+faststart",
            "-an",
        ],
        data=data,
        input_suffix=".mp4",
        output_suffix=".mp4",
        ffmpeg_bin=ffmpeg_bin,
    )


def poster_frame(data: bytes, *, ffmpeg_bin: str | None = None) -> bytes:
    """Extract a single poster frame from a video source."""

    return _run_ffmpeg(
        ["-frames:v", "1", "-q:v", "2"],
        data=data,
        input_suffix=".mp4",
        output_suffix=".jpg",
        ffmpeg_bin=ffmpeg_bin,
    )


def transcribe(data: bytes, *, provider_available: bool = False) -> str | None:
    """Return a caption/transcript for ``data``, or ``None`` when unavailable.

    Kept as an explicit no-op boundary: transcription requires an approved
    provider, and absence (the default) must never fail processing. ``data``
    is unreferenced today but kept in the signature so the provider hook can
    consume the same source bytes when one is configured.
    """

    if not provider_available:
        return None
    # No transcription provider is wired yet; a transcript must never be
    # fabricated, so the boundary returns None rather than a placeholder.
    return None


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class MediaProcessors(Protocol):
    """The processing operations the job runner depends on.

    The protocol lets unit tests inject deterministic fakes (no ffmpeg/GCS) and
    lets the real runner fail closed when an external binary is absent.
    """

    def photo_derivatives(self, data: bytes) -> dict[str, bytes]: ...

    def transcode_video(self, data: bytes) -> bytes: ...

    def poster_frame(self, data: bytes) -> bytes: ...

    def transcribe(self, data: bytes) -> str | None: ...

    def ffmpeg_available(self) -> bool: ...

    def ffprobe_available(self) -> bool: ...

    def probe_video_duration(self, data: bytes) -> float | None: ...


class DefaultMediaProcessors:
    """Real processors backed by Pillow/ffmpeg/ffprobe."""

    def photo_derivatives(self, data: bytes) -> dict[str, bytes]:
        return photo_derivatives(data)

    def transcode_video(self, data: bytes) -> bytes:
        return transcode_video(data)

    def poster_frame(self, data: bytes) -> bytes:
        return poster_frame(data)

    def transcribe(self, data: bytes) -> str | None:
        # No transcription provider is configured; absence never fails a job.
        return transcribe(data, provider_available=False)

    def ffmpeg_available(self) -> bool:
        return ffmpeg_available()

    def ffprobe_available(self) -> bool:
        return ffprobe_available()

    def probe_video_duration(self, data: bytes) -> float | None:
        return probe_video_duration(data)


__all__ = [
    "DefaultMediaProcessors",
    "MediaProcessingUnavailableError",
    "MediaProcessors",
    "PHOTO_VARIANT_WIDTHS",
    "ProcessingBudget",
    "budget_reasons",
    "ffmpeg_available",
    "ffprobe_available",
    "photo_derivatives",
    "poster_frame",
    "probe_video_duration",
    "processing_budget_from_settings",
    "sha256_hex",
    "transcode_video",
    "transcribe",
]
