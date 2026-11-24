"""A test that fails if anyone writes SQL by pasting a variable into the string.

WHY THIS EXISTS
    On 2026-11-24 the whole estate was audited for SQL injection surface instead of installing a
    SQLi scanner. 202 raw execute() calls across four projects: job-assistant 24, kita 6,
    threads-assistant 162, trading-lab 10. Every one uses %s placeholders with a parameter tuple, and
    a search for f-strings, concatenation or .format() inside a SQL string returned nothing.

    So the risk here is not an existing hole. It is a future one, added at 1am by someone in a hurry,
    and a scanner would only find it after it reached a running service. A grep in CI finds it in the
    pull request.

WHAT IT REFUSES
    execute(f"..."), execute("..." + var), execute("...".format(...)), execute("... % var")

WHAT IT ALLOWS
    execute("... WHERE id = %s", (value,))     -- the correct form, and the one used everywhere here
    text("...") inside a SQLAlchemy construct with bound parameters
"""

import re
from pathlib import Path

# tests/ lives at backend/tests or backend/app/tests depending on the repo
ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "app" if (ROOT / "app").is_dir() else ROOT

DANGEROUS = [
    (re.compile(r"""\.execute\(\s*f["']"""), "f-string passed to execute()"),
    (re.compile(r"""\.execute\(\s*["'][^"']*["']\s*\+"""), "string concatenation inside execute()"),
    (re.compile(r"""\.execute\(\s*["'][^"']*["']\.format\("""), ".format() inside execute()"),
    (re.compile(r"""\.execute\(\s*["'][^"']*["']\s*%\s*"""), "% formatting inside execute()"),
    (re.compile(r"""\.execute\(\s*["'][^"']*\{[^}]*\}["']""" ), "brace interpolation inside execute()"),
]


def python_files():
    for path in SOURCE.rglob("*.py"):
        if any(part in {".venv", "node_modules", "__pycache__"} for part in path.parts):
            continue
        yield path


def test_no_sql_is_built_from_a_string():
    offenders = []
    for path in python_files():
        for number, line in enumerate(path.read_text(errors="ignore").splitlines(), start=1):
            if line.lstrip().startswith("#"):
                continue
            for pattern, reason in DANGEROUS:
                if pattern.search(line):
                    try:
                        shown = path.relative_to(ROOT)
                    except ValueError:
                        # a planted file, or a path outside the repo: still report it, do not crash
                        shown = path
                    offenders.append(f"{shown}:{number}  {reason}\n    {line.strip()}")

    assert not offenders, (
        "SQL must not be assembled from a string -- use a placeholder and a parameter tuple:\n"
        "    cursor.execute(\"SELECT ... WHERE id = %s\", (value,))\n\n"
        + "\n".join(offenders)
    )


def test_the_scan_actually_looked_at_something():
    """A guard that matches nothing passes for the same reason a broken guard passes."""
    files = list(python_files())
    assert len(files) >= 5, f"only {len(files)} python files found under {SOURCE} — check the path"
    total = sum(1 for f in files for line in f.read_text(errors="ignore").splitlines()
                if ".execute(" in line)
    assert total >= 1, (
        f"found no execute() calls in {len(files)} files. Either this codebase does not use raw SQL "
        "(fine) or the search is wrong (not fine) -- this test cannot tell, so it refuses to pass."
    )
