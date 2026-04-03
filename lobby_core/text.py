import re

BASE_REPLACEMENTS = {
    "US$$": "US$",
    "USS": "US$",
    "uS$": "US$",
    "U5$": "US$",
    "OSs": "US$",
    "Oss": "US$",
    "US$US$": "US$",
    "US$ US$": "US$",
    "Qo": "0",
    "Cc": "0",
    "|": " ",
    "||": " ",
    "—": " ",
    "_": " ",
}


def clean_ocr_text(text: str, replacements: dict | None = None) -> str:
    merged = dict(BASE_REPLACEMENTS)
    if replacements:
        merged.update(replacements)

    for old, new in merged.items():
        text = text.replace(old, new)

    return text


def clean_line(line: str, replacements: dict | None = None) -> str:
    line = clean_ocr_text(line, replacements=replacements)
    line = re.sub(r"\s+", " ", line).strip()
    return line


def clean_lines(text: str, replacements: dict | None = None):
    lines = []
    for line in text.splitlines():
        line = clean_line(line, replacements=replacements)
        if line:
            lines.append(line)
    return lines
