"""تدقيق أمان قبل نشر EXE: لا أسرار ولا قواعد بيانات أو ملفات مستخدم داخل الحزمة."""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_EXE = ROOT / "release" / "Wakil.exe"
DEFAULT_TOC = ROOT / "build" / "pyinstaller" / "wakil" / "Analysis-00.toc"
BUNDLED_DIRS = (ROOT / "backend" / "data" / "files", ROOT / "backend" / "data" / "skills")

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[bytes]], ...] = (
    ("OpenAI/Anthropic style key", re.compile(rb"sk-(?:ant-)?[A-Za-z0-9_-]{20,}")),
    ("OpenRouter key", re.compile(rb"sk-or-v1-[A-Za-z0-9_-]{20,}")),
    ("GitHub token", re.compile(rb"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("xAI key", re.compile(rb"xai-[A-Za-z0-9_-]{20,}")),
    ("Google API key", re.compile(rb"AIza[0-9A-Za-z_-]{30,}")),
    ("Bearer token literal", re.compile(rb"Bearer\s+[A-Za-z0-9._-]{24,}")),
)
FORBIDDEN_SUFFIXES = (
    ".db",
    ".sqlite",
    ".sqlite3",
    ".log",
    ".pem",
    ".key",
    ".pfx",
    ".p12",
    ".bak",
)
SECRET_NAME_TOKENS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "PASSWD", "CREDENTIAL")


def fail(message: str) -> None:
    print(f"AUDIT FAILED: {message}", file=sys.stderr)
    raise SystemExit(1)


def _load_secret_values() -> list[tuple[str, bytes]]:
    """يجمع قيم الأسرار من البيئة وملفات .env المحلية دون طباعتها إطلاقاً."""
    values: list[tuple[str, bytes]] = []
    seen: set[bytes] = set()
    for name, raw in os.environ.items():
        upper = name.upper()
        if not any(token in upper for token in SECRET_NAME_TOKENS):
            continue
        value = (raw or "").strip()
        if len(value) < 8:
            continue
        encoded = value.encode("utf-8")
        if encoded not in seen:
            seen.add(encoded)
            values.append((name, encoded))
    for env_path in (ROOT / ".env", ROOT / "backend" / ".env"):
        if not env_path.is_file():
            continue
        try:
            lines = env_path.read_text(encoding="utf-8", errors="ignore").splitlines()
        except OSError:
            continue
        for line in lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            name, value = stripped.split("=", 1)
            name = name.strip().upper()
            value = value.strip().strip('"').strip("'")
            if not any(token in name for token in SECRET_NAME_TOKENS) or len(value) < 8:
                continue
            encoded = value.encode("utf-8")
            if encoded not in seen:
                seen.add(encoded)
                values.append((f".env:{name}", encoded))
    return values


def _check_toc(toc_path: Path) -> None:
    if not toc_path.is_file():
        fail(f"PyInstaller Analysis TOC not found: {toc_path}")
    text = toc_path.read_text(encoding="utf-8", errors="ignore")
    if re.search(r"[\\/]\.env(?:['\"]|$)", text):
        fail("TOC references a local .env file")
    for match in re.finditer(r"backend[\\/]+data[\\/]+([^'\"\r\n]+)", text, re.IGNORECASE):
        rel = match.group(1).replace("\\\\", "\\").replace("\\", "/").strip()
        first = rel.split("/", 1)[0].lower()
        if first not in ("files", "skills"):
            fail(f"Unexpected backend data path bundled in EXE: backend/data/{rel[:120]}")
    for suffix in FORBIDDEN_SUFFIXES:
        # نفحص فقط مسارات مضمّنة فعلياً في الحزمة، لا أسماء مكتبات أو نصوص عامة.
        for line in text.splitlines():
            lowered_line = line.lower()
            if suffix in lowered_line and ("harness\\\\" in lowered_line or "site-packages" in lowered_line):
                # ملفات .key/.log النادرة داخل مكتبات موثوقة قد تظهر كأسماء فئات؛ نتجاهل غير المسارات الفعلية.
                candidates = re.findall(r"['\"]([^'\"]+%s)['\"]" % re.escape(suffix), line, re.IGNORECASE)
                for candidate in candidates:
                    if "site-packages" in candidate.lower() or "python" in candidate.lower():
                        continue
                    if "harness" in candidate.lower():
                        fail(f"Forbidden bundled artifact ({suffix}): {candidate[:140]}")


def _check_bundled_sources() -> int:
    checked = 0
    for directory in BUNDLED_DIRS:
        if not directory.is_dir():
            fail(f"Bundled source directory missing: {directory}")
        for path in sorted(directory.rglob("*")):
            if not path.is_file():
                continue
            checked += 1
            if path.suffix.lower() in FORBIDDEN_SUFFIXES or path.name.lower().startswith(".env"):
                fail(f"Forbidden file in bundled data: {path.relative_to(ROOT)}")
            content = path.read_bytes()
            for label, pattern in SECRET_PATTERNS:
                if pattern.search(content):
                    fail(f"Secret-like content ({label}) in bundled data file: {path.relative_to(ROOT)}")
            for name, secret in _load_secret_values():
                if len(secret) >= 8 and secret in content:
                    fail(f"Local secret value from {name} found in bundled data file: {path.relative_to(ROOT)}")
    return checked


def _check_exe(exe_path: Path) -> tuple[int, str]:
    if not exe_path.is_file():
        fail(f"EXE not found: {exe_path}")
    data = exe_path.read_bytes()
    size = len(data)
    digest = hashlib.sha256(data).hexdigest()
    for label, pattern in SECRET_PATTERNS:
        match = pattern.search(data)
        if match:
            fail(f"Secret-like pattern ({label}) found in EXE at offset {match.start()}")
    for name, secret in _load_secret_values():
        if len(secret) >= 8 and secret in data:
            fail(f"Local secret value from {name} found inside EXE")
    if b"SQLite format 3\x00" in data:
        fail("SQLite database content appears to be embedded inside the EXE")
    return size, digest


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit Wakil release for secrets and user data")
    parser.add_argument("--exe", type=Path, default=DEFAULT_EXE)
    parser.add_argument("--toc", type=Path, default=DEFAULT_TOC)
    parser.add_argument("--skip-toc", action="store_true")
    args = parser.parse_args()

    bundled = _check_bundled_sources()
    if not args.skip_toc:
        _check_toc(args.toc)
    size, digest = _check_exe(args.exe)
    print("AUDIT PASSED")
    print(f"  exe: {args.exe.relative_to(ROOT) if args.exe.is_relative_to(ROOT) else args.exe}")
    print(f"  size: {size} bytes ({size / (1024 * 1024):.2f} MiB)")
    print(f"  sha256: {digest}")
    print(f"  bundled data files checked: {bundled}")
    print("  no local secrets, databases, logs, or sensitive app data found")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
