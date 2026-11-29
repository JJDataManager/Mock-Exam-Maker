import os
import sys
import json
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm

def resource_path(relative_path: str) -> str:
    """Resolve path for both normal Python execution and PyInstaller bundles."""
    base_path = getattr(sys, "_MEIPASS", os.path.abspath("."))
    return os.path.join(base_path, relative_path)

def create_cover_pdf(filepath, board, subject, paper):
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    c = canvas.Canvas(filepath, pagesize=A4)
    w, h = A4
    margin = 20 * mm

    c.setLineWidth(1.5)
    c.rect(margin, margin, w - 2 * margin, h - 2 * margin)

    c.setFont("Helvetica-Bold", 20)
    c.drawString(margin + 10 * mm, h - 38 * mm, board.upper())

    c.setLineWidth(1)
    c.line(margin + 10 * mm, h - 43 * mm, w - margin - 10 * mm, h - 43 * mm)

    box_top = h - 52 * mm
    c.rect(margin + 10 * mm, box_top - 32 * mm, w - 2 * margin - 20 * mm, 32 * mm)
    c.setFont("Helvetica", 10)
    c.drawString(margin + 14 * mm, box_top - 10 * mm, "Surname: ____________________________________   Other Names: ___________________________")
    c.drawString(margin + 14 * mm, box_top - 22 * mm, "Centre Number: [   ][   ][   ][   ][   ]              Candidate Number: [   ][   ][   ][   ]")

    c.setFont("Helvetica-Bold", 18)
    c.drawString(margin + 10 * mm, h - 105 * mm, subject)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(margin + 10 * mm, h - 115 * mm, paper)

    c.setFont("Helvetica", 11)
    c.drawString(margin + 10 * mm, h - 130 * mm, "Time allowed: 1 hour 30 minutes")
    c.drawString(margin + 10 * mm, h - 138 * mm, "Materials required: Ruler, Pen, Pencil, Eraser")

    inst_top = h - 155 * mm
    c.setFont("Helvetica-Bold", 11)
    c.drawString(margin + 10 * mm, inst_top, "INSTRUCTIONS")
    c.setFont("Helvetica", 10)
    instructions = [
        "• Use black ink or black ball-point pen.",
        "• Fill in the boxes at the top of this page with your name, centre number and candidate number.",
        "• Answer all questions in the spaces provided.",
        "• Do all rough work in this book. Cross through any work you do not want to be marked."
    ]
    y = inst_top - 8 * mm
    for line in instructions:
        c.drawString(margin + 12 * mm, y, line)
        y -= 6.5 * mm

    c.setFont("Helvetica-Bold", 11)
    c.drawString(margin + 10 * mm, y - 6 * mm, "INFORMATION")
    c.setFont("Helvetica", 10)
    c.drawString(margin + 12 * mm, y - 14 * mm, "• The marks for questions are shown in brackets.")
    c.drawString(margin + 12 * mm, y - 20.5 * mm, "• Replace this cover PDF in templates/covers/ with your own custom cover template anytime.")

    c.setFont("Helvetica-Bold", 10)
    c.drawRightString(w - margin - 10 * mm, margin + 10 * mm, "Turn over ►")

    c.showPage()
    c.save()


def ensure_covers_exist():
    boards_file = resource_path(os.path.join("templates", "boards.json"))
    if not os.path.exists(boards_file):
        return
    with open(boards_file, "r", encoding="utf-8") as f:
        data = json.load(f)
    for board, subjects in data.items():
        for subject, papers in subjects.items():
            for paper, rel_path in papers.items():
                full_cover_path = resource_path(rel_path)
                if not os.path.exists(full_cover_path):
                    create_cover_pdf(full_cover_path, board, subject, paper)


if __name__ == "__main__":
    ensure_covers_exist()
    print("Sample covers generated.")
