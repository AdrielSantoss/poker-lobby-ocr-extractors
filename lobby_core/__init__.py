from .runtime import ensure_utf8_stdout
from .capture import activate_window, get_absolute_region, minimize_windows_with_titles, screenshot_region
from .ocr import preprocess, run_ocr_tesseract
from .text import clean_ocr_text, clean_line, clean_lines
from .io_utils import write_json
