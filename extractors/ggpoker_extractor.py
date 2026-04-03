import json
import re

import cv2
import pytesseract

from lobby_core import (
    activate_window,
    ensure_utf8_stdout,
    get_absolute_region,
    minimize_windows_with_titles,
    screenshot_region,
    write_json,
)

try:
    import easyocr
    EASYOCR_AVAILABLE = True
    reader = easyocr.Reader(["en"], gpu=False)
except ImportError:
    EASYOCR_AVAILABLE = False
    reader = None

pytesseract.pytesseract.tesseract_cmd = r"C:\Users\PC\AppData\Local\Programs\Tesseract-OCR\tesseract.exe"

WINDOW_TITLE_PART = "GGPoker"
OUTPUT_FILE = "mesas_ggpoker.json"
BLOCKING_WINDOW_TITLES = ["Visual Studio Code", "Code"]
WINDOW_TITLE_EXCLUDES = ["Visual Studio Code", "Code"]

# Ajuste conforme sua janela
REGION_RELATIVE = (20, 40, 1520, 930)

# Area da tabela dentro da imagem capturada (proporcoes)
# [x1, y1, x2, y2] em percentual da imagem capturada.
TABLE_RELATIVE_BOUNDS = (0.00, 0.16, 0.55, 0.985)

# Proporções horizontais aproximadas da tabela da imagem enviada
# [status | event_name | buy_in | players | prize]
COLUMN_SPLITS = {
    "status": (0.00, 0.16),
    "event_name": (0.16, 0.69),
    "buy_in": (0.69, 0.79),
    "players": (0.79, 0.90),
    "prize": (0.90, 1.00),
}

HEADER_SKIP_PX = 34
ROW_HEIGHT_PX = 27

NOISE_TEXTS = [
    "start", "event name", "buy-in", "players", "prize",
    "responsible gaming", "testlabs", "record", "folder"
]


def clean_text(text: str) -> str:
    if not text:
        return ""

    text = text.replace("\n", " ")
    text = text.replace("|", " ")
    text = text.replace("¥", "$")
    text = text.replace("§", "$")
    text = text.replace("S$", "$")
    text = text.replace("Omaholic", "Omaholic")
    text = re.sub(r"\s+", " ", text).strip()

    # OCR comum em valores
    text = re.sub(r"(?i)\bLate Req[.,;: ]*", "Late Reg. ", text)
    text = re.sub(r"(?i)\bGID\b", "GTD", text)
    text = re.sub(r"(?i)\bGTO\b", "GTD", text)

    return text.strip()


def is_noise_row(joined: str) -> bool:
    low = joined.lower().strip()

    if not low:
        return True

    if any(n in low for n in NOISE_TEXTS):
        return True

    if len(low) < 5:
        return True

    return False


def detect_row_bounds(img):
    h, w = img.shape[:2]
    rx1, ry1, rx2, ry2 = TABLE_RELATIVE_BOUNDS
    table_x1 = max(0, int(w * rx1))
    table_y1 = max(0, int(h * ry1))
    table_x2 = min(w, int(w * rx2))
    table_y2 = min(h, int(h * ry2))

    bounds = []
    y = table_y1 + HEADER_SKIP_PX
    while y + ROW_HEIGHT_PX <= table_y2:
        bounds.append((y, y + ROW_HEIGHT_PX, table_x1, table_x2))
        y += ROW_HEIGHT_PX

    return bounds


def crop_column(row_img, col_name: str):
    h, w = row_img.shape[:2]
    x1p, x2p = COLUMN_SPLITS[col_name]
    x1 = int(w * x1p)
    x2 = int(w * x2p)
    return row_img[:, x1:x2]


def preprocess_cell(cell_img, upscale=2):
    gray = cv2.cvtColor(cell_img, cv2.COLOR_BGR2GRAY)
    gray = cv2.resize(gray, None, fx=upscale, fy=upscale, interpolation=cv2.INTER_CUBIC)

    # melhora contraste
    gray = cv2.convertScaleAbs(gray, alpha=1.35, beta=0)

    # threshold leve
    _, thr = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return thr


def ocr_tesseract(cell_img, psm=7, whitelist=None):
    proc = preprocess_cell(cell_img)

    config = f"--oem 3 --psm {psm}"
    if whitelist:
        safe_whitelist = re.sub(r"\s+", "", whitelist)
        config += f" -c tessedit_char_whitelist={safe_whitelist}"

    text = pytesseract.image_to_string(proc, config=config, lang="eng")
    return clean_text(text)


def ocr_easyocr(cell_img):
    if not EASYOCR_AVAILABLE:
        return ""

    proc = preprocess_cell(cell_img, upscale=2)
    results = reader.readtext(proc, detail=0, paragraph=False)
    if not results:
        return ""

    text = " ".join(results)
    return clean_text(text)


def best_ocr(cell_img, kind: str):
    if kind == "status":
        whitelist = "LateReg.()0123456789: "
        t1 = ocr_tesseract(cell_img, psm=7, whitelist=whitelist)
        e1 = ocr_easyocr(cell_img)
        return choose_best([t1, e1], kind)

    if kind == "buy_in":
        whitelist = "$.,0123456789"
        t1 = ocr_tesseract(cell_img, psm=7, whitelist=whitelist)
        e1 = ocr_easyocr(cell_img)
        return choose_best([t1, e1], kind)

    if kind == "players":
        whitelist = "0123456789"
        t1 = ocr_tesseract(cell_img, psm=7, whitelist=whitelist)
        e1 = ocr_easyocr(cell_img)
        return choose_best([t1, e1], kind)

    if kind == "prize":
        whitelist = "$, .0123456789"
        t1 = ocr_tesseract(cell_img, psm=7, whitelist=whitelist)
        e1 = ocr_easyocr(cell_img)
        return choose_best([t1, e1], kind)

    # event_name
    t1 = ocr_tesseract(cell_img, psm=7)
    e1 = ocr_easyocr(cell_img)
    return choose_best([t1, e1], kind)


def choose_best(candidates, kind: str):
    cleaned = [clean_text(x) for x in candidates if clean_text(x)]
    if not cleaned:
        return ""

    if kind in ("buy_in", "prize"):
        money_like = [x for x in cleaned if "$" in x or re.search(r"\d+[.,]\d{2}", x)]
        if money_like:
            return max(money_like, key=len)

    if kind == "players":
        numeric = []
        for x in cleaned:
            m = re.search(r"\d+", x)
            if m:
                numeric.append(m.group(0))
        if numeric:
            return max(numeric, key=len)

    if kind == "status":
        reg_like = [x for x in cleaned if "late" in x.lower() or "reg" in x.lower()]
        if reg_like:
            return max(reg_like, key=len)

    return max(cleaned, key=len)


def normalize_status(text: str):
    text = clean_text(text)
    text = re.sub(r"(?i)late\s*reg\.?", "Late Reg.", text)
    text = re.sub(r"\s+", " ", text).strip()

    m = re.search(r"(?i)(late reg\.)\s*\(?([0-9: ]+|[0-9]+ sec)\)?", text)
    if m:
        return f"{m.group(1)} ({m.group(2).strip()})"

    return text


def normalize_money(text: str):
    text = clean_text(text)

    if not text:
        return ""

    text = text.replace(" ", "")
    text = text.replace("..", ".")
    text = text.replace(",,", ",")
    text = text.replace("S", "$")

    if text.startswith("$"):
        text = "$" + re.sub(r"[^0-9,.-]", "", text[1:])
    else:
        text = re.sub(r"[^0-9,.$-]", "", text)

    if "$" not in text and re.search(r"\d", text):
        text = f"${text}"

    if re.match(r"^\d+\$", text):
        text = "$" + text.replace("$", "")

    return text


def money_to_float(text: str) -> float | None:
    if not text:
        return None
    cleaned = text.replace("$", "").replace(",", "")
    try:
        return float(cleaned)
    except ValueError:
        return None


def pick_buyin_from_event(event_name: str):
    candidates = re.findall(r"\$\s*\d+(?:[.,]\d{1,2})?", event_name)
    parsed = []
    for c in candidates:
        m = normalize_money(c)
        v = money_to_float(m)
        if v is None:
            continue
        # buy-in tipicamente <= 300 nesses lobbies
        if 0 < v <= 300:
            parsed.append((v, m))
    if not parsed:
        return ""
    return parsed[0][1]


def clean_event_name(text: str):
    text = clean_text(text)
    text = text.replace("{", "[").replace("}", "]")
    text = re.sub(r"^[^A-Za-z0-9$]+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def is_event_name_quality_ok(event_name: str):
    if not event_name or len(event_name) < 8:
        return False

    words = re.findall(r"[A-Za-z]{3,}", event_name)
    if len(words) < 2:
        return False

    weird = re.findall(r"[^A-Za-z0-9\s\$\[\]\(\)\.,:\-']", event_name)
    if len(weird) > max(3, int(len(event_name) * 0.12)):
        return False

    return True


def normalize_players(text: str):
    text = clean_text(text)
    m = re.search(r"\d+", text)
    return int(m.group(0)) if m else 0


def parse_event_name(text: str):
    text = clean_event_name(text)

    gtd = None
    stage = None

    gtd_match = re.search(r"\$[\d.,]+(?:[KMB])?\s*GTD", text, re.IGNORECASE)
    if gtd_match:
        gtd = gtd_match.group(0).upper().replace("  ", " ")

    stage_match = re.search(r"\[Stage\s+[^\]]+\]", text, re.IGNORECASE)
    if stage_match:
        stage = stage_match.group(0)

    return {
        "event_name": text,
        "gtd": gtd,
        "stage": stage,
    }


def extract_row_data(row_img):
    status_img = crop_column(row_img, "status")
    event_img = crop_column(row_img, "event_name")
    buyin_img = crop_column(row_img, "buy_in")
    players_img = crop_column(row_img, "players")
    prize_img = crop_column(row_img, "prize")

    status = normalize_status(best_ocr(status_img, "status"))
    event_name_raw = best_ocr(event_img, "event_name")
    buy_in = normalize_money(best_ocr(buyin_img, "buy_in"))
    players = normalize_players(best_ocr(players_img, "players"))
    prize = normalize_money(best_ocr(prize_img, "prize"))

    parsed_event = parse_event_name(event_name_raw)

    event_name = parsed_event["event_name"]

    # fallback/correcao de buy-in com base no nome do evento
    fallback_buyin = pick_buyin_from_event(event_name)
    buyin_value = money_to_float(buy_in)
    if not buy_in and fallback_buyin:
        buy_in = fallback_buyin
        buyin_value = money_to_float(buy_in)
    elif fallback_buyin and buyin_value is not None and buyin_value > 300:
        buy_in = fallback_buyin
        buyin_value = money_to_float(buy_in)

    joined = f"{status} {event_name} {buy_in} {players} {prize}".strip()
    if is_noise_row(joined):
        return None

    # regra básica de validade
    if not is_event_name_quality_ok(event_name):
        return None
    if not buy_in and not prize:
        return None
    if buyin_value is not None and buyin_value > 400:
        return None
    if players == 0 and not re.search(r"gtd|satellite|hyper|bounty|daily|step|ggmasters", event_name, re.IGNORECASE):
        return None

    return {
        "status": status,
        "event_name": event_name,
        "buy_in": buy_in,
        "players": players,
        "prize": prize,
        "gtd": parsed_event["gtd"],
        "stage": parsed_event["stage"],
    }


def deduplicate_rows(rows):
    unique = []
    seen = set()

    for row in rows:
        key = (
            row.get("status", ""),
            row.get("event_name", ""),
            row.get("buy_in", ""),
            row.get("players", 0),
            row.get("prize", ""),
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)

    return unique


def save_debug_columns(row_img, idx):
    for col in COLUMN_SPLITS:
        cell = crop_column(row_img, col)
        cv2.imwrite(f"debug_row_{idx:02d}_{col}.png", cell)


def main():
    ensure_utf8_stdout()

    # Prevent overlay windows from blocking OCR capture.
    minimize_windows_with_titles(BLOCKING_WINDOW_TITLES)

    print("Ativando janela...")
    win = activate_window(WINDOW_TITLE_PART, exclude_title_parts=WINDOW_TITLE_EXCLUDES)

    region_abs = get_absolute_region(win, REGION_RELATIVE)
    print("Região absoluta:", region_abs)

    img = screenshot_region(region_abs)
    cv2.imwrite("debug_torneios_original.png", img)

    row_bounds = detect_row_bounds(img)
    print(f"Linhas detectadas: {len(row_bounds)}")

    rows = []
    debug_preview = img.copy()

    for idx, (y1, y2, x1, x2) in enumerate(row_bounds):
        row_img = img[y1:y2, x1:x2]
        cv2.rectangle(debug_preview, (x1, y1), (x2 - 1, y2), (0, 255, 0), 1)

        if idx < 3:
            save_debug_columns(row_img, idx)

        item = extract_row_data(row_img)
        if item:
            item["row_index"] = idx
            rows.append(item)

    rows = deduplicate_rows(rows)

    write_json(OUTPUT_FILE, rows)
    cv2.imwrite("debug_torneios_rows.png", debug_preview)

    print("\n--- Resultado ---")
    print(json.dumps(rows[:5], indent=2, ensure_ascii=False))

    print(f"\nArquivo salvo em: {OUTPUT_FILE}")
    print(f"Total de linhas válidas: {len(rows)}")
    print("Imagem original: debug_torneios_original.png")
    print("Imagem com linhas: debug_torneios_rows.png")
    print("Primeiras colunas de debug: debug_row_00_*.png")


if __name__ == "__main__":
    main()