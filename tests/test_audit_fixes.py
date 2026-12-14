"""Regression tests for audit findings (KB robustness, Telegram, config, capped downloads, poller offset)."""

from __future__ import annotations

import importlib.util
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_kb_skips_malformed_jsonl_lines(tmp_path):
    from research_agent.kb.store import KnowledgeBaseStore

    kb = KnowledgeBaseStore(tmp_path)
    kb.ensure_dirs()
    kb.papers_jsonl.write_text(
        '{"canonical_id":"arxiv:1","title":"Good"}\nNOT JSON\n{"broken":\n', encoding="utf-8"
    )
    kb.articles_jsonl.write_text('{"canonical_id":"news:1","title":"T","url":"u","source":"s"}\nBAD\n', encoding="utf-8")
    assert list(kb.load_all_papers()) == ["arxiv:1"]
    assert list(kb.load_all_articles()) == ["news:1"]


def test_kb_fts_cpp_single_letter_and_stale_index(tmp_path):
    from research_agent.kb.store import KnowledgeBaseStore
    from research_agent.models import PaperRecord

    kb = KnowledgeBaseStore(tmp_path)
    kb.upsert_papers(
        [PaperRecord(canonical_id="arxiv:1", title="C++ Systems", abstract="C++ runtime internals", keywords=["c++"])],
        write_notes=False,
    )
    assert kb.search_papers("C++")
    assert kb.search_papers("c")
    # Externally appended paper (e.g. after git pull) must be searchable without manual index deletion
    rec = PaperRecord(canonical_id="arxiv:2", title="Quantum Widgets", abstract="quantum zzzunique widgets")
    with open(kb.papers_jsonl, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec.to_dict()) + "\n")
    assert kb.search_papers("zzzunique")


def test_kb_delete_checkpoint(tmp_path):
    from research_agent.kb.store import KnowledgeBaseStore

    kb = KnowledgeBaseStore(tmp_path)
    kb.save_checkpoint("run-1", {"x": 1})
    kb.delete_checkpoint("run-1")
    assert kb.load_checkpoint("run-1") is None


def test_telegram_escape_does_not_exceed_limit(tmp_path):
    from research_agent.notifiers.telegram import TelegramNotifier

    bodies: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content.decode())["text"])
        return httpx.Response(200, json={"ok": True})

    tg = TelegramNotifier(bot_token="t", chat_id="1", transport=httpx.MockTransport(handler))
    tg.send_text("<" * 3900)
    assert bodies
    assert all(len(b) <= 4096 for b in bodies)


def test_nested_arxiv_sections_not_duplicated():
    from research_agent.sources.fulltext import extract_arxiv_html_sections

    html = (
        "<html><body><section><h2>Method</h2><p>" + "word " * 50
        + "</p><section><h2>Experiments</h2><p>" + "res " * 50 + "</p></section></section></body></html>"
    )
    out = extract_arxiv_html_sections(html)
    assert out.count("word") == 50
    assert out.count("res") == 50


def test_http_get_capped_aborts_oversized():
    from research_agent.http_client import PoliteHttpClient

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 10000)

    client = PoliteHttpClient(transport=httpx.MockTransport(handler), enforce_rate_limits=False)
    try:
        status, content, _headers = client.get_capped("https://example.test/big", max_bytes=1000)
        assert status == 200
        assert content is None
        status2, content2, _ = client.get_capped("https://example.test/big", max_bytes=20000)
        assert status2 == 200
        assert content2 == b"x" * 10000
    finally:
        client.close()


def test_parse_command_ignores_edited_and_fails_closed():
    from research_agent.pipelines.telegram_inbox import parse_telegram_command

    edited = {"update_id": 1, "edited_message": {"from": {"id": 9}, "chat": {"id": 9}, "text": "/daily"}}
    assert parse_telegram_command(edited, allowed_user_id="9") is None
    normal = {"update_id": 2, "message": {"from": {"id": 9}, "chat": {"id": 9}, "text": "/daily"}}
    assert parse_telegram_command(normal, allowed_user_id="") is None


def test_poller_saves_offset_per_update_before_crash(tmp_path, monkeypatch):
    from research_agent.config import load_config
    from research_agent.pipelines.telegram_inbox import poll_telegram_inbox

    (tmp_path / "config").mkdir()
    for name in ("topics.yaml", "sources.yaml", "providers.yaml"):
        (tmp_path / "config" / name).write_text((REPO_ROOT / "config" / name).read_text(encoding="utf-8"), encoding="utf-8")
    cfg = load_config(tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        if "getUpdates" in str(request.url):
            return httpx.Response(200, json={"ok": True, "result": [
                {"update_id": 600, "message": {"from": {"id": 42}, "chat": {"id": 42}, "text": "/help"}},
                {"update_id": "bad", "message": {"from": {"id": 42}, "chat": {"id": 42}, "text": "/help"}},
            ]})
        return httpx.Response(200, json={"ok": True})

    with pytest.raises(ValueError):
        poll_telegram_inbox(cfg, bot_token="tg", allowed_user_id="42", transport=httpx.MockTransport(handler))
    offset = json.loads((tmp_path / ".state" / "telegram_offset.json").read_text(encoding="utf-8"))["offset"]
    assert offset == 601


def test_config_duplicate_and_missing_ids_and_provider_name(tmp_path):
    from research_agent.config import load_config

    cfgdir = tmp_path / "config" / "routines"
    cfgdir.mkdir(parents=True)
    for name in ("topics.yaml", "sources.yaml", "providers.yaml"):
        (tmp_path / "config" / name).write_text((REPO_ROOT / "config" / name).read_text(encoding="utf-8"), encoding="utf-8")

    (cfgdir / "a.yaml").write_text("id: dup\nname: A\n", encoding="utf-8")
    (cfgdir / "b.yaml").write_text("id: dup\nname: B\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(tmp_path)

    (cfgdir / "b.yaml").unlink()
    (cfgdir / "a.yaml").write_text("name: NoId\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(tmp_path)

    (cfgdir / "a.yaml").unlink()
    (tmp_path / "config" / "providers.yaml").write_text("providers:\n  - enabled: true\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(tmp_path)


def test_deep_research_report_paths_unique_same_day(tmp_path, monkeypatch):
    from research_agent.config import load_config
    from research_agent.http_client import PoliteHttpClient
    from research_agent.kb.store import KnowledgeBaseStore
    from research_agent.notifiers.dispatcher import NotificationDispatcher
    from research_agent.notifiers.repo_archive import RepoArchiveNotifier
    from research_agent.pipelines.deep_research import run_deep_research

    shutil.copytree(REPO_ROOT / "config", tmp_path / "config")
    for var in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "CUSTOM_LLM_BASE_URL", "CUSTOM_LLM_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    arxiv_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom"><entry>
    <id>http://arxiv.org/abs/2612.00555v1</id><published>{today}T00:00:00Z</published>
    <title>Agentic RAG Widget</title><summary>We improve agent retrieval by 18.5%.</summary>
    <author><name>Researcher One</name></author><category term="cs.AI" /></entry></feed>"""

    def handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "export.arxiv.org" in u:
            return httpx.Response(200, text=arxiv_xml)
        if "huggingface.co" in u:
            return httpx.Response(200, json=[])
        if "hn.algolia.com" in u:
            return httpx.Response(200, json={"hits": []})
        return httpx.Response(200, json={"data": [], "results": []})

    cfg = load_config(tmp_path)
    paths = []
    for _ in range(2):
        http = PoliteHttpClient(transport=httpx.MockTransport(handler), enforce_rate_limits=False)
        rep = run_deep_research(
            cfg, topic="Agentic RAG Widget", depth="quick", max_papers=1,
            http=http, kb=KnowledgeBaseStore(tmp_path),
            dispatcher=NotificationDispatcher(notifiers=[RepoArchiveNotifier(tmp_path)]),
            notifiers=["repo_archive"], no_llm=True,
        )
        paths.append(rep.report_path)
    assert paths[0] != paths[1]


def test_setup_wizard_secrets_not_in_argv(monkeypatch):
    spec = importlib.util.spec_from_file_location("setup_wizard", REPO_ROOT / "scripts" / "setup_wizard.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    captured = {}

    class Proc:
        returncode = 0
        stderr = ""

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["input"] = kwargs.get("input")
        return Proc()

    monkeypatch.setattr(mod.shutil, "which", lambda _x: "gh")
    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    out = mod.sync_github_secrets({"MY_SECRET": "s3cr3t-value"}, dry_run=False)
    assert out == ["set:MY_SECRET"]
    assert "s3cr3t-value" not in captured["cmd"]
    assert captured["input"] == "s3cr3t-value"
