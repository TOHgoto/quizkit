from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass
class ParsedQuestion:
    canonical_key: str
    source_path: str
    source_hash: str
    question_no: int | None
    lecture: str
    question_type: str
    question_text: str
    options: list[str]
    answer_text: str
    explanation: str | None
    tags: list[str]
    difficulty: str | None


QUESTION_RE = re.compile(r"^(\d+)\.\s+(.*)$")
OPTION_RE = re.compile(r"^[ \t]*([A-D])\)\s+(.+)$")
ANSWER_SECTION_RE = re.compile(r"^##\s+3\.\s+Answer Key\s*$", re.IGNORECASE)
HEADING_RE = re.compile(r"^###\s+(.*)$")
SECTION_RE = re.compile(r"^##\s+(.*)$")
ANSWER_VALUE_LETTER_RE = re.compile(r"^([A-D])(?:\s*\((.*?)\))?.*$")
LECTURE_NUM_RE = re.compile(r"lecture\s*(\d+)", re.IGNORECASE)



def file_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()



def parse_markdown_file(file_path: Path, content: str) -> list[ParsedQuestion]:
    source_hash = file_hash(content)
    source_path = str(file_path)

    quiz_block_questions = _parse_quiz_blocks(source_path, source_hash, content)
    legacy_questions = _parse_inclass_quiz_style(source_path, source_hash, content)

    merged: list[ParsedQuestion] = []
    seen: set[str] = set()
    for q in quiz_block_questions + legacy_questions:
        if q.canonical_key in seen:
            continue
        seen.add(q.canonical_key)
        merged.append(q)
    return merged



def _parse_quiz_blocks(source_path: str, source_hash: str, content: str) -> list[ParsedQuestion]:
    results: list[ParsedQuestion] = []
    block_pattern = re.compile(r":::quiz\s*(.*?)\s*:::", re.DOTALL)
    for idx, block_match in enumerate(block_pattern.finditer(content), start=1):
        block_body = block_match.group(1)
        try:
            payload = yaml.safe_load(block_body) or {}
        except yaml.YAMLError:
            continue

        q_type = str(payload.get("type", "single_choice")).strip().lower()
        question_text = str(payload.get("question", "")).strip()
        answer_text = str(payload.get("answer", "")).strip()
        options = [str(x).strip() for x in payload.get("options", []) if str(x).strip()]
        explanation = payload.get("explanation")
        tags = payload.get("tags", []) or []
        difficulty = payload.get("difficulty")

        if not question_text or not answer_text:
            continue

        canonical_key = f"{source_path}#quizblock-{idx}"
        results.append(
            ParsedQuestion(
                canonical_key=canonical_key,
                source_path=source_path,
                source_hash=source_hash,
                question_no=None,
                lecture=_lecture_from_path(source_path),
                question_type="single_choice" if q_type in {"single_choice", "mcq", "multiple_choice"} else q_type,
                question_text=question_text,
                options=options,
                answer_text=answer_text,
                explanation=str(explanation).strip() if explanation else None,
                tags=[str(t).strip() for t in tags if str(t).strip()],
                difficulty=str(difficulty).strip() if difficulty else None,
            )
        )
    return results



def _parse_inclass_quiz_style(source_path: str, source_hash: str, content: str) -> list[ParsedQuestion]:
    lines = content.splitlines()
    answer_start_idx = None
    for idx, line in enumerate(lines):
        if ANSWER_SECTION_RE.match(line.strip()):
            answer_start_idx = idx
            break

    if answer_start_idx is None:
        return []

    question_lines = lines[:answer_start_idx]
    answer_lines = lines[answer_start_idx + 1 :]
    answer_map = _parse_answer_map(answer_lines)

    questions: dict[int, dict[str, Any]] = {}
    current_qid: int | None = None
    current_heading = _lecture_from_path(source_path)

    for raw_line in question_lines:
        line = raw_line.rstrip()
        section_match = SECTION_RE.match(line.strip())
        if section_match:
            section_title = section_match.group(1).strip()
            if "lecture" in section_title.lower():
                current_heading = section_title
            continue

        heading_match = HEADING_RE.match(line.strip())
        if heading_match:
            heading_title = heading_match.group(1).strip()
            if "lecture" in heading_title.lower():
                current_heading = heading_title
            continue

        q_match = QUESTION_RE.match(line.strip())
        if q_match:
            qid = int(q_match.group(1))
            qtext = q_match.group(2).strip()
            current_qid = qid
            questions[qid] = {
                "question_text": qtext,
                "options": [],
                "lecture": current_heading,
            }
            continue

        if current_qid is not None:
            opt_match = OPTION_RE.match(line)
            if opt_match:
                letter = opt_match.group(1).strip()
                text = opt_match.group(2).strip()
                questions[current_qid]["options"].append((letter, text))

    parsed: list[ParsedQuestion] = []
    for qid in sorted(questions.keys()):
        qobj = questions[qid]
        answer_raw = answer_map.get(qid, "")
        options_pairs: list[tuple[str, str]] = qobj["options"]

        q_type = "single_choice"
        options_list: list[str] = [text for _, text in options_pairs]

        if options_pairs:
            answer_text = _resolve_choice_answer(answer_raw, options_pairs)
        else:
            if answer_raw.lower().startswith("true") or answer_raw.lower().startswith("false"):
                q_type = "true_false"
                options_list = ["True", "False"]
                answer_text = "True" if answer_raw.lower().startswith("true") else "False"
            else:
                q_type = "short_answer"
                answer_text = answer_raw

        canonical_key = f"{source_path}#q{qid}"
        lecture_label = _derive_lecture_label(
            source_path=source_path,
            question_no=qid,
            fallback=qobj["lecture"],
        )
        parsed.append(
            ParsedQuestion(
                canonical_key=canonical_key,
                source_path=source_path,
                source_hash=source_hash,
                question_no=qid,
                lecture=lecture_label,
                question_type=q_type,
                question_text=qobj["question_text"],
                options=options_list,
                answer_text=answer_text,
                explanation=None,
                tags=[],
                difficulty=None,
            )
        )

    return parsed



def _resolve_choice_answer(answer_raw: str, options_pairs: list[tuple[str, str]]) -> str:
    match = ANSWER_VALUE_LETTER_RE.match(answer_raw.strip())
    if not match:
        return answer_raw.strip()

    letter = match.group(1)
    for opt_letter, opt_text in options_pairs:
        if opt_letter.upper() == letter.upper():
            return opt_text

    explicit_text = match.group(2)
    return explicit_text.strip() if explicit_text else answer_raw.strip()



def _parse_answer_map(answer_lines: list[str]) -> dict[int, str]:
    answers: dict[int, str] = {}
    for raw_line in answer_lines:
        line = raw_line.strip()
        match = QUESTION_RE.match(line)
        if not match:
            continue
        qid = int(match.group(1))
        answers[qid] = match.group(2).strip()
    return answers



def _lecture_from_path(source_path: str) -> str:
    stem = Path(source_path).stem
    num_match = LECTURE_NUM_RE.search(stem)
    if num_match:
        return f"Lecture{num_match.group(1)}"
    if "lecture" in stem.lower():
        return stem.replace("_", " ")
    return "General"


def _derive_lecture_label(source_path: str, question_no: int | None, fallback: str) -> str:
    file_name = Path(source_path).name.lower()
    if file_name == "in-class_quiz.md" and question_no is not None:
        if 1 <= question_no <= 12:
            return "Lecture2-3"
        if 13 <= question_no <= 20:
            return "Lecture4"
        if 21 <= question_no <= 26:
            return "Lecture5"
        if 27 <= question_no <= 32:
            return "Lecture6"

    normalized_fallback = fallback.strip().replace("_", " ")
    if normalized_fallback:
        return normalized_fallback
    return _lecture_from_path(source_path)
