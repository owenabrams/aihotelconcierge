# Copyright 2026 Safari Client Onboarding
"""Pure-ASGI reverse-proxy subpath middleware and HTML/client URL rewriter.

Allows this FastAPI + built-Vite platform (Hotels, Safari Packages, Ops, Admin)
to run seamlessly behind a reverse-proxy subpath such as
``https://microsavings.vercel.app/aihotelconcierge`` without affecting local
development (where ``APP_BASE_PATH`` is empty and the middleware is a zero-cost
pass-through).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from starlette.types import ASGIApp, Message, Receive, Scope, Send

_APP_PREFIX_RE_GROUP = (
    r"api|hotel|safari|client|ops|admin|media|static|internal|health|healthz|readyz|hub"
)

# Match root-relative href/src/action attributes referencing internal app paths
# (or exact "/"), skipping protocol-relative "//..." and already-prefixed paths.
_HTML_ATTR_RE = re.compile(
    rf"""(?P<attr>\b(?:href|src|action)\s*=\s*)(?P<q>["'])/(?P<rest>(?:(?:{_APP_PREFIX_RE_GROUP})(?:[/?#"'\s]|$)|(?=["'])))""",
    re.IGNORECASE,
)

_HEAD_OPEN_RE = re.compile(r"<head\b[^>]*>", re.IGNORECASE)


def normalize_base_path(raw: str | None) -> str:
    """Normalize a configured mount prefix to '' or '/segment'."""
    clean = (raw or "").strip()
    if not clean or clean == "/":
        return ""
    return "/" + clean.strip("/")


def build_client_subpath_shim(base_path: str) -> str:
    """Return a lightweight inline script that prefixes runtime fetch/SSE/link calls."""
    norm = normalize_base_path(base_path)
    if not norm:
        return ""
    bp_json = json.dumps(norm)
    return (
        "<script>"
        "(function(){"
        f"var BP={bp_json};"
        "if(!BP||window.__APP_BASE_PATH__===BP)return;"
        "window.__APP_BASE_PATH__=BP;"
        "var APPS=/^\\/(?:api|hotel|safari|client|ops|admin|media|static|internal|health|healthz|readyz|hub)(?:[/?#]|$)/i;"
        "function pfx(u){"
        "if(typeof u!=='string')return u;"
        "if(u.indexOf(BP+'/')===0||u===BP)return u;"
        "if(u==='/')return BP+'/';"
        "if(u.charAt(0)==='/'&&u.charAt(1)!=='/'&&APPS.test(u))return BP+u;"
        "try{"
        "if(u.indexOf(window.location.origin+'/')===0){"
        "var rel=u.slice(window.location.origin.length);"
        "if(rel.indexOf(BP+'/')!==0&&rel!==BP&&APPS.test(rel))return window.location.origin+BP+rel;"
        "}"
        "}catch(_e){}"
        "return u;"
        "}"
        "window.__prefixAppPath=pfx;"
        "if(typeof window.fetch==='function'){"
        "var _origFetch=window.fetch.bind(window);"
        "window.fetch=function(input,init){"
        "if(typeof input==='string'){input=pfx(input);}"
        "else if(input&&typeof Request!=='undefined'&&input instanceof Request){"
        "var nu=pfx(input.url);"
        "if(nu!==input.url){input=new Request(nu,input);}"
        "}"
        "return _origFetch(input,init);"
        "};"
        "}"
        "if(typeof window.EventSource==='function'){"
        "var _OrigES=window.EventSource;"
        "window.EventSource=function(url,cfg){return new _OrigES(pfx(url),cfg);};"
        "window.EventSource.prototype=_OrigES.prototype;"
        "}"
        "if(typeof XMLHttpRequest!=='undefined'&&XMLHttpRequest.prototype.open){"
        "var _origOpen=XMLHttpRequest.prototype.open;"
        "XMLHttpRequest.prototype.open=function(method,url){"
        "var args=Array.prototype.slice.call(arguments);"
        "if(typeof url==='string')args[1]=pfx(url);"
        "return _origOpen.apply(this,args);"
        "};"
        "}"
        "if(typeof window.open==='function'){"
        "var _origWinOpen=window.open;"
        "window.open=function(url,name,specs){"
        "return _origWinOpen.call(window,typeof url==='string'?pfx(url):url,name,specs);"
        "};"
        "}"
        "document.addEventListener('click',function(ev){"
        "var t=ev.target&&ev.target.closest?ev.target.closest('a[href]'):null;"
        "if(!t)return;"
        "var h=t.getAttribute('href');"
        "if(!h)return;"
        "var nh=pfx(h);"
        "if(nh!==h)t.setAttribute('href',nh);"
        "},true);"
        "})();"
        "</script>"
    )


def rewrite_html_for_base_path(html: str, base_path: str) -> str:
    """Rewrite root-relative HTML attributes and inject the runtime client shim."""
    norm = normalize_base_path(base_path)
    if not norm or not html:
        return html

    norm_bare = norm.lstrip("/")

    def _repl_attr(match: re.Match[str]) -> str:
        rest = match.group("rest")
        if rest == norm_bare or rest.startswith(norm_bare + "/"):
            return match.group(0)
        return f"{match.group('attr')}{match.group('q')}{norm}/{rest}"

    rewritten = _HTML_ATTR_RE.sub(_repl_attr, html)
    if "__APP_BASE_PATH__" not in rewritten:
        shim = build_client_subpath_shim(norm)
        head_match = _HEAD_OPEN_RE.search(rewritten)
        if head_match:
            idx = head_match.end()
            rewritten = rewritten[:idx] + shim + rewritten[idx:]
        else:
            rewritten = shim + rewritten
    return rewritten


def _rewrite_location_value(raw_loc: str, base_path: str, request_host: str = "") -> str:
    if not raw_loc or not base_path:
        return raw_loc
    if raw_loc.startswith("//"):
        return raw_loc
    if raw_loc.startswith(("http://", "https://")):
        parsed = urlsplit(raw_loc)
        if not request_host or parsed.netloc.lower() != request_host.lower():
            return raw_loc
        path = parsed.path or "/"
        if path != base_path and not path.startswith(base_path + "/"):
            path = f"{base_path}{path}"
        if parsed.query:
            path = f"{path}?{parsed.query}"
        if parsed.fragment:
            path = f"{path}#{parsed.fragment}"
        return path
    if not raw_loc.startswith("/"):
        return raw_loc
    if raw_loc == base_path or raw_loc.startswith(base_path + "/"):
        return raw_loc
    return f"{base_path}{raw_loc}"


class SubpathPrefixMiddleware:
    """Pure ASGI middleware stripping/prefixing `base_path` cleanly for reverse proxies."""

    def __init__(self, app: ASGIApp, base_path_getter: Callable[[], str]) -> None:
        self.app = app
        self.base_path_getter = base_path_getter

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        base_path = normalize_base_path(self.base_path_getter())
        if not base_path:
            await self.app(scope, receive, send)
            return

        new_scope: dict[str, Any] = dict(scope)
        request_host = ""
        for hk, hv in scope.get("headers") or []:
            if hk.lower() == b"host":
                request_host = hv.decode("latin-1").strip()
                break
        path = new_scope.get("path") or "/"
        if path == base_path:
            new_scope["path"] = "/"
            new_scope["raw_path"] = b"/"
        elif path.startswith(base_path + "/"):
            stripped = path[len(base_path) :] or "/"
            new_scope["path"] = stripped
            new_scope["raw_path"] = stripped.encode("ascii", errors="ignore")

        if scope["type"] != "http":
            await self.app(new_scope, receive, send)
            return

        pending_start: Message | None = None
        buffer_html = False
        html_chunks: list[bytes] = []

        async def _send_wrapper(message: Message) -> None:
            nonlocal pending_start, buffer_html
            msg_type = message["type"]

            if msg_type == "http.response.start":
                headers_raw: list[tuple[bytes, bytes]] = list(message.get("headers") or [])
                content_type = ""
                updated_headers: list[tuple[bytes, bytes]] = []
                for k, v in headers_raw:
                    k_low = k.lower()
                    if k_low == b"location":
                        loc_str = v.decode("latin-1")
                        loc_new = _rewrite_location_value(
                            loc_str, base_path, request_host=request_host
                        )
                        updated_headers.append((k, loc_new.encode("latin-1")))
                    else:
                        if k_low == b"content-type":
                            content_type = v.decode("latin-1").lower()
                        updated_headers.append((k, v))

                if "text/html" in content_type:
                    buffer_html = True
                    pending_start = {
                        "type": "http.response.start",
                        "status": message["status"],
                        "headers": updated_headers,
                    }
                    return

                await send(
                    {
                        "type": "http.response.start",
                        "status": message["status"],
                        "headers": updated_headers,
                    }
                )
                return

            if msg_type == "http.response.body" and buffer_html and pending_start is not None:
                body_part = message.get("body") or b""
                if body_part:
                    html_chunks.append(body_part)
                if message.get("more_body", False):
                    return

                raw_bytes = b"".join(html_chunks)
                try:
                    decoded = raw_bytes.decode("utf-8")
                    rewritten = rewrite_html_for_base_path(decoded, base_path).encode("utf-8")
                except UnicodeDecodeError:
                    rewritten = raw_bytes

                final_headers = [
                    (k, v)
                    for k, v in pending_start["headers"]
                    if k.lower() != b"content-length"
                ]
                final_headers.append((b"content-length", str(len(rewritten)).encode("ascii")))
                await send(
                    {
                        "type": "http.response.start",
                        "status": pending_start["status"],
                        "headers": final_headers,
                    }
                )
                await send(
                    {
                        "type": "http.response.body",
                        "body": rewritten,
                        "more_body": False,
                    }
                )
                pending_start = None
                buffer_html = False
                return

            await send(message)

        await self.app(new_scope, receive, _send_wrapper)
