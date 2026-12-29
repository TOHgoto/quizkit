"""Build the standalone Agensi upload from an explicit list of UTF-8 sources."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "skills" / "quizkit"
FILES = ("SKILL.md", "scripts/quizkit.py", "examples/notes.md", "examples/draft.json")


def package(destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(destination, "w") as archive:
        for name in FILES:
            text = (SOURCE / name).read_text(encoding="utf-8")
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, text.encode("utf-8"), compress_type=ZIP_DEFLATED)


if __name__ == "__main__":
    target = ROOT / "dist" / "quizkit-agensi.zip"
    package(target)
    print(target)
