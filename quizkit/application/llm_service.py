from __future__ import annotations

import hashlib
import json
import time
import sqlite3
from typing import Any, List

from quizkit.application.common import get_attempt_details, get_attempt_summary, utc_now
from quizkit.config import LLMConfig
from quizkit.infrastructure.llm_client import LLMProviderError, get_llm_provider


from quizkit.infrastructure.llm_schemas import QuestionGenerationResponse, GradingResponse, HintResponse


def llm_generate_questions_from_markdown(
    conn: sqlite3.Connection,
    llm_cfg: LLMConfig,
    lecture_content: str,
    count: int = 5,
    question_types: list[str] | None = None,
) -> List[dict[str, Any]]:
    if not llm_cfg.enable_question_generation:
        raise ValueError("Question generation is disabled in LLM config.")
    if not llm_cfg.api_key:
         raise ValueError("LLM API key is empty. Please set it in config.yaml or env.")

    provider = get_llm_provider(llm_cfg)
    started = time.time()
    try:
        result = provider.generate_questions(lecture_content, count, question_types=question_types)
        clean_text = _extract_json(result.text)
        parsed = QuestionGenerationResponse.model_validate_json(clean_text)
        
        # Log audit
        _llm_audit_log(
            conn=conn,
            task_type="generate_questions",
            request_hash=None,
            provider=llm_cfg.provider,
            model=llm_cfg.model,
            question_id=None,
            status="success",
            cache_hit=False,
            retries=0,
            latency_ms=int((time.time() - started) * 1000),
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            total_tokens=result.total_tokens,
            error_message=None,
        )
        return [item.model_dump() for item in parsed.items]
    except Exception as exc:
        _llm_audit_log(
            conn=conn,
            task_type="generate_questions",
            request_hash=None,
            provider=llm_cfg.provider,
            model=llm_cfg.model,
            question_id=None,
            status="failed",
            cache_hit=False,
            retries=0,
            latency_ms=int((time.time() - started) * 1000),
            prompt_tokens=None,
            completion_tokens=None,
            total_tokens=None,
            error_message=str(exc),
        )
        raise

def llm_grade_short_answer(
    conn: sqlite3.Connection,
    llm_cfg: LLMConfig,
    question_text: str,
    answer_text: str,
    user_answer: str,
) -> dict[str, Any]:
    if not llm_cfg.enable_grading:
        raise ValueError("AI grading is disabled in LLM config.")
    
    provider = get_llm_provider(llm_cfg)
    started = time.time()
    try:
        result = provider.grade_answer(question_text, answer_text, user_answer)
        clean_text = _extract_json(result.text)
        parsed = GradingResponse.model_validate_json(clean_text)
        
        _llm_audit_log(
            conn=conn,
            task_type="grade_answer",
            request_hash=None,
            provider=llm_cfg.provider,
            model=llm_cfg.model,
            question_id=None,
            status="success",
            cache_hit=False,
            retries=0,
            latency_ms=int((time.time() - started) * 1000),
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            total_tokens=result.total_tokens,
            error_message=None,
        )
        return parsed.model_dump()
    except Exception as exc:
        _llm_audit_log(
            conn=conn,
            task_type="grade_answer",
            request_hash=None,
            provider=llm_cfg.provider,
            model=llm_cfg.model,
            question_id=None,
            status="failed",
            cache_hit=False,
            retries=0,
            latency_ms=int((time.time() - started) * 1000),
            prompt_tokens=None,
            completion_tokens=None,
            total_tokens=None,
            error_message=str(exc),
        )
        raise

def llm_get_question_hint(
    conn: sqlite3.Connection,
    llm_cfg: LLMConfig,
    question_text: str,
    options: List[str],
    answer_text: str,
    user_state: dict[str, Any],
) -> dict[str, Any]:
    if not llm_cfg.enable_hints:
        raise ValueError("Hints are disabled in LLM config.")

    provider = get_llm_provider(llm_cfg)
    started = time.time()
    try:
        result = provider.generate_hint(question_text, options, answer_text, user_state)
        clean_text = _extract_json(result.text)
        parsed = HintResponse.model_validate_json(clean_text)
        
        _llm_audit_log(
            conn=conn,
            task_type="generate_hint",
            request_hash=None,
            provider=llm_cfg.provider,
            model=llm_cfg.model,
            question_id=None,
            status="success",
            cache_hit=False,
            retries=0,
            latency_ms=int((time.time() - started) * 1000),
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            total_tokens=result.total_tokens,
            error_message=None,
        )
        return parsed.model_dump()
    except Exception as exc:
        _llm_audit_log(
            conn=conn,
            task_type="generate_hint",
            request_hash=None,
            provider=llm_cfg.provider,
            model=llm_cfg.model,
            question_id=None,
            status="failed",
            cache_hit=False,
            retries=0,
            latency_ms=int((time.time() - started) * 1000),
            prompt_tokens=None,
            completion_tokens=None,
            total_tokens=None,
            error_message=str(exc),
        )
        raise
def llm_optimize_questions(
    conn: sqlite3.Connection,
    llm_cfg: LLMConfig,
    lectures: list[str],
    limit: int,
) -> list[dict[str, Any]]:
    if not llm_cfg.enable_question_optimization:
        raise ValueError("Question optimization is disabled in LLM config.")
    if not llm_cfg.api_key:
        raise ValueError("LLM API key is empty. Please set it in config.yaml or env.")

    provider = get_llm_provider(llm_cfg)
    bounded_limit = max(1, min(int(limit), int(llm_cfg.max_batch_items)))
    rows = _get_active_questions(conn, lectures=lectures, limit=bounded_limit)

    output: list[dict[str, Any]] = []
    for row in rows:
        options = json.loads(row["options_json"] or "[]")
        payload = {
            "question_text": row["question_text"],
            "options": options,
            "answer_text": row["answer_text"],
        }
        request_hash = _llm_request_hash(
            task_type="optimize_question",
            provider=llm_cfg.provider,
            model=llm_cfg.model,
            payload=payload,
        )

        cached = _llm_cache_get(conn, request_hash=request_hash)
        if cached is not None:
            output.append(
                {
                    "question_id": row["id"],
                    "lecture": row["lecture"],
                    "question_text": row["question_text"],
                    "optimized_text": cached["response_text"],
                    "provider": cached["provider"],
                    "model": cached["model"],
                    "request_hash": request_hash,
                    "cache_hit": True,
                    "error": None,
                }
            )
            _llm_audit_log(
                conn=conn,
                task_type="optimize_question",
                request_hash=request_hash,
                provider=llm_cfg.provider,
                model=llm_cfg.model,
                question_id=int(row["id"]),
                status="success",
                cache_hit=True,
                retries=0,
                latency_ms=0,
                prompt_tokens=None,
                completion_tokens=None,
                total_tokens=None,
                error_message=None,
            )
            continue

        started = time.time()
        retries_used = 0
        try:
            result, retries_used = _with_item_retry(
                invoke=lambda: provider.optimize_question(
                    question_text=row["question_text"],
                    options=options,
                    answer_text=row["answer_text"],
                ),
                max_retries=llm_cfg.item_max_retries,
                backoff_seconds=llm_cfg.retry_backoff_seconds,
            )
            _llm_cache_upsert(
                conn=conn,
                request_hash=request_hash,
                task_type="optimize_question",
                provider=llm_cfg.provider,
                model=llm_cfg.model,
                response_text=result.text,
                response_json=None,
                usage_json={
                    "prompt_tokens": result.prompt_tokens,
                    "completion_tokens": result.completion_tokens,
                    "total_tokens": result.total_tokens,
                },
            )
            latency_ms = int((time.time() - started) * 1000)
            _llm_audit_log(
                conn=conn,
                task_type="optimize_question",
                request_hash=request_hash,
                provider=llm_cfg.provider,
                model=llm_cfg.model,
                question_id=int(row["id"]),
                status="success",
                cache_hit=False,
                retries=retries_used,
                latency_ms=latency_ms,
                prompt_tokens=result.prompt_tokens,
                completion_tokens=result.completion_tokens,
                total_tokens=result.total_tokens,
                error_message=None,
            )
            output.append(
                {
                    "question_id": row["id"],
                    "lecture": row["lecture"],
                    "question_text": row["question_text"],
                    "optimized_text": result.text,
                    "provider": result.provider,
                    "model": result.model,
                    "request_hash": request_hash,
                    "cache_hit": False,
                    "error": None,
                }
            )
        except LLMProviderError as exc:
            latency_ms = int((time.time() - started) * 1000)
            _llm_audit_log(
                conn=conn,
                task_type="optimize_question",
                request_hash=request_hash,
                provider=llm_cfg.provider,
                model=llm_cfg.model,
                question_id=int(row["id"]),
                status="failed",
                cache_hit=False,
                retries=retries_used,
                latency_ms=latency_ms,
                prompt_tokens=None,
                completion_tokens=None,
                total_tokens=None,
                error_message=str(exc),
            )
            output.append(
                {
                    "question_id": row["id"],
                    "lecture": row["lecture"],
                    "question_text": row["question_text"],
                    "optimized_text": None,
                    "provider": llm_cfg.provider,
                    "model": llm_cfg.model,
                    "request_hash": request_hash,
                    "cache_hit": False,
                    "error": str(exc),
                }
            )

    conn.commit()
    return output


def llm_generate_missing_explanations(
    conn: sqlite3.Connection,
    llm_cfg: LLMConfig,
    lectures: list[str],
    limit: int,
) -> dict[str, Any]:
    if not llm_cfg.enable_explanation_generation:
        raise ValueError("Explanation generation is disabled in LLM config.")
    if not llm_cfg.api_key:
        raise ValueError("LLM API key is empty. Please set it in config.yaml or env.")

    provider = get_llm_provider(llm_cfg)
    bounded_limit = max(1, min(int(limit), int(llm_cfg.max_batch_items)))
    rows = _get_active_questions(conn, lectures=lectures, limit=bounded_limit, only_missing_explanation=True)

    updated = 0
    errors: list[dict[str, Any]] = []
    for row in rows:
        options = json.loads(row["options_json"] or "[]")
        payload = {
            "question_text": row["question_text"],
            "options": options,
            "answer_text": row["answer_text"],
        }
        request_hash = _llm_request_hash(
            task_type="generate_explanation",
            provider=llm_cfg.provider,
            model=llm_cfg.model,
            payload=payload,
        )

        cached = _llm_cache_get(conn, request_hash=request_hash)
        if cached is not None:
            conn.execute(
                "UPDATE questions SET explanation = ? WHERE id = ?",
                (cached["response_text"], row["id"]),
            )
            _llm_audit_log(
                conn=conn,
                task_type="generate_explanation",
                request_hash=request_hash,
                provider=llm_cfg.provider,
                model=llm_cfg.model,
                question_id=int(row["id"]),
                status="success",
                cache_hit=True,
                retries=0,
                latency_ms=0,
                prompt_tokens=None,
                completion_tokens=None,
                total_tokens=None,
                error_message=None,
            )
            updated += 1
            continue

        started = time.time()
        retries_used = 0
        try:
            result, retries_used = _with_item_retry(
                invoke=lambda: provider.generate_explanation(
                    question_text=row["question_text"],
                    options=options,
                    answer_text=row["answer_text"],
                ),
                max_retries=llm_cfg.item_max_retries,
                backoff_seconds=llm_cfg.retry_backoff_seconds,
            )
            _llm_cache_upsert(
                conn=conn,
                request_hash=request_hash,
                task_type="generate_explanation",
                provider=llm_cfg.provider,
                model=llm_cfg.model,
                response_text=result.text,
                response_json=None,
                usage_json={
                    "prompt_tokens": result.prompt_tokens,
                    "completion_tokens": result.completion_tokens,
                    "total_tokens": result.total_tokens,
                },
            )
            conn.execute(
                "UPDATE questions SET explanation = ? WHERE id = ?",
                (result.text, row["id"]),
            )
            _llm_audit_log(
                conn=conn,
                task_type="generate_explanation",
                request_hash=request_hash,
                provider=llm_cfg.provider,
                model=llm_cfg.model,
                question_id=int(row["id"]),
                status="success",
                cache_hit=False,
                retries=retries_used,
                latency_ms=int((time.time() - started) * 1000),
                prompt_tokens=result.prompt_tokens,
                completion_tokens=result.completion_tokens,
                total_tokens=result.total_tokens,
                error_message=None,
            )
            updated += 1
        except LLMProviderError as exc:
            _llm_audit_log(
                conn=conn,
                task_type="generate_explanation",
                request_hash=request_hash,
                provider=llm_cfg.provider,
                model=llm_cfg.model,
                question_id=int(row["id"]),
                status="failed",
                cache_hit=False,
                retries=retries_used,
                latency_ms=int((time.time() - started) * 1000),
                prompt_tokens=None,
                completion_tokens=None,
                total_tokens=None,
                error_message=str(exc),
            )
            errors.append(
                {
                    "question_id": row["id"],
                    "lecture": row["lecture"],
                    "error": str(exc),
                }
            )

    conn.commit()
    return {
        "requested": len(rows),
        "updated": updated,
        "failed": len(errors),
        "errors": errors,
    }


def llm_build_attempt_recommendation(conn: sqlite3.Connection, llm_cfg: LLMConfig, attempt_id: int) -> str:
    if not llm_cfg.enable_study_recommendation:
        raise ValueError("Study recommendation is disabled in LLM config.")
    if not llm_cfg.api_key:
        raise ValueError("LLM API key is empty. Please set it in config.yaml or env.")

    provider = get_llm_provider(llm_cfg)

    summary = get_attempt_summary(conn, attempt_id)
    if summary is None:
        raise ValueError(f"Attempt not found: {attempt_id}")

    details = get_attempt_details(conn, attempt_id)
    wrong_items = [
        {
            "lecture": item.get("lecture", "Unknown"),
            "question": item.get("question_text", ""),
            "selected": item.get("selected_option", ""),
            "correct": item.get("answer_text", ""),
        }
        for item in details
        if int(item.get("is_correct", 0)) == 0
    ]

    payload = {
        "score": int(summary["score"]),
        "total": int(summary["total"]),
        "lecture_scope": summary["lecture_filter_json"],
        "wrong_questions": wrong_items,
    }

    request_hash = _llm_request_hash(
        task_type="study_recommendation",
        provider=llm_cfg.provider,
        model=llm_cfg.model,
        payload=payload,
    )
    cached = _llm_cache_get(conn, request_hash=request_hash)
    if cached is not None:
        _llm_audit_log(
            conn=conn,
            task_type="study_recommendation",
            request_hash=request_hash,
            provider=llm_cfg.provider,
            model=llm_cfg.model,
            question_id=None,
            attempt_id=attempt_id,
            status="success",
            cache_hit=True,
            retries=0,
            latency_ms=0,
            prompt_tokens=None,
            completion_tokens=None,
            total_tokens=None,
            error_message=None,
        )
        conn.commit()
        return cached["response_text"]

    started = time.time()
    retries_used = 0
    try:
        result, retries_used = _with_item_retry(
            invoke=lambda: provider.generate_study_recommendation(payload),
            max_retries=llm_cfg.item_max_retries,
            backoff_seconds=llm_cfg.retry_backoff_seconds,
        )
        _llm_cache_upsert(
            conn=conn,
            request_hash=request_hash,
            task_type="study_recommendation",
            provider=llm_cfg.provider,
            model=llm_cfg.model,
            response_text=result.text,
            response_json=None,
            usage_json={
                "prompt_tokens": result.prompt_tokens,
                "completion_tokens": result.completion_tokens,
                "total_tokens": result.total_tokens,
            },
        )
        _llm_audit_log(
            conn=conn,
            task_type="study_recommendation",
            request_hash=request_hash,
            provider=llm_cfg.provider,
            model=llm_cfg.model,
            question_id=None,
            attempt_id=attempt_id,
            status="success",
            cache_hit=False,
            retries=retries_used,
            latency_ms=int((time.time() - started) * 1000),
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            total_tokens=result.total_tokens,
            error_message=None,
        )
        conn.commit()
        return result.text
    except LLMProviderError as exc:
        _llm_audit_log(
            conn=conn,
            task_type="study_recommendation",
            request_hash=request_hash,
            provider=llm_cfg.provider,
            model=llm_cfg.model,
            question_id=None,
            attempt_id=attempt_id,
            status="failed",
            cache_hit=False,
            retries=retries_used,
            latency_ms=int((time.time() - started) * 1000),
            prompt_tokens=None,
            completion_tokens=None,
            total_tokens=None,
            error_message=str(exc),
        )
        conn.commit()
        raise


def llm_apply_optimizations_to_drafts(conn: sqlite3.Connection, optimization_items: list[dict[str, Any]]) -> dict[str, int]:
    created = 0
    skipped = 0
    failed = 0

    for item in optimization_items:
        if item.get("error"):
            failed += 1
            continue

        question_id = int(item["question_id"])
        request_hash = str(item.get("request_hash") or "")
        provider = str(item.get("provider") or "")
        model = str(item.get("model") or "")
        optimized_text = str(item.get("optimized_text") or "")

        parsed = _parse_optimized_json(optimized_text)

        try:
            cursor = conn.execute(
                """
                INSERT INTO question_drafts (
                    question_id,
                    request_hash,
                    provider,
                    model,
                    draft_question_text,
                    draft_options_json,
                    draft_answer_text,
                    draft_rationale,
                    draft_content_markdown,
                    status,
                    created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                ON CONFLICT(question_id, request_hash) DO NOTHING
                """,
                (
                    question_id,
                    request_hash,
                    provider,
                    model,
                    parsed.get("improved_question"),
                    json.dumps(parsed.get("improved_options"), ensure_ascii=False) if parsed.get("improved_options") is not None else None,
                    parsed.get("improved_answer"),
                    parsed.get("rationale"),
                    optimized_text,
                    utc_now(),
                ),
            )
            if int(cursor.rowcount or 0) > 0:
                created += 1
            else:
                skipped += 1
        except sqlite3.Error:
            failed += 1

    conn.commit()
    return {"created": created, "skipped": skipped, "failed": failed}


def get_recent_llm_audit(conn: sqlite3.Connection, limit: int = 100) -> list[sqlite3.Row]:
    bounded = max(1, min(int(limit), 500))
    return conn.execute(
        """
        SELECT id, task_type, provider, model, status, cache_hit, retries, latency_ms,
               prompt_tokens, completion_tokens, total_tokens, question_id, attempt_id, created_at, error_message
        FROM llm_audit_logs
        ORDER BY id DESC
        LIMIT ?
        """,
        (bounded,),
    ).fetchall()


def get_draft_summary(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT status, COUNT(*) AS cnt
        FROM question_drafts
        GROUP BY status
        ORDER BY status
        """
    ).fetchall()


def _get_active_questions(
    conn: sqlite3.Connection,
    lectures: list[str],
    limit: int,
    only_missing_explanation: bool = False,
) -> list[sqlite3.Row]:
    sql = """
    SELECT id, lecture, question_text, options_json, answer_text, explanation
    FROM questions
    WHERE is_active = 1
      AND question_type IN ('single_choice', 'true_false')
    """
    params: list[Any] = []
    if only_missing_explanation:
        sql += " AND (explanation IS NULL OR TRIM(explanation) = '')"
    if lectures:
        placeholders = ",".join("?" for _ in lectures)
        sql += f" AND lecture IN ({placeholders})"
        params.extend(lectures)

    sql += " ORDER BY id LIMIT ?"
    params.append(limit)
    return conn.execute(sql, tuple(params)).fetchall()


def _llm_request_hash(task_type: str, provider: str, model: str, payload: dict[str, Any]) -> str:
    canon = json.dumps(
        {
            "task_type": task_type,
            "provider": provider,
            "model": model,
            "payload": payload,
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def _llm_cache_get(conn: sqlite3.Connection, request_hash: str) -> sqlite3.Row | None:
    row = conn.execute(
        "SELECT * FROM llm_cache WHERE request_hash = ?",
        (request_hash,),
    ).fetchone()
    if row is None:
        return None
    conn.execute(
        """
        UPDATE llm_cache
        SET last_accessed_at = ?, hit_count = hit_count + 1
        WHERE request_hash = ?
        """,
        (utc_now(), request_hash),
    )
    return row


def _llm_cache_upsert(
    conn: sqlite3.Connection,
    request_hash: str,
    task_type: str,
    provider: str,
    model: str,
    response_text: str,
    response_json: dict[str, Any] | None,
    usage_json: dict[str, Any] | None,
) -> None:
    conn.execute(
        """
        INSERT INTO llm_cache (
            request_hash, task_type, provider, model,
            response_text, response_json, usage_json,
            created_at, last_accessed_at, hit_count
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
        ON CONFLICT(request_hash) DO UPDATE SET
            response_text = excluded.response_text,
            response_json = excluded.response_json,
            usage_json = excluded.usage_json,
            last_accessed_at = excluded.last_accessed_at
        """,
        (
            request_hash,
            task_type,
            provider,
            model,
            response_text,
            json.dumps(response_json, ensure_ascii=False) if response_json is not None else None,
            json.dumps(usage_json, ensure_ascii=False) if usage_json is not None else None,
            utc_now(),
            utc_now(),
        ),
    )


def _extract_json(text: str) -> str:
    """Extracts JSON content from a string, handling Markdown code blocks."""
    text = text.strip()
    if text.startswith("```json"):
        text = text[7:]
    elif text.startswith("```"):
        text = text[3:]
    
    if text.endswith("```"):
        text = text[:-3]
    
    # Sometimes LLMs output just 'json' or '[' directly after the block start
    text = text.strip()
    # If it starts with 'json' (no backticks) due to some prompt leak
    if text.lower().startswith("json"):
        text = text[4:].strip()
        
    return text


def _llm_audit_log(
    conn: sqlite3.Connection,
    task_type: str,
    request_hash: str | None,
    provider: str | None,
    model: str | None,
    question_id: int | None,
    status: str,
    cache_hit: bool,
    retries: int,
    latency_ms: int,
    prompt_tokens: int | None,
    completion_tokens: int | None,
    total_tokens: int | None,
    error_message: str | None,
    attempt_id: int | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO llm_audit_logs (
            task_type, request_hash, provider, model,
            question_id, attempt_id, status, cache_hit,
            retries, latency_ms, prompt_tokens,
            completion_tokens, total_tokens, error_message, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            task_type,
            request_hash,
            provider,
            model,
            question_id,
            attempt_id,
            status,
            1 if cache_hit else 0,
            retries,
            latency_ms,
            prompt_tokens,
            completion_tokens,
            total_tokens,
            error_message,
            utc_now(),
        ),
    )


def _with_item_retry(invoke: Any, max_retries: int, backoff_seconds: float) -> tuple[Any, int]:
    retries_used = 0
    while True:
        try:
            return invoke(), retries_used
        except LLMProviderError:
            if retries_used >= max_retries:
                raise
            retries_used += 1
            time.sleep(max(backoff_seconds, 0.0) * retries_used)


def _parse_optimized_json(content: str) -> dict[str, Any]:
    try:
        payload = json.loads(content)
        if isinstance(payload, dict):
            return {
                "improved_question": payload.get("improved_question"),
                "improved_options": payload.get("improved_options"),
                "improved_answer": payload.get("improved_answer"),
                "rationale": payload.get("rationale"),
            }
    except json.JSONDecodeError:
        pass
    return {
        "improved_question": None,
        "improved_options": None,
        "improved_answer": None,
        "rationale": None,
    }