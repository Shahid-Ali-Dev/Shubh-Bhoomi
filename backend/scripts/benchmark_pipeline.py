# backend/scripts/benchmark_pipeline.py
"""
Reproducible local benchmark comparing legacy sequential scraping vs async v2 pooled httpx scraping.
Spins up a local in-process mock HTTP server with realistic 200ms network latency, /contact subpages,
and bot-protected 403 responses so results are repeatable with zero external network flakiness.

Run:
    python backend/scripts/benchmark_pipeline.py
"""
import asyncio
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402
import requests  # noqa: E402

from app.services.async_scraper import (  # noqa: E402
    DomainRateLimiter,
    ScrapeTelemetry,
    _parse_html_contacts,
)

MOCK_DELAY_SEC = 0.20


class MockBuyerHandler(BaseHTTPRequestHandler):
    def log_message(self, _format, *_args):
        return

    def do_GET(self):
        time.sleep(MOCK_DELAY_SEC)
        if self.path.startswith("/site/blocked"):
            self.send_response(403)
            self.end_headers()
            return
        if self.path.endswith("/contact"):
            body = (
                "<html><body><h1>Contact Us</h1>"
                "<a href='mailto:procurement@mockbuyer.co.ng'>Email</a>"
                "<a href='tel:+2348012345678'>Call</a></body></html>"
            )
        else:
            idx = self.path.strip("/").split("/")[-1]
            body = (
                f"<html><body><h1>Buyer {idx} Industrial Chemicals</h1>"
                f"<p>We distribute caustic soda flakes 25kg bags COA ready.</p>"
                f"<a href='/site/{idx}/contact'>Contact Page</a></body></html>"
            )
        raw = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class HighQueueThreadingHTTPServer(ThreadingHTTPServer):
    request_queue_size = 128
    allow_reuse_address = True


def start_mock_server() -> tuple[ThreadingHTTPServer, str]:
    server = HighQueueThreadingHTTPServer(("127.0.0.1", 0), MockBuyerHandler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server, f"http://127.0.0.1:{port}"


def run_legacy_sequential(base_url: str, count: int) -> float:
    t0 = time.perf_counter()
    with requests.Session() as sess:
        for i in range(count):
            r = sess.get(f"{base_url}/site/{i}", timeout=5)
            if r.status_code == 200:
                _parse_html_contacts(r.text, r.url, "Nigeria")
                r2 = sess.get(f"{base_url}/site/{i}/contact", timeout=5)
                if r2.status_code == 200:
                    _parse_html_contacts(r2.text, r2.url, "Nigeria")
    return time.perf_counter() - t0


async def run_async_v2(base_url: str, count: int, concurrency: int = 25) -> tuple[float, dict]:
    t0 = time.perf_counter()
    tel = ScrapeTelemetry()
    sem = asyncio.Semaphore(concurrency)
    limits = httpx.Limits(max_connections=80, max_keepalive_connections=30)

    async with httpx.AsyncClient(timeout=httpx.Timeout(10.0), limits=limits) as client:

        async def _fetch_one(i: int):
            async with sem:
                u1 = f"{base_url}/site/{i}"
                u2 = f"{base_url}/site/{i}/contact"
                r1, r2 = await asyncio.gather(client.get(u1), client.get(u2))
                if r1.status_code == 200:
                    _parse_html_contacts(r1.text, str(r1.url), "Nigeria")
                    if r2.status_code == 200:
                        _parse_html_contacts(r2.text, str(r2.url), "Nigeria")
                    tel.ok += 1
                else:
                    tel.bot_protected += 1

        await asyncio.gather(*(_fetch_one(i) for i in range(count)))
    return time.perf_counter() - t0, tel.to_dict()


def main() -> None:
    server, base_url = start_mock_server()
    try:
        print("Shubh Bhoomi Scraper Benchmark (200ms simulated latency/page, home + /contact)")
        print("-" * 78)
        for n in (10, 30, 60):
            sync_s = run_legacy_sequential(base_url, n)
            async_s, _ = asyncio.run(run_async_v2(base_url, n, concurrency=25))
            speedup = sync_s / async_s if async_s > 0 else 0
            print(
                f"Buyers: {n:>3} | Sequential: {sync_s:>6.2f}s ({(n/sync_s)*60:>6.1f}/min) "
                f"| Async v2: {async_s:>5.2f}s ({(n/async_s)*60:>7.1f}/min) | Speedup: {speedup:>5.1f}x"
            )
    finally:
        server.shutdown()


if __name__ == "__main__":
    main()
