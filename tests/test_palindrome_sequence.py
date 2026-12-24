import functools
import http.client
import http.server
import threading
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def server():
    handler = functools.partial(_QuietHandler, directory=str(ROOT))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def fetch(port, path):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", path)
        resp = conn.getresponse()
        body = resp.read().decode("utf-8", errors="replace")
        return resp.status, resp.getheader("Content-Type") or "", body
    finally:
        conn.close()


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stylesheets = []
        self.scripts = []
        self.inline_script = []
        self.inline_style = []
        self.title = ""
        self.headings = []
        self.id_count = {}
        self.texts = {}
        self._stack = []
        self._current = None
        self._heading = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "link" and "stylesheet" in (a.get("rel") or "").lower():
            self.stylesheets.append(a.get("href") or "")
        elif tag == "script":
            if a.get("src"):
                self.scripts.append(a["src"])
            self._current = "script"
        elif tag == "style":
            self._current = "style"
        elif tag == "title":
            self._current = "title"
        elif tag in ("h1", "h2", "h3"):
            self._heading = len(self.headings)
            self.headings.append("")
        if a.get("id"):
            self.id_count[a["id"]] = self.id_count.get(a["id"], 0) + 1
            self.texts.setdefault(a["id"], "")
        if tag not in ("br", "meta", "link", "img", "input", "hr"):
            self._stack.append((tag, a.get("id")))

    def handle_endtag(self, tag):
        if tag in ("script", "style", "title"):
            self._current = None
        if tag in ("h1", "h2", "h3"):
            self._heading = None
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i][0] == tag:
                del self._stack[i:]
                break

    def handle_data(self, data):
        if self._current == "script":
            if data.strip():
                self.inline_script.append(data)
            return
        if self._current == "style":
            if data.strip():
                self.inline_style.append(data)
            return
        if self._current == "title":
            self.title += data
            return
        if self._heading is not None:
            self.headings[self._heading] += data
        for _, eid in self._stack:
            if eid:
                self.texts[eid] += data


def parsed_main(port):
    status, _, body = fetch(port, "/")
    assert status == 200
    p = PageParser()
    p.feed(body)
    return p


def items(p):
    assert p.id_count.get("palindrome-sequence") == 1
    return p.texts["palindrome-sequence"].split()


def test_main_page_served_as_html(server):
    status, ctype, body = fetch(server, "/")
    assert status == 200
    assert "text/html" in ctype
    assert "<html" in body.lower()
    assert "directory listing" not in body.lower()


def test_main_page_has_palindrome_sequence_element(server):
    p = parsed_main(server)
    assert p.id_count.get("palindrome-sequence") == 1
    assert len(items(p)) >= 5


def test_palindrome_sequence_reads_same_both_ways(server):
    seq = items(parsed_main(server))
    assert seq == seq[::-1]
    assert len(set(seq)) > 1


def test_main_page_has_palindrome_label(server):
    p = parsed_main(server)
    texts = [p.title] + p.headings
    assert any("palindrome" in t.lower() for t in texts)


def test_main_page_has_no_inline_code_and_assets_load(server):
    p = parsed_main(server)
    assert p.id_count.get("palindrome-sequence") == 1
    assert p.inline_script == []
    assert p.inline_style == []
    for ref in p.stylesheets + p.scripts:
        assert "://" not in ref and not ref.startswith("//"), ref
    for href in p.stylesheets:
        status, ctype, _ = fetch(server, "/" + href.lstrip("./"))
        assert status == 200, href
        assert "css" in ctype, href
    for src in p.scripts:
        status, ctype, _ = fetch(server, "/" + src.lstrip("./"))
        assert status == 200, src
        assert "javascript" in ctype, src
