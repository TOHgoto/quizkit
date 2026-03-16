from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class AppConfig:
    config_file_path: Path | None
    lecture_dir: Path
    exam_question_count: int
    exam_duration_minutes: int
    allow_underfilled_exam: bool
    db_path: Path
    llm: "LLMConfig | None"


@dataclass(frozen=True)
class LLMConfig:
    enabled: bool
    provider: str
    api_key: str
    base_url: str
    model: str
    timeout_seconds: int
    max_retries: int
    temperature: float
    max_tokens: int
    max_batch_items: int
    item_max_retries: int
    retry_backoff_seconds: float
    enable_question_optimization: bool
    enable_explanation_generation: bool
    enable_study_recommendation: bool
    enable_question_generation: bool
    enable_grading: bool
    enable_hints: bool



def _as_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _as_int(value: str | None, default: int) -> int:
    if value is None or value.strip() == "":
        return default
    return int(value)


def _as_float(value: str | None, default: float) -> float:
    if value is None or value.strip() == "":
        return default
    return float(value)


def _read_yaml_config(config_path: Path) -> dict[str, Any]:
    if not config_path.exists():
        return {}
    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if payload is None:
        return {}
    if not isinstance(payload, dict):
        raise ValueError(f"Config file must be a mapping: {config_path}")
    return payload


def _resolve_path(path_str: str, base_dir: Path) -> Path:
    path = Path(path_str).expanduser()
    if not path.is_absolute():
        path = (base_dir / path).resolve()
    else:
        path = path.resolve()
    return path



def load_config() -> AppConfig:
    package_dir = Path(__file__).resolve().parent
    repo_root = package_dir.parent
    workspace_root = repo_root.parents[1]

    default_config_path = repo_root / "config.yaml"
    config_path = Path(os.getenv("APP_CONFIG_FILE", str(default_config_path))).expanduser().resolve()

    yaml_cfg = _read_yaml_config(config_path)
    config_base_dir = config_path.parent if config_path.exists() else repo_root

    lecture_dir_raw = os.getenv("LECTURE_DIR") or str(
        yaml_cfg.get("lecture_dir", workspace_root / "blackboard" / "lectures" / "markdown")
    )
    lecture_dir = _resolve_path(lecture_dir_raw, config_base_dir)

    exam_question_count = _as_int(
        os.getenv("EXAM_QUESTION_COUNT"),
        int(yaml_cfg.get("exam_question_count", 20)),
    )
    exam_duration_minutes = _as_int(
        os.getenv("EXAM_DURATION_MINUTES"),
        int(yaml_cfg.get("exam_duration_minutes", 40)),
    )
    allow_underfilled_exam = _as_bool(
        os.getenv("ALLOW_UNDERFILLED_EXAM"),
        default=bool(yaml_cfg.get("allow_underfilled_exam", False)),
    )

    db_path_raw = os.getenv("DB_PATH") or str(yaml_cfg.get("db_path", repo_root / "data" / "app.db"))
    db_path = _resolve_path(db_path_raw, config_base_dir)

    llm_section = yaml_cfg.get("llm", {})
    if not isinstance(llm_section, dict):
        llm_section = {}

    llm_enabled = _as_bool(
        os.getenv("LLM_ENABLED"),
        default=bool(llm_section.get("enabled", False)),
    )

    llm: LLMConfig | None = None
    if llm_enabled:
        provider = str(os.getenv("LLM_PROVIDER") or llm_section.get("provider", "openai_compatible")).strip()
        api_key = str(os.getenv("LLM_API_KEY") or llm_section.get("api_key", "")).strip()
        base_url_default = "https://api.openai.com/v1" if provider != "anthropic" else "https://api.anthropic.com"
        base_url = str(os.getenv("LLM_BASE_URL") or llm_section.get("base_url", base_url_default)).strip()
        model = str(os.getenv("LLM_MODEL") or llm_section.get("model", "gpt-4o-mini")).strip()

        llm = LLMConfig(
            enabled=True,
            provider=provider,
            api_key=api_key,
            base_url=base_url,
            model=model,
            timeout_seconds=_as_int(os.getenv("LLM_TIMEOUT_SECONDS"), int(llm_section.get("timeout_seconds", 30))),
            max_retries=_as_int(os.getenv("LLM_MAX_RETRIES"), int(llm_section.get("max_retries", 2))),
            temperature=_as_float(os.getenv("LLM_TEMPERATURE"), float(llm_section.get("temperature", 0.2))),
            max_tokens=_as_int(os.getenv("LLM_MAX_TOKENS"), int(llm_section.get("max_tokens", 600))),
            max_batch_items=_as_int(
                os.getenv("LLM_MAX_BATCH_ITEMS"),
                int(llm_section.get("max_batch_items", 30)),
            ),
            item_max_retries=_as_int(
                os.getenv("LLM_ITEM_MAX_RETRIES"),
                int(llm_section.get("item_max_retries", 1)),
            ),
            retry_backoff_seconds=_as_float(
                os.getenv("LLM_RETRY_BACKOFF_SECONDS"),
                float(llm_section.get("retry_backoff_seconds", 0.6)),
            ),
            enable_question_optimization=_as_bool(
                os.getenv("LLM_ENABLE_QUESTION_OPTIMIZATION"),
                default=bool(llm_section.get("enable_question_optimization", True)),
            ),
            enable_explanation_generation=_as_bool(
                os.getenv("LLM_ENABLE_EXPLANATION_GENERATION"),
                default=bool(llm_section.get("enable_explanation_generation", True)),
            ),
            enable_study_recommendation=_as_bool(
                os.getenv("LLM_ENABLE_STUDY_RECOMMENDATION"),
                default=bool(llm_section.get("enable_study_recommendation", True)),
            ),
            enable_question_generation=_as_bool(
                os.getenv("LLM_ENABLE_QUESTION_GENERATION"),
                default=bool(llm_section.get("enable_question_generation", True)),
            ),
            enable_grading=_as_bool(
                os.getenv("LLM_ENABLE_GRADING"),
                default=bool(llm_section.get("enable_grading", True)),
            ),
            enable_hints=_as_bool(
                os.getenv("LLM_ENABLE_HINTS"),
                default=bool(llm_section.get("enable_hints", True)),
            ),
        )

    return AppConfig(
        config_file_path=config_path if config_path.exists() else None,
        lecture_dir=lecture_dir,
        exam_question_count=exam_question_count,
        exam_duration_minutes=exam_duration_minutes,
        allow_underfilled_exam=allow_underfilled_exam,
        db_path=db_path,
        llm=llm,
    )
