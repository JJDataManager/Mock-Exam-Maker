import base64
import copy
import hashlib
import io
import os
import pymupdf
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader, simpleSplit


_AQA_LOGO_LAYOUT: dict = {
    "base_y_pt": 22.0,
    "box_h_pt": 68.0,
    "box_w_pt": 185.0,
    "margin_left": 45.0,
    "margin_right": 550.0,
    "align": "Right",
}

_CAMBRIDGE_LOGO_LAYOUT: dict = {
    "base_y_pt": 22.0,
    "box_h_pt": 62.0,
    "box_w_pt": 200.0,
    "margin_left": 55.0,
    "margin_right": 540.0,
    "align": "Left",
}

_EDEXCEL_LOGO_LAYOUT: dict = {
    "base_y_pt": 88.0,
    "box_h_pt": 64.0,
    "box_w_pt": 98.0,
    "margin_left": 112.0,
    "margin_right": 522.0,
    "align": "Right",
}

COVER_LOGO_DEFAULTS: dict[str, dict] = {
    "AQA": dict(_AQA_LOGO_LAYOUT),
    "AQA (GCSE)": dict(_AQA_LOGO_LAYOUT),
    "Cambridge": dict(_CAMBRIDGE_LOGO_LAYOUT),
    "Cambridge (IGCSE)": dict(_CAMBRIDGE_LOGO_LAYOUT),
    "Cambridge (AS-Level)": dict(_CAMBRIDGE_LOGO_LAYOUT),
    "Pearson Edexcel": dict(_EDEXCEL_LOGO_LAYOUT),
    "Pearson Edexcel (IGCSE)": dict(_EDEXCEL_LOGO_LAYOUT),
}

DEFAULT_COVER_LOGO_LAYOUT: dict = {
    "base_y_pt": 22.0,
    "box_h_pt": 68.0,
    "box_w_pt": 185.0,
    "margin_left": 45.0,
    "margin_right": 550.0,
    "align": "Right",
}


def get_cover_logo_defaults(board: str) -> dict:
    """Return default logo placement settings for the given exam board."""
    return dict(COVER_LOGO_DEFAULTS.get(board, DEFAULT_COVER_LOGO_LAYOUT))


def create_cover_logo_config(image_path: str, board: str = "") -> dict:
    """Builds a logo config whose initial width_pct fits cleanly inside the board's header slot."""
    layout = get_cover_logo_defaults(board)
    usable_w = max(40.0, float(layout["margin_right"]) - float(layout["margin_left"]))
    box_w = float(layout["box_w_pt"])
    box_h = float(layout["box_h_pt"])

    width_pct = 20
    if image_path and os.path.exists(image_path):
        try:
            pix = pymupdf.Pixmap(image_path)
            iw, ih = pix.width, pix.height
            pix = None
            if iw > 0 and ih > 0:
                scale = min(box_w / float(iw), box_h / float(ih))
                fitted_w = iw * scale
                width_pct = max(5, min(100, int(round((fitted_w / usable_w) * 100.0))))
        except Exception:
            pass

    return {
        "image_path": image_path,
        "width_pct": width_pct,
        "align": layout["align"],
        "v_offset_mm": 0,
    }


def _stamp_cover_logo(doc: pymupdf.Document, logo_config: dict | None, board: str = "") -> None:
    """Stamps a school logo image onto page 0 of a cover PDF using board-aware placement."""
    if not logo_config or len(doc) == 0:
        return
    img_path = str(logo_config.get("image_path", "") or "").strip()
    if not img_path or not os.path.exists(img_path):
        return

    page = doc[0]
    page_w = page.rect.width
    page_h = page.rect.height
    layout = get_cover_logo_defaults(board)

    margin_left = float(layout["margin_left"])
    margin_right = min(page_w - 15.0, float(layout["margin_right"]))
    usable_w = max(40.0, margin_right - margin_left)

    width_pct = max(5.0, min(100.0, float(logo_config.get("width_pct", 20.0))))
    align = str(logo_config.get("align", layout["align"]) or layout["align"])
    v_offset_pt = float(logo_config.get("v_offset_mm", 0.0)) * 2.83465
    max_h = page_h * 0.35

    pix = pymupdf.Pixmap(img_path)
    try:
        iw, ih = pix.width, pix.height
    finally:
        pix = None

    if iw <= 0 or ih <= 0:
        return

    aspect = ih / float(iw)
    target_w = usable_w * (width_pct / 100.0)
    target_h = target_w * aspect
    if target_h > max_h and aspect > 0:
        target_h = max_h
        target_w = target_h / aspect

    if align == "Left":
        x0 = margin_left
    elif align == "Right":
        x0 = margin_right - target_w
    else:
        x0 = margin_left + (usable_w - target_w) / 2.0

    y0 = float(layout["base_y_pt"]) + v_offset_pt
    y0 = max(8.0, min(max(8.0, page_h - 8.0 - target_h), y0))

    target_rect = pymupdf.Rect(x0, y0, x0 + target_w, y0 + target_h)
    page.insert_image(target_rect, filename=img_path, keep_proportion=True, overlay=True)


def get_pdf_form_fields(pdf_path: str) -> list[str]:
    """Returns unique interactive form field (widget) names in page order."""
    fields: list[str] = []
    if not pdf_path or not os.path.exists(pdf_path):
        return fields

    doc = pymupdf.open(pdf_path)
    try:
        for page in doc:
            for widget in page.widgets() or []:
                name = (widget.field_name or "").strip()
                if name and name not in fields:
                    fields.append(name)
    finally:
        doc.close()
    return fields


def _make_error_page_doc(message: str) -> pymupdf.Document:
    """Creates a single A4 page showing a clear missing-asset/error notice."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_textbox(
        pymupdf.Rect(50, 80, 545, 760),
        message,
        fontsize=12,
        fontname="helv",
        color=(0.75, 0.1, 0.1),
    )
    return doc


def fill_pdf_template(
    template_path: str,
    field_values: dict[str, str] | None = None,
    flatten: bool = False,
    logo_config: dict | None = None,
    board: str = "",
) -> pymupdf.Document:
    """Opens a fillable cover PDF, applies field_values to matching widgets, stamps optional logo, and returns Document."""
    if not template_path or not os.path.exists(template_path):
        return _make_error_page_doc(f"Cover PDF Not Found:\n{template_path}")

    values = field_values or {}
    doc = pymupdf.open(template_path)

    for page in doc:
        for widget in page.widgets() or []:
            fname = (widget.field_name or "").strip()
            if fname and fname in values and values[fname] is not None:
                val = str(values[fname])
                if widget.field_type == pymupdf.PDF_WIDGET_TYPE_CHECKBOX:
                    widget.field_value = val.lower() in ("1", "true", "yes", "on", "checked")
                else:
                    widget.field_value = val
                widget.update()

    if flatten and hasattr(doc, "bake"):
        doc.bake(annots=False, widgets=True)

    if logo_config:
        _stamp_cover_logo(doc, logo_config, board=board)

    return doc


def _compute_image_box(
    iw: int,
    ih: int,
    usable_w: float,
    width_pct: float = 65.0,
    max_h: float = 135 * mm,
    align: str = "Center",
    margin_x: float = 20 * mm,
    page_w: float = 210 * mm,
):
    """Computes exact (x, display_w, display_h) on A4 without unwanted upscaling beyond chosen width_pct."""
    pct = max(10.0, min(100.0, float(width_pct))) / 100.0
    target_w = usable_w * pct
    aspect = ih / float(iw) if iw > 0 else 1.0
    target_h = target_w * aspect

    if target_h > max_h and aspect > 0:
        target_h = max_h
        target_w = target_h / aspect

    if align == "Left":
        x = margin_x
    elif align == "Right":
        x = page_w - margin_x - target_w
    else:  # Center
        x = (page_w - target_w) / 2.0

    return x, target_w, target_h


def _draw_wrapped_text(
    c,
    text: str,
    x: float,
    start_y: float,
    max_width: float,
    bold: bool = False,
    font_size: float = 11.0,
    page_h: float = 297 * mm,
    bottom_margin: float = 24 * mm,
):
    """Draws proportional-width wrapped multiline text with automatic page breaks, returning updated cursor_y."""
    font_name = "Helvetica-Bold" if bold else "Helvetica"
    leading = font_size + 4.5
    cursor_y = start_y
    c.setFont(font_name, font_size)

    for raw_para in text.split("\n"):
        wrapped_lines = simpleSplit(raw_para, font_name, font_size, max(20.0, max_width)) if raw_para.strip() else [""]
        for wline in wrapped_lines:
            if cursor_y < bottom_margin:
                c.showPage()
                cursor_y = page_h - 24 * mm
                c.setFont(font_name, font_size)
            c.drawString(x, cursor_y, wline)
            cursor_y -= leading

    return cursor_y


def _draw_answer_lines(
    c,
    start_y: float,
    lines: int,
    left_x: float,
    right_x: float,
    line_style: str = "dotted",
    page_h: float = 297 * mm,
):
    """Draws dotted or solid answer lines, automatically breaking to a new page if needed."""
    cursor_y = start_y
    if lines <= 0:
        return cursor_y

    def _apply_style():
        if line_style == "dotted":
            c.setDash(1, 2)
        else:
            c.setDash()
        c.setLineWidth(0.7)

    _apply_style()

    for _ in range(lines):
        if cursor_y < 30 * mm:
            c.showPage()
            cursor_y = page_h - 25 * mm
            _apply_style()
        cursor_y -= 9 * mm
        c.line(left_x, cursor_y, right_x, cursor_y)

    c.setDash()
    return cursor_y


def create_modular_question_pdf(block: dict) -> bytes:
    """
    Renders Question Page containing any sequence of elements:
    - text: Introductory text or follow-up text after a diagram
    - image: Diagram/picture with adjustable width_pct, align, and v_offset_mm
    - subpart: Sub-question like (a), (b), (i), (ii) with its own text, marks, and answer lines.
    """
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    margin_x = 20 * mm
    right_x = width - margin_x
    usable_w = width - 2 * margin_x
    cursor_y = height - 24 * mm

    q_num = str(block.get("question_num", "1")).strip()
    elements = block.get("elements", [])
    show_total = block.get("show_total_marks", True)

    if q_num:
        c.setFont("Helvetica-Bold", 11.5)
        c.drawString(margin_x, cursor_y, f"{q_num}.")

    content_left = margin_x + (9 * mm if q_num else 0)
    total_marks = 0
    first_element = True

    for elem in elements:
        e_type = elem.get("type")

        if e_type == "text":
            txt = elem.get("text", "").strip()
            if not txt:
                continue
            if cursor_y < 38 * mm:
                c.showPage()
                cursor_y = height - 24 * mm
            cursor_y = _draw_wrapped_text(
                c,
                txt,
                content_left,
                cursor_y,
                max_width=right_x - content_left,
                bold=False,
                font_size=11.0,
                page_h=height,
            )
            cursor_y -= 5 * mm
            first_element = False

        elif e_type == "image":
            img_path = elem.get("image_path", "")
            if not img_path or not os.path.exists(img_path):
                if cursor_y < 34 * mm:
                    c.showPage()
                    cursor_y = height - 24 * mm
                c.setFont("Helvetica-Oblique", 9.5)
                c.drawString(content_left, cursor_y, f"[Missing image: {os.path.basename(img_path) or img_path}]")
                cursor_y -= 8 * mm
                first_element = False
                continue
            try:
                img = ImageReader(img_path)
                iw, ih = img.getSize()
                width_pct = float(elem.get("width_pct", 60.0))
                align = elem.get("align", "Center")
                v_offset = float(elem.get("v_offset_mm", 0.0)) * mm

                cursor_y = min(height - 16 * mm, cursor_y - v_offset)

                x, disp_w, disp_h = _compute_image_box(
                    iw,
                    ih,
                    usable_w=usable_w - (9 * mm if q_num else 0),
                    width_pct=width_pct,
                    max_h=145 * mm,
                    align=align,
                    margin_x=content_left,
                    page_w=width,
                )

                if cursor_y - disp_h < 32 * mm:
                    c.showPage()
                    cursor_y = height - 24 * mm

                c.drawImage(
                    img,
                    x,
                    cursor_y - disp_h,
                    width=disp_w,
                    height=disp_h,
                    preserveAspectRatio=True,
                    mask="auto",
                )
                cursor_y -= (disp_h + 6 * mm)

                caption = elem.get("caption", "").strip()
                if caption:
                    c.setFont("Helvetica-Oblique", 9.5)
                    c.drawCentredString(x + disp_w / 2.0, cursor_y + 1.5 * mm, caption)
                    cursor_y -= 4 * mm
            except Exception as e:
                c.setFont("Helvetica-Oblique", 9)
                c.drawString(content_left, cursor_y, f"[Image error: {e}]")
                cursor_y -= 8 * mm
            first_element = False

        elif e_type == "subpart":
            label = str(elem.get("label", "")).strip()
            txt = elem.get("text", "").strip()
            marks = int(elem.get("marks", 0))
            lines = int(elem.get("answer_lines", 0))
            line_style = elem.get("line_style", "dotted")
            total_marks += marks

            if cursor_y < 42 * mm:
                c.showPage()
                cursor_y = height - 24 * mm

            if not first_element:
                cursor_y -= 2 * mm

            sub_text_x = content_left
            if label:
                c.setFont("Helvetica-Bold", 11)
                c.drawString(content_left, cursor_y, label)
                sub_text_x = content_left + 11 * mm

            reserve_for_inline_mark = 18 * mm if (lines == 0 and marks > 0) else 0.0
            if txt:
                cursor_y = _draw_wrapped_text(
                    c,
                    txt,
                    sub_text_x,
                    cursor_y,
                    max_width=right_x - sub_text_x - reserve_for_inline_mark,
                    bold=False,
                    font_size=11.0,
                    page_h=height,
                )
            else:
                cursor_y -= 4 * mm

            if lines > 0:
                cursor_y = _draw_answer_lines(
                    c,
                    cursor_y - 1 * mm,
                    lines,
                    left_x=sub_text_x,
                    right_x=right_x,
                    line_style=line_style,
                    page_h=height,
                )
                if marks > 0:
                    if cursor_y - 6 * mm < 22 * mm:
                        c.showPage()
                        cursor_y = height - 24 * mm
                    c.setFont("Helvetica-Bold", 10)
                    c.drawRightString(right_x, cursor_y - 6 * mm, f"[{marks}]")
                    cursor_y -= 10 * mm
                else:
                    cursor_y -= 4 * mm
            else:
                if marks > 0:
                    c.setFont("Helvetica-Bold", 10)
                    c.drawRightString(right_x, cursor_y + 5.5 * mm, f"[{marks}]")
                cursor_y -= 5 * mm

            first_element = False

    if show_total and total_marks > 0 and q_num:
        if cursor_y < 26 * mm:
            c.showPage()
            cursor_y = height - 24 * mm
        c.setFont("Helvetica-Bold", 10)
        mark_label = "mark" if total_marks == 1 else "marks"
        c.drawRightString(
            right_x,
            cursor_y - 4 * mm,
            f"(Total for Question {q_num} = {total_marks} {mark_label})",
        )

    c.showPage()
    c.save()
    return buffer.getvalue()


def create_lined_page_pdf(header_text: str = "Additional writing space", line_style: str = "dotted") -> bytes:
    """Generates an A4 page of lines."""
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    margin_x = 20 * mm

    if header_text:
        c.setFont("Helvetica-Oblique", 9.5)
        c.drawString(margin_x, height - 18 * mm, header_text)

    if line_style == "dotted":
        c.setDash(1, 2)
    else:
        c.setDash()
    c.setLineWidth(0.7)

    y = height - 28 * mm
    while y > 24 * mm:
        c.line(margin_x, y, width - margin_x, y)
        y -= 9 * mm

    c.showPage()
    c.save()
    return buffer.getvalue()


def create_blank_page_pdf(label_text: str = "BLANK PAGE") -> bytes:
    """Generates an intentional A4 blank page with optional centered exam-style label."""
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    text = (label_text or "").strip()
    if text:
        c.setFillColorRGB(0.45, 0.45, 0.45)
        c.setFont("Helvetica-Bold", 12)
        c.drawCentredString(width / 2.0, height / 2.0, text)
    c.showPage()
    c.save()
    return buffer.getvalue()


def create_image_page_pdf(
    image_path: str,
    caption: str = "",
    marks: int = 0,
    lines: int = 0,
    width_pct: float = 80.0,
    align: str = "Center",
    v_offset_mm: float = 0.0,
    line_style: str = "dotted",
) -> bytes:
    """Places a screenshot/image onto an A4 exam page with customizable width %, alignment, and vertical offset."""
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    margin_x = 20 * mm
    usable_w = width - 2 * margin_x
    cursor_y = min(height - 14 * mm, height - 22 * mm - (float(v_offset_mm) * mm))

    if caption:
        c.setFont("Helvetica-Bold", 11)
        c.drawString(margin_x, cursor_y, caption)
        cursor_y -= 8 * mm

    if image_path and os.path.exists(image_path):
        try:
            img = ImageReader(image_path)
            iw, ih = img.getSize()
            reserved_bottom = 32 * mm + (lines * 9 * mm)
            max_h = max(55 * mm, cursor_y - reserved_bottom)

            x, display_w, display_h = _compute_image_box(
                iw,
                ih,
                usable_w=usable_w,
                width_pct=width_pct,
                max_h=max_h,
                align=align,
                margin_x=margin_x,
                page_w=width,
            )

            c.drawImage(
                img,
                x,
                cursor_y - display_h,
                width=display_w,
                height=display_h,
                preserveAspectRatio=True,
                mask="auto",
            )
            cursor_y -= (display_h + 8 * mm)
        except Exception as e:
            c.setFont("Helvetica-Oblique", 10)
            c.drawString(margin_x, cursor_y - 6 * mm, f"[Image error: {e}]")
            cursor_y -= 14 * mm
    else:
        c.setFont("Helvetica-Oblique", 10)
        c.drawString(margin_x, cursor_y - 6 * mm, f"[Missing image: {os.path.basename(image_path) or image_path}]")
        cursor_y -= 14 * mm

    if lines > 0:
        cursor_y = _draw_answer_lines(c, cursor_y, lines, margin_x, width - margin_x, line_style, height)

    if marks > 0:
        if cursor_y - 8 * mm < 22 * mm:
            c.showPage()
            cursor_y = height - 24 * mm
        c.setFont("Helvetica-Bold", 10)
        mark_label = "mark" if marks == 1 else "marks"
        c.drawRightString(width - margin_x, cursor_y - 8 * mm, f"[{marks} {mark_label}]")

    c.showPage()
    c.save()
    return buffer.getvalue()


def build_block_doc(
    block: dict,
    flatten_cover: bool = False,
    cover_field_overrides: dict[str, str] | None = None,
) -> pymupdf.Document:
    """Builds a single PyMuPDF document representing one exam block."""
    b_type = block.get("type")

    if b_type == "cover":
        path = block.get("template_path", "")
        cover_fields = dict(block.get("cover_fields", {}))
        if cover_field_overrides:
            for k, v in cover_field_overrides.items():
                if not str(cover_fields.get(k, "") or "").strip():
                    cover_fields[k] = v
        return fill_pdf_template(
            path,
            cover_fields,
            flatten=flatten_cover,
            logo_config=block.get("logo"),
            board=str(block.get("board", "") or ""),
        )

    elif b_type == "pdf_page":
        src_path = block.get("source_pdf", "")
        page_idx = int(block.get("page_number", 0))
        crop_rect = block.get("crop_rect")
        width_pct = float(block.get("width_pct", 100.0))
        align = block.get("align", "Center")
        v_offset_pt = float(block.get("v_offset_mm", 0.0)) * 2.83465

        if not src_path or not os.path.exists(src_path):
            return _make_error_page_doc(f"Source PDF Not Found:\n{src_path}")

        src_doc = pymupdf.open(src_path)
        try:
            if len(src_doc) == 0:
                return _make_error_page_doc(f"Source PDF has no pages:\n{src_path}")
            page_idx = max(0, min(page_idx, len(src_doc) - 1))
            out_doc = pymupdf.open()
            if crop_rect:
                clip = pymupdf.Rect(crop_rect)
                if clip.width <= 0 or clip.height <= 0:
                    out_doc.insert_pdf(src_doc, from_page=page_idx, to_page=page_idx)
                    return out_doc

                a4_page = out_doc.new_page(width=595, height=842)
                margin = 45.0
                usable_w = 595.0 - 2 * margin
                max_h = 842.0 - 2 * margin
                target_w = usable_w * (max(10.0, min(100.0, width_pct)) / 100.0)
                scale = target_w / clip.width
                target_h = clip.height * scale
                if target_h > max_h:
                    target_h = max_h
                    target_w = clip.width * (target_h / clip.height)

                if align == "Left":
                    x0 = margin
                elif align == "Right":
                    x0 = 595.0 - margin - target_w
                else:
                    x0 = (595.0 - target_w) / 2.0

                max_y0 = max(20.0, 842.0 - 20.0 - target_h)
                y0 = max(20.0, min(max_y0, margin + v_offset_pt))
                target_rect = pymupdf.Rect(x0, y0, x0 + target_w, y0 + target_h)
                a4_page.show_pdf_page(target_rect, src_doc, page_idx, clip=clip)
            else:
                out_doc.insert_pdf(src_doc, from_page=page_idx, to_page=page_idx)
            return out_doc
        finally:
            src_doc.close()

    elif b_type == "question_page":
        pdf_bytes = create_modular_question_pdf(block)
        return pymupdf.open("pdf", pdf_bytes)

    elif b_type == "typed_question":
        # Backward compatibility for v1 saved projects
        elements = []
        if block.get("text"):
            elements.append({"type": "text", "text": block["text"]})
        if block.get("image_path"):
            elements.append({
                "type": "image",
                "image_path": block["image_path"],
                "width_pct": block.get("width_pct", 60.0),
                "align": block.get("align", "Center"),
                "v_offset_mm": block.get("v_offset_mm", 0.0),
            })
        elements.append({
            "type": "subpart",
            "label": "",
            "text": "",
            "marks": int(block.get("marks", 0)),
            "answer_lines": int(block.get("answer_lines", 0)),
            "line_style": block.get("line_style", "dotted"),
        })
        migrated = {
            "question_num": block.get("question_num", "1"),
            "elements": elements,
            "show_total_marks": True,
        }
        return pymupdf.open("pdf", create_modular_question_pdf(migrated))

    elif b_type == "image_question":
        pdf_bytes = create_image_page_pdf(
            image_path=block.get("image_path", ""),
            caption=block.get("caption", ""),
            marks=int(block.get("marks", 0)),
            lines=int(block.get("answer_lines", 0)),
            width_pct=float(block.get("width_pct", 80.0)),
            align=block.get("align", "Center"),
            v_offset_mm=float(block.get("v_offset_mm", 0.0)),
            line_style=block.get("line_style", "dotted"),
        )
        return pymupdf.open("pdf", pdf_bytes)

    elif b_type == "lined_page":
        pdf_bytes = create_lined_page_pdf(
            header_text=block.get("header_text", "Additional writing space"),
            line_style=block.get("line_style", "dotted"),
        )
        return pymupdf.open("pdf", pdf_bytes)

    elif b_type == "blank_page":
        pdf_bytes = create_blank_page_pdf(label_text=block.get("label_text", "BLANK PAGE"))
        return pymupdf.open("pdf", pdf_bytes)

    return pymupdf.open()


def get_block_page_count(block: dict) -> int:
    """Returns the number of A4 pages this block will occupy in the compiled exam."""
    b_type = block.get("type")
    if b_type in ("lined_page", "blank_page", "pdf_page"):
        return 1
    if b_type == "cover":
        tpl = block.get("template_path", "")
        if tpl and os.path.exists(tpl):
            try:
                with pymupdf.open(tpl) as doc:
                    return max(1, len(doc))
            except Exception:
                return 1
        return 1
    try:
        doc = build_block_doc(block)
        try:
            return max(1, len(doc))
        finally:
            doc.close()
    except Exception:
        return 1


def _encode_file_b64(path: str, max_bytes: int = 8 * 1024 * 1024) -> tuple[str, str] | None:
    """Returns (ext, base64_str) for an existing file up to max_bytes, or None."""
    if not path or not os.path.isfile(path):
        return None
    try:
        if os.path.getsize(path) > max_bytes:
            return None
        with open(path, "rb") as f:
            raw = f.read()
        ext = os.path.splitext(path)[1].lower() or ".bin"
        return ext, base64.b64encode(raw).decode("ascii")
    except OSError:
        return None


def _decode_b64_to_dir(b64_data: str, ext: str, target_dir: str, prefix: str = "asset") -> str | None:
    """Materializes a base64-encoded asset into target_dir using a content-hash filename."""
    if not b64_data:
        return None
    try:
        raw = base64.b64decode(b64_data.encode("ascii"))
    except Exception:
        return None
    os.makedirs(target_dir, exist_ok=True)
    digest = hashlib.sha256(raw).hexdigest()[:14]
    safe_ext = ext if ext.startswith(".") else f".{ext}"
    out_path = os.path.join(target_dir, f"{prefix}_{digest}{safe_ext}")
    if not os.path.exists(out_path):
        with open(out_path, "wb") as f:
            f.write(raw)
    return out_path


def serialize_portable_blocks(blocks: list[dict]) -> list[dict]:
    """
    Returns a deep copy of blocks with linked images, school logos, custom covers,
    and single-page PDF extracts embedded as base64 so saved .json projects are portable across PCs.
    """
    portable = copy.deepcopy(blocks)
    for block in portable:
        b_type = block.get("type")
        if b_type == "cover":
            if block.get("custom_cover"):
                enc = _encode_file_b64(block.get("template_path", ""))
                if enc:
                    block["_embedded_cover_ext"], block["_embedded_cover_b64"] = enc
            logo = block.get("logo")
            if isinstance(logo, dict) and logo.get("image_path"):
                enc = _encode_file_b64(logo["image_path"])
                if enc:
                    logo["_embedded_ext"], logo["_embedded_b64"] = enc
        elif b_type in ("image_question", "typed_question"):
            enc = _encode_file_b64(block.get("image_path", ""))
            if enc:
                block["_embedded_ext"], block["_embedded_b64"] = enc
        elif b_type == "question_page":
            for el in block.get("elements", []):
                if el.get("type") == "image" and el.get("image_path"):
                    enc = _encode_file_b64(el["image_path"])
                    if enc:
                        el["_embedded_ext"], el["_embedded_b64"] = enc
        elif b_type == "pdf_page":
            src_path = block.get("source_pdf", "")
            page_idx = int(block.get("page_number", 0))
            if src_path and os.path.isfile(src_path):
                try:
                    with pymupdf.open(src_path) as src_doc:
                        if len(src_doc) > 0:
                            clamped_idx = max(0, min(page_idx, len(src_doc) - 1))
                            single = pymupdf.open()
                            try:
                                single.insert_pdf(src_doc, from_page=clamped_idx, to_page=clamped_idx)
                                pdf_bytes = single.tobytes(garbage=3, deflate=True)
                                if len(pdf_bytes) <= 8 * 1024 * 1024:
                                    block["_embedded_pdf_b64"] = base64.b64encode(pdf_bytes).decode("ascii")
                            finally:
                                single.close()
                except Exception:
                    pass
    return portable


def hydrate_portable_blocks(blocks: list[dict], assets_dir: str) -> list[dict]:
    """
    Restores any missing local files in loaded project blocks from embedded base64 payloads
    into assets_dir, stripping temporary _embedded_* keys from the live in-memory dicts.
    """
    hydrated = copy.deepcopy(blocks)
    for block in hydrated:
        b_type = block.get("type")
        if b_type == "cover":
            cov_b64 = block.pop("_embedded_cover_b64", None)
            cov_ext = block.pop("_embedded_cover_ext", ".pdf")
            if cov_b64 and (not block.get("template_path") or not os.path.exists(block["template_path"])):
                restored = _decode_b64_to_dir(cov_b64, cov_ext, assets_dir, prefix="cover")
                if restored:
                    block["template_path"] = restored
            logo = block.get("logo")
            if isinstance(logo, dict):
                l_b64 = logo.pop("_embedded_b64", None)
                l_ext = logo.pop("_embedded_ext", ".png")
                if l_b64 and (not logo.get("image_path") or not os.path.exists(logo["image_path"])):
                    restored = _decode_b64_to_dir(l_b64, l_ext, assets_dir, prefix="logo")
                    if restored:
                        logo["image_path"] = restored
        elif b_type in ("image_question", "typed_question"):
            img_b64 = block.pop("_embedded_b64", None)
            img_ext = block.pop("_embedded_ext", ".png")
            if img_b64 and (not block.get("image_path") or not os.path.exists(block["image_path"])):
                restored = _decode_b64_to_dir(img_b64, img_ext, assets_dir, prefix="img")
                if restored:
                    block["image_path"] = restored
        elif b_type == "question_page":
            for el in block.get("elements", []):
                if el.get("type") == "image":
                    img_b64 = el.pop("_embedded_b64", None)
                    img_ext = el.pop("_embedded_ext", ".png")
                    if img_b64 and (not el.get("image_path") or not os.path.exists(el["image_path"])):
                        restored = _decode_b64_to_dir(img_b64, img_ext, assets_dir, prefix="diag")
                        if restored:
                            el["image_path"] = restored
        elif b_type == "pdf_page":
            pdf_b64 = block.pop("_embedded_pdf_b64", None)
            if pdf_b64 and (not block.get("source_pdf") or not os.path.exists(block["source_pdf"])):
                restored = _decode_b64_to_dir(pdf_b64, ".pdf", assets_dir, prefix="pdfpage")
                if restored:
                    block["source_pdf"] = restored
                    block["page_number"] = 0
    return hydrated


def get_block_total_marks(block: dict) -> int:
    """Calculates total marks for any block type, including multi-subpart question pages."""
    if block.get("type") == "question_page":
        return sum(int(el.get("marks", 0)) for el in block.get("elements", []) if el.get("type") == "subpart")
    return int(block.get("marks", 0))


def validate_exam_blocks(blocks: list[dict]) -> list[str]:
    """Checks all blocks for missing external files (cover PDFs, source PDFs, images)."""
    issues: list[str] = []
    for idx, block in enumerate(blocks, start=1):
        b_type = block.get("type")
        label = block.get("label", b_type or f"Block {idx}")
        if b_type == "cover":
            path = block.get("template_path", "")
            if not path or not os.path.exists(path):
                issues.append(f"Item {idx} ({label}): Cover PDF not found: {path}")
            logo_cfg = block.get("logo")
            if isinstance(logo_cfg, dict) and logo_cfg.get("image_path"):
                logo_path = str(logo_cfg["image_path"])
                if not os.path.exists(logo_path):
                    issues.append(f"Item {idx} ({label}): School logo image not found: {logo_path}")
        elif b_type == "pdf_page":
            path = block.get("source_pdf", "")
            if not path or not os.path.exists(path):
                issues.append(f"Item {idx} ({label}): Source PDF not found: {path}")
        elif b_type in ("image_question", "typed_question"):
            path = block.get("image_path", "")
            if path and not os.path.exists(path):
                issues.append(f"Item {idx} ({label}): Image not found: {path}")
            elif b_type == "image_question" and not path:
                issues.append(f"Item {idx} ({label}): Missing image path.")
        elif b_type == "question_page":
            for el in block.get("elements", []):
                if el.get("type") == "image":
                    path = el.get("image_path", "")
                    if not path or not os.path.exists(path):
                        issues.append(f"Item {idx} ({label}): Diagram image not found: {path}")
    return issues


def compile_exam(
    blocks: list,
    output_path: str,
    add_page_numbers: bool = True,
    add_turn_over: bool = True,
    flatten_cover: bool = True,
):
    """Compiles all blocks into a single final PDF, flattening cover forms and stamping footers."""
    # Pre-build non-cover blocks and measure cover page counts so dynamic cover fields
    # (such as Cambridge's number_of_pages and AQA's total_question_marks) can be auto-filled if blank.
    built_docs: list[pymupdf.Document | None] = []
    total_pages = 0
    total_marks = sum(get_block_total_marks(b) for b in blocks)

    try:
        for block in blocks:
            if block.get("type") == "cover":
                built_docs.append(None)
                tpl_path = block.get("template_path", "")
                if tpl_path and os.path.exists(tpl_path):
                    with pymupdf.open(tpl_path) as tmp:
                        total_pages += max(1, len(tmp))
                else:
                    total_pages += 1
            else:
                b_doc = build_block_doc(block)
                built_docs.append(b_doc)
                total_pages += len(b_doc)

        auto_cover_overrides: dict[str, str] = {"number_of_pages": str(total_pages)}
        if total_marks > 0:
            auto_cover_overrides["total_question_marks"] = str(total_marks)

        final_doc = pymupdf.open()
        try:
            for block, b_doc in zip(blocks, built_docs):
                if b_doc is None:
                    b_doc = build_block_doc(
                        block,
                        flatten_cover=flatten_cover,
                        cover_field_overrides=auto_cover_overrides,
                    )
                    if len(b_doc) > 0:
                        final_doc.insert_pdf(b_doc)
                    b_doc.close()
                else:
                    if len(b_doc) > 0:
                        final_doc.insert_pdf(b_doc)

            final_total_pages = len(final_doc)
            has_leading_cover = bool(blocks and blocks[0].get("type") == "cover")
            start_idx = 1 if has_leading_cover else 0

            for idx in range(start_idx, final_total_pages):
                page = final_doc[idx]
                rect = page.rect
                page_num = idx + 1

                if add_page_numbers:
                    page.insert_text(
                        (rect.width / 2 - 8, rect.height - 22),
                        f"{page_num}",
                        fontsize=10,
                        fontname="helv",
                    )

                if add_turn_over and (page_num % 2 == 1) and (idx < final_total_pages - 1):
                    page.insert_text(
                        (rect.width - 105, rect.height - 22),
                        "Turn over ►",
                        fontsize=9.5,
                        fontname="hebo",
                    )

            final_doc.save(output_path)
        finally:
            final_doc.close()
    finally:
        for b_doc in built_docs:
            if b_doc is not None:
                b_doc.close()
