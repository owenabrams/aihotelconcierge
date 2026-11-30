# Copyright 2026 Safari Client Onboarding
"""Integration tests for production reverse-proxy subpath (`/aihotelconcierge`), Neon pooler URL normalization, and Vite subpath builds."""

from __future__ import annotations

import mimetypes
import pathlib
import re

import pytest
from httpx import ASGITransport, AsyncClient

from app.db import _normalize_database_url, create_all_tables
from app.fast_api_app import app
from app.settings import Settings, get_settings
from app.subpath_middleware import (
    _rewrite_location_value,
    build_client_subpath_shim,
    normalize_base_path,
    rewrite_html_for_base_path,
)

RAW_EMOJI_PATTERN = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")


def test_app_base_path_and_neon_pooler_normalization() -> None:
    """Verify APP_BASE_PATH validation and Neon direct vs `-pooler` asyncpg args."""
    assert normalize_base_path("") == ""
    assert normalize_base_path("/") == ""
    assert normalize_base_path("aihotelconcierge/") == "/aihotelconcierge"
    assert normalize_base_path("/aihotelconcierge/") == "/aihotelconcierge"

    s = Settings(APP_BASE_PATH="aihotelconcierge/")
    assert s.APP_BASE_PATH == "/aihotelconcierge"

    direct_url, direct_args = _normalize_database_url(
        "postgresql://user:pass@ep-cool-pine-1234.us-east-2.aws.neon.tech/aihotelconcierge?sslmode=require&channel_binding=require"
    )
    assert direct_url.startswith("postgresql+asyncpg://")
    assert "sslmode" not in direct_url
    assert direct_args.get("ssl") is True
    assert "statement_cache_size" not in direct_args

    pooler_url, pooler_args = _normalize_database_url(
        "postgresql://user:pass@ep-cool-pine-1234-pooler.us-east-2.aws.neon.tech/aihotelconcierge?sslmode=require"
    )
    assert pooler_url.startswith("postgresql+asyncpg://")
    assert pooler_args.get("ssl") is True
    assert pooler_args.get("statement_cache_size") == 0


def test_html_rewriter_prefixes_app_paths_once_and_preserves_external_urls() -> None:
    """Ensure HTML rewriter prefixes internal paths cleanly without double-prefixing or mutating external URLs."""
    sample = (
        '<html><head><title>Test</title></head><body>'
        '<a href="/hotel/khotels">KHotels</a>'
        '<a href="/aihotelconcierge/hotel/josire">Josire</a>'
        '<a href="/safari">Safari</a>'
        '<a href="https://example.com/external">Ext</a>'
        '<img src="/media/test.jpg">'
        '<form action="/api/stays/lookup"></form>'
        "</body></html>"
    )
    out = rewrite_html_for_base_path(sample, "/aihotelconcierge")
    assert 'href="/aihotelconcierge/hotel/khotels"' in out
    assert 'href="/aihotelconcierge/hotel/josire"' in out
    assert "/aihotelconcierge/aihotelconcierge" not in out
    assert 'href="/aihotelconcierge/safari"' in out
    assert 'src="/aihotelconcierge/media/test.jpg"' in out
    assert 'action="/aihotelconcierge/api/stays/lookup"' in out
    assert 'href="https://example.com/external"' in out
    assert 'var BP="/aihotelconcierge"' in out
    assert "window.__APP_BASE_PATH__=BP" in out


@pytest.mark.asyncio
async def test_subpath_middleware_routes_hub_hotels_safari_and_json_apis() -> None:
    """Verify full `/aihotelconcierge` subpath routing for Portal Hub, Hotels, Safari, and JSON APIs."""
    await create_all_tables()
    settings = get_settings()
    prev_base_path = settings.APP_BASE_PATH
    settings.APP_BASE_PATH = "/aihotelconcierge"
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            # 1. Portal Hub at /aihotelconcierge and stripped /
            for hub_url in ("/aihotelconcierge", "/"):
                res = await client.get(hub_url)
                assert res.status_code == 200, hub_url
                assert "/aihotelconcierge/hotel" in res.text
                assert "/aihotelconcierge/safari" in res.text
                assert "/aihotelconcierge/ops/" in res.text
                assert "/aihotelconcierge/admin/" in res.text
                assert 'var BP="/aihotelconcierge"' in res.text
                assert not RAW_EMOJI_PATTERN.search(res.text)

            # 2. Dedicated /safari route rewrites Location header cleanly under subpath
            saf_res = await client.get("/aihotelconcierge/safari", follow_redirects=False)
            assert saf_res.status_code in (302, 307)
            loc = saf_res.headers.get("location", "")
            assert loc.startswith("/aihotelconcierge/client/")
            assert "outfitter=" in loc

            # 3. Hotel Fleet & Portals inject runtime shim and rewrite root-relative links
            for path in (
                "/aihotelconcierge/hotel",
                "/aihotelconcierge/hotel/khotels",
                "/aihotelconcierge/hotel/josire",
                "/aihotelconcierge/hotel/khotels/guest",
                "/aihotelconcierge/hotel/khotels/ops",
            ):
                r = await client.get(path)
                assert r.status_code == 200, path
                assert 'var BP="/aihotelconcierge"' in r.text
                assert not RAW_EMOJI_PATTERN.search(r.text)
                if path == "/aihotelconcierge/hotel":
                    assert 'href="/aihotelconcierge/docs"' in r.text
                    assert 'href="/docs"' not in r.text

            chk = await client.get("/aihotelconcierge/hotel/khotels/checkout")
            assert chk.status_code == 200
            assert "let targetRef =" in chk.text
            assert "const targetRef =" not in chk.text
            assert "window.__prefixAppPath(rel)" in chk.text

            # 4. JSON APIs stay pure JSON without HTML injection
            api_res = await client.get("/aihotelconcierge/api/properties/prop_khotels_entebbe/landing")
            assert api_res.status_code == 200
            assert "application/json" in api_res.headers.get("content-type", "")
            assert api_res.json().get("property", {}).get("id") == "prop_khotels_entebbe"

            hz = await client.get("/aihotelconcierge/healthz")
            assert hz.status_code == 200
            assert hz.json()["status"] == "ok"
    finally:
        settings.APP_BASE_PATH = prev_base_path


def test_location_rewriter_handles_same_host_and_external_redirects() -> None:
    """Verify Starlette same-host absolute redirects are converted to subpath paths while external URLs stay intact."""
    host = "aihotelconcierge-api.onrender.com"
    assert (
        _rewrite_location_value(f"https://{host}/ops/", "/aihotelconcierge", request_host=host)
        == "/aihotelconcierge/ops/"
    )
    assert (
        _rewrite_location_value(
            f"https://{host}/client/?outfitter=bigtensafaris#hero",
            "/aihotelconcierge",
            request_host=host,
        )
        == "/aihotelconcierge/client/?outfitter=bigtensafaris#hero"
    )
    assert (
        _rewrite_location_value(
            f"https://{host}/aihotelconcierge/admin/",
            "/aihotelconcierge",
            request_host=host,
        )
        == "/aihotelconcierge/admin/"
    )
    ext = "https://checkout.stripe.com/c/pay/cs_123"
    assert _rewrite_location_value(ext, "/aihotelconcierge", request_host=host) == ext


def test_mime_types_and_dom_media_shim_registered() -> None:
    """Verify web image/3D MIME types and runtime DOM src/srcset rewriting hooks are present."""
    assert mimetypes.guess_type("hero.webp")[0] == "image/webp"
    assert mimetypes.guess_type("safari.glb")[0] == "model/gltf-binary"

    shim = build_client_subpath_shim("/aihotelconcierge")
    for token in (
        "pfxSrcset",
        "HTMLImageElement",
        "HTMLSourceElement",
        "setAttribute",
        "MutationObserver",
        "pushState",
        "replaceState",
        "auxclick",
        "submit",
        "window.navigation",
        "docs",
    ):
        assert token in shim, f"Missing {token} in client subpath shim"


def test_no_unguarded_root_navigation_or_origin_paths_in_codebase() -> None:
    """Ensure no Python template or frontend module emits unprefixed root JS redirects or origin URLs."""
    banned = [
        ("location_root_assign", re.compile(r"""(?:window\.)?location(?:\.href\s*=|\.(?:assign|replace)\s*\()\s*[`'"](?:/(?!aihotelconcierge(?:/|$)|/))""")),
        ("origin_plus_root_path", re.compile(r"""window\.location\.origin\s*\+\s*[`'"]/(?:hotel|safari|client|ops|admin|api|media|static|hub|docs)""")),
        ("origin_tpl_root_path", re.compile(r"""\$\{\{?window\.location\.origin\}?\}/(?:hotel|safari|client|ops|admin|api|media|static|hub|docs)""")),
        ("history_root_state", re.compile(r"""history\.(?:pushState|replaceState)\([^)]*,\s*[`'"](?:/(?!aihotelconcierge(?:/|$)|/))""")),
    ]
    roots = (
        pathlib.Path("app"),
        pathlib.Path("frontend/client-portal/src"),
        pathlib.Path("frontend/ops-portal/src"),
        pathlib.Path("frontend/admin-portal/src"),
    )
    offenders: list[str] = []
    for root in roots:
        for file_path in sorted(root.rglob("*")):
            if not file_path.is_file() or file_path.suffix not in (".py", ".ts", ".tsx", ".js", ".jsx"):
                continue
            if any(part in ("static", "__pycache__", "__tests__") for part in file_path.parts):
                continue
            txt = file_path.read_text(encoding="utf-8", errors="ignore")
            for lineno, line in enumerate(txt.splitlines(), 1):
                for label, rx in banned:
                    if rx.search(line):
                        offenders.append(f"{file_path}:{lineno} [{label}] {line.strip()[:120]}")
    assert not offenders, "Found unguarded root subpath navigation/URLs:\n" + "\n".join(offenders)


def test_new_deployment_files_have_zero_raw_emojis() -> None:
    """Enforce zero raw Unicode emojis in new deployment middleware, render blueprint, and docs."""
    for rel in (
        "app/subpath_middleware.py",
        "render.yaml",
        "deployment/RENDER_VERCEL_DEPLOY_GUIDE.md",
    ):
        txt = pathlib.Path(rel).read_text(encoding="utf-8")
        assert not RAW_EMOJI_PATTERN.search(txt), f"Unexpected raw emoji in {rel}"
