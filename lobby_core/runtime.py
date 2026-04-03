import sys


def ensure_utf8_stdout() -> None:
    """Force UTF-8 output on Windows consoles when available."""
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
