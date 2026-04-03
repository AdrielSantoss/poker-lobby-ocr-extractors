import re

import cv2
import numpy as np
import pytesseract

from lobby_core import (
    activate_window,
    clean_line as core_clean_line,
    clean_lines as core_clean_lines,
    clean_ocr_text as core_clean_ocr_text,
    ensure_utf8_stdout,
    get_absolute_region,
    preprocess,
    run_ocr_tesseract,
    screenshot_region,
    write_json,
)

try:
    import easyocr

    EASYOCR_AVAILABLE = True
    reader = easyocr.Reader(['en'])
except ImportError:
    EASYOCR_AVAILABLE = False

pytesseract.pytesseract.tesseract_cmd = r"C:\Users\PC\AppData\Local\Programs\Tesseract-OCR\tesseract.exe"

WINDOW_TITLE_PART = "Lobby PokerStars"
OUTPUT_FILE = "mesas.json"
REGION_RELATIVE = (150, 180, 1350, 850)

NOISE_KEYWORDS = [
    "jogue agora", "observar", "aprenda como jogar poker", "guia de funções",
    "guia de fungdes", "boost", "obter fichas", "operado pela", "malta",
    "licença", "licenga", "moody", "gordon", "pokerstars.py", "site-packages",
    "tesseract.py", "the rail", "describe what to build",
]

GAME_HINTS = [
    "limite stud", "stud", "hold'em", "holdem", "omaha", "draw",
    "5-card", "5 card", "nl", "pl", "fl",
]

OCR_GAME_FIXES = {
    "aw": "NL 5-Card Draw",
    "a.": "NL Hold'em",
    "a": "NL Hold'em",
    "if": "NL Omaha",
    "al": "NL",
    "aL": "NL",
    "fl": "FL",
    "i": "NL",
}

OCR_REPLACEMENTS = {
    "Jo.wEsp": "",
    "Jo.wEsp..": "",
    "Mie": "",
    "ig]": "",
}


def clean_ocr_text(text: str) -> str:
    return core_clean_ocr_text(text, replacements=OCR_REPLACEMENTS)


def clean_line(line: str) -> str:
    return core_clean_line(line, replacements=OCR_REPLACEMENTS)


def clean_lines(text: str):
    return core_clean_lines(text, replacements=OCR_REPLACEMENTS)


def extract_table_easyocr(img):
    if not EASYOCR_AVAILABLE:
        return None

    results = reader.readtext(img, detail=1, paragraph=False)
    if not results:
        return None

    items = []
    for bbox, text, conf in results:
        if conf < 0.15:
            continue
        xs = [p[0] for p in bbox]
        ys = [p[1] for p in bbox]
        x1, x2 = min(xs), max(xs)
        y1, y2 = min(ys), max(ys)
        items.append({
            'x1': x1,
            'x2': x2,
            'y1': y1,
            'y2': y2,
            'xc': (x1 + x2) / 2,
            'yc': (y1 + y2) / 2,
            'h': y2 - y1,
            'text': clean_ocr_text(text.strip()),
        })

    if not items:
        return None

    col_keywords = {'jogo', 'buy-in', 'buy', 'nome', 'total', 'inscritos', 'premios', 'prêmios'}
    header_y = None
    for item in items:
        if item['text'].lower() in col_keywords:
            header_y = item['yc']
            break
    if header_y is None:
        for item in sorted(items, key=lambda x: x['yc']):
            t = item['text'].lower()
            if 'jogo' in t or 'nome' in t:
                header_y = item['yc']
                break

    img_w = img.shape[1]

    if header_y is not None:
        header_items = [i for i in items if abs(i['yc'] - header_y) < 25]
        header_items.sort(key=lambda x: x['x1'])
        col_x1 = {}
        for h in header_items:
            t = h['text'].lower()
            if 'jogo' in t:
                col_x1['jogo'] = h['x1']
            elif 'buy' in t:
                col_x1['buy_in'] = h['x1']
            elif 'nome' in t:
                col_x1['nome'] = h['x1']
            elif 'total' in t or 'premi' in t or 'prêmi' in t:
                col_x1['total_premios'] = h['x1']
            elif 'inscrit' in t:
                col_x1['inscritos'] = h['x1']

        if 'jogo' not in col_x1:
            col_x1['jogo'] = img_w * 0.01
        if 'buy_in' not in col_x1:
            col_x1['buy_in'] = img_w * 0.16
        if 'nome' not in col_x1:
            col_x1['nome'] = img_w * 0.26
        if 'total_premios' not in col_x1:
            col_x1['total_premios'] = img_w * 0.57
        if 'inscritos' not in col_x1:
            col_x1['inscritos'] = img_w * 0.70
    else:
        col_x1 = {
            'jogo': img_w * 0.01,
            'buy_in': img_w * 0.16,
            'nome': img_w * 0.26,
            'total_premios': img_w * 0.57,
            'inscritos': img_w * 0.70,
        }

    buy_x1 = col_x1['buy_in']
    total_x1 = col_x1['total_premios']
    ins_x1 = col_x1['inscritos']

    table_x2 = ins_x1 + img_w * 0.12
    min_data_y = (header_y + 15) if header_y else 0

    data_items = [i for i in items if i['yc'] > min_data_y and i['x1'] < table_x2]

    data_items.sort(key=lambda x: x['yc'])
    rows = []
    used = set()
    for item in data_items:
        iid = id(item)
        if iid in used:
            continue
        row_y = item['yc']
        row_h = max(item['h'], 14)
        tolerance = row_h * 0.65
        group = [i for i in data_items if abs(i['yc'] - row_y) <= tolerance and id(i) not in used]
        for i in group:
            used.add(id(i))
        group.sort(key=lambda x: x['x1'])
        rows.append(group)

    def assign_row_semantic(row_items):
        s = sorted(row_items, key=lambda x: x['x1'])
        total_margin = total_x1 - img_w * 0.04
        ins_margin = ins_x1 - img_w * 0.04

        jogo_parts, nome_parts = [], []
        buy_in_text, total_text = '', ''
        ins_val = 0
        buy_in_found = False

        for item in s:
            t = item['text']
            x = item['x1']
            low = t.lower()

            if x >= ins_margin and re.match(r'^\d{1,5}$', t) and int(t) >= 5:
                ins_val = int(t)
                continue

            if x >= total_margin and re.search(r'us\$', low) and 'gtd' not in low:
                total_text = t
                continue

            if x >= total_margin:
                continue

            if x < buy_x1 - 15:
                jogo_parts.append(t)
                continue

            if not buy_in_found and re.search(r'us\$\s*[\d.,]+', low) and 'gtd' not in low:
                buy_in_text = t
                buy_in_found = True
                continue

            nome_parts.append(t)

        return {
            'jogo': ' '.join(jogo_parts).strip(),
            'buy_in': buy_in_text,
            'nome': ' '.join(nome_parts).strip(),
            'total_premios': total_text,
            'inscritos': ins_val,
        }

    records = []
    for row_items in rows:
        assigned = assign_row_semantic(row_items)

        jogo_raw = assigned['jogo']
        buy_in = assigned['buy_in']
        nome = assigned['nome']
        total = assigned['total_premios']
        inscritos = assigned['inscritos']

        if not re.search(r'us\$', buy_in, re.IGNORECASE):
            continue
        if 'jogo' in jogo_raw.lower() and 'buy' in buy_in.lower():
            continue

        jogo = detect_tournament_game_name(jogo_raw + ' ' + nome)
        if not jogo:
            jogo = jogo_raw

        gtd_m = re.search(r'US\$\s*[\d.,]+[KkMm]?\s*Gtd[s]?', nome, re.IGNORECASE)
        gtd = gtd_m.group(0) if gtd_m else None

        nome = re.sub(r'[>@\-\*\(\)\[\]{}|\\/:©®™]+', ' ', nome)
        nome = re.sub(r'\s+', ' ', nome).strip()

        records.append({
            'jogo': jogo,
            'buy_in': buy_in,
            'nome': nome,
            'gtd': gtd,
            'total_premios': total,
            'inscritos': inscritos,
        })

    return records if records else None


def extract_rows_by_grid(img):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (3, 3), 0)
    _, thresh = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    inverted = 255 - thresh

    cols = img.shape[1]
    horizontalsize = max(16, cols // 30)
    horizontal_structure = cv2.getStructuringElement(cv2.MORPH_RECT, (horizontalsize, 1))
    horizontal = cv2.morphologyEx(inverted, cv2.MORPH_OPEN, horizontal_structure, iterations=2)

    y_sum = np.sum(horizontal > 0, axis=1)
    ys = np.where(y_sum > (cols * 0.15))[0]
    if len(ys) < 3:
        return None

    groups = []
    current = [ys[0]]
    for y in ys[1:]:
        if y - current[-1] <= 8:
            current.append(y)
        else:
            groups.append(int(np.mean(current)))
            current = [y]
    groups.append(int(np.mean(current)))

    row_bounds = []
    for idx in range(len(groups) - 1):
        y1 = groups[idx] + 3
        y2 = groups[idx + 1] - 3
        if y2 - y1 >= 20:
            row_bounds.append((y1, y2))

    if not row_bounds:
        return None

    rows = []
    for y1, y2 in row_bounds:
        crop = img[max(0, y1 - 2):min(img.shape[0], y2 + 2), 0:img.shape[1]]
        rows.append(crop)

    return rows


def is_noise_line(line: str) -> bool:
    low = line.lower()

    if len(low) < 8:
        return True

    if any(keyword in low for keyword in NOISE_KEYWORDS):
        return True

    if "jogo" in low and "tipo" in low and "jogadores" in low:
        return True
    if "jogo" in low and "valores" in low and "buy-in" in low:
        return True
    if "jogo" in low and "buy-in" in low and "nome" in low:
        return True
    if "anunciado" in low and "andamento" in low:
        return True

    if "us$" not in low:
        return True

    return False


def is_tournament_line(line: str) -> bool:
    low = line.lower()
    return bool(re.search(r"gtd[s]?\b", low))


def detect_tournament_game_name(line: str) -> str:
    low = line.lower()
    low_norm = re.sub(r"nlhol[^\s]*", "nl hold'em", low)

    if "hold'em" in low_norm or "holdem" in low_norm:
        return "NL Hold'em" if ("nl" in low_norm) else "Hold'em"
    if "omaha" in low:
        return "NL Omaha" if "nl" in low else ("PL Omaha" if "pl" in low else "Omaha")
    if "5 card" in low or "5-card" in low:
        return "PL 5-Card Draw" if "pl" in low else "NL 5-Card Draw"
    if "3-game" in low or "3 game" in low:
        return "3-Game"
    if "razz" in low:
        return "Razz"
    if "stud" in low:
        return "Stud"

    parts = re.split(r"US\$", line, maxsplit=1, flags=re.IGNORECASE)
    if len(parts) >= 2:
        prefix = re.sub(r"[^A-Za-z0-9\s'.\-]", " ", parts[0]).strip()
        prefix = re.sub(r"\s+", " ", prefix).strip()
        if prefix and len(prefix) <= 30:
            return prefix
    return ""


def parse_tournament_line(line: str) -> dict:
    original = line
    line = clean_line(line)

    buyin_match = re.search(r"US\$\s*[\d.,]+", line, re.IGNORECASE)
    buy_in = buyin_match.group(0).strip() if buyin_match else None

    gtd_match = re.search(r"US\$\s*[\d.,]+[KkMm]?\s*Gtd[s]?", line, re.IGNORECASE)
    gtd = gtd_match.group(0).strip() if gtd_match else None

    total_premios = None
    if gtd_match:
        after_gtd = line[gtd_match.end():]
        total_match = re.search(r"US\$\s*[\d.,]+[KkMm]?", after_gtd, re.IGNORECASE)
        total_premios = total_match.group(0).strip() if total_match else None

    nums = re.findall(r"\b(\d+)\b", line)
    inscritos = 0
    for n in reversed(nums):
        if int(n) >= 10:
            inscritos = int(n)
            break

    jogo = detect_tournament_game_name(line)

    nome = ""
    if buyin_match and gtd_match:
        nome_raw = line[buyin_match.end():gtd_match.start()]
        nome = re.sub(r"[>@\-\*\(\)\[\]{}|\\/]+", " ", nome_raw)
        nome = re.sub(r"US\$\s*[\d.,]+", "", nome, flags=re.IGNORECASE)
        nome = re.sub(r"\s+", " ", nome).strip()

    return {
        "jogo": jogo,
        "nome": nome,
        "buy_in": buy_in,
        "gtd": gtd,
        "total_premios": total_premios,
        "inscritos": inscritos,
        "raw": original,
    }


def filter_lines(lines):
    filtered = []
    for line in lines:
        if is_noise_line(line):
            continue
        filtered.append(line)
    return filtered


def extract_money_pairs(line: str):
    pattern = re.compile(r"US\$\s*[\d.,]+\s*/\s*US\$\s*[\d.,]+", re.IGNORECASE)
    return pattern.findall(line)


def extract_buyin(line: str):
    pattern = re.compile(r"US\$\s*[\d.,]+\s*-\s*US\$\s*[\d.,]+", re.IGNORECASE)
    match = pattern.search(line)
    return match.group(0) if match else None


def extract_jogadores(line: str, valores: str | None = None, buy_in: str | None = None):
    low = line.lower()

    explicit = re.search(r"\b(\d{1,2})\s*(?:jogadores|jog|players?)\b", low, flags=re.IGNORECASE)
    if explicit:
        return int(explicit.group(1))

    working = line
    if valores:
        working = working.replace(valores, " ")
    if buy_in:
        working = working.replace(buy_in, " ")

    working = re.sub(r"US\$\s*[\d.,]+\s*/\s*US\$\s*[\d.,]+", " ", working, flags=re.IGNORECASE)
    working = re.sub(r"US\$\s*[\d.,]+\s*-\s*US\$\s*[\d.,]+", " ", working, flags=re.IGNORECASE)

    noise_pattern = r"\b(?:e|aw|a\.|if|nl|draw|holdem|stud|omaha|card|limit|no|the|rail|mesa|pote|jogue|agora|observar|aprenda|como|jogar|poker|guia|de|funções|fungdes|mais|boost|obter|fichas|operado|pela|malta|licença|licenga|moody|gordon|pokerstars\.py|site-packages|tesseract\.py|tabela|lideres|desafios|desaflos|jgas|vg|ther|pal|larink|ill|jogador|fichas|desafi|lider|ferram|aluste|alud|impulso|conta|online|requiamentado|malla|matta|gaming|authority|prejudicial|ndo|controlado|pode|levar|vicio|utilize|ferranentas|gniine|gue|respansab|ibdade|ist|hak|fin|ios|tos|coe|lk|pe|als)\b"
    working = re.sub(noise_pattern, " ", working, flags=re.IGNORECASE)

    nums = re.findall(r"\b\d+\b", working)
    for n in reversed(nums):
        value = int(n)
        if 0 <= value <= 10:
            return value

    if nums:
        return int(nums[-1])

    return 0


def detect_game_name(line: str):
    low = line.lower()

    if "5-card" in low or "5 card" in low or "draw" in low:
        if "nl" in low or "no limit" in low:
            return "NL 5-Card Draw"
        return "5-Card Draw"

    if "hold'em" in low or "holdem" in low:
        if "nl" in low or "no limit" in low:
            return "NL Hold'em"
        return "Hold'em"

    if "oma" in low:
        return "Omaha"

    if "stud" in low:
        return "Stud"

    prefix = line.strip().split()[0].lower() if line.strip() else ""

    if prefix in OCR_GAME_FIXES:
        fix = OCR_GAME_FIXES[prefix]
        if fix == "NL" and ("draw" in low or "5-card" in low or "5 card" in low):
            return "NL 5-Card Draw"
        if fix == "NL" and ("hold" in low or "holdem" in low):
            return "NL Hold'em"
        if fix == "NL" and "oma" in low:
            return "NL Omaha"
        return fix

    for hint in GAME_HINTS:
        pos = low.find(hint)
        if pos != -1:
            start = max(0, pos - 12)
            raw = line[start:pos + len(hint)]
            raw = re.sub(r"^[^A-Za-z0-9]+", "", raw).strip()
            return raw

    parts = re.split(r"US\$", line, maxsplit=1, flags=re.IGNORECASE)
    if len(parts) >= 2:
        prefix = parts[0].strip()
        prefix = re.sub(r"^[^A-Za-z0-9]+", "", prefix).strip()
        if prefix and len(prefix) <= 40:
            return prefix

    return ""


def extract_tipo(line: str, valores: str, buy_in: str, jogadores: int | None):
    working = line

    if valores:
        working = working.replace(valores, " ")

    if buy_in:
        working = working.replace(buy_in, " ")

    if jogadores is not None:
        working = re.sub(rf"\b{jogadores}\s*$", " ", working)

    working = clean_line(working)
    nums = re.findall(r"\b\d+\b", working)

    if nums:
        for n in nums:
            value = int(n)
            if 1 <= value <= 10:
                return value

    return None


def normalize_valores(valores: str) -> str:
    valores = re.sub(r"\s+", " ", valores).strip()
    valores = re.sub(r"\s*/\s*", "/", valores)
    return valores


def normalize_buy_in(buy_in: str) -> str:
    buy_in = re.sub(r"\s+", " ", buy_in).strip()
    buy_in = re.sub(r"\s*-\s*", " - ", buy_in)
    return buy_in


def parse_line(line: str):
    original = line
    line = clean_line(line)

    if is_tournament_line(line):
        return parse_tournament_line(line)

    valores_list = extract_money_pairs(line)
    buy_in = extract_buyin(line)
    valores = normalize_valores(valores_list[0]) if valores_list else None
    jogadores = extract_jogadores(line, valores, buy_in)

    erro = False
    if not valores_list and not buy_in:
        erro = True

    tipo = extract_tipo(line, valores, buy_in, jogadores) if valores or buy_in else None
    jogo = detect_game_name(line)

    if erro:
        return {
            "raw": original,
            "cleaned": line,
            "erro_parse": True,
            "jogo": jogo if jogo else None,
            "valores": valores,
            "tipo": tipo,
            "buy_in": normalize_buy_in(buy_in) if buy_in else None,
            "jogadores": jogadores,
        }

    return {
        "jogo": jogo,
        "valores": valores,
        "tipo": tipo,
        "buy_in": normalize_buy_in(buy_in) if buy_in else None,
        "jogadores": jogadores,
        "raw": original,
    }


def deduplicate_rows(rows):
    unique = []
    seen = set()

    for row in rows:
        key = (
            row.get("jogo", ""),
            row.get("valores", ""),
            row.get("tipo"),
            row.get("buy_in", ""),
            row.get("jogadores"),
        )

        if row.get("erro_parse"):
            key = ("erro", row.get("cleaned", row.get("raw", "")))

        if key in seen:
            continue

        seen.add(key)
        unique.append(row)

    return unique


def main():
    ensure_utf8_stdout()

    print("Ativando janela...")
    win = activate_window(WINDOW_TITLE_PART)

    region_abs = get_absolute_region(win, REGION_RELATIVE)
    print("Regiao absoluta capturada:", region_abs)

    img = screenshot_region(region_abs)
    cv2.imwrite("debug_original.png", img)

    proc = preprocess(img)
    cv2.imwrite("debug_grid.png", proc)

    output_data = None
    if EASYOCR_AVAILABLE:
        print("Extraindo tabela com EasyOCR...")
        output_data = extract_table_easyocr(img)
        if output_data:
            print(f"EasyOCR extraiu {len(output_data)} linhas.")
        else:
            print("EasyOCR nao retornou dados; usando Tesseract como fallback.")

    if not output_data:
        print("Usando Tesseract OCR...")
        text = run_ocr_tesseract(proc)
        print("\nTexto OCR bruto (Tesseract):\n")
        print(text)
        lines = clean_lines(text)
        lines = filter_lines(lines)
        data = [parse_line(line) for line in lines]
        data = deduplicate_rows(data)
        valid_data = [row for row in data if not row.get("erro_parse")]
        error_data = [row for row in data if row.get("erro_parse")]
        output_data = valid_data + error_data
    else:
        valid_data = output_data

    write_json(OUTPUT_FILE, output_data)

    if valid_data:
        first = valid_data[0]
        print("\n--- Primeiro registro (formatado) ---")
        if "gtd" in first:
            print(f"Jogo:          {first.get('jogo', '')}")
            print(f"Nome:          {first.get('nome', '')}")
            print(f"Buy-In:        {first.get('buy_in', '')}")
            print(f"GTD:           {first.get('gtd', '')}")
            print(f"Total Premios: {first.get('total_premios', '')}")
            print(f"Inscritos:     {first.get('inscritos', '')}")
        else:
            print(f"Jogo:      {first.get('jogo', '')}")
            print(f"Valores:   {first.get('valores', '')}")
            print(f"BUY-IN:    {first.get('buy_in', '')}")
            print(f"JOGADORES: {first.get('jogadores', '')}")

    print(f"\nArquivo salvo em: {OUTPUT_FILE}")
    print(f"Total de linhas (validas+erro): {len(output_data)}")
    print(f"Total de linhas validas: {len(valid_data)}")
    print("Imagem original salva em: debug_original.png")
    print("Imagem preprocessada salva em: debug_grid.png")
