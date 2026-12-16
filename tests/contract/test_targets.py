"""Command target with real child processes; HTTP target against a stub server on 127.0.0.1 only."""

from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from conftest import AGENT, ROOT

from agent_eval_harness.providers import FakeProvider
from agent_eval_harness.targets import CommandTarget, HttpTarget

LOCAL = pytest.mark.allow_hosts(["127.0.0.1"])
STOP = threading.Event()


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        text = body["input"]
        if text == "status":
            self.send_response(503)
            self.end_headers()
            return
        if text == "slow":
            STOP.wait(30)
        payload = (
            b"not json" if text == "garbage" else json.dumps({"output": f"echo: {text}"}).encode()
        )
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


@pytest.fixture
def stub_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    STOP.clear()
    yield f"http://127.0.0.1:{server.server_address[1]}/agent"
    STOP.set()
    server.shutdown()
    server.server_close()


@LOCAL
def test_http_target_reads_the_output_field(stub_url):
    res = HttpTarget(stub_url).run("hello", FakeProvider, 5)
    assert res.error is None and res.text == "echo: hello"


@LOCAL
def test_http_target_reports_status_bad_json_and_missing_field(stub_url):
    assert HttpTarget(stub_url).run("status", FakeProvider, 5).error == "HTTP 503"
    assert HttpTarget(stub_url).run("garbage", FakeProvider, 5).error == "reply is not JSON"
    assert "no text field" in HttpTarget(stub_url, field="answer").run("x", FakeProvider, 5).error


@LOCAL
def test_http_target_timeout(stub_url):
    assert HttpTarget(stub_url).run("slow", FakeProvider, 0.2).error == "timeout"


@LOCAL
def test_http_target_connection_refused():
    res = HttpTarget("http://127.0.0.1:9/agent").run("x", FakeProvider, 2)
    assert res.error.startswith("connection failed")


def test_http_target_rejects_non_http_urls():
    with pytest.raises(ValueError):
        HttpTarget("file:///etc/hosts")


def test_command_target_stdin_to_stdout_in_a_fresh_cwd(tmp_path):
    code = "import os,sys; print(sys.stdin.read().upper()); print(os.getcwd(), file=sys.stderr)"
    t = CommandTarget(["{python}", "-c", code], tmp_path)
    res = t.run("hello", FakeProvider, 10)
    assert res.error is None and res.text == "HELLO"


def test_command_target_nonzero_exit_and_timeout(tmp_path):
    bad = CommandTarget(["{python}", "-c", "import sys; sys.exit('broken')"], tmp_path)
    assert bad.run("x", FakeProvider, 10).error.startswith("exit 1: broken")
    slow = CommandTarget(["{python}", "-c", "import threading; threading.Event().wait()"], tmp_path)
    assert slow.run("", FakeProvider, 0.3).error == "timeout"


def test_command_target_missing_program(tmp_path):
    res = CommandTarget(["/nonexistent/aeh-no-such-program"], tmp_path).run("x", FakeProvider, 5)
    assert res.error == "cannot start command: FileNotFoundError"


def test_toy_agent_as_a_command(tmp_path):
    env_path = str(ROOT / "src")
    code = (
        f"import sys; sys.path[:0] = [{env_path!r}, {str(AGENT)!r}]; sys.argv = ['cli', 'v2'];"
        f" import runpy; runpy.run_path({str(AGENT / 'cli.py')!r}, run_name='__main__')"
    )
    res = CommandTarget([sys.executable, "-c", code], Path(tmp_path)).run(
        "Do you ship to Germany?", FakeProvider, 20
    )
    assert res.error is None and "US and Canada" in res.text
