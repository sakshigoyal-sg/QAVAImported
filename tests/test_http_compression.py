"""core/http_compression.py - gzip only text-like payloads, never binaries / partial content."""
import gzip

import httpx
import pytest
from starlette.applications import Starlette
from starlette.responses import Response, StreamingResponse
from starlette.routing import Route

from core.http_compression import SelectiveGZipMiddleware, is_compressible

BIG_TEXT = ("portal row " * 400).encode()          # ~4.4 KB, compresses very well
BIG_BINARY = bytes(range(256)) * 20                # 5 KB of "already compressed"-style payload


def _app():
    async def js(request):
        return Response(BIG_TEXT, media_type="application/javascript")

    async def small(request):
        return Response(b'{"ok": true}', media_type="application/json")

    async def xlsx(request):
        return Response(BIG_BINARY, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    async def csv_stream(request):
        def gen():
            for _ in range(5):
                yield BIG_TEXT
        return StreamingResponse(gen(), media_type="text/csv")

    async def partial(request):
        return Response(BIG_TEXT, status_code=206, media_type="text/plain",
                        headers={"Content-Range": "bytes 0-4399/9999"})

    async def pre_encoded(request):
        return Response(gzip.compress(BIG_TEXT), media_type="application/json",
                        headers={"Content-Encoding": "gzip"})

    async def sse(request):
        return Response(BIG_TEXT, media_type="text/event-stream")

    app = Starlette(routes=[Route("/app.js", js), Route("/small", small), Route("/report.xlsx", xlsx),
                            Route("/export.csv", csv_stream), Route("/partial", partial),
                            Route("/pre", pre_encoded), Route("/events", sse)])
    app.add_middleware(SelectiveGZipMiddleware, minimum_size=1024, compresslevel=5)
    return app


async def _get(path, accept="gzip"):
    transport = httpx.ASGITransport(app=_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        return await c.get(path, headers={"Accept-Encoding": accept})


def test_is_compressible_classification():
    for ok in ("text/html", "text/css; charset=utf-8", "text/csv", "application/json", "application/javascript",
               "application/problem+json", "image/svg+xml", "application/xml", "application/atom+xml"):
        assert is_compressible(ok), ok
    for no in ("", "application/octet-stream", "application/zip", "application/pdf", "image/png", "image/webp",
               "video/mp4", "font/woff2", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"):
        assert not is_compressible(no), no


@pytest.mark.anyio
async def test_text_assets_are_gzipped_and_roundtrip():
    r = await _get("/app.js")
    assert r.headers["content-encoding"] == "gzip" and "Accept-Encoding" in r.headers.get("vary", "")
    assert r.content == BIG_TEXT                      # httpx transparently decodes
    assert int(r.headers["content-length"]) < len(BIG_TEXT) // 4


@pytest.mark.anyio
async def test_client_without_gzip_gets_identity():
    r = await _get("/app.js", accept="identity")
    assert "content-encoding" not in r.headers and r.content == BIG_TEXT


@pytest.mark.anyio
async def test_small_responses_are_left_alone():
    r = await _get("/small")
    assert "content-encoding" not in r.headers and r.json() == {"ok": True}


@pytest.mark.anyio
async def test_binary_downloads_are_never_recompressed():
    r = await _get("/report.xlsx")
    assert "content-encoding" not in r.headers and r.content == BIG_BINARY
    assert int(r.headers["content-length"]) == len(BIG_BINARY)


@pytest.mark.anyio
async def test_streaming_csv_is_gzipped():
    r = await _get("/export.csv")
    assert r.headers["content-encoding"] == "gzip" and r.content == BIG_TEXT * 5


@pytest.mark.anyio
async def test_partial_content_and_preencoded_and_event_streams_pass_through():
    p = await _get("/partial")
    assert p.status_code == 206 and "content-encoding" not in p.headers and p.content == BIG_TEXT

    pre = await _get("/pre")                          # the booth catalogue is served pre-gzipped
    assert pre.headers["content-encoding"] == "gzip" and pre.content == BIG_TEXT   # decoded exactly once

    s = await _get("/events")
    assert "content-encoding" not in s.headers and s.content == BIG_TEXT
