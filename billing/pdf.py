"""
Module xuất PDF chuẩn khổ A4 hỗ trợ tiếng Việt Unicode cho Báo giá & phiếu bán hàng.

Cơ chế phân tầng tự động (Multi-tier PDF Renderer):
1. WeasyPrint (nếu môi trường có đủ thư viện GTK/Pango).
2. xhtml2pdf (fallback thuần Python trên Windows, nhúng font TTF Unicode từ static/fonts/).
3. Trang in HTML chuẩn @media print A4 (fallback cuối cùng nếu không có PDF engine).
"""

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.http import HttpResponse
from django.template.loader import render_to_string

from billing.models import Invoice, Quote
from billing.utils_vn_money import document_amount_in_words


@dataclass(frozen=True)
class UnicodeFontPair:
    regular_uri: str
    bold_uri: str
    italic_uri: str
    bold_italic_uri: str


def resolve_vietnamese_unicode_fonts() -> UnicodeFontPair:
    """
    Tìm bộ font TTF hỗ trợ đầy đủ tiếng Việt Unicode nằm trong thư mục dự án (static/fonts/)
    hoặc font hệ thống (sử dụng đường dẫn POSIX để cả WeasyPrint và xhtml2pdf đọc chuẩn).
    """
    static_fonts = Path(settings.BASE_DIR) / "static" / "fonts"
    candidates = [
        (
            static_fonts / "arial.ttf",
            static_fonts / "arialbd.ttf",
            static_fonts / "ariali.ttf",
            static_fonts / "arialbi.ttf",
        ),
        (
            static_fonts / "DejaVuSans.ttf",
            static_fonts / "DejaVuSans-Bold.ttf",
            static_fonts / "DejaVuSans-Oblique.ttf",
            static_fonts / "DejaVuSans-BoldOblique.ttf",
        ),
        (
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-BoldOblique.ttf"),
        ),
    ]

    for reg, bold, italic, bold_italic in candidates:
        if reg.exists():
            bold_path = bold if bold.exists() else reg
            italic_path = italic if italic.exists() else reg
            bold_italic_path = bold_italic if bold_italic.exists() else bold_path
            return UnicodeFontPair(
                regular_uri=reg.as_posix(),
                bold_uri=bold_path.as_posix(),
                italic_uri=italic_path.as_posix(),
                bold_italic_uri=bold_italic_path.as_posix(),
            )

    return UnicodeFontPair(regular_uri="", bold_uri="", italic_uri="", bold_italic_uri="")


def build_document_pdf_context(
    document: Quote | Invoice,
    *,
    is_print_preview: bool = False,
) -> dict:
    """Chuẩn bị context thống nhất cho cả Báo giá và phiếu bán hàng khi in/xuất PDF A4."""
    is_invoice = isinstance(document, Invoice)
    items = list(document.items.select_related("product").order_by("line_order", "id"))
    return {
        "doc": document,
        "doc_type": "INVOICE" if is_invoice else "QUOTE",
        "doc_title": "PHIẾU BÁN HÀNG" if is_invoice else "BẢNG BÁO GIÁ",
        "is_invoice": is_invoice,
        "items": items,
        "company": settings.COMPANY_INFO,
        "total_in_words": document_amount_in_words(document.total_amount),
        "fonts": resolve_vietnamese_unicode_fonts(),
        "is_print_preview": is_print_preview,
    }


def render_html_to_pdf_bytes(html_string: str) -> tuple[bytes | None, str]:
    """
    Chuyển HTML sang bytes PDF.
    Trả về (pdf_bytes, engine_name). Nếu cả WeasyPrint & xhtml2pdf đều không khả dụng,
    trả về (None, "print_fallback").
    """
    # 1. Ưu tiên WeasyPrint nếu hệ thống có đủ GTK/Pango
    try:
        from weasyprint import HTML  # type: ignore[import-not-found]

        pdf_bytes = HTML(
            string=html_string,
            base_url=str(settings.BASE_DIR),
        ).write_pdf()
        return pdf_bytes, "weasyprint"
    except Exception:
        pass

    # 2. Fallback sang xhtml2pdf (thuần Python + nhúng TTF tiếng Việt trong static/fonts/)
    try:
        from xhtml2pdf import pisa

        output = BytesIO()
        status = pisa.CreatePDF(
            src=html_string,
            dest=output,
            encoding="utf-8",
            path=str(settings.BASE_DIR),
        )
        if not status.err:
            return output.getvalue(), "xhtml2pdf"
    except Exception:
        pass

    return None, "print_fallback"


def render_document_pdf_response(
    document: Quote | Invoice,
    *,
    inline: bool = False,
) -> HttpResponse:
    """
    Tạo HttpResponse tải PDF cho Báo giá hoặc phiếu bán hàng.
    Tự động fallback sang trang in chuẩn @media print A4 nếu thiếu engine PDF.
    """
    context = build_document_pdf_context(document, is_print_preview=False)
    html_string = render_to_string("billing/pdf/document_a4.html", context)
    pdf_bytes, engine = render_html_to_pdf_bytes(html_string)

    if pdf_bytes is not None:
        disposition = "inline" if inline else "attachment"
        response = HttpResponse(pdf_bytes, content_type="application/pdf")
        response["Content-Disposition"] = f'{disposition}; filename="{document.code}.pdf"'
        response["X-PDF-Engine"] = engine
        return response

    # Fallback cuối cùng: trả HTML bản in chuẩn khổ A4 kích hoạt hộp thoại in
    fallback_ctx = build_document_pdf_context(document, is_print_preview=True)
    fallback_html = render_to_string("billing/pdf/document_a4.html", fallback_ctx)
    response = HttpResponse(fallback_html, content_type="text/html; charset=utf-8")
    response["X-PDF-Engine"] = "print_fallback"
    return response
