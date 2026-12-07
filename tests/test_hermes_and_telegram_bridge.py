"""Tests for Hermes SKILL.md manifests, Telegram Inbox Poller, and CLI commands."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import yaml

from research_agent.cli import main as cli_main
from research_agent.config import load_config
from research_agent.pipelines.telegram_inbox import parse_telegram_command, poll_telegram_inbox


def test_hermes_skills_frontmatter_valid():
    repo_root = Path(__file__).resolve().parents[1]
    skills = list((repo_root / "hermes" / "skills").glob("*/SKILL.md"))
    assert len(skills) == 4
    for skill_path in skills:
        text = skill_path.read_text(encoding="utf-8")
        assert text.startswith("---")
        parts = text.split("---", 2)
        meta = yaml.safe_load(parts[1])
        assert meta["name"] == skill_path.parent.name
        assert meta["description"]
        assert "hermes" in meta["metadata"]


def test_parse_telegram_command_authorization():
    allowed_update = {
        "update_id": 101,
        "message": {
            "from": {"id": 999},
            "chat": {"id": 999},
            "text": "/research test-time compute",
        },
    }
    cmd = parse_telegram_command(allowed_update, allowed_user_id="999")
    assert cmd is not None
    assert cmd.command == "research"
    assert cmd.argument == "test-time compute"

    # Unauthorized user is rejected
    assert parse_telegram_command(allowed_update, allowed_user_id="111") is None

    # Plain text routes to Hermes
    plain = {
        "update_id": 102,
        "message": {"from": {"id": 999}, "chat": {"id": 999}, "text": "Summarize top AI news"},
    }
    cmd_plain = parse_telegram_command(plain, allowed_user_id="999")
    assert cmd_plain is not None
    assert cmd_plain.command == "hermes"
    assert cmd_plain.argument == "Summarize top AI news"


def test_telegram_inbox_poller_help_and_search(tmp_path):
    repo_root = Path(__file__).resolve().parents[1]
    # Copy minimal config
    (tmp_path / "config").mkdir()
    for name in ("topics.yaml", "sources.yaml", "providers.yaml"):
        (tmp_path / "config" / name).write_text(
            (repo_root / "config" / name).read_text(encoding="utf-8"), encoding="utf-8"
        )
    cfg = load_config(tmp_path)

    sent_messages: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if "getUpdates" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "result": [
                        {
                            "update_id": 500,
                            "message": {"from": {"id": 42}, "chat": {"id": 42}, "text": "/help"},
                        },
                        {
                            "update_id": 501,
                            "message": {"from": {"id": 42}, "chat": {"id": 42}, "text": "/search verifier"},
                        },
                    ],
                },
            )
        if "sendMessage" in str(request.url):
            body = json.loads(request.content.decode("utf-8"))
            sent_messages.append(body["text"])
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404)

    outcomes = poll_telegram_inbox(
        cfg,
        bot_token="tg-test",
        allowed_user_id="42",
        transport=httpx.MockTransport(handler),
    )
    assert outcomes == ["help:500", "search:501"]
    assert len(sent_messages) == 2
    offset_data = json.loads((tmp_path / ".state" / "telegram_offset.json").read_text(encoding="utf-8"))
    assert offset_data["offset"] == 502


def test_cli_doctor_and_kb_stats():
    repo_root = Path(__file__).resolve().parents[1]
    assert cli_main(["--root", str(repo_root), "doctor"]) == 0
    assert cli_main(["--root", str(repo_root), "kb", "stats"]) == 0
