# QuizKit for AI agents

Use the same Markdown bank for practice in an agent and in the Streamlit app.
The agent writes the questions. A single Python 3.9+ standard-library script
checks their structure and source excerpts, builds a bank and scores attempts.
The script itself makes no network calls. Your agent may send the selected
notes to its model provider. Only use material you are allowed to share.

## Try it

Use the [skill folder](../skills/quizkit) in a compatible local agent, or ask
an agent with repository access to follow **skills/quizkit/SKILL.md**. Try:

> Use QuizKit on my lecture notes. Give me five questions, wait for my answers,
> then explain my mistakes and save them for tomorrow.

> 用 QuizKit 把这份课程笔记变成中文题库，出 5 道题。等我答完再评分，错题附上笔记原文。

For a reproducible example without a model, start from the repository root.
Run in a fresh directory for each demo. Commands never overwrite files.

~~~sh
skill="$PWD/skills/quizkit"
cli="$skill/scripts/quizkit.py"
work="$(mktemp -d)"
python3 "$cli" build "$skill/examples/notes.md" "$skill/examples/draft.json" --out "$work/Lecture1.md"
python3 "$cli" exam "$work/Lecture1.md" --out "$work/exam.json"
python3 "$cli" grade "$work/Lecture1.md" "$work/exam.json" A A --out "$work/report.json"
python3 "$cli" exam "$work/Lecture1.md" --review "$work/report.json" --out "$work/retry.json"
python3 "$cli" grade "$work/Lecture1.md" "$work/retry.json" B --out "$work/retry-report.json"
~~~

Expect 1/2, then 1/1 on the reachability question. Keep the bank and reports
to resume. A changed bank requires a new exam. The reports and bank contain
answers in plain text. Share only the exam file with learners taking the test.

### Streamlit

With the app requirements installed, use the same work directory as above:

~~~sh
LECTURE_DIR="$work" DB_PATH="$work/demo.db" EXAM_QUESTION_COUNT=2 python3 -m streamlit run app.py
~~~

Click **Reindex Lectures** and select **Lecture1**. The skill writes JSON inside
the app's YAML-compatible quiz blocks. It reads only banks produced by its own
build command. Agent reports remain separate from the app's SQLite history.
The original app startup and configuration still work independently.

## Package and test

From the repository root, run tests with the app requirements installed.
Packaging itself only needs the standard library.

~~~sh
python3 -m unittest discover -s tests -v
python3 scripts/package_skill.py
~~~

Upload **dist/quizkit-agensi.zip** as one free skill. Its root contains SKILL.md,
with a standalone script and a worked example in subdirectories. The build
includes only those four files. It excludes the app, configuration, databases,
user notes and virtual environments. Test the uploaded skill after approval.

## Suggested Agensi listing

**Name** — QuizKit · Markdown Notes to Practice Exams

**Category** — Education & Learning
**Price** — Free
**Tags** — study, markdown, practice exam, question bank, revision

**Summary**

Turn Markdown notes into reusable practice exams. Answer before seeing the key,
get a score with evidence from your notes, then retry just the questions you missed.

**What it does**

- Builds a Markdown bank of single-choice and true/false questions and checks
  that each supporting excerpt appears in the notes.
- Presents a separate exam without the answer key and scores responses with Python.
- Saves a report with explanations, source excerpts and missed questions for a
  targeted retry, including in a later session if you keep your files.

**Example request**

Quiz me on these robotics notes. Give me two questions, wait for my answers,
and save a second exam with only my mistakes.

**Example result**

Score 1/2. You identified forward kinematics correctly. Review reachability.
The notes say, “A target outside the reachable workspace has no exact inverse
kinematics solution.” Your retry contains one question.

**Requirements and permissions**

An agent with terminal and local file access, Python 3.9+ and permission to read
the selected notes and write study files. No separate API key, external tool,
Python package or hosted app is required. Normal agent usage costs may apply.

**Limitations**

Designed for self-study. The agent drafts the questions and can make mistakes.
Excerpt matching checks source presence, not factual correctness. No free-text
grading, PDF extraction, secure proctoring or automatic cloud sync.
