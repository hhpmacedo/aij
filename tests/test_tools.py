from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest

from journalist import llm
from journalist.tools import archive, search, text
from tests.fakes import ATA_HTML


def pdf(*pages: str) -> bytes:
    """A minimal PDF with one line of Helvetica text per page."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for p in pages:
        stream = f"BT /F1 12 Tf 72 720 Td ({p}) Tj ET".encode()
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream.decode()}\nendstream")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {len(objs)} 0 R /Resources << /Font << /F1 3 0 R >> >> >>")
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(pages)} >>"
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


def test_locate_ignores_whitespace_and_quote_marks_but_not_wording():
    doc = "Foi aprovada a\n  prorrogação do prazo   por 45 dias. Aprovado o “plano de trabalhos”."
    start, end = text.locate("aprovada a prorrogação do prazo por 45 dias", doc)
    assert doc[start:end] == "aprovada a\n  prorrogação do prazo   por 45 dias"
    assert text.locate('Aprovado o "plano de trabalhos"', doc) is not None
    assert text.locate("aprovada a prorrogação do prazo por 60 dias", doc) is None
    assert text.locate("45 dias", doc) is None                  # too short to pin down


def test_ocr_errors_are_kept_not_corrected():
    doc = "Empreitada do Rossio de S. Brás, ia Fase"
    assert text.locate("Rossio de S. Brás, ia Fase", doc) is not None
    assert text.locate("Rossio de S. Brás, 1.ª Fase", doc) is None


def test_html_text_drops_scripts_and_keeps_the_title():
    body, title = text.html_to_text(ATA_HTML)
    assert title == "Ata n.º 18/2026"
    assert "var x" not in body and "Ata da reunião de 3 de setembro\n" in body
    assert "por 45 dias,\ncom fundamento" in body


def test_pdf_text_has_page_breaks_for_locators():
    data = pdf("Primeira pagina do edital", "Prorrogacao do prazo por 60 dias")
    body, title, extractor = text.extract("application/pdf", data)
    assert extractor == "pypdf" and title is None
    start, _ = text.locate("Prorrogacao do prazo por 60 dias", body)
    assert text.page_of(body, start) == 2


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "ftp://example.org/x", "http://localhost/x", "http://127.0.0.1/x", "http://10.0.0.5/x",
    "http://[::1]/x", "http://169.254.169.254/latest/meta-data", "http://printer.local/x",
])
def test_only_public_http_urls_are_fetched(url):
    with pytest.raises(archive.FetchError):
        archive.check_url(url, resolve=False)


def test_redirects_into_the_local_network_are_refused():
    def handler(request):
        if request.url.host == "example.org":
            return httpx.Response(302, headers={"location": "http://192.168.1.1/admin"})
        return httpx.Response(200, content=b"segredo")

    f = archive.Fetcher(transport=httpx.MockTransport(handler))
    with pytest.raises(archive.FetchError, match="not a public address"):
        f.fetch("https://example.org/a")


def test_fetch_limits_size_and_reports_http_errors():
    def handler(request):
        if request.url.path == "/big":
            return httpx.Response(200, content=b"x" * 2000)
        return httpx.Response(503)

    f = archive.Fetcher(max_bytes=1000, transport=httpx.MockTransport(handler))
    with pytest.raises(archive.FetchError, match="larger than"):
        f.fetch("https://example.org/big")
    with pytest.raises(archive.FetchError, match="HTTP 503"):
        f.fetch("https://example.org/down")


def test_archive_keeps_one_document_per_distinct_body(conn, tmp_path):
    from journalist import workspace

    a = workspace.create_assignment(conn, "x", actor="ana")
    bodies = iter([b"versao um do documento", b"versao um do documento", b"versao dois do documento"])
    f = archive.Fetcher(transport=httpx.MockTransport(lambda r: httpx.Response(200, headers={"content-type": "text/plain"}, content=next(bodies))))
    docs = [archive.archive(conn, tmp_path, a["id"], f.fetch("https://example.org/doc")) for _ in range(3)]
    assert docs[0]["id"] == docs[1]["id"] != docs[2]["id"]
    assert conn.execute("SELECT count(*) AS n FROM source").fetchone()["n"] == 1
    assert all(archive.verify(d) for d in docs)
    (tmp_path / "archive" / docs[0]["sha256"][:2] / docs[0]["sha256"]).write_bytes(b"alterado")
    assert not archive.verify(docs[0])


def test_search_results_are_parsed_and_errors_raise():
    ok = [{"type": "text", "text": "feito"},
          {"type": "web_search_tool_result", "content": [
              {"type": "web_search_result", "url": "https://a.example/1", "title": "Um", "page_age": "2026-09-01"},
              SimpleNamespace(type="web_search_result", url="https://a.example/2", title="Dois", page_age=None),
              {"type": "web_search_result", "url": "https://a.example/1", "title": "Um outra vez"}]}]
    assert [(r.url, r.title) for r in search.parse_results(ok)] == [("https://a.example/1", "Um"), ("https://a.example/2", "Dois")]
    with pytest.raises(search.SearchError, match="too_many_requests"):
        search.parse_results([{"type": "web_search_tool_result", "content": {"type": "web_search_tool_result_error", "error_code": "too_many_requests"}}])


def test_hosted_search_is_one_logged_call_with_the_search_fee(conn):
    class Client:
        provider = "fake"

        def complete(self, **kwargs):
            self.kwargs = kwargs
            return llm.Completion(
                text="feito", data=None, tool_calls=[], stop_reason="end_turn", served_model=kwargs["model"],
                usage=llm.Usage(1000, 50, web_search_requests=1), request_id="req_s",
                content=[{"type": "web_search_tool_result", "content": [{"url": "https://a.example/1", "title": "Um"}]}],
            )

    client, checked = Client(), []
    s = search.AnthropicSearch(conn, client, model="claude-opus-5-5", tool_type="web_search_20260318", effort="low",
                               max_tokens=4000, max_results=5, assignment_id=None, before_call=lambda m, t: checked.append((m, t)))
    results, call_id = s.search("Rossio de São Brás")
    assert [r.url for r in results] == ["https://a.example/1"] and checked == [("claude-opus-5-5", 4000)]
    assert client.kwargs["tools"] == [{"type": "web_search_20260318", "name": "web_search", "max_uses": 1}]
    row = conn.execute("SELECT * FROM model_call WHERE id = %s", (call_id,)).fetchone()
    # 1000 * $4/M + 50 * $20/M + one search at $0.01
    assert (row["stage"], row["web_search_requests"], row["cost_usd"]) == ("search", 1, Decimal("0.015000"))
