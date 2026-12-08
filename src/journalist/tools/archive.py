"""Fetch a URL and archive what came back (technical-discovery D7).

The body is kept on disk under `<data_dir>/archive/<sha[:2]>/<sha256>`, and its extracted text in the database,
so a quote can be re-checked later without fetching again. A source is one URL within one assignment; each
distinct body fetched from it is a `source_document`.
"""

import hashlib
import ipaddress
import socket
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx
import psycopg

from journalist.ids import new_id
from journalist.tools import text as textlib


class FetchError(RuntimeError):
    pass


@dataclass(frozen=True)
class Fetched:
    url: str                 # as asked
    final_url: str           # after redirects
    status: int
    content_type: str
    body: bytes
    fetched_at: datetime


class Fetcher:
    def __init__(self, *, timeout_s: float = 30, max_bytes: int = 20_000_000, user_agent: str = "aij-research/0.1",
                 transport: httpx.BaseTransport | None = None, check_host: bool = True):
        self.max_bytes = max_bytes
        self.check_host = check_host and transport is None
        self._client = httpx.Client(
            timeout=timeout_s, follow_redirects=True, max_redirects=5, transport=transport,
            headers={"User-Agent": user_agent, "Accept": "text/html,application/pdf,text/plain;q=0.9,*/*;q=0.5"},
            event_hooks={"request": [self._guard]},
        )

    def _guard(self, request: httpx.Request) -> None:
        # Runs for every hop, so a redirect cannot lead into the local network either.
        check_url(str(request.url), resolve=self.check_host)

    def fetch(self, url: str) -> Fetched:
        check_url(url, resolve=False)
        try:
            with self._client.stream("GET", url) as r:
                chunks, size = [], 0
                for chunk in r.iter_bytes():
                    size += len(chunk)
                    if size > self.max_bytes:
                        raise FetchError(f"{url}: larger than {self.max_bytes} bytes")
                    chunks.append(chunk)
                if r.status_code >= 400:
                    raise FetchError(f"{url}: HTTP {r.status_code}")
                return Fetched(url, str(r.url), r.status_code, r.headers.get("content-type", ""), b"".join(chunks),
                               datetime.now(timezone.utc))
        except httpx.HTTPError as exc:
            raise FetchError(f"{url}: {type(exc).__name__}: {exc}") from exc

    def close(self) -> None:
        self._client.close()


def check_url(url: str, *, resolve: bool) -> None:
    """Only public http(s) addresses. URLs come from pages the model read, so they are not trusted."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise FetchError(f"{url}: only http and https URLs are fetched")
    host = p.hostname
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise FetchError(f"{url}: local addresses are not fetched")
    addresses = []
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        if resolve:
            try:
                addresses = [ipaddress.ip_address(info[4][0]) for info in socket.getaddrinfo(host, None)]
            except socket.gaierror as exc:
                raise FetchError(f"{url}: cannot resolve {host}") from exc
    if any(not a.is_global for a in addresses):
        raise FetchError(f"{url}: {host} is not a public address")


def archive(conn: psycopg.Connection, data_dir: Path, assignment_id: str, fetched: Fetched) -> dict:
    """Store a fetched body and its text; return the source_document row (existing if the same body was seen)."""
    sha = hashlib.sha256(fetched.body).hexdigest()
    path = data_dir / "archive" / sha[:2] / sha
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(fetched.body)
        tmp.replace(path)
    text, title, extractor = textlib.extract(fetched.content_type, fetched.body)
    with conn.transaction():
        conn.execute(
            """
            INSERT INTO source (id, assignment_id, url, publisher, title) VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (assignment_id, url) DO UPDATE SET title = coalesce(source.title, EXCLUDED.title), updated_at = now()
            """,
            (new_id("src"), assignment_id, fetched.url, urlparse(fetched.final_url).hostname, title),
        )
        source = conn.execute("SELECT * FROM source WHERE assignment_id = %s AND url = %s", (assignment_id, fetched.url)).fetchone()
        conn.execute(
            """
            INSERT INTO source_document (id, source_id, sha256, content_type, bytes, path, final_url, http_status, fetched_at, text, extractor)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (source_id, sha256) DO NOTHING
            """,
            (new_id("doc"), source["id"], sha, fetched.content_type, len(fetched.body), str(path), fetched.final_url,
             fetched.status, fetched.fetched_at, text, extractor),
        )
    return conn.execute(
        "SELECT d.*, s.url, s.title, s.publisher FROM source_document d JOIN source s ON s.id = d.source_id WHERE d.source_id = %s AND d.sha256 = %s",
        (source["id"], sha),
    ).fetchone()


def verify(document: dict) -> bool:
    """The archived body on disk still has the hash recorded for it."""
    p = Path(document["path"])
    return p.exists() and hashlib.sha256(p.read_bytes()).hexdigest() == document["sha256"]


def elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
