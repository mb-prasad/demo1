import functools
import http.client
import http.server
import json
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


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stylesheets = []
        self.scripts = []
        self.inline_script = []
        self.inline_style = []
        self.headings = []
        self.viewport = False
        self.table_found = False
        self.table_ancestors = []  # attrs dicts of ancestors of #user-table
        self.headers = []
        self.tbody_id = None
        self.tbody_rows = 0
        self._stack = []
        self._current = None
        self._heading = None
        self._in_thead = False
        self._th = None
        self._in_tbody = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta" and a.get("name") == "viewport":
            self.viewport = True
        if tag == "link" and "stylesheet" in (a.get("rel") or "").lower():
            self.stylesheets.append(a.get("href") or "")
        elif tag == "script":
            if a.get("src"):
                self.scripts.append(a["src"])
            self._current = "script"
        elif tag == "style":
            self._current = "style"
        elif tag in ("h1", "h2", "h3"):
            self._heading = len(self.headings)
            self.headings.append("")
        if tag == "table" and a.get("id") == "user-table":
            self.table_found = True
            self.table_ancestors = [dict(x[2]) for x in self._stack]
        if self.table_found:
            if tag == "thead":
                self._in_thead = True
            elif tag == "th" and self._in_thead:
                self._th = ""
            elif tag == "tbody":
                self._in_tbody = True
                self.tbody_id = a.get("id")
            elif tag == "tr" and self._in_tbody:
                self.tbody_rows += 1
        if tag not in ("meta", "link", "br", "img", "input"):
            self._stack.append((tag, a.get("id"), attrs))

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._current = None
        if tag in ("h1", "h2", "h3"):
            self._heading = None
        if tag == "th" and self._th is not None:
            self.headers.append(self._th.strip())
            self._th = None
        if tag == "thead":
            self._in_thead = False
        if tag == "tbody":
            self._in_tbody = False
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
        if self._heading is not None:
            self.headings[self._heading] += data
        if self._th is not None:
            self._th += data


def parsed_index(port):
    status, ctype, body = fetch(port, "/")
    assert status == 200
    assert "text/html" in ctype
    p = PageParser()
    p.feed(body)
    return p


def served_js(port):
    p = parsed_index(port)
    js_srcs = [s for s in p.scripts if s.lstrip("./") == "js/main.js"]
    assert js_srcs, "index.html must load js/main.js"
    status, ctype, js = fetch(port, "/js/main.js")
    assert status == 200
    assert "javascript" in ctype
    return js


def served_css(port):
    status, ctype, css = fetch(port, "/css/styles.css")
    assert status == 200
    assert "css" in ctype
    return css


NODE_HARNESS = r"""
const fs = require('fs');
const code = fs.readFileSync(0, 'utf8');
function makeEl(tag) {
  return {
    tagName: tag.toUpperCase(),
    children: [],
    _text: '',
    set textContent(v) { this._text = String(v); },
    get textContent() { return this._text; },
    appendChild(c) { this.children.push(c); return c; },
    setAttribute() {},
    classList: { add() {} },
    addEventListener() {},
  };
}
const body = makeEl('tbody');
const elements = { 'user-table-body': body, 'user-table': makeEl('table') };
const handlers = [];
const document = {
  getElementById: (id) => elements[id] || null,
  querySelector: (sel) => elements[sel.replace(/^#/, '')] || null,
  createElement: makeEl,
  addEventListener(type, fn) { if (type === 'DOMContentLoaded') handlers.push(fn); },
  readyState: 'loading',
};
const window = { document, addEventListener() {} };
new Function('document', 'window', code)(document, window);
if (handlers.length > 0) handlers.forEach((fn) => fn());
const rows = body.children.map((tr) => ({
  tag: tr.tagName,
  cells: tr.children.map((td) => ({ tag: td.tagName, text: td.textContent })),
}));
console.log(JSON.stringify(rows));
"""


def run_harness(js):
    node = shutil.which("node") or shutil.which("nodejs")
    if node is None:
        return None
    result = subprocess.run(
        [node, "-e", NODE_HARNESS],
        input=js,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_index_has_user_table_with_expected_headers(server):
    p = parsed_index(server)
    assert p.table_found, "#user-table missing"
    assert p.headers == ["ID", "Name", "Email", "Role"]
    assert p.tbody_id == "user-table-body"
    assert p.tbody_rows == 0
    assert "This is a Sample Project" in [h.strip() for h in p.headings]


def test_script_populates_table_rows(server):
    js = served_js(server)
    rows = run_harness(js)
    if rows is None:
        assert re.search(r"getElementById\(\s*['\"]user-table-body['\"]", js)
        assert "createElement" in js and "appendChild" in js
        assert js.count("createElement") >= 2
        assert re.search(r"DOMContentLoaded|readyState", js)
        return
    assert len(rows) >= 3
    for row in rows:
        assert row["tag"] == "TR"
        assert len(row["cells"]) == 4
        assert all(c["tag"] == "TD" for c in row["cells"])


def test_rendered_rows_have_valid_sample_data(server):
    js = served_js(server)
    rows = run_harness(js)
    if rows is None:
        assert len(re.findall(r"@", js)) >= 3
        assert re.search(r"\bid\s*:\s*\d+", js)
        assert re.search(r"\bname\s*:", js) and re.search(r"\brole\s*:", js)
        assert re.search(r"\bemail\s*:", js)
        return
    assert len(rows) >= 3
    ids = []
    for row in rows:
        id_, name, email, role = [c["text"].strip() for c in row["cells"]]
        assert re.fullmatch(r"\d+", id_), id_
        assert name
        assert "@" in email
        assert role
        ids.append(id_)
    assert len(set(ids)) == len(ids)


def test_script_uses_dom_text_not_innerhtml_and_renders_once(server):
    js = served_js(server)
    assert "innerHTML" not in js
    assert "textContent" in js
    rows = run_harness(js)
    if rows is None:
        assert "createElement" in js
        assert "user-table-body" in js
        return
    assert len(rows) >= 3
    tuples = [tuple(c["text"] for c in r["cells"]) for r in rows]
    assert len(set(tuples)) == len(tuples)
    assert len({t[0] for t in tuples}) == len(tuples)


def test_stylesheet_styles_user_table(server):
    p = parsed_index(server)
    assert any(h.lstrip("./") == "css/styles.css" for h in p.stylesheets)
    assert p.inline_script == []
    assert p.inline_style == []
    css = served_css(server)
    rules = re.findall(r"([^{}]+)\{([^{}]*)\}", css)
    table_bodies = [b for sel, b in rules if "#user-table" in sel]
    joined = "\n".join(table_bodies)
    assert re.search(r"border-collapse\s*:\s*collapse", joined)
    assert re.search(r"padding\s*:", joined)
    assert any(
        "#user-table" in sel and "th" in sel for sel, _ in rules
    ), "distinct header style missing"


def test_table_is_responsive(server):
    p = parsed_index(server)
    assert p.viewport
    assert p.table_found
    css = served_css(server)
    assert re.search(r"@media[^{]*max-width", css)
    scrollers = []
    for attrs in p.table_ancestors:
        for cls in (attrs.get("class") or "").split():
            scrollers.append("." + cls)
        if attrs.get("id"):
            scrollers.append("#" + attrs["id"])
    assert scrollers, "#user-table must sit in a wrapper with a class or id"
    found = False
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if re.search(r"overflow-x\s*:\s*auto", body):
            if any(re.search(re.escape(s) + r"(?![\w-])", sel) for s in scrollers):
                found = True
    assert found, "wrapper needs overflow-x: auto in the stylesheet"
