import sys
import os
import json
import uuid
import copy
import hashlib
import fitz
import urllib.request
import urllib.error

#Helper for cover import
def resource_path(relative_path: str) -> str:
    """Resolve path for both normal Python execution and PyInstaller bundles."""
    base_path = getattr(sys, "_MEIPASS", os.path.abspath("."))
    return os.path.join(base_path, relative_path)

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QComboBox, QPushButton, QListWidget, QListWidgetItem,
    QFileDialog, QTextEdit, QLineEdit, QSpinBox, QGroupBox,
    QFormLayout, QMessageBox, QScrollArea, QSplitter, QInputDialog,
    QSlider, QDialog, QDialogButtonBox, QCheckBox
)
from PySide6.QtGui import QPixmap, QImage, QKeySequence, QShortcut, QDesktopServices
from PySide6.QtCore import Qt, QSettings, QUrl

from generate_sample_covers import ensure_covers_exist
from pdf_compiler import build_block_doc, compile_exam, get_block_total_marks
from pdf_picker_dialog import PdfPagePickerDialog


APP_VERSION = "v1.0.0"
GITHUB_OWNER = "JJDataManager"
GITHUB_REPO = "Mock-Exam-Maker"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"


def _normalize_version(ver: str) -> tuple[int, ...]:
    cleaned = ver.strip().lstrip("vV")
    parts = []
    for chunk in cleaned.split("."):
        digits = "".join(ch for ch in chunk if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def check_latest_github_release(timeout_sec: float = 5.0) -> tuple[bool, str, str]:
    req = urllib.request.Request(
        LATEST_RELEASE_API,
        headers={
            "User-Agent": "MockExamMaker-Updater/1.0",
            "Accept": "application/vnd.github+json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        latest_tag = str(payload.get("tag_name", "")).strip()
        html_url = str(payload.get("html_url", "")).strip() or RELEASES_PAGE_URL
        if not latest_tag:
            return False, "unknown", html_url

        is_current = _normalize_version(APP_VERSION) >= _normalize_version(latest_tag)
        return is_current, latest_tag, html_url
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return False, "unavailable", RELEASES_PAGE_URL


class MandatoryUpdateDialog(QDialog):
    def __init__(self, current_ver: str, latest_ver: str, download_url: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Update Required")
        self.setModal(True)
        self.resize(470, 220)
        self.download_url = download_url

        layout = QVBoxLayout(self)

        if latest_ver == "unavailable":
            message = (
                "<b>Unable to verify the latest version from GitHub.</b><br><br>"
                f"Installed version: <b>{current_ver}</b><br>"
                "An active internet connection to GitHub is required to verify your version "
                "before this application can launch."
            )
        else:
            message = (
                "<b>A newer version is required.</b><br><br>"
                f"Your version: <b>{current_ver}</b><br>"
                f"Latest version: <b>{latest_ver}</b><br><br>"
                "Please download and install the latest release to continue."
            )

        lbl = QLabel(message)
        lbl.setWordWrap(True)
        layout.addWidget(lbl)

        btn_row = QHBoxLayout()
        btn_download = QPushButton("Download Latest Update")
        btn_download.setStyleSheet("background-color: #2b6cb0; color: white; font-weight: bold; padding: 8px 14px;")
        btn_download.clicked.connect(self._open_download_page)

        btn_exit = QPushButton("Exit")
        btn_exit.clicked.connect(self.reject)

        btn_row.addWidget(btn_download)
        btn_row.addStretch()
        btn_row.addWidget(btn_exit)
        layout.addLayout(btn_row)

    def _open_download_page(self):
        QDesktopServices.openUrl(QUrl(self.download_url))
        

EULA_RELEASE_PREFIX = "v1"


class EULADialog(QDialog):
    def __init__(self, EULA_text: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("End User License Agreement")
        self.resize(620, 440)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("<b>Please read and accept the EULA to continue:</b>"))

        self.viewer = QTextEdit()
        self.viewer.setReadOnly(True)
        self.viewer.setPlainText(EULA_text)
        layout.addWidget(self.viewer)

        self.chk_agree = QCheckBox("I have read and agree to the terms of this End User License Agreement")
        self.chk_agree.toggled.connect(self._on_toggled)
        layout.addWidget(self.chk_agree)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.btn_accept = btns.button(QDialogButtonBox.Ok)
        self.btn_accept.setText("Accept")
        self.btn_accept.setEnabled(False)

        self.btn_decline = btns.button(QDialogButtonBox.Cancel)
        self.btn_decline.setText("Decline")

        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _on_toggled(self, checked: bool):
        self.btn_accept.setEnabled(checked)


def get_EULA_text_and_version() -> tuple[str, str]:
    path = resource_path("EULA.txt")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            text = f.read().strip()
        if not text:
            text = "EULA file is empty."
    else:
        text = f"EULA file not found at:\n{path}"

    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
    version = f"{EULA_RELEASE_PREFIX}:{digest}"
    return text, version


class TextElementDialog(QDialog):
    def __init__(self, initial_text="", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Question Text / Information Block")
        self.resize(480, 260)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Enter question stem, context, or text below a diagram:"))
        self.editor = QTextEdit()
        self.editor.setPlainText(initial_text)
        layout.addWidget(self.editor)
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)


class SubpartElementDialog(QDialog):
    def __init__(self, label="(a)", text="", marks=2, lines=3, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Question Subpart (e.g. (a), (b), (i), (ii))")
        self.resize(500, 320)
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.edit_label = QLineEdit(label)
        self.edit_label.setPlaceholderText("e.g. (a), (b), (i), (ii) or leave blank")

        self.edit_text = QTextEdit()
        self.edit_text.setPlainText(text)
        self.edit_text.setPlaceholderText("Subpart question prompt...")

        self.spin_marks = QSpinBox()
        self.spin_marks.setRange(0, 100)
        self.spin_marks.setValue(marks)

        self.spin_lines = QSpinBox()
        self.spin_lines.setRange(0, 30)
        self.spin_lines.setValue(lines)

        form.addRow("Subpart Label:", self.edit_label)
        form.addRow("Subpart Prompt:", self.edit_text)
        form.addRow("Marks:", self.spin_marks)
        form.addRow("Answer Lines:", self.spin_lines)
        layout.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)


class ImageElementDialog(QDialog):
    def __init__(self, image_path="", caption="", width_pct=55, align="Center", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Diagram / Picture Settings")
        self.resize(460, 250)
        self.image_path = image_path
        layout = QVBoxLayout(self)
        form = QFormLayout()

        file_row = QHBoxLayout()
        self.lbl_file = QLabel(os.path.basename(image_path) if image_path else "No image chosen")
        btn_browse = QPushButton("Choose Image...")
        btn_browse.clicked.connect(self._browse)
        btn_paste = QPushButton("Paste Clipboard")
        btn_paste.clicked.connect(self._paste)
        file_row.addWidget(self.lbl_file)
        file_row.addWidget(btn_browse)
        file_row.addWidget(btn_paste)

        self.edit_caption = QLineEdit(caption)
        self.edit_caption.setPlaceholderText("Optional label below image (e.g. Fig. 1.1)")

        self.spin_width = QSpinBox()
        self.spin_width.setRange(10, 100)
        self.spin_width.setSuffix("%")
        self.spin_width.setValue(int(width_pct))

        self.combo_align = QComboBox()
        self.combo_align.addItems(["Center", "Left", "Right"])
        self.combo_align.setCurrentText(align)

        form.addRow("Image File:", file_row)
        form.addRow("Initial Width:", self.spin_width)
        form.addRow("Alignment:", self.combo_align)
        form.addRow("Caption:", self.edit_caption)
        layout.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._validate_accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select Diagram / Picture", "", "Images (*.png *.jpg *.jpeg *.bmp)")
        if path:
            self.image_path = path
            self.lbl_file.setText(os.path.basename(path))

    def _paste(self):
        img = QApplication.clipboard().image()
        if img.isNull():
            QMessageBox.information(self, "Clipboard Empty", "No image found on clipboard.")
            return
        os.makedirs("temp_assets", exist_ok=True)
        out_path = os.path.join("temp_assets", f"clip_{uuid.uuid4().hex[:8]}.png")
        img.save(out_path, "PNG")
        self.image_path = out_path
        self.lbl_file.setText(os.path.basename(out_path))

    def _validate_accept(self):
        if not self.image_path:
            QMessageBox.warning(self, "Missing Image", "Please select or paste an image first.")
            return
        self.accept()


class ExamBuilderWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Mock Exam Maker")
        self.resize(1380, 880)

        ensure_covers_exist()
        self.boards_data = self._load_boards()
        self.blocks = []  # Ordered list of exam pages/blocks
        self.draft_elements = []  # Ordered elements inside the Question Page Composer
        self.editing_block_index = None  # None when adding new, int index when updating an existing question_page
        self._updating_inspector = False

        self._setup_ui()
        self._populate_boards()
        self._add_default_cover()

    def _load_boards(self):
        path = resource_path(os.path.join("templates", "boards.json"))
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        return {}

    def _setup_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)

        # --- TOP BAR: Exam Board / Subject / Paper Selection ---
        top_group = QGroupBox("1. Exam Board & Cover Sheet Setup")
        top_layout = QHBoxLayout(top_group)

        self.combo_board = QComboBox()
        self.combo_board.currentTextChanged.connect(self._on_board_changed)

        self.combo_subject = QComboBox()
        self.combo_subject.currentTextChanged.connect(self._on_subject_changed)

        self.combo_paper = QComboBox()

        btn_apply_cover = QPushButton("Set / Update Cover Sheet")
        btn_apply_cover.setStyleSheet("background-color: #2b6cb0; color: white; font-weight: bold; padding: 5px 12px;")
        btn_apply_cover.clicked.connect(self._apply_cover_sheet)

        btn_custom_cover = QPushButton("Browse Custom Cover PDF...")
        btn_custom_cover.clicked.connect(self._browse_custom_cover)

        top_layout.addWidget(QLabel("Board:"))
        top_layout.addWidget(self.combo_board)
        top_layout.addWidget(QLabel("Subject:"))
        top_layout.addWidget(self.combo_subject)
        top_layout.addWidget(QLabel("Paper:"))
        top_layout.addWidget(self.combo_paper)
        top_layout.addWidget(btn_apply_cover)
        top_layout.addWidget(btn_custom_cover)
        top_layout.addStretch()

        root_layout.addWidget(top_group)

        # --- MIDDLE SPLITTER: Left (Structure) | Center (Builder Controls) | Right (Live Preview + Layout Tuner) ---
        splitter = QSplitter(Qt.Horizontal)

        # LEFT PANEL: Exam Pages / Questions Outline
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.addWidget(QLabel("<b>2. Exam Structure (Drag to Reorder)</b>"))

        self.block_list = QListWidget()
        self.block_list.setDragDropMode(QListWidget.InternalMove)
        self.block_list.model().rowsMoved.connect(self._sync_order_from_list)
        self.block_list.currentRowChanged.connect(self._on_block_selected)
        self.block_list.itemDoubleClicked.connect(self._load_selected_question_for_edit)
        left_layout.addWidget(self.block_list)

        list_btns = QHBoxLayout()
        btn_up = QPushButton("↑ Up")
        btn_up.clicked.connect(lambda: self._move_block(-1))
        btn_down = QPushButton("↓ Down")
        btn_down.clicked.connect(lambda: self._move_block(1))
        btn_edit_q = QPushButton("Edit Q")
        btn_edit_q.setToolTip("Load selected custom question back into composer")
        btn_edit_q.clicked.connect(self._load_selected_question_for_edit)
        btn_del = QPushButton("Delete")
        btn_del.setStyleSheet("color: #c53030;")
        btn_del.clicked.connect(self._delete_selected_block)

        list_btns.addWidget(btn_up)
        list_btns.addWidget(btn_down)
        list_btns.addWidget(btn_edit_q)
        list_btns.addWidget(btn_del)
        left_layout.addLayout(list_btns)

        self.lbl_total_marks = QLabel("<b>Total Marks: 0</b>")
        left_layout.addWidget(self.lbl_total_marks)

        # CENTER PANEL: Insert PDFs, Screenshots, Lined Pages & Modular Typed Question Composer
        center_widget = QWidget()
        center_layout = QVBoxLayout(center_widget)
        center_layout.addWidget(QLabel("<b>3. Add Content to Exam</b>"))

        # Quick Insert Buttons
        quick_group = QGroupBox("Insert From Past Papers, Screenshots, or Lined Pages")
        quick_layout = QVBoxLayout(quick_group)

        btn_insert_pdf = QPushButton("📄 Insert Page / Crop Question from Existing PDF...")
        btn_insert_pdf.setStyleSheet("padding: 7px; font-weight: bold;")
        btn_insert_pdf.clicked.connect(self._insert_from_pdf)

        img_row = QHBoxLayout()
        btn_insert_img = QPushButton("🖼️ Insert Image Page...")
        btn_insert_img.setStyleSheet("padding: 6px;")
        btn_insert_img.clicked.connect(self._insert_standalone_image)

        btn_paste_img = QPushButton("📋 Paste Screenshot Page (Ctrl+V)")
        btn_paste_img.setStyleSheet("padding: 6px;")
        btn_paste_img.clicked.connect(self._paste_clipboard_as_page)
        img_row.addWidget(btn_insert_img)
        img_row.addWidget(btn_paste_img)

        lined_row = QHBoxLayout()
        btn_add_dotted = QPushButton("📝 Insert Dotted Lined Page")
        btn_add_dotted.clicked.connect(lambda: self._insert_lined_page("dotted"))
        btn_add_solid = QPushButton("📏 Insert Solid Lined Page")
        btn_add_solid.clicked.connect(lambda: self._insert_lined_page("solid"))
        lined_row.addWidget(btn_add_dotted)
        lined_row.addWidget(btn_add_solid)

        quick_layout.addWidget(btn_insert_pdf)
        quick_layout.addLayout(img_row)
        quick_layout.addLayout(lined_row)
        center_layout.addWidget(quick_group)

        # Modular Typed Question Composer (supports Text -> Diagram -> More Text -> Subparts (a), (b), (i)...)
        composer_group = QGroupBox("Build Custom Question Page (Mix Text, Pictures & Subparts)")
        comp_layout = QVBoxLayout(composer_group)

        q_header_row = QHBoxLayout()
        q_header_row.addWidget(QLabel("Question #:"))
        self.edit_q_num = QLineEdit("1")
        self.edit_q_num.setFixedWidth(65)
        q_header_row.addWidget(self.edit_q_num)

        self.chk_show_total = QCheckBox("Show '(Total for Question = X marks)'")
        self.chk_show_total.setChecked(True)
        q_header_row.addWidget(self.chk_show_total)
        q_header_row.addStretch()
        comp_layout.addLayout(q_header_row)

        # Buttons to append elements in any order
        add_el_row = QHBoxLayout()
        btn_add_text_el = QPushButton("+ Text / Info")
        btn_add_text_el.clicked.connect(self._composer_add_text)

        btn_add_img_el = QPushButton("+ Picture / Diagram")
        btn_add_img_el.clicked.connect(self._composer_add_image)

        btn_add_sub_el = QPushButton("+ Subpart (a), (b), (i)...")
        btn_add_sub_el.clicked.connect(self._composer_add_subpart)

        add_el_row.addWidget(btn_add_text_el)
        add_el_row.addWidget(btn_add_img_el)
        add_el_row.addWidget(btn_add_sub_el)
        comp_layout.addLayout(add_el_row)

        comp_layout.addWidget(QLabel("Question Sequence (Double-click to edit, drag to reorder):"))
        self.draft_list = QListWidget()
        self.draft_list.setDragDropMode(QListWidget.InternalMove)
        self.draft_list.model().rowsMoved.connect(self._sync_draft_order)
        self.draft_list.itemDoubleClicked.connect(self._composer_edit_selected)
        comp_layout.addWidget(self.draft_list)

        draft_ctrl_row = QHBoxLayout()
        btn_d_up = QPushButton("↑")
        btn_d_up.setFixedWidth(32)
        btn_d_up.clicked.connect(lambda: self._move_draft_element(-1))
        btn_d_down = QPushButton("↓")
        btn_d_down.setFixedWidth(32)
        btn_d_down.clicked.connect(lambda: self._move_draft_element(1))
        btn_d_edit = QPushButton("Edit Part")
        btn_d_edit.clicked.connect(self._composer_edit_selected)
        btn_d_del = QPushButton("Remove Part")
        btn_d_del.clicked.connect(self._composer_delete_selected)
        btn_d_clear = QPushButton("Clear All")
        btn_d_clear.clicked.connect(self._composer_clear)

        draft_ctrl_row.addWidget(btn_d_up)
        draft_ctrl_row.addWidget(btn_d_down)
        draft_ctrl_row.addWidget(btn_d_edit)
        draft_ctrl_row.addWidget(btn_d_del)
        draft_ctrl_row.addStretch()
        draft_ctrl_row.addWidget(btn_d_clear)
        comp_layout.addLayout(draft_ctrl_row)

        self.btn_commit_question = QPushButton("➕ Add Question Page to Exam")
        self.btn_commit_question.setStyleSheet("background-color: #2f855a; color: white; font-weight: bold; padding: 8px;")
        self.btn_commit_question.clicked.connect(self._commit_question_page)
        comp_layout.addWidget(self.btn_commit_question)

        center_layout.addWidget(composer_group, stretch=1)

        # RIGHT PANEL: Live A4 Page Preview + Live Image/Layout Adjustment Panel
        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.addWidget(QLabel("<b>4. Live Page Preview & Picture Adjustment</b>"))

        self.preview_scroll = QScrollArea()
        self.preview_scroll.setWidgetResizable(True)
        self.preview_image_label = QLabel("Select an item on the left to preview")
        self.preview_image_label.setAlignment(Qt.AlignCenter)
        self.preview_scroll.setWidget(self.preview_image_label)
        right_layout.addWidget(self.preview_scroll, stretch=1)

        # Live Image Adjustment Controls (active whenever selected page contains an image or cropped PDF)
        self.inspector_group = QGroupBox("Adjust Picture / Crop Size & Position on Selected Page")
        insp_form = QFormLayout(self.inspector_group)

        self.combo_target_image = QComboBox()
        self.combo_target_image.currentIndexChanged.connect(self._on_target_image_changed)

        width_row = QHBoxLayout()
        self.slider_width = QSlider(Qt.Horizontal)
        self.slider_width.setRange(10, 100)
        self.slider_width.setValue(60)
        self.slider_width.valueChanged.connect(self._on_inspector_value_changed)

        self.spin_width_pct = QSpinBox()
        self.spin_width_pct.setRange(10, 100)
        self.spin_width_pct.setSuffix("%")
        self.spin_width_pct.setValue(60)
        self.spin_width_pct.valueChanged.connect(self.slider_width.setValue)
        self.slider_width.valueChanged.connect(self.spin_width_pct.setValue)

        width_row.addWidget(self.slider_width)
        width_row.addWidget(self.spin_width_pct)

        pos_row = QHBoxLayout()
        self.combo_align = QComboBox()
        self.combo_align.addItems(["Center", "Left", "Right"])
        self.combo_align.currentTextChanged.connect(self._on_inspector_value_changed)

        self.spin_v_offset = QSpinBox()
        self.spin_v_offset.setRange(-40, 140)
        self.spin_v_offset.setSuffix(" mm")
        self.spin_v_offset.setValue(0)
        self.spin_v_offset.setToolTip("Shift picture down (+) or up (-) on the page")
        self.spin_v_offset.valueChanged.connect(self._on_inspector_value_changed)

        pos_row.addWidget(QLabel("Align:"))
        pos_row.addWidget(self.combo_align)
        pos_row.addWidget(QLabel("Vertical Shift:"))
        pos_row.addWidget(self.spin_v_offset)

        insp_form.addRow("Picture on Page:", self.combo_target_image)
        insp_form.addRow("Page Width:", width_row)
        insp_form.addRow("Placement:", pos_row)
        self.inspector_group.setEnabled(False)
        right_layout.addWidget(self.inspector_group)

        splitter.addWidget(left_widget)
        splitter.addWidget(center_widget)
        splitter.addWidget(right_widget)
        splitter.setSizes([290, 520, 540])

        root_layout.addWidget(splitter, stretch=1)

        # --- BOTTOM BAR: Save/Load Project & Export PDF ---
        bottom_bar = QHBoxLayout()
        btn_save_proj = QPushButton("💾 Save Project (.json)")
        btn_save_proj.clicked.connect(self._save_project)

        btn_load_proj = QPushButton("📂 Open Project (.json)")
        btn_load_proj.clicked.connect(self._load_project)

        btn_export_pdf = QPushButton("🚀 Export Complete Exam to PDF")
        btn_export_pdf.setStyleSheet("background-color: #1a365d; color: white; font-size: 14px; font-weight: bold; padding: 10px 22px;")
        btn_export_pdf.clicked.connect(self._export_pdf)

        bottom_bar.addWidget(btn_save_proj)
        bottom_bar.addWidget(btn_load_proj)
        bottom_bar.addStretch()
        bottom_bar.addWidget(btn_export_pdf)

        root_layout.addLayout(bottom_bar)

        # Keyboard shortcut Ctrl+V to paste clipboard screenshot
        shortcut_paste = QShortcut(QKeySequence("Ctrl+V"), self)
        shortcut_paste.activated.connect(self._handle_ctrl_v)

    # --- BOARD / COVER LOGIC ---
    def _populate_boards(self):
        self.combo_board.clear()
        self.combo_board.addItems(list(self.boards_data.keys()))

    def _on_board_changed(self, board_name):
        self.combo_subject.clear()
        if board_name in self.boards_data:
            self.combo_subject.addItems(list(self.boards_data[board_name].keys()))

    def _on_subject_changed(self, subject_name):
        self.combo_paper.clear()
        board = self.combo_board.currentText()
        if board in self.boards_data and subject_name in self.boards_data[board]:
            self.combo_paper.addItems(list(self.boards_data[board][subject_name].keys()))

    def _get_selected_cover_path(self):
        board = self.combo_board.currentText()
        subj = self.combo_subject.currentText()
        paper = self.combo_paper.currentText()
        return self.boards_data.get(board, {}).get(subj, {}).get(paper, "")

    def _add_default_cover(self):
        path = self._get_selected_cover_path()
        if path:
            resolved_path = resource_path(path)
            self.blocks.insert(0, {
                "type": "cover",
                "label": f"Cover: {self.combo_board.currentText()} - {self.combo_paper.currentText()}",
                "template_path": resolved_path,
            })
            self._refresh_list(select_row=0)

    def _apply_cover_sheet(self):
        path = self._get_selected_cover_path()
        if not path:
            return
        resolved_path = resource_path(path)
        cover_block = {
            "type": "cover",
            "label": f"Cover: {self.combo_board.currentText()} - {self.combo_paper.currentText()}",
            "template_path": resolved_path,
        }
        if self.blocks and self.blocks[0]["type"] == "cover":
            self.blocks[0] = cover_block
        else:
            self.blocks.insert(0, cover_block)
        self._refresh_list(select_row=0)

    def _browse_custom_cover(self):
        file_path, _ = QFileDialog.getOpenFileName(self, "Select Custom Cover PDF", "", "PDF Files (*.pdf)")
        if file_path:
            cover_block = {
                "type": "cover",
                "label": f"Custom Cover: {os.path.basename(file_path)}",
                "template_path": file_path,
            }
            if self.blocks and self.blocks[0]["type"] == "cover":
                self.blocks[0] = cover_block
            else:
                self.blocks.insert(0, cover_block)
            self._refresh_list(select_row=0)

    # --- MODULAR QUESTION COMPOSER ---
    def _refresh_draft_list(self, select_row=None):
        self.draft_list.blockSignals(True)
        self.draft_list.clear()
        for idx, el in enumerate(self.draft_elements):
            etype = el["type"]
            if etype == "text":
                preview = el["text"].replace("\n", " ")[:48]
                summary = f"Text: {preview}"
            elif etype == "image":
                summary = f"Picture: {os.path.basename(el['image_path'])} ({int(el.get('width_pct', 60))}% {el.get('align', 'Center')})"
            elif etype == "subpart":
                lbl = el.get("label", "")
                preview = el.get("text", "").replace("\n", " ")[:36]
                summary = f"Subpart {lbl}: {preview} [{el.get('marks', 0)}m, {el.get('answer_lines', 0)} lines]"
            else:
                summary = etype
            item = QListWidgetItem(f"{idx + 1}. {summary}")
            item.setData(Qt.UserRole, el)
            self.draft_list.addItem(item)
        self.draft_list.blockSignals(False)
        if select_row is not None and 0 <= select_row < self.draft_list.count():
            self.draft_list.setCurrentRow(select_row)

    def _sync_draft_order(self):
        new_els = []
        for i in range(self.draft_list.count()):
            new_els.append(self.draft_list.item(i).data(Qt.UserRole))
        self.draft_elements = new_els
        self._refresh_draft_list(select_row=self.draft_list.currentRow())

    def _move_draft_element(self, delta: int):
        row = self.draft_list.currentRow()
        new_row = row + delta
        if 0 <= row < len(self.draft_elements) and 0 <= new_row < len(self.draft_elements):
            self.draft_elements[row], self.draft_elements[new_row] = self.draft_elements[new_row], self.draft_elements[row]
            self._refresh_draft_list(select_row=new_row)

    def _suggest_next_subpart_label(self) -> str:
        subparts = [el.get("label", "") for el in self.draft_elements if el["type"] == "subpart"]
        if not subparts:
            return "(a)"
        last = subparts[-1].strip()
        if len(last) == 3 and last.startswith("(") and last.endswith(")") and "a" <= last[1] < "z":
            return f"({chr(ord(last[1]) + 1)})"
        roman_map = {"(i)": "(ii)", "(ii)": "(iii)", "(iii)": "(iv)", "(iv)": "(v)"}
        if last in roman_map:
            return roman_map[last]
        return ""

    def _composer_add_text(self):
        dlg = TextElementDialog(parent=self)
        if dlg.exec():
            txt = dlg.editor.toPlainText().strip()
            if txt:
                self.draft_elements.append({"type": "text", "text": txt})
                self._refresh_draft_list(select_row=len(self.draft_elements) - 1)

    def _composer_add_image(self):
        dlg = ImageElementDialog(parent=self)
        if dlg.exec():
            self.draft_elements.append({
                "type": "image",
                "image_path": dlg.image_path,
                "caption": dlg.edit_caption.text().strip(),
                "width_pct": dlg.spin_width.value(),
                "align": dlg.combo_align.currentText(),
                "v_offset_mm": 0,
            })
            self._refresh_draft_list(select_row=len(self.draft_elements) - 1)

    def _composer_add_subpart(self):
        suggested = self._suggest_next_subpart_label()
        dlg = SubpartElementDialog(label=suggested, parent=self)
        if dlg.exec():
            self.draft_elements.append({
                "type": "subpart",
                "label": dlg.edit_label.text().strip(),
                "text": dlg.edit_text.toPlainText().strip(),
                "marks": dlg.spin_marks.value(),
                "answer_lines": dlg.spin_lines.value(),
                "line_style": "dotted",
            })
            self._refresh_draft_list(select_row=len(self.draft_elements) - 1)

    def _composer_edit_selected(self):
        row = self.draft_list.currentRow()
        if row < 0 or row >= len(self.draft_elements):
            return
        el = self.draft_elements[row]
        if el["type"] == "text":
            dlg = TextElementDialog(initial_text=el.get("text", ""), parent=self)
            if dlg.exec():
                el["text"] = dlg.editor.toPlainText().strip()
        elif el["type"] == "image":
            dlg = ImageElementDialog(
                image_path=el.get("image_path", ""),
                caption=el.get("caption", ""),
                width_pct=el.get("width_pct", 60),
                align=el.get("align", "Center"),
                parent=self,
            )
            if dlg.exec():
                el["image_path"] = dlg.image_path
                el["caption"] = dlg.edit_caption.text().strip()
                el["width_pct"] = dlg.spin_width.value()
                el["align"] = dlg.combo_align.currentText()
        elif el["type"] == "subpart":
            dlg = SubpartElementDialog(
                label=el.get("label", ""),
                text=el.get("text", ""),
                marks=el.get("marks", 2),
                lines=el.get("answer_lines", 3),
                parent=self,
            )
            if dlg.exec():
                el["label"] = dlg.edit_label.text().strip()
                el["text"] = dlg.edit_text.toPlainText().strip()
                el["marks"] = dlg.spin_marks.value()
                el["answer_lines"] = dlg.spin_lines.value()
        self._refresh_draft_list(select_row=row)

    def _composer_delete_selected(self):
        row = self.draft_list.currentRow()
        if 0 <= row < len(self.draft_elements):
            self.draft_elements.pop(row)
            self._refresh_draft_list(select_row=min(row, len(self.draft_elements) - 1))

    def _composer_clear(self):
        self.draft_elements = []
        self.editing_block_index = None
        self.btn_commit_question.setText("➕ Add Question Page to Exam")
        self._refresh_draft_list()

    def _commit_question_page(self):
        if not self.draft_elements:
            QMessageBox.warning(self, "Empty Question", "Add at least one text block, picture, or subpart first.")
            return
        q_num = self.edit_q_num.text().strip() or "1"
        total_m = sum(int(el.get("marks", 0)) for el in self.draft_elements if el["type"] == "subpart")

        first_text = next((el.get("text", "") for el in self.draft_elements if el.get("text")), "Custom Question")
        snippet = first_text.replace("\n", " ")[:28]

        block = {
            "type": "question_page",
            "label": f"Q{q_num}: {snippet}... ({total_m}m)",
            "question_num": q_num,
            "elements": copy.deepcopy(self.draft_elements),
            "show_total_marks": self.chk_show_total.isChecked(),
        }

        if self.editing_block_index is not None and 0 <= self.editing_block_index < len(self.blocks):
            self.blocks[self.editing_block_index] = block
            target_row = self.editing_block_index
        else:
            self.blocks.append(block)
            target_row = len(self.blocks) - 1
            if q_num.isdigit():
                self.edit_q_num.setText(str(int(q_num) + 1))

        self._composer_clear()
        self._refresh_list(select_row=target_row)

    def _load_selected_question_for_edit(self):
        row = self.block_list.currentRow()
        if row < 0 or row >= len(self.blocks):
            return
        block = self.blocks[row]
        if block.get("type") != "question_page":
            QMessageBox.information(
                self,
                "Preview Adjustment Available",
                "For images or cropped PDFs, adjust their size and placement directly in the panel under Section 4."
            )
            return
        self.editing_block_index = row
        self.edit_q_num.setText(str(block.get("question_num", "1")))
        self.chk_show_total.setChecked(bool(block.get("show_total_marks", True)))
        self.draft_elements = copy.deepcopy(block.get("elements", []))
        self.btn_commit_question.setText(f"✔ Save Changes to Question {block.get('question_num', '')}")
        self._refresh_draft_list(select_row=0 if self.draft_elements else None)

    # --- OTHER CONTENT BLOCKS (PDF, STANDALONE IMAGE, LINED PAGE) ---
    def _insert_from_pdf(self):
        pdf_path, _ = QFileDialog.getOpenFileName(self, "Open Existing Exam PDF", "", "PDF Files (*.pdf)")
        if not pdf_path:
            return
        dlg = PdfPagePickerDialog(pdf_path, self)
        if dlg.exec() and dlg.result_data:
            res = dlg.result_data
            mode = "Cropped" if res["crop_rect"] else "Full Page"
            marks, ok = QInputDialog.getInt(self, "Question Marks", "Enter marks for this PDF question (0 if none):", 0, 0, 100)
            block = {
                "type": "pdf_page",
                "label": f"PDF ({mode}): {os.path.basename(pdf_path)} [p.{res['page_number'] + 1}]",
                "source_pdf": res["source_pdf"],
                "page_number": res["page_number"],
                "crop_rect": res["crop_rect"],
                "width_pct": 100,
                "align": "Center",
                "v_offset_mm": 0,
                "marks": marks if ok else 0,
            }
            self.blocks.append(block)
            self._refresh_list(select_row=len(self.blocks) - 1)

    def _save_clipboard_image(self):
        clipboard = QApplication.clipboard()
        img = clipboard.image()
        if img.isNull():
            return None
        os.makedirs("temp_assets", exist_ok=True)
        out_path = os.path.join("temp_assets", f"clip_{uuid.uuid4().hex[:8]}.png")
        img.save(out_path, "PNG")
        return out_path

    def _handle_ctrl_v(self):
        clipboard = QApplication.clipboard()
        if not clipboard.image().isNull():
            self._paste_clipboard_as_page()

    def _paste_clipboard_as_page(self):
        img_path = self._save_clipboard_image()
        if not img_path:
            QMessageBox.information(self, "Clipboard Empty", "No screenshot or image found on your clipboard.")
            return
        self._prompt_image_details_and_add(img_path, "Clipboard Screenshot")

    def _insert_standalone_image(self):
        img_path, _ = QFileDialog.getOpenFileName(
            self, "Select Screenshot / Question Image", "", "Images (*.png *.jpg *.jpeg *.bmp)"
        )
        if img_path:
            self._prompt_image_details_and_add(img_path, os.path.basename(img_path))

    def _prompt_image_details_and_add(self, img_path: str, title: str):
        caption, ok1 = QInputDialog.getText(self, "Question Header", "Optional question number/title (e.g. Question 3):", text="")
        marks, ok2 = QInputDialog.getInt(self, "Marks", "Marks for this question (0 if already in screenshot):", 0, 0, 100)
        lines, ok3 = QInputDialog.getInt(self, "Answer Lines", "Add dotted answer lines below image?", 0, 0, 25)
        block = {
            "type": "image_question",
            "label": f"Image: {caption or title}",
            "image_path": img_path,
            "caption": caption if ok1 else "",
            "marks": marks if ok2 else 0,
            "answer_lines": lines if ok3 else 0,
            "width_pct": 65,
            "align": "Center",
            "v_offset_mm": 0,
        }
        self.blocks.append(block)
        self._refresh_list(select_row=len(self.blocks) - 1)

    def _insert_lined_page(self, style="dotted"):
        block = {
            "type": "lined_page",
            "label": f"Lined Page ({style.capitalize()})",
            "header_text": "Additional writing space",
            "line_style": style,
            "marks": 0,
        }
        self.blocks.append(block)
        self._refresh_list(select_row=len(self.blocks) - 1)

    # --- LIVE PREVIEW & PICTURE INSPECTOR ---
    def _populate_inspector_for_block(self, block: dict):
        self._updating_inspector = True
        self.combo_target_image.clear()
        b_type = block.get("type")

        if b_type == "image_question":
            self.combo_target_image.addItem(os.path.basename(block.get("image_path", "Image")), ("root", None))
            self.inspector_group.setEnabled(True)
            self._load_target_metrics(block)
        elif b_type == "pdf_page" and block.get("crop_rect"):
            self.combo_target_image.addItem(f"Cropped PDF (p.{block.get('page_number', 0) + 1})", ("root", None))
            self.inspector_group.setEnabled(True)
            self._load_target_metrics(block)
        elif b_type == "question_page":
            img_indices = [
                (idx, el) for idx, el in enumerate(block.get("elements", [])) if el.get("type") == "image"
            ]
            if img_indices:
                for idx, el in img_indices:
                    self.combo_target_image.addItem(
                        f"Diagram #{idx + 1}: {os.path.basename(el.get('image_path', ''))}",
                        ("element", idx),
                    )
                self.inspector_group.setEnabled(True)
                self._load_target_metrics(img_indices[0][1])
            else:
                self.inspector_group.setEnabled(False)
        else:
            self.inspector_group.setEnabled(False)

        self._updating_inspector = False

    def _load_target_metrics(self, target_dict: dict):
        w_pct = int(target_dict.get("width_pct", 60))
        align = target_dict.get("align", "Center")
        v_off = int(target_dict.get("v_offset_mm", 0))
        self.slider_width.setValue(w_pct)
        self.spin_width_pct.setValue(w_pct)
        self.combo_align.setCurrentText(align)
        self.spin_v_offset.setValue(v_off)

    def _get_active_inspector_target(self):
        row = self.block_list.currentRow()
        if row < 0 or row >= len(self.blocks):
            return None
        block = self.blocks[row]
        data = self.combo_target_image.currentData()
        if not data:
            return None
        mode, idx = data
        if mode == "root":
            return block
        if mode == "element" and block.get("type") == "question_page":
            els = block.get("elements", [])
            if 0 <= idx < len(els):
                return els[idx]
        return None

    def _on_target_image_changed(self):
        if self._updating_inspector:
            return
        target = self._get_active_inspector_target()
        if target:
            self._updating_inspector = True
            self._load_target_metrics(target)
            self._updating_inspector = False

    def _on_inspector_value_changed(self):
        if self._updating_inspector:
            return
        target = self._get_active_inspector_target()
        if not target:
            return
        target["width_pct"] = self.spin_width_pct.value()
        target["align"] = self.combo_align.currentText()
        target["v_offset_mm"] = self.spin_v_offset.value()
        self._render_preview_for_row(self.block_list.currentRow())

    # --- LIST REORDERING & PREVIEW RENDER ---
    def _refresh_list(self, select_row=None):
        self.block_list.blockSignals(True)
        self.block_list.clear()
        total_marks = 0
        for idx, b in enumerate(self.blocks):
            total_marks += get_block_total_marks(b)
            item = QListWidgetItem(f"{idx + 1}. {b.get('label', b['type'])}")
            item.setData(Qt.UserRole, b)
            self.block_list.addItem(item)
        self.block_list.blockSignals(False)

        self.lbl_total_marks.setText(f"<b>Total Marks: {total_marks}</b>")
        if select_row is not None and 0 <= select_row < self.block_list.count():
            self.block_list.setCurrentRow(select_row)
            self._on_block_selected(select_row)

    def _sync_order_from_list(self):
        new_blocks = []
        for i in range(self.block_list.count()):
            new_blocks.append(self.block_list.item(i).data(Qt.UserRole))
        self.blocks = new_blocks
        self._refresh_list(select_row=self.block_list.currentRow())

    def _move_block(self, delta: int):
        row = self.block_list.currentRow()
        new_row = row + delta
        if 0 <= row < len(self.blocks) and 0 <= new_row < len(self.blocks):
            self.blocks[row], self.blocks[new_row] = self.blocks[new_row], self.blocks[row]
            self._refresh_list(select_row=new_row)

    def _delete_selected_block(self):
        row = self.block_list.currentRow()
        if 0 <= row < len(self.blocks):
            self.blocks.pop(row)
            next_row = min(row, len(self.blocks) - 1)
            self._refresh_list(select_row=next_row if next_row >= 0 else None)
            if not self.blocks:
                self.preview_image_label.setText("No pages in exam.")
                self.inspector_group.setEnabled(False)

    def _on_block_selected(self, row: int):
        if row < 0 or row >= len(self.blocks):
            self.inspector_group.setEnabled(False)
            return
        block = self.blocks[row]
        self._populate_inspector_for_block(block)
        self._render_preview_for_row(row)

    def _render_preview_for_row(self, row: int):
        if row < 0 or row >= len(self.blocks):
            return
        block = self.blocks[row]
        try:
            doc = build_block_doc(block)
            if len(doc) > 0:
                page = doc[0]
                pix = page.get_pixmap(matrix=fitz.Matrix(0.85, 0.85))
                img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
                self.preview_image_label.setPixmap(QPixmap.fromImage(img))
            doc.close()
        except Exception as e:
            self.preview_image_label.setText(f"Preview error: {e}")

    # --- SAVE / LOAD / EXPORT ---
    def _save_project(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save Exam Project", "projects/MockExam.json", "JSON Project (*.json)")
        if path:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self.blocks, f, indent=2)
            QMessageBox.information(self, "Saved", "Mock Exam project saved successfully.")

    def _load_project(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open Exam Project", "projects", "JSON Project (*.json)")
        if path:
            with open(path, "r", encoding="utf-8") as f:
                self.blocks = json.load(f)
            self._refresh_list(select_row=0 if self.blocks else None)

    def _export_pdf(self):
        if not self.blocks:
            QMessageBox.warning(self, "Empty Mock Exam", "Add a cover sheet or questions before exporting.")
            return
        out_path, _ = QFileDialog.getSaveFileName(self, "Export Final Exam PDF", "Compiled_MockExam.pdf", "PDF Files (*.pdf)")
        if not out_path:
            return
        try:
            compile_exam(self.blocks, out_path)
            QMessageBox.information(self, "Export Complete", f"Mock Exam PDF created successfully:\n{out_path}")
            if sys.platform == "win32":
                os.startfile(out_path)
        except Exception as e:
            QMessageBox.critical(self, "Export Error", f"Failed to compile PDF:\n{e}")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setOrganizationName("MockExamMaker")
    app.setApplicationName("MockExamMaker")

    EULA_text, current_EULA_version = get_EULA_text_and_version()
    settings = QSettings()
    accepted_version = settings.value("EULA/accepted_version", "", type=str)

    if accepted_version != current_EULA_version:
        EULA_dlg = EULADialog(EULA_text=EULA_text)
        if EULA_dlg.exec() != QDialog.Accepted:
            sys.exit(0)
        settings.setValue("EULA/accepted_version", current_EULA_version)
    
    is_up_to_date, latest_tag, release_url = check_latest_github_release()
    if not is_up_to_date:
        update_dlg = MandatoryUpdateDialog(APP_VERSION, latest_tag, release_url)
        update_dlg.exec()
        sys.exit(0)

    window = ExamBuilderWindow()
    window.show()
    sys.exit(app.exec())
