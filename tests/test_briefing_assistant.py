import json
from copy import deepcopy

import pytest

from api.services.briefing_assistant import assist


@pytest.fixture
def report():
    row = dict(id="local-id", version=2, asset_id="research:test", source="private source",
               category="fact", status="current", reliability="high", statement="本季收入增加",
               published_at="t1", acquired_at="t2", recorded_at="t3", rationale="private notes")
    return dict(mode="manual", cutoff="t4", evidence=[row], edition={"content": "private report"},
                review={"outcome": "unchanged"}, alerts={"notices": []})


def finding():
    return dict(kind="observation", note="需核实增幅", uncertainty="未提供具体数值",
                citations=[dict(ref=1, version=2, quote="收入增加")])


def test_provenance_is_local_and_manual_report_is_unchanged(report):
    report["evidence"].append(dict(report["evidence"][0], id="other", statement="收入下降"))
    before = deepcopy(report)

    def generate(context, schema):
        assert "private" not in context and "local-id" not in context
        assert json.loads(context)["evidence"][1]["ref"] == 2
        assert not schema["additionalProperties"]
        item = finding()
        item["kind"] = "conflict"
        item["citations"].append(dict(ref=2, version=2, quote="收入下降"))
        return json.dumps(dict(findings=[item]))

    result = assist(report, generate)
    assert report == before and result["mode"] == "assisted"
    links = result["assistance"]["findings"][0]["citations"]
    assert [r["id"] for r in links] == ["local-id", "other"]
    assert links[0]["source"] == "private source" and links[0]["recorded_at"] == "t3"
    assert result["review"] == report["review"] and result["alerts"] == report["alerts"]


@pytest.mark.parametrize("change", [
    {"ref": 2}, {"ref": 0}, {"version": 1}, {"version": True},
    {"quote": "虚构"}, {"quote": ""}, {"id": "other"},
])
def test_single_invalid_citation_discards_entire_draft(report, change):
    bad = finding()
    bad["citations"][0].update(change)
    result = assist(report, lambda *_: json.dumps(dict(findings=[finding(), bad])))
    assert result == dict(report, assistance=dict(status="fallback", reason="invalid_response"))


@pytest.mark.parametrize("bad", [
    "not JSON", '{"findings":[],"findings":[]}', json.dumps(dict(findings=[dict(finding(), approved=True)])),
    json.dumps(dict(findings=[dict(finding(), kind="conflict")])),
    json.dumps(dict(findings=[dict(finding(), uncertainty=" ")])),
    json.dumps(dict(findings=[dict(finding(), citations=finding()["citations"]*2)])),
])
def test_no_unverified_output(report, bad):
    assert assist(report, lambda *_: bad)["assistance"]["reason"] == "invalid_response"


def test_manual_fallback(report):
    def timeout(*_):
        raise TimeoutError("private error")

    assert assist(report, timeout)["assistance"] == dict(status="fallback", reason="timeout")
    report["evidence"][0]["statement"] = "大" * 20000
    assert assist(report, None)["assistance"]["reason"] == "context_too_large"
    report["evidence"].clear()
    assert assist(report, None)["assistance"]["reason"] == "no_evidence"


@pytest.mark.parametrize("info", [{"remote_model": "cloud"}, {"remote_host": "external"}, {}, {"details": None}])
def test_model_preflight_never_sends_evidence_to_unknown_models(monkeypatch, report, info):
    from api.services import briefing_ollama as local

    def post(endpoint, body, timeout):
        assert endpoint == "/api/show" and body == {"model": "fixture"}
        return info

    monkeypatch.setattr(local, "_post", post)
    for model in ("fixture", "fixture:cloud", "https://external?"):
        result = assist(report, lambda *args: local.generate(model, *args))
        assert result["assistance"] == dict(status="fallback", reason="unavailable")


def test_loopback_model_contract_and_no_redirects(report, monkeypatch):
    from functools import partial
    from http.client import HTTPConnection
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Thread
    from api.services import briefing_ollama as local

    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, data))
            if self.path == "/api/show":
                response = {"details": {"format": "gguf"}}
            else:
                response = dict(done=True, done_reason="stop", message=dict(
                    role="assistant", content=json.dumps(dict(findings=[finding()]))))
            self.send_response(self.server.code)
            self.send_header("Location", "/redirect")
            self.end_headers()
            self.wfile.write(json.dumps(response).encode())

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        def connect(host, port, timeout):
            assert (host, port) == ("127.0.0.1", 11434)
            return HTTPConnection(host, server.server_port, timeout=timeout)

        monkeypatch.setattr(local, "HTTPConnection", connect)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            server.code = 200
            run = partial(local.generate, "fixture")
            assert assist(report, run)["mode"] == "assisted"
            assert [path for path, _ in requests] == ["/api/show", "/api/chat"]
            payload = requests[-1][1]
            assert "tools" not in payload and not payload["stream"]
            assert "private" not in str(payload)
            assert json.loads(payload["messages"][1]["content"])["evidence"][0]["version"] == 2
            server.code = 307
            assert assist(report, run)["assistance"]["reason"] == "unavailable"
            assert len(requests) == 3
        finally:
            server.shutdown()
            thread.join(timeout=5)


def test_cli_preserves_manual_output_on_timeout_and_only_opts_in_with_details(report, monkeypatch, capsys):
    from api.services import briefing_ollama as local
    from scripts import briefing_preview as cli

    calls = []

    def unavailable(*args):
        calls.append(args[0])
        raise TimeoutError("private provider error")

    monkeypatch.setattr(local, "generate", unavailable)
    monkeypatch.setattr(cli, "preview", lambda *args, **kwargs: report)
    args = ["fixture.db", "--day", "2026-01-05", "--slot", "08:00", "--version", "1"]
    assert cli.main(args + ["--details"]) == 0
    assert json.loads(capsys.readouterr().out) == report
    with pytest.raises(SystemExit) as exc:
        cli.main(args + ["--ollama", "fixture"])
    assert exc.value.code == 2 and not calls
    assert cli.main(args + ["--details", "--ollama", "fixture"]) == 0
    assert calls == ["fixture"]
    result = json.loads(capsys.readouterr().out)
    assert result == dict(report, assistance=dict(status="fallback", reason="timeout"))


@pytest.mark.parametrize("change", [{"done": False}, {"done_reason": "length"},
                                    {"message": {"role": "assistant", "tool_calls": ["unknown"]}}])
def test_no_partial_or_tool_responses(monkeypatch, report, change):
    from api.services import briefing_ollama as local

    def post(endpoint, body, timeout):
        if endpoint == "/api/show":
            return {"details": {"format": "gguf"}}
        result = dict(done=True, done_reason="stop", message=dict(
            role="assistant", content=json.dumps(dict(findings=[finding()]))))
        result.update(change)
        return result

    monkeypatch.setattr(local, "_post", post)
    assert assist(report, lambda *args: local.generate("fixture", *args))["mode"] == "manual"
