"""YAML configuration loader and environment variable resolution."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from research_agent.models import RoutineConfig


@dataclass
class ProviderConfig:
    """Configuration for an OpenAI-compatible free LLM provider."""

    name: str
    enabled: bool
    api_key_env: str
    base_url: str
    models: list[str]
    model_env_override: str = ""
    max_input_chars: int = 16000
    max_output_tokens: int = 2048
    rpm: int = 10
    min_delay_sec: float = 3.0
    cooldown_sec: int = 120
    supports_long_context: bool = True
    extra_headers: dict[str, str] = field(default_factory=dict)

    def resolve_api_key(self) -> str:
        return os.environ.get(self.api_key_env, "").strip()

    def resolve_models(self) -> list[str]:
        models = list(self.models)
        if self.model_env_override:
            override = os.environ.get(self.model_env_override, "").strip()
            if override:
                models = [override] + [m for m in models if m != override]
        return models


@dataclass
class TopicDomainConfig:
    """Configuration for a research topic domain."""

    key: str
    name: str
    enabled: bool = True
    arxiv_categories: list[str] = field(default_factory=list)
    openalex_queries: list[str] = field(default_factory=list)
    include_keywords: list[str] = field(default_factory=list)
    exclude_keywords: list[str] = field(default_factory=list)


@dataclass
class TopicsDefaults:
    daily_paper_limit: int = 12
    daily_news_limit: int = 15
    deep_read_daily_top_n: int = 3
    min_relevance_score: float = 1.5
    lookback_days: int = 3


@dataclass
class AppConfig:
    """Top-level loaded configuration for the agent."""

    root_dir: Path
    defaults: TopicsDefaults
    domains: dict[str, TopicDomainConfig]
    sources: dict[str, Any]
    providers: list[ProviderConfig]
    routines: dict[str, RoutineConfig]

    def active_domains(self, selected: list[str] | None = None) -> dict[str, TopicDomainConfig]:
        if selected:
            return {k: v for k, v in self.domains.items() if k in selected and v.enabled}
        return {k: v for k, v in self.domains.items() if v.enabled}


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError(f"Expected YAML mapping in {path}, got {type(raw).__name__}")
    return raw


def load_dotenv_if_present(root_dir: Path) -> None:
    """Load simple KEY=VALUE lines from .env if not already set in os.environ."""
    env_path = root_dir / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def load_routines(root_dir: Path) -> dict[str, RoutineConfig]:
    routines_dir = root_dir / "config" / "routines"
    routines: dict[str, RoutineConfig] = {}
    if not routines_dir.exists():
        return routines
    for path in sorted(routines_dir.glob("*.y*ml")):
        data = _load_yaml(path)
        if not data or "id" not in data:
            continue
        routine = RoutineConfig.from_dict(data)
        routines[routine.id] = routine
    return routines


def load_config(root_dir: str | Path | None = None) -> AppConfig:
    """Load all YAML config files from config/ relative to root_dir."""
    resolved_root = Path(root_dir).resolve() if root_dir else Path.cwd().resolve()
    load_dotenv_if_present(resolved_root)

    topics_raw = _load_yaml(resolved_root / "config" / "topics.yaml")
    defaults_raw = topics_raw.get("defaults", {}) or {}
    defaults = TopicsDefaults(
        daily_paper_limit=int(defaults_raw.get("daily_paper_limit", 12)),
        daily_news_limit=int(defaults_raw.get("daily_news_limit", 15)),
        deep_read_daily_top_n=int(defaults_raw.get("deep_read_daily_top_n", 3)),
        min_relevance_score=float(defaults_raw.get("min_relevance_score", 1.5)),
        lookback_days=int(defaults_raw.get("lookback_days", 3)),
    )

    domains: dict[str, TopicDomainConfig] = {}
    for key, val in (topics_raw.get("domains", {}) or {}).items():
        if not isinstance(val, dict):
            continue
        domains[key] = TopicDomainConfig(
            key=key,
            name=str(val.get("name", key)),
            enabled=bool(val.get("enabled", True)),
            arxiv_categories=[str(x) for x in val.get("arxiv_categories", []) or []],
            openalex_queries=[str(x) for x in val.get("openalex_queries", []) or []],
            include_keywords=[str(x).lower() for x in val.get("include_keywords", []) or []],
            exclude_keywords=[str(x).lower() for x in val.get("exclude_keywords", []) or []],
        )

    sources_raw = _load_yaml(resolved_root / "config" / "sources.yaml")
    providers_raw = _load_yaml(resolved_root / "config" / "providers.yaml")
    providers: list[ProviderConfig] = []
    for entry in providers_raw.get("providers", []) or []:
        if not isinstance(entry, dict):
            continue
        providers.append(
            ProviderConfig(
                name=str(entry["name"]),
                enabled=bool(entry.get("enabled", True)),
                api_key_env=str(entry["api_key_env"]),
                model_env_override=str(entry.get("model_env_override", "")),
                base_url=str(entry["base_url"]),
                models=[str(m) for m in entry.get("models", []) or []],
                max_input_chars=int(entry.get("max_input_chars", 16000)),
                max_output_tokens=int(entry.get("max_output_tokens", 2048)),
                rpm=int(entry.get("rpm", 10)),
                min_delay_sec=float(entry.get("min_delay_sec", 3.0)),
                cooldown_sec=int(entry.get("cooldown_sec", 120)),
                supports_long_context=bool(entry.get("supports_long_context", True)),
                extra_headers={str(k): str(v) for k, v in (entry.get("extra_headers", {}) or {}).items()},
            )
        )

    routines = load_routines(resolved_root)
    return AppConfig(
        root_dir=resolved_root,
        defaults=defaults,
        domains=domains,
        sources=sources_raw,
        providers=providers,
        routines=routines,
    )
