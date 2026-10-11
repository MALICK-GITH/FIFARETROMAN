"""Small dependency-free secret scan for tracked working-tree files.

Only filenames, line numbers, and secret categories are printed; values are
never included in diagnostics. This scans the current tree, not Git history.
"""

from pathlib import Path
import re
import subprocess
import sys


RULES = (
    ("provider-token", re.compile(r"\bsk-[A-Za-z0-9_-]{24,}\b")),
    ("credentialed-database-url", re.compile(
        r"\bpostgres(?:ql)?://[^\s:@/]+:[^\s@/]+@[^\s/]+", re.IGNORECASE)),
    ("private-key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("cloud-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
)


def main() -> int:
    files = subprocess.run(
        ["git", "ls-files", "-z"], check=True, capture_output=True
    ).stdout.split(b"\0")
    findings = []
    for raw_path in files:
        if not raw_path:
            continue
        path = Path(raw_path.decode("utf-8", errors="replace"))
        if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".woff", ".woff2", ".pdf"}:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        for line_number, line in enumerate(text.splitlines(), 1):
            for name, pattern in RULES:
                if pattern.search(line):
                    normalized = line.lower()
                    if name == "credentialed-database-url" and any(
                        marker in normalized for marker in
                        ("user:password@host", "votre_password", "postgresql://...", "host:5432/database")
                    ):
                        continue
                    findings.append((path.as_posix(), line_number, name))
    if findings:
        for filename, line_number, category in findings:
            print(f"Potential {category}: {filename}:{line_number}")
        return 1
    print("No tracked-file secret patterns found (Git history is not scanned).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
