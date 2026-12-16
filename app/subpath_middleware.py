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
    r"api|hotel|safari|client|ops|admin|media|static|internal|health|healthz|readyz|hub|docs|openapi\.json|redoc"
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
    """Return a lightweight inline script that prefixes runtime fetch/DOM/media/link calls."""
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
        "var APPS=/^\\/(?:api|hotel|safari|client|ops|admin|media|static|internal|health|healthz|readyz|hub|docs|openapi\\.json|redoc)(?:[/?#]|$)/i;"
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
        "function pfxSrcset(v){"
        "if(typeof v!=='string'||!v)return v;"
        "return v.split(',').map(function(part){"
        "var tr=part.trim();"
        "if(!tr)return part;"
        "var m=tr.match(/^(\\S+)([\\s\\S]*)$/);"
        "return m?(pfx(m[1])+m[2]):part;"
        "}).join(', ');"
        "}"
        "function pfxCssUrls(v){"
        "if(typeof v!=='string'||v.indexOf('url(')===-1)return v;"
        "return v.replace(/url\\(\\s*(['\"]?)(\\/[^)'\"\\s]+)\\1\\s*\\)/gi,function(_m,q,u){"
        "return 'url('+q+pfx(u)+q+')';"
        "});"
        "}"
        "window.__prefixAppPath=pfx;"
        "window.__appUrl=function(u){"
        "var p=pfx(u);"
        "if(typeof p==='string'&&p.charAt(0)==='/')return window.location.origin+p;"
        "return p;"
        "};"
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
        "if(typeof window.Worker==='function'){"
        "var _OrigWorker=window.Worker;"
        "window.Worker=function(url,opts){return new _OrigWorker(typeof url==='string'?pfx(url):url,opts);};"
        "window.Worker.prototype=_OrigWorker.prototype;"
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
        "if(typeof Element!=='undefined'&&Element.prototype.setAttribute){"
        "var _origSetAttr=Element.prototype.setAttribute;"
        "Element.prototype.setAttribute=function(name,val){"
        "var low=typeof name==='string'?name.toLowerCase():'';"
        "if(typeof val==='string'){"
        "if(low==='src'||low==='href'||low==='poster'||low==='action'){val=pfx(val);}"
        "else if(low==='srcset'){val=pfxSrcset(val);}"
        "else if(low==='style'){val=pfxCssUrls(val);}"
        "}"
        "return _origSetAttr.call(this,name,val);"
        "};"
        "}"
        "function patchProp(proto,prop,fn){"
        "try{"
        "if(!proto)return;"
        "var d=Object.getOwnPropertyDescriptor(proto,prop);"
        "if(!d||!d.set||!d.get||d.configurable===false)return;"
        "Object.defineProperty(proto,prop,{"
        "configurable:true,enumerable:d.enumerable,"
        "get:function(){return d.get.call(this);},"
        "set:function(v){return d.set.call(this,typeof v==='string'?fn(v):v);}"
        "});"
        "}catch(_e){}"
        "}"
        "if(typeof HTMLImageElement!=='undefined'){patchProp(HTMLImageElement.prototype,'src',pfx);patchProp(HTMLImageElement.prototype,'srcset',pfxSrcset);}"
        "if(typeof HTMLSourceElement!=='undefined'){patchProp(HTMLSourceElement.prototype,'src',pfx);patchProp(HTMLSourceElement.prototype,'srcset',pfxSrcset);}"
        "if(typeof HTMLVideoElement!=='undefined'){patchProp(HTMLVideoElement.prototype,'src',pfx);patchProp(HTMLVideoElement.prototype,'poster',pfx);}"
        "if(typeof HTMLAudioElement!=='undefined'){patchProp(HTMLAudioElement.prototype,'src',pfx);}"
        "if(typeof HTMLIFrameElement!=='undefined'){patchProp(HTMLIFrameElement.prototype,'src',pfx);}"
        "if(typeof HTMLAnchorElement!=='undefined'){patchProp(HTMLAnchorElement.prototype,'href',pfx);}"
        "if(typeof HTMLLinkElement!=='undefined'){patchProp(HTMLLinkElement.prototype,'href',pfx);}"
        "if(typeof HTMLScriptElement!=='undefined'){patchProp(HTMLScriptElement.prototype,'src',pfx);}"
        "if(typeof HTMLFormElement!=='undefined'){patchProp(HTMLFormElement.prototype,'action',pfx);}"
        "if(typeof CSSStyleDeclaration!=='undefined'){"
        "if(CSSStyleDeclaration.prototype.setProperty){"
        "var _origSetProp=CSSStyleDeclaration.prototype.setProperty;"
        "CSSStyleDeclaration.prototype.setProperty=function(p,v,pri){"
        "return _origSetProp.call(this,p,typeof v==='string'?pfxCssUrls(v):v,pri);"
        "};"
        "}"
        "patchProp(CSSStyleDeclaration.prototype,'backgroundImage',pfxCssUrls);"
        "patchProp(CSSStyleDeclaration.prototype,'background',pfxCssUrls);"
        "}"
        "function rewriteEl(el){"
        "if(!el||el.nodeType!==1)return;"
        "['src','href','poster','action'].forEach(function(a){"
        "var cur=el.getAttribute&&el.getAttribute(a);"
        "if(cur){var nxt=pfx(cur);if(nxt!==cur)el.setAttribute(a,nxt);}"
        "});"
        "var ss=el.getAttribute&&el.getAttribute('srcset');"
        "if(ss){var nss=pfxSrcset(ss);if(nss!==ss)el.setAttribute('srcset',nss);}"
        "var st=el.getAttribute&&el.getAttribute('style');"
        "if(st&&st.indexOf('url(')!==-1){var nst=pfxCssUrls(st);if(nst!==st)el.setAttribute('style',nst);}"
        "}"
        "if(typeof MutationObserver!=='undefined'&&document.documentElement){"
        "var _obs=new MutationObserver(function(muts){"
        "for(var i=0;i<muts.length;i++){"
        "var added=muts[i].addedNodes;"
        "for(var j=0;j<added.length;j++){"
        "var n=added[j];"
        "if(!n||n.nodeType!==1)continue;"
        "rewriteEl(n);"
        "if(n.querySelectorAll){"
        "var desc=n.querySelectorAll('[src],[srcset],[href],[poster],[action],[style]');"
        "for(var k=0;k<desc.length;k++)rewriteEl(desc[k]);"
        "}"
        "}"
        "}"
        "});"
        "_obs.observe(document.documentElement,{childList:true,subtree:true});"
        "}"
        "if(window.history){"
        "['pushState','replaceState'].forEach(function(m){"
        "if(typeof window.history[m]==='function'){"
        "var origH=window.history[m].bind(window.history);"
        "window.history[m]=function(st,ti,url){"
        "return origH(st,ti,typeof url==='string'?pfx(url):url);"
        "};"
        "}"
        "});"
        "}"
        "function fixAnchor(t){"
        "if(!t)return;"
        "var h=t.getAttribute('href');"
        "if(!h)return;"
        "var nh=pfx(h);"
        "if(nh!==h)t.setAttribute('href',nh);"
        "}"
        "document.addEventListener('click',function(ev){fixAnchor(ev.target&&ev.target.closest?ev.target.closest('a[href]'):null);},true);"
        "document.addEventListener('auxclick',function(ev){fixAnchor(ev.target&&ev.target.closest?ev.target.closest('a[href]'):null);},true);"
        "document.addEventListener('submit',function(ev){"
        "var f=ev.target&&ev.target.closest?ev.target.closest('form'):null;"
        "if(!f)return;"
        "var a=f.getAttribute('action');"
        "if(a){var na=pfx(a);if(na!==a)f.setAttribute('action',na);}"
        "},true);"
        "if(window.navigation&&typeof window.navigation.addEventListener==='function'){"
        "try{"
        "window.navigation.addEventListener('navigate',function(ev){"
        "var du=ev.destination&&ev.destination.url;"
        "if(!du||typeof du!=='string')return;"
        "var origin=window.location.origin;"
        "if(du.indexOf(origin+'/')!==0)return;"
        "var rel=du.slice(origin.length);"
        "if(rel.indexOf(BP+'/')===0||rel===BP||!APPS.test(rel))return;"
        "if(ev.cancelable){ev.preventDefault();window.location.replace(origin+BP+rel);}"
        "});"
        "}catch(_e){}"
        "}"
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
        loc_hostname = (parsed.hostname or "").lower()
        allowed_hosts = {
            h.strip().split(":", 1)[0].lower()
            for h in request_host.split(",")
            if h.strip()
        }
        is_same_host = bool(
            loc_hostname
            and (loc_hostname in allowed_hosts or loc_hostname.endswith(".onrender.com"))
        )
        if not is_same_host:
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
        host_candidates: list[str] = []
        for hk, hv in scope.get("headers") or []:
            hk_low = hk.lower()
            if hk_low in (b"host", b"x-forwarded-host"):
                val = hv.decode("latin-1").strip()
                if val:
                    host_candidates.append(val)
        request_host = ",".join(host_candidates)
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
