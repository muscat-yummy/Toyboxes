"""Regenerate the offline operator/SDK reference from its source guides."""
import argparse
from pathlib import Path
import posixpath
import re

ROOT = Path(__file__).resolve().parents[1]


def chapter(name):
    # Keep relative Markdown links usable from the repository root.
    def relative(match):
        link = match.group(1)
        if ":" in link or link.startswith(("#", "/")):
            return match.group(0)
        return "](" + posixpath.normpath(posixpath.join(posixpath.dirname(name), link)) + ")"

    source = (ROOT / name).read_text(encoding="utf-8").strip()
    return re.sub(r"\]\(([^)]+)\)", relative, source)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    target = ROOT / "llms-full.txt"
    docs = ["README.md", "docs/cli.md", "docs/sdk.md"]
    text = "\n\n---\n\n".join(map(chapter, docs)) + "\n"
    if args.check:
        if not target.exists() or target.read_text(encoding="utf-8") != text:
            raise SystemExit("Run python3 scripts/llms.py to refresh llms-full.txt")
    else:
        target.write_bytes(text.encode("utf-8"))


if __name__ == "__main__":
    main()
