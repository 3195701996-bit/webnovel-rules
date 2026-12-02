"""Read physical pages from a personally imported PDF, without modifying the original."""
import io
import math
import re
from threading import Lock

from .config import IS_MOBILE

KEY = re.compile(r"local_pdf_[0-9a-f]{64}")
MAX_BYTES = 128 * 1024 * 1024
MAX_PAGES = 4096
# PDFium is not thread-safe, even across different open documents.
_renderer_lock = Lock()


def _android_raster():
    from java import jclass
    return jclass("com.webnovel.mobile.PdfRaster")


def inspect(path):
    try:
        if IS_MOBILE:
            count = _android_raster().pageCount(str(path))
        else:
            import pypdfium2 as pdf
            with _renderer_lock, pdf.PdfDocument(str(path)) as doc:
                count = len(doc)
    except Exception as exc:
        raise ValueError("PDF 无法打开，请选择完整且无需密码的文件") from exc
    if not 1 <= count <= MAX_PAGES:
        raise ValueError(f"PDF 页数须在 1 至 {MAX_PAGES} 之间")
    return count


def page_png(path, number):
    """Render one physical page at a bounded resolution."""
    if IS_MOBILE:
        return bytes(_android_raster().pagePng(str(path), number))
    import pypdfium2 as pdf
    with _renderer_lock, pdf.PdfDocument(str(path)) as doc:
        if not 1 <= number <= len(doc):
            raise IndexError(number)
        page = doc[number - 1]
        try:
            width, height = page.get_size()
            if not all(math.isfinite(x) and x > 0 for x in (width, height)):
                raise ValueError("PDF 原页尺寸无效")
            bitmap = page.render(scale=1800 / max(width, height))
            try:
                out = io.BytesIO()
                bitmap.to_pil().save(out, format="PNG")
                return out.getvalue()
            finally:
                bitmap.close()
        finally:
            page.close()
