"""Portable QuizKit bank builder, exam, grading and retry commands (Python 3.9+)."""
import argparse
import hashlib
import json
import random
import re
from pathlib import Path

LABELS = "ABCD"
FIELDS = {"type", "question", "options", "answer", "explanation", "topic", "evidence"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return Path(path).read_text(encoding="utf-8-sig")


def dump(value):
    return json.dumps(value, ensure_ascii=False, indent=2)


def write(path, content):
    # Never truncate notes, an existing bank, or an earlier attempt.
    with Path(path).open("x", encoding="utf-8") as stream:
        stream.write(content + "\n")


def clean(value):
    return isinstance(value, str) and value and value == value.strip() and ":::" not in value


def validate(items, notes=None):
    require(isinstance(items, list) and items, "Expected a non-empty array of questions.")
    seen = set()
    for index, item in enumerate(items, 1):
        prefix = f"Question {index}: "
        require(isinstance(item, dict) and set(item) == FIELDS, prefix + "check field names.")
        require(all(clean(item[k]) for k in FIELDS - {"options"}),
                prefix + "fields must be trimmed nonempty strings without :::.")
        key = " ".join(item["question"].casefold().split())
        require(key not in seen, prefix + "duplicate question.")
        seen.add(key)
        options = item["options"]
        require(isinstance(options, list) and 2 <= len(options) <= 4 and all(map(clean, options)),
                prefix + "supply 2–4 nonempty options.")
        require(len({s.casefold() for s in options}) == len(options), prefix + "duplicate options.")
        require(item["type"] in ("single_choice", "true_false"), prefix + "unsupported type.")
        if item["type"] == "true_false":
            require(len(options) == 2, prefix + "expected two truth values.")
        require(item["answer"] in options, prefix + "answer must equal one option exactly.")
        if notes is not None:
            require(item["evidence"] in notes, prefix + "evidence not found verbatim in notes.")


def build(args):
    items = json.loads(read(args.draft))
    validate(items, read(args.notes))
    blocks = []
    for item in items:
        # Single-line JSON is also YAML. The app reads tags and ignores extra fields.
        payload = dict(item, tags=[item["topic"]])
        body = json.dumps(payload, ensure_ascii=False)
        for char in ("\x85", "\u2028", "\u2029"):
            body = body.replace(char, f"\\u{ord(char):04x}")
        blocks.append(":::quiz\n" + body + "\n:::")
    write(args.out, "\n\n".join(blocks))
    return {"questions": len(items), "bank": args.out}


def load_bank(path):
    content = read(path).strip()
    blocks = re.split(r"\n\s*\n", content)
    items = []
    for block in blocks:
        match = re.fullmatch(r":::quiz\n([^\n]+)\n:::", block)
        require(match, "Use a QuizKit skill bank made by build.")
        item = json.loads(match[1])
        require(isinstance(item, dict), "Invalid question block.")
        item.pop("tags", None)
        items.append(item)
    validate(items)
    return items, hashlib.sha256(content.encode()).hexdigest()


def load_record(path, fingerprint, field, size):
    record = json.loads(read(path))
    require(isinstance(record, dict) and record.get("bank_id") == fingerprint,
            "Record belongs to a different bank or version.")
    ids = record.get(field)
    require(isinstance(ids, list) and all(type(i) is int and 1 <= i <= size for i in ids)
            and len(set(ids)) == len(ids), f"Invalid {field} list.")
    return record, ids


def paper(items, fingerprint, ids):
    questions = []
    for i in ids:
        item = items[i - 1]
        questions.append({"question": item["question"],
                          "choices": dict(zip(LABELS, item["options"]))})
    return {"bank_id": fingerprint, "ids": ids, "questions": questions}


def exam(args):
    items, fingerprint = load_bank(args.bank)
    ids = list(range(1, len(items) + 1))
    if args.review:
        _, ids = load_record(args.review, fingerprint, "missed", len(items))
        if not ids:
            return {"message": "No missed questions. No exam written."}
    if args.count is not None:
        require(1 <= args.count <= len(ids), f"Choose a count between 1 and {len(ids)}.")
        ids = random.sample(ids, args.count)
    result = paper(items, fingerprint, ids)
    write(args.out, dump(result))
    return result


def grade(args):
    items, fingerprint = load_bank(args.bank)
    record, ids = load_record(args.exam, fingerprint, "ids", len(items))
    require(ids and record == paper(items, fingerprint, ids), "Exam changed. Use the original.")
    require(len(args.answers) == len(ids), f"Expected {len(ids)} answers. Use - to skip.")
    missed, results = [], []
    for pos, (i, answer) in enumerate(zip(ids, args.answers), 1):
        item = items[i - 1]
        choices = dict(zip(LABELS, item["options"]))
        label = answer.upper()
        require(label == "-" or label in choices, f"Invalid choice for question {pos}.")
        correct = choices.get(label) == item["answer"]
        if not correct:
            missed.append(i)
        results.append({"number": pos, "question": item["question"], "selected": choices.get(label),
                        "correct": correct, "answer": item["answer"], "topic": item["topic"],
                        "explanation": item["explanation"], "evidence": item["evidence"]})
    report = {"bank_id": fingerprint, "score": len(ids) - len(missed), "total": len(ids),
              "missed": missed, "results": results}
    write(args.out, dump(report))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    for action, fields in [(build, ("notes", "draft")), (exam, ("bank",)), (grade, ("bank", "exam"))]:
        cmd = commands.add_parser(action.__name__)
        cmd.set_defaults(run=action)
        for field in fields:
            cmd.add_argument(field)
        cmd.add_argument("--out", required=True, help="New output file (never overwritten)")
        if action is exam:
            cmd.add_argument("--count", type=int, help="Sample without replacement")
            cmd.add_argument("--review", help="Use only mistakes from this report")
        if action is grade:
            cmd.add_argument("answers", nargs="+", help="Letters in exam order, or - to skip")
    args = parser.parse_args()
    try:
        print(dump(args.run(args)))
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
