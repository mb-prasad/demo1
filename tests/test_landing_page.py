import functools
import http.client
import http.server
import threading
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MESSAGE = "This is a Sample Project"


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
        self.in_body = False
        self.skip = 0
        self.body_text = []
        self.stylesheets = []
        self.scripts = []
        self.inline_style = []
        self.inline_script = []
        self._current = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "body":
            self.in_body = True
        elif tag == "link" and "stylesheet" in (a.get("rel") or "").lower():
            self.stylesheets.append(a.get("href") or "")
        elif tag == "script":
            if a.get("src"):
                self.scripts.append(a["src"])
            self._current = "script"
            self.skip += 1
        elif tag == "style":
            self._current = "style"
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip -= 1
            self._current = None

    def handle_data(self, data):
        if self._current == "script" and data.strip():
            self.inline_script.append(data)
        elif self._current == "style" and data.strip():
            self.inline_style.append(data)
        elif self.in_body and not self.skip:
            self.body_text.append(data)


def parsed_page(port):
    status, ctype, body = fetch(port, "/")
    assert status == 200
    p = PageParser()
    p.feed(body)
    return p


def test_root_serves_html_with_sample_message(server):
    status, ctype, body = fetch(server, "/")
    assert status == 200
    assert "text/html" in ctype
    p = PageParser()
    p.feed(body)
    assert MESSAGE in " ".join(" ".join(p.body_text).split())


def test_page_links_external_css_and_js_from_folders(server):
    p = parsed_page(server)
    assert any(h.lstrip("./").startswith("css/") for h in p.stylesheets)
    assert any(s.lstrip("./").startswith("js/") for s in p.scripts)
    assert p.inline_style == []
    assert p.inline_script == []


def test_all_referenced_resources_load(server):
    p = parsed_page(server)
    assert p.stylesheets and p.scripts
    for href in p.stylesheets:
        status, ctype, _ = fetch(server, "/" + href.lstrip("./"))
        assert status == 200, href
        assert "css" in ctype, href
    for src in p.scripts:
        status, ctype, _ = fetch(server, "/" + src.lstrip("./"))
        assert status == 200, src
        assert "javascript" in ctype, src


def test_css_js_assets_folders_are_served(server):
    assert fetch(server, "/css/styles.css")[0] == 200
    assert fetch(server, "/js/main.js")[0] == 200
    assert fetch(server, "/assets/")[0] == 200


def test_page_has_no_external_dependencies(server):
    p = parsed_page(server)
    assert p.stylesheets and p.scripts
    for ref in p.stylesheets + p.scripts:
        assert "://" not in ref and not ref.startswith("//"), ref
    for src in p.scripts:
        status, _, js = fetch(server, "/" + src.lstrip("./"))
        assert status == 200
        assert "innerHTML" not in js
        assert "document.body" not in js
