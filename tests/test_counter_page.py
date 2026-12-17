import functools
import http.client
import http.server
import re
import shutil
import subprocess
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


class CounterParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stylesheets = []
        self.scripts = []
        self.inline_script = []
        self.inline_style = []
        self.title = ""
        self.headings = []
        self.elements = {}  # id -> (tag, text)
        self._stack = []  # (tag, id or None)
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
            self.elements[a["id"]] = [tag, ""]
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
                self.elements[eid][1] += data


def parsed_counter(port):
    status, ctype, body = fetch(port, "/counter.html")
    assert status == 200
    p = CounterParser()
    p.feed(body)
    return p


def test_counter_page_served_as_html(server):
    status, ctype, body = fetch(server, "/counter.html")
    assert status == 200
    assert "text/html" in ctype
    p = CounterParser()
    p.feed(body)
    texts = [p.title] + p.headings
    assert any("counter" in t.lower() for t in texts)


def test_counter_page_has_count_display_starting_at_zero(server):
    p = parsed_counter(server)
    assert "count" in p.elements
    assert p.elements["count"][1].strip() == "0"


def test_counter_page_has_increment_button(server):
    p = parsed_counter(server)
    assert "increment" in p.elements
    tag, text = p.elements["increment"]
    assert tag == "button"
    assert text.strip() != ""


def test_counter_page_uses_external_local_assets(server):
    p = parsed_counter(server)
    assert any(s.lstrip("./").startswith("js/") for s in p.scripts)
    assert any(h.lstrip("./").startswith("css/") for h in p.stylesheets)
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


NODE_HARNESS = r"""
const fs = require('fs');
const code = fs.readFileSync(0, 'utf8');
const listeners = {};
const elements = {
  count: { textContent: '0', addEventListener() {} },
  increment: {
    textContent: 'Increment',
    addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
  },
};
const document = {
  getElementById: (id) => elements[id] || null,
  querySelector: (sel) => elements[sel.replace(/^#/, '')] || null,
  addEventListener(type, fn) { if (type === 'DOMContentLoaded') fn(); },
  readyState: 'complete',
};
const window = { document, addEventListener(type, fn) { if (type === 'load') fn(); } };
new Function('document', 'window', code)(document, window);
const clicks = listeners.click || [];
if (clicks.length === 0) { console.log('NO_LISTENER'); process.exit(2); }
for (let i = 0; i < 3; i++) clicks.forEach((fn) => fn({ type: 'click', target: elements.increment }));
console.log(elements.count.textContent);
"""


def test_counter_script_wires_click_increment(server):
    p = parsed_counter(server)
    js_srcs = [s for s in p.scripts if s.lstrip("./").startswith("js/")]
    assert js_srcs
    status, _, js = fetch(server, "/" + js_srcs[0].lstrip("./"))
    assert status == 200
    assert "innerHTML" not in js
    assert "document.body" not in js
    assert "addEventListener" in js
    assert "click" in js

    node = shutil.which("node") or shutil.which("nodejs")
    if node is None:
        # No JS engine: check the served script's wiring instead.
        assert "getElementById" in js or "querySelector" in js
        assert "increment" in js and "count" in js
        assert "textContent" in js
        assert re.search(r"addEventListener\(\s*['\"]click['\"]", js)
        assert re.search(r"\+\+|\+=\s*1|\+\s*1", js)
        return
    result = subprocess.run(
        [node, "-e", NODE_HARNESS],
        input=js,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == "3"
