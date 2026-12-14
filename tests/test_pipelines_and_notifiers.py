"""End-to-end mocked tests for pipelines (daily, deep-research + resume, weekly, routines) & all 5 notifiers."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import httpx

from research_agent.config import load_config
from research_agent.http_client import PoliteHttpClient
from research_agent.kb.store import KnowledgeBaseStore
from research_agent.llm.router import LLMRouter
from research_agent.notifiers.base import NotificationPayload
from research_agent.notifiers.dispatcher import NotificationDispatcher
from research_agent.notifiers.email_notifier import EmailNotifier
from research_agent.notifiers.github_issue import GitHubIssueNotifier
from research_agent.notifiers.repo_archive import RepoArchiveNotifier
from research_agent.notifiers.telegram import TelegramNotifier
from research_agent.notifiers.webhooks import DiscordNotifier, SlackNotifier
from research_agent.pipelines.daily_radar import run_daily_radar
from research_agent.pipelines.deep_research import run_deep_research
from research_agent.pipelines.weekly_synthesis import run_weekly_synthesis


def _prepare_temp_workspace(tmp_path: Path) -> Path:
    repo_root = Path(__file__).resolve().parents[1]
    shutil.copytree(repo_root / "config", tmp_path / "config")
    (tmp_path / "README.md").write_text(
        "# Test Repo\n\n<!-- DASHBOARD:START -->\nold\n<!-- DASHBOARD:END -->\n",
        encoding="utf-8",
    )
    return tmp_path


def _mock_source_transport() -> httpx.MockTransport:
    today_iso = datetime.now(UTC).strftime("%Y-%m-%d")
    arxiv_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>http://arxiv.org/abs/2612.00555v1</id>
        <published>{today_iso}T00:00:00Z</published>
        <title>Agentic RAG with Verifier Loops</title>
        <summary>We improve autonomous agent retrieval and reasoning by 18.5% on multi-hop QA.</summary>
        <author><name>Researcher One</name></author>
        <category term="cs.AI" />
      </entry>
    </feed>"""

    def handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "export.arxiv.org" in u:
            return httpx.Response(200, text=arxiv_xml)
        if "arxiv.org/html" in u:
            return httpx.Response(
                200,
                text="<html><body><section><h2>Method</h2><p>Iterative agentic retrieval with learned verifier scoring outperforms baselines by 18.5%.</p></section></body></html>",
            )
        if "huggingface.co/api/daily_papers" in u:
            return httpx.Response(200, json=[])
        if "semanticscholar.org" in u:
            return httpx.Response(200, json={"data": []})
        if "api.openalex.org" in u:
            return httpx.Response(200, json={"results": []})
        if "hn.algolia.com" in u:
            return httpx.Response(
                200,
                json={
                    "hits": [
                        {
                            "objectID": "1",
                            "title": "New AI Agent Benchmark",
                            "url": "https://news.example/agent",
                            "points": 90,
                            "num_comments": 12,
                            "created_at": f"{today_iso}T01:00:00Z",
                        }
                    ]
                },
            )
        return httpx.Response(200, text="<html><article><p>Article body text for extraction.</p></article></html>")

    return httpx.MockTransport(handler)


def test_notifiers_dispatch_and_telegram_document(tmp_path):
    ws = _prepare_temp_workspace(tmp_path)
    sent_requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent_requests.append(str(request.url))
        if "api.github.com" in str(request.url):
            return httpx.Response(201, json={"number": 42})
        return httpx.Response(200, json={"ok": True})

    transport = httpx.MockTransport(handler)
    dispatcher = NotificationDispatcher(
        notifiers=[
            RepoArchiveNotifier(ws),
            GitHubIssueNotifier(token="gh-tok", repository="user/repo", transport=transport),
            TelegramNotifier(bot_token="tg-tok", chat_id="12345", transport=transport),
            DiscordNotifier(webhook_url="https://discord.test/wh", transport=transport),
            SlackNotifier(webhook_url="https://slack.test/wh", transport=transport),
            EmailNotifier(
                resend_api_key="re-tok",
                email_from="bot@test.dev",
                email_to="me@test.dev",
                transport=transport,
            ),
        ]
    )

    payload = NotificationPayload(
        title="Test Report",
        short_summary="Concise executive summary.",
        markdown_body="# Test Report\n\nFull markdown content.",
        report_rel_path="reports/deep-research/test.md",
        labels=["deep-research"],
    )
    results = dispatcher.dispatch(payload)
    assert results["repo_archive"] == "saved:reports/deep-research/test.md"
    assert results["github_issue"] == "created:issue#42"
    assert results["telegram"] == "sent:message+document"
    assert results["discord"] == "sent:discord"
    assert results["slack"] == "sent:slack"
    assert results["email"] == "sent:resend"
    assert any("sendMessage" in u for u in sent_requests)
    assert any("sendDocument" in u for u in sent_requests)
    assert "reports/deep-research/test.md" in (ws / "README.md").read_text(encoding="utf-8")


def test_daily_deep_research_checkpoint_resume_and_weekly(tmp_path, monkeypatch):
    ws = _prepare_temp_workspace(tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key")

    def llm_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        sys_msg = body["messages"][0]["content"]
        if "Respond with valid JSON only" in sys_msg and "queries" in sys_msg:
            content = json.dumps(
                {
                    "queries": ["agentic RAG verifier"],
                    "sub_questions": ["How does verifier scoring improve multi-hop RAG?"],
                }
            )
        elif "Respond with valid JSON only" in sys_msg:
            content = json.dumps(
                {
                    "core_claim": "Verifier-scored retrieval boosts multi-hop accuracy by 18.5%.",
                    "methodology": "Iterative RAG with learned verifier.",
                    "datasets_benchmarks": ["HotpotQA"],
                    "quantitative_results": ["+18.5% EM"],
                    "key_innovations": ["Process verifier"],
                    "limitations": ["Added latency"],
                    "practical_takeaways": "Use lightweight verifier reranking.",
                    "confidence": "high",
                }
            )
        else:
            content = "## Executive Summary\nSynthesized findings [1].\n\n## Thematic Findings & Technical Analysis\nDetails [1].\n\n## Consensus, Contradictions & Research Gaps\nLatency trade-off [1].\n\n## Actionable Recommendations & Open Questions\nTest smaller verifiers."
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    cfg = load_config(ws)
    for p in cfg.providers:
        p.min_delay_sec = 0.0  # no real sleeps in tests
    http = PoliteHttpClient(transport=_mock_source_transport(), enforce_rate_limits=False)
    llm = LLMRouter(cfg.providers, transport=httpx.MockTransport(llm_handler))
    kb = KnowledgeBaseStore(ws)
    dispatcher = NotificationDispatcher(notifiers=[RepoArchiveNotifier(ws)])

    # 1. Daily radar
    daily_rep = run_daily_radar(
        cfg,
        http=http,
        llm=llm,
        kb=kb,
        dispatcher=dispatcher,
        notifiers=["repo_archive"],
    )
    assert daily_rep.papers_analyzed >= 1
    assert (ws / daily_rep.report_path).exists()

    # 2. Deep research with simulated checkpoint resume
    deep_rep = run_deep_research(
        cfg,
        topic="Agentic RAG with Verifier Loops",
        depth="quick",
        max_papers=2,
        http=http,
        llm=llm,
        kb=kb,
        dispatcher=dispatcher,
        notifiers=["repo_archive"],
    )
    assert (ws / deep_rep.report_path).exists()
    assert "Cross-Paper Comparison Matrix" in deep_rep.markdown_body
    assert "Continue in ChatGPT Free" in deep_rep.markdown_body

    resumed_rep = run_deep_research(
        cfg,
        topic="Agentic RAG with Verifier Loops",
        depth="quick",
        resume_run_id=deep_rep.run_id,
        http=http,
        llm=llm,
        kb=kb,
        dispatcher=dispatcher,
        notifiers=["repo_archive"],
    )
    assert resumed_rep.papers_analyzed == deep_rep.papers_analyzed

    # 3. Weekly synthesis (zero-LLM fallback mode verified too)
    weekly_rep = run_weekly_synthesis(
        cfg,
        days=7,
        kb=kb,
        dispatcher=dispatcher,
        notifiers=["repo_archive"],
        no_llm=True,
    )
    assert (ws / weekly_rep.report_path).exists()
    assert "Weekly Overview" in weekly_rep.markdown_body


def test_deep_mode_gap_fill_chunked_extraction_bibtex_and_step_summary(tmp_path, monkeypatch):
    ws = _prepare_temp_workspace(tmp_path)
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq")
    step_summary_file = tmp_path / "step_summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(step_summary_file))

    arxiv_main = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>http://arxiv.org/abs/2612.01111v1</id>
        <published>2026-12-06T00:00:00Z</published>
        <title>Primary Memory Paper</title>
        <summary>Initial study on memory.</summary>
        <author><name>Author One</name></author>
        <category term="cs.AI" />
      </entry>
    </feed>"""
    arxiv_gap = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>http://arxiv.org/abs/2612.02222v1</id>
        <published>2026-12-06T00:00:00Z</published>
        <title>Gap Fill Evaluation Paper</title>
        <summary>Benchmark limitations on long memory.</summary>
        <author><name>Author Two</name></author>
        <category term="cs.AI" />
      </entry>
    </feed>"""

    def src_handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "export.arxiv.org" in u:
            if "gap_eval" in u:
                return httpx.Response(200, text=arxiv_gap)
            return httpx.Response(200, text=arxiv_main)
        if "arxiv.org/html/2612.01111" in u:
            # Long HTML > Groq 14k char budget so chunked extraction triggers!
            long_para = "We evaluate episodic memory compression across 128k contexts achieving 91.2% recall. " * 260
            return httpx.Response(
                200,
                text=f"<html><body><section><h2>1 Method</h2><p>{long_para}</p></section></body></html>",
            )
        if "arxiv.org/html/2612.02222" in u:
            return httpx.Response(404)
        if "huggingface.co/api/daily_papers" in u:
            return httpx.Response(200, json=[])
        if "semanticscholar.org" in u:
            return httpx.Response(200, json={"data": []})
        if "api.openalex.org" in u:
            return httpx.Response(200, json={"results": []})
        if "hn.algolia.com" in u:
            return httpx.Response(200, json={"hits": []})
        return httpx.Response(404)

    extraction_calls = {"count": 0}

    def llm_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        sys_msg = body["messages"][0]["content"]
        if "queries" in sys_msg:
            content = json.dumps({"queries": ["memory agents"], "sub_questions": ["How does memory scale?"]})
        elif "gap_query" in sys_msg:
            content = json.dumps({"gap_query": "gap_eval memory"})
        elif "Respond with valid JSON only" in sys_msg:
            extraction_calls["count"] += 1
            content = json.dumps(
                {
                    "core_claim": f"Chunk {extraction_calls['count']} claim.",
                    "methodology": "Episodic memory compression.",
                    "datasets_benchmarks": [f"Bench-{extraction_calls['count']}"],
                    "quantitative_results": ["91.2% recall"],
                    "key_innovations": ["Compressed buffer"],
                    "limitations": ["Context drift"],
                    "practical_takeaways": "Use hybrid retrieval.",
                    "confidence": "high",
                }
            )
        else:
            content = "## Executive Summary\nDeep synthesis [1][2].\n\n## Thematic Findings & Technical Analysis\nFindings.\n\n## Consensus, Contradictions & Research Gaps\nGaps.\n\n## Actionable Recommendations & Open Questions\nNext steps."
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    cfg = load_config(ws)
    # Remove delay on groq for fast unit test
    for p in cfg.providers:
        p.min_delay_sec = 0.0

    http = PoliteHttpClient(transport=httpx.MockTransport(src_handler), enforce_rate_limits=False)
    llm = LLMRouter(cfg.providers, transport=httpx.MockTransport(llm_handler))
    kb = KnowledgeBaseStore(ws)
    dispatcher = NotificationDispatcher(notifiers=[RepoArchiveNotifier(ws)])

    rep = run_deep_research(
        cfg,
        topic="Memory Architectures",
        depth="deep",
        max_papers=1,
        http=http,
        llm=llm,
        kb=kb,
        dispatcher=dispatcher,
        notifiers=["repo_archive"],
    )
    assert rep.papers_analyzed == 2  # 1 initial + 1 gap-fill paper
    assert extraction_calls["count"] >= 3  # chunked extraction ran multiple chunks on long HTML + gap paper
    bib_path = ws / rep.report_path.replace(".md", ".bib")
    assert bib_path.exists()
    assert "Primary Memory Paper" in bib_path.read_text(encoding="utf-8")
    assert step_summary_file.exists()
    assert "Comparison Matrix" in step_summary_file.read_text(encoding="utf-8")
