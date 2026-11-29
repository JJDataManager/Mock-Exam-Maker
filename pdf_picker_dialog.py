import fitz
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QListWidget, QListWidgetItem,
    QLabel, QPushButton, QRubberBand, QMessageBox, QScrollArea
)
from PySide6.QtGui import QPixmap, QImage, QIcon
from PySide6.QtCore import Qt, QRect, QPoint, QSize


class CropLabel(QLabel):
    """QLabel supporting click and drag rectangular selection."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.rubber_band = QRubberBand(QRubberBand.Rectangle, self)
        self.origin = QPoint()
        self.selection_rect = QRect()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.origin = event.position().toPoint()
            self.rubber_band.setGeometry(QRect(self.origin, QSize()))
            self.rubber_band.show()

    def mouseMoveEvent(self, event):
        if not self.origin.isNull():
            self.rubber_band.setGeometry(QRect(self.origin, event.position().toPoint()).normalized())

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.selection_rect = self.rubber_band.geometry()

    def clear_selection(self):
        self.selection_rect = QRect()
        self.rubber_band.hide()


class PdfPagePickerDialog(QDialog):
    """Allows a teacher to browse a past paper PDF and insert either a full page or a cropped question region."""
    def __init__(self, pdf_path: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Select PDF Page or Crop Question")
        self.resize(1050, 760)
        self.pdf_path = pdf_path
        self.doc = fitz.open(pdf_path)
        self.current_page_idx = 0
        self.render_zoom = 1.35
        self.result_data = None

        self._setup_ui()
        self._load_thumbnails()
        if len(self.doc) > 0:
            self.page_list.setCurrentRow(0)

    def _setup_ui(self):
        main_layout = QHBoxLayout(self)

        left_layout = QVBoxLayout()
        left_layout.addWidget(QLabel("<b>Pages in PDF:</b>"))
        self.page_list = QListWidget()
        self.page_list.setFixedWidth(180)
        self.page_list.setIconSize(QSize(130, 180))
        self.page_list.currentRowChanged.connect(self._on_page_selected)
        left_layout.addWidget(self.page_list)
        main_layout.addLayout(left_layout)

        right_layout = QVBoxLayout()
        hint = QLabel("Tip: Click <b>Insert Full Page</b>, or <b>click & drag a box</b> over a single question and click <b>Insert Cropped Area</b>.")
        right_layout.addWidget(hint)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.preview_label = CropLabel()
        self.preview_label.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.scroll.setWidget(self.preview_label)
        right_layout.addWidget(self.scroll)

        btn_row = QHBoxLayout()
        self.btn_clear_crop = QPushButton("Clear Selection Box")
        self.btn_clear_crop.clicked.connect(self.preview_label.clear_selection)

        self.btn_insert_crop = QPushButton("Insert Cropped Area")
        self.btn_insert_crop.setStyleSheet("background-color: #2b6cb0; color: white; font-weight: bold; padding: 6px 14px;")
        self.btn_insert_crop.clicked.connect(self._accept_crop)

        self.btn_insert_full = QPushButton("Insert Full Page")
        self.btn_insert_full.setStyleSheet("background-color: #2f855a; color: white; font-weight: bold; padding: 6px 14px;")
        self.btn_insert_full.clicked.connect(self._accept_full)

        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)

        btn_row.addWidget(self.btn_clear_crop)
        btn_row.addStretch()
        btn_row.addWidget(self.btn_insert_crop)
        btn_row.addWidget(self.btn_insert_full)
        btn_row.addWidget(btn_cancel)
        right_layout.addLayout(btn_row)

        main_layout.addLayout(right_layout)

    def _load_thumbnails(self):
        for i in range(len(self.doc)):
            page = self.doc[i]
            pix = page.get_pixmap(matrix=fitz.Matrix(0.25, 0.25))
            img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
            item = QListWidgetItem(QIcon(QPixmap.fromImage(img)), f"Page {i + 1}")
            self.page_list.addItem(item)

    def _on_page_selected(self, row: int):
        if row < 0 or row >= len(self.doc):
            return
        self.current_page_idx = row
        self.preview_label.clear_selection()
        page = self.doc[row]
        pix = page.get_pixmap(matrix=fitz.Matrix(self.render_zoom, self.render_zoom))
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
        qpix = QPixmap.fromImage(img)
        self.preview_label.setPixmap(qpix)
        self.preview_label.resize(qpix.size())

    def _accept_full(self):
        self.result_data = {
            "source_pdf": self.pdf_path,
            "page_number": self.current_page_idx,
            "crop_rect": None,
        }
        self.accept()

    def _accept_crop(self):
        rect = self.preview_label.selection_rect
        if rect.isNull() or rect.width() < 15 or rect.height() < 15:
            QMessageBox.warning(self, "No Selection", "Click and drag a rectangle over the question you want to crop first.")
            return

        x0 = rect.left() / self.render_zoom
        y0 = rect.top() / self.render_zoom
        x1 = rect.right() / self.render_zoom
        y1 = rect.bottom() / self.render_zoom

        self.result_data = {
            "source_pdf": self.pdf_path,
            "page_number": self.current_page_idx,
            "crop_rect": [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
        }
        self.accept()

    def closeEvent(self, event):
        self.doc.close()
        super().closeEvent(event)
