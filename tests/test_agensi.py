import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from scripts.package_skill import package


class SkillTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        archive = self.root / "skill.zip"
        package(archive)
        with ZipFile(archive) as bundle:
            self.assertEqual(set(bundle.namelist()), {
                "SKILL.md", "scripts/quizkit.py", "examples/notes.md", "examples/draft.json"})
            self.assertIsNone(bundle.testzip())
            self.instructions = bundle.read("SKILL.md").decode()
            # Agensi runs a single temporary script, without the source tree.
            for source, name in [("scripts/quizkit.py", "temp.py"),
                                 ("examples/notes.md", "notes.md"),
                                 ("examples/draft.json", "draft.json")]:
                (self.root / name).write_bytes(bundle.read(source))

    def cli(self, *args, error=False):
        proc = subprocess.run([sys.executable, "-IS", "temp.py", *args],
                              capture_output=True, text=True, cwd=self.root)
        self.assertEqual(proc.returncode, 2 if error else 0, proc.stderr)
        if not error:
            return json.loads(proc.stdout)

    def build(self, **kwargs):
        return self.cli("build", "notes.md", "draft.json", "--out", "Lecture1.md", **kwargs)

    def test_exam_grade_retry_and_finish(self):
        self.assertEqual(self.build()["questions"], 2)
        paper = self.cli("exam", "Lecture1.md", "--out", "exam.json")
        for q in paper["questions"]:
            self.assertEqual(set(q), {"question", "choices"})
        report = self.cli("grade", "Lecture1.md", "exam.json", "a", "-", "--out", "report.json")
        self.assertEqual((report["score"], report["missed"]), (1, [2]))
        retry = self.cli("exam", "Lecture1.md", "--review", "report.json", "--out", "retry.json")
        self.assertEqual(retry["questions"], paper["questions"][1:])
        self.assertEqual(self.cli("grade", "Lecture1.md", "retry.json", "B",
                                  "--out", "fixed.json")["score"], 1)
        self.cli("exam", "Lecture1.md", "--review", "fixed.json", "--out", "empty.json")
        self.assertFalse((self.root / "empty.json").exists())

    def test_rejects_bad_drafts(self):
        path = self.root / "draft.json"
        items = json.loads(path.read_text())
        for bad in [[], items * 2, [dict(items[0], answer="A")],
                    [dict(items[0], evidence="made up")], [dict(items[0], options=["x", "X"])],
                    [dict(items[0], question=":::quiz")]]:
            with self.subTest(bad=bad):
                path.write_text(json.dumps(bad))
                self.build(error=True)
                self.assertFalse((self.root / "Lecture1.md").exists())

    def test_no_overwrite_or_invalid_submissions(self):
        self.build()
        self.build(error=True)
        self.cli("exam", "Lecture1.md", "--count", "3", "--out", "exam.json", error=True)
        paper = self.cli("exam", "Lecture1.md", "--count", "1", "--out", "exam.json")
        self.assertEqual(len(paper["ids"]), 1)
        for answers in [("A", "B"), ("D",)]:
            self.cli("grade", "Lecture1.md", "exam.json", *answers, "--out", "result.json", error=True)
        paper["questions"][0]["question"] = "Edited"
        (self.root / "exam.json").write_text(json.dumps(paper))
        self.cli("grade", "Lecture1.md", "exam.json", "A", "--out", "result.json", error=True)
        self.assertFalse((self.root / "result.json").exists())

    def test_previous_bank_report_rejected(self):
        self.build()
        self.cli("exam", "Lecture1.md", "--out", "exam.json")
        self.cli("grade", "Lecture1.md", "exam.json", "A", "A", "--out", "report.json")
        bank = self.root / "Lecture1.md"
        bank.write_text(bank.read_text().replace("Reachability", "Workspace"))
        self.cli("exam", "Lecture1.md", "--review", "report.json", "--out", "retry.json", error=True)

    def test_app_interoperability(self):
        import yaml
        from quizkit.application import quiz_service
        from quizkit.infrastructure.db import get_connection, init_db

        meta = yaml.safe_load(self.instructions.split("---", 2)[1])
        self.assertEqual(meta["name"], "quizkit")
        self.assertTrue(meta["description"])
        draft = self.root / "draft.json"
        items = json.loads(draft.read_text())
        items[0]["question"] = "已知关节位置，如何计算末端位姿？"
        draft.write_text(json.dumps(items))
        self.build()
        self.cli("exam", "Lecture1.md", "--out", "exam.json")
        result = self.cli("grade", "Lecture1.md", "exam.json", "A", "A", "--out", "result.json")
        (self.root / "notes.md").unlink()
        conn = get_connection(self.root / "test.db")
        self.addCleanup(conn.close)
        init_db(conn)
        self.assertEqual(quiz_service.reindex_lectures(conn, self.root)["questions_upserted"], 2)
        rows = conn.execute("SELECT * FROM questions ORDER BY id").fetchall()
        self.assertEqual(rows[0]["question_text"], items[0]["question"])
        exam = quiz_service.create_exam_from_questions(conn, [q["id"] for q in rows], "Lecture1", 60)
        answers = {q["id"]: json.loads(q["options_json"])[0] for q in rows}
        attempt = quiz_service.submit_attempt(conn, exam, answers)
        score = conn.execute("SELECT score FROM attempts WHERE id=?", (attempt,)).fetchone()[0]
        self.assertEqual(score, result["score"])
        self.assertEqual(score, 1)
