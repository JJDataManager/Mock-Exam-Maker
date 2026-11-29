import io
import os
import textwrap
import fitz  # PyMuPDF
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader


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

    if target_h > max_h:
        target_h = max_h
        target_w = target_h / aspect

    if align == "Left":
        x = margin_x
    elif align == "Right":
        x = page_w - margin_x - target_w
    else:  # Center
        x = (page_w - target_w) / 2.0

    return x, target_w, target_h


def _draw_wrapped_text(c, text: str, x: float, start_y: float, wrap_chars: int = 80, bold: bool = False, font_size: float = 11.0):
    """Draws wrapped multiline text and returns the updated cursor_y."""
    c.setFont("Helvetica-Bold" if bold else "Helvetica", font_size)
    text_obj = c.beginText(x, start_y)
    text_obj.setLeading(font_size + 4.5)

    for raw_para in text.split("\n"):
        wrapped_lines = textwrap.wrap(raw_para, width=wrap_chars) if raw_para.strip() else [""]
        for wline in wrapped_lines:
            text_obj.textLine(wline)

    c.drawText(text_obj)
    return text_obj.getY()


def _draw_answer_lines(c, start_y: float, lines: int, left_x: float, right_x: float, line_style: str = "dotted", page_h: float = 297 * mm):
    """Draws dotted or solid answer lines, automatically breaking to a new page if needed."""
    cursor_y = start_y
    if lines <= 0:
        return cursor_y

    if line_style == "dotted":
        c.setDash(1, 2)
    else:
        c.setDash()
    c.setLineWidth(0.7)

    for _ in range(lines):
        if cursor_y < 30 * mm:
            c.showPage()
            cursor_y = page_h - 25 * mm
            if line_style == "dotted":
                c.setDash(1, 2)
            c.setLineWidth(0.7)
        cursor_y -= 9 * mm
        c.line(left_x, cursor_y, right_x, cursor_y)

    c.setDash()
    return cursor_y


def create_modular_question_pdf(block: dict) -> bytes:
    """
    Renders Question Page containing any sequence of elements:
    text: Introductory text or follow-up text after a diagram
    image: Diagram/picture with adjustable width_pct, align, and v_offset_mm
    subpart: Sub-question like (a), (b), (i), (ii) with its own text, marks, and answer lines. ((i)/(ii) do not indent further need to implement)
    """
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4  # 210mm x 297mm
    margin_x = 20 * mm
    usable_w = width - 2 * margin_x
    cursor_y = height - 24 * mm

    q_num = str(block.get("question_num", "1")).strip()
    elements = block.get("elements", [])
    show_total = block.get("show_total_marks", True)

    # Draw main Question Number at top-left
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
            cursor_y = _draw_wrapped_text(c, txt, content_left, cursor_y, wrap_chars=80, bold=False, font_size=11.0)
            cursor_y -= 5 * mm
            first_element = False

        elif e_type == "image":
            img_path = elem.get("image_path", "")
            if not img_path or not os.path.exists(img_path):
                continue
            try:
                img = ImageReader(img_path)
                iw, ih = img.getSize()
                width_pct = float(elem.get("width_pct", 60.0))
                align = elem.get("align", "Center")
                v_offset = float(elem.get("v_offset_mm", 0.0)) * mm

                # Apply vertical nudge (positive moves down, negative moves up)
                cursor_y -= v_offset

                x, disp_w, disp_h = _compute_image_box(
                    iw, ih,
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
            label = str(elem.get("label", "")).strip()  # e.g. "(a)", "(b)", "(i)"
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

            if txt:
                cursor_y = _draw_wrapped_text(c, txt, sub_text_x, cursor_y, wrap_chars=74, bold=False, font_size=11.0)
            else:
                cursor_y -= 4 * mm

            # Inline mark bracket at the end of the subpart prompt if no lines, or below lines
            if lines > 0:
                cursor_y = _draw_answer_lines(
                    c, cursor_y - 1 * mm, lines,
                    left_x=sub_text_x,
                    right_x=width - margin_x,
                    line_style=line_style,
                    page_h=height,
                )
                if marks > 0:
                    c.setFont("Helvetica-Bold", 10)
                    c.drawRightString(width - margin_x, max(20 * mm, cursor_y - 6 * mm), f"[{marks}]")
                    cursor_y -= 9 * mm
                else:
                    cursor_y -= 4 * mm
            else:
                if marks > 0:
                    c.setFont("Helvetica-Bold", 10)
                    c.drawRightString(width - margin_x, cursor_y + 2 * mm, f"[{marks}]")
                cursor_y -= 5 * mm

            first_element = False

    # Optional Total Marks line at bottom of question
    if show_total and total_marks > 0 and q_num:
        if cursor_y < 24 * mm:
            c.showPage()
            cursor_y = height - 24 * mm
        c.setFont("Helvetica-Bold", 10)
        mark_label = "mark" if total_marks == 1 else "marks"
        c.drawRightString(
            width - margin_x,
            max(20 * mm, cursor_y - 4 * mm),
            f"(Total for Question {q_num} = {total_marks} {mark_label})"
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


def create_image_page_pdf(
    image_path: str,
    caption: str = "",
    marks: int = 0,
    lines: int = 0,
    width_pct: float = 80.0,
    align: str = "Center",
    v_offset_mm: float = 0.0,
) -> bytes:
    """Places a screenshot/image onto an A4 exam page with customizable width %, alignment, and vertical offset."""
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    margin_x = 20 * mm
    usable_w = width - 2 * margin_x
    cursor_y = height - 22 * mm - (float(v_offset_mm) * mm)

    if caption:
        c.setFont("Helvetica-Bold", 11)
        c.drawString(margin_x, cursor_y, caption)
        cursor_y -= 8 * mm

    if image_path and os.path.exists(image_path):
        img = ImageReader(image_path)
        iw, ih = img.getSize()
        reserved_bottom = 32 * mm + (lines * 9 * mm)
        max_h = max(55 * mm, cursor_y - reserved_bottom)

        x, display_w, display_h = _compute_image_box(
            iw, ih,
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

    if lines > 0:
        cursor_y = _draw_answer_lines(c, cursor_y, lines, margin_x, width - margin_x, "dotted", height)

    if marks > 0:
        c.setFont("Helvetica-Bold", 10)
        mark_label = "mark" if marks == 1 else "marks"
        c.drawRightString(width - margin_x, max(20 * mm, cursor_y - 8 * mm), f"[{marks} {mark_label}]")

    c.showPage()
    c.save()
    return buffer.getvalue()


def build_block_doc(block: dict) -> fitz.Document:
    """Builds a single PyMuPDF document representing one exam block."""
    b_type = block.get("type")

    if b_type == "cover":
        path = block.get("template_path", "")
        if os.path.exists(path):
            return fitz.open(path)
        doc = fitz.open()
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 100), f"Cover PDF Not Found: {path}", fontsize=14)
        return doc

    elif b_type == "pdf_page":
        src_path = block.get("source_pdf", "")
        page_idx = int(block.get("page_number", 0))
        crop_rect = block.get("crop_rect")
        width_pct = float(block.get("width_pct", 100.0))
        align = block.get("align", "Center")
        v_offset_pt = float(block.get("v_offset_mm", 0.0)) * 2.83465

        if os.path.exists(src_path):
            src_doc = fitz.open(src_path)
            page_idx = max(0, min(page_idx, len(src_doc) - 1))
            out_doc = fitz.open()
            if crop_rect:
                clip = fitz.Rect(crop_rect)
                a4_page = out_doc.new_page(width=595, height=842)
                margin = 45.0
                usable_w = 595.0 - 2 * margin
                target_w = usable_w * (max(10.0, min(100.0, width_pct)) / 100.0)
                scale = target_w / clip.width if clip.width > 0 else 1.0
                target_h = clip.height * scale
                if target_h > (842.0 - 2 * margin):
                    target_h = 842.0 - 2 * margin
                    target_w = clip.width * (target_h / clip.height)

                if align == "Left":
                    x0 = margin
                elif align == "Right":
                    x0 = 595.0 - margin - target_w
                else:
                    x0 = (595.0 - target_w) / 2.0

                y0 = max(20.0, margin + v_offset_pt)
                target_rect = fitz.Rect(x0, y0, x0 + target_w, y0 + target_h)
                a4_page.show_pdf_page(target_rect, src_doc, page_idx, clip=clip)
            else:
                out_doc.insert_pdf(src_doc, from_page=page_idx, to_page=page_idx)
            src_doc.close()
            return out_doc

    elif b_type == "question_page":
        pdf_bytes = create_modular_question_pdf(block)
        return fitz.open("pdf", pdf_bytes)

    elif b_type == "typed_question":
        # Backward compatibility with v1 saved JSON projects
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
        return fitz.open("pdf", create_modular_question_pdf(migrated))

    elif b_type == "image_question":
        pdf_bytes = create_image_page_pdf(
            image_path=block.get("image_path", ""),
            caption=block.get("caption", ""),
            marks=int(block.get("marks", 0)),
            lines=int(block.get("answer_lines", 0)),
            width_pct=float(block.get("width_pct", 80.0)),
            align=block.get("align", "Center"),
            v_offset_mm=float(block.get("v_offset_mm", 0.0)),
        )
        return fitz.open("pdf", pdf_bytes)

    elif b_type == "lined_page":
        pdf_bytes = create_lined_page_pdf(
            header_text=block.get("header_text", "Additional writing space"),
            line_style=block.get("line_style", "dotted"),
        )
        return fitz.open("pdf", pdf_bytes)

    return fitz.open()


def get_block_total_marks(block: dict) -> int:
    """Calculates total marks for any block type, including multi-subpart question pages."""
    if block.get("type") == "question_page":
        return sum(int(el.get("marks", 0)) for el in block.get("elements", []) if el.get("type") == "subpart")
    return int(block.get("marks", 0))


def compile_exam(blocks: list, output_path: str, add_page_numbers: bool = True, add_turn_over: bool = True):
    """Compiles all blocks into a single final PDF."""
    final_doc = fitz.open()

    for block in blocks:
        b_doc = build_block_doc(block)
        if len(b_doc) > 0:
            final_doc.insert_pdf(b_doc)
        b_doc.close()

    total_pages = len(final_doc)
    for idx in range(1, total_pages):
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

        if add_turn_over and (page_num % 2 == 1) and (idx < total_pages - 1):
            page.insert_text(
                (rect.width - 105, rect.height - 22),
                "Turn over ►",
                fontsize=9.5,
                fontname="hebo",
            )

    final_doc.save(output_path)
    final_doc.close()
