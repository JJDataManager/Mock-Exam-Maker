import sys
import os
import json
import uuid
import copy
import hashlib
import urllib.request
import urllib.error
import pymupdf

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QComboBox, QPushButton, QListWidget, QListWidgetItem,
    QFileDialog, QTextEdit, QLineEdit, QSpinBox, QGroupBox,
    QFormLayout, QMessageBox, QScrollArea, QSplitter, QInputDialog,
    QSlider, QDialog, QDialogButtonBox, QCheckBox, QPlainTextEdit,
    QAbstractSpinBox, QTabWidget,
)
from PySide6.QtGui import QPixmap, QImage, QKeySequence, QShortcut, QDesktopServices, QIcon, QPalette
from PySide6.QtCore import Qt, QSettings, QUrl, QTimer, QStandardPaths, QThread, Signal

from pdf_compiler import (
    build_block_doc,
    compile_exam,
    create_cover_logo_config,
    get_block_page_count,
    get_block_total_marks,
    get_pdf_form_fields,
    hydrate_portable_blocks,
    serialize_portable_blocks,
    validate_exam_blocks,
)
from pdf_picker_dialog import PdfPagePickerDialog


def resource_path(relative_path: str) -> str:
    """Resolve path for both normal Python execution and PyInstaller bundles."""
    base_path = getattr(sys, "_MEIPASS", os.path.abspath("."))
    return os.path.join(base_path, relative_path)


def get_temp_assets_dir() -> str:
    """Return a writable directory for temporary clipboard and unpacked project assets."""
    base = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)
    path = os.path.join(base, "temp_assets") if base else os.path.abspath("temp_assets")
    os.makedirs(path, exist_ok=True)
    return path


def get_default_projects_dir() -> str:
    """Return a writable default directory for saved exam project files."""
    docs = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
    path = os.path.join(docs, "MockExamMaker Projects") if docs else os.path.abspath("projects")
    os.makedirs(path, exist_ok=True)
    return path


def _format_field_label(field_name: str) -> str:
    """Format raw PDF form field names into readable labels for the UI."""
    cleaned = field_name.replace("_", " ").replace("-", " / ").strip()
    return " ".join(word.capitalize() for word in cleaned.split()) if cleaned else field_name


def apply_app_theme(theme_name: str) -> None:
    """Applies System, Light, or Dark color scheme via Qt 6 styleHints."""
    app = QApplication.instance()
    if app is None:
        return
    hints = app.styleHints()
    if hasattr(hints, "setColorScheme"):
        norm = str(theme_name or "System").strip().lower()
        if norm == "light":
            hints.setColorScheme(Qt.ColorScheme.Light)
        elif norm == "dark":
            hints.setColorScheme(Qt.ColorScheme.Dark)
        else:
            hints.setColorScheme(Qt.ColorScheme.Unknown)


def is_dark_theme_active(theme_pref: str = "System") -> bool:
    """Returns True if the application is currently rendering in Dark Mode."""
    norm = str(theme_pref or "System").strip().lower()
    if norm == "dark":
        return True
    if norm == "light":
        return False
    app = QApplication.instance()
    if app is None:
        return False
    hints = app.styleHints()
    if hasattr(hints, "colorScheme"):
        scheme = hints.colorScheme()
        if scheme == Qt.ColorScheme.Dark:
            return True
        if scheme == Qt.ColorScheme.Light:
            return False
    return app.palette().color(QPalette.Window).lightness() < 128


APP_VERSION = "v2.1.0"
GITHUB_OWNER = "JJDataManager"
GITHUB_REPO = "Mock-Exam-Maker"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"

OTHER_SUBJECT_LABEL = "Other Exam (Blank / Custom)"
OTHER_PAPER_LABEL = "Blank / Custom Paper"

LEGACY_BOARD_ALIASES: dict[str, str] = {
    "AQA": "AQA (GCSE)",
    "Cambridge": "Cambridge (IGCSE)",
    "Pearson Edexcel": "Pearson Edexcel (IGCSE)",
}


def normalize_board_name(board: str) -> str:
    """Maps legacy v2.0.0 board names (e.g. 'AQA', 'Cambridge', 'Pearson Edexcel') to current board keys."""
    return LEGACY_BOARD_ALIASES.get(board, board)


BOARD_COVER_FILES = {
    "AQA (GCSE)": os.path.join("templates", "covers", "AQA Cover_2.pdf"),
    "Cambridge (IGCSE)": os.path.join("templates", "covers", "Cambridge Cover_2.pdf"),
    "Cambridge (AS-Level)": os.path.join("templates", "covers", "Cambridge AS-Level Cover_2.pdf"),
    "Pearson Edexcel (IGCSE)": os.path.join("templates", "covers", "Pearson Edexcel Cover_2.pdf"),
}

_CAMBRIDGE_COVER_FIELDS = [
    "exam_subject_name",
    "exam_paper",
    "mock_exam_text",
    "exam_code",
    "exam_length",
    "where_to_answer_paper_or_lined",
    "materials_needed",
    "instructions",
    "information",
    "number_of_pages",
]

BOARD_FIELDS: dict[str, list[str]] = {
    "AQA (GCSE)": [
        "exam_subject_name",
        "exam_tier_higher_or_foundation",
        "exam_tier_paper-number_name",
        "date",
        "morning_or_afternoon_test",
        "time_allowed",
        "materials",
        "instructions",
        "information",
        "exam_code",
        "question_numbers",
        "question_marks",
        "total_question_marks",
    ],
    "Cambridge (IGCSE)": list(_CAMBRIDGE_COVER_FIELDS),
    "Cambridge (AS-Level)": list(_CAMBRIDGE_COVER_FIELDS),
    "Pearson Edexcel (IGCSE)": [
        "date",
        "subject_name",
        "exam_unit_code",
        "paper_number_code",
        "full_exam_code",
        "equipment",
        "instructions",
        "information",
        "advice",
        "morning_or_afternoon_and_exam_time",
    ],
}

MULTILINE_COVER_FIELDS = {
    "instructions",
    "information",
    "advice",
    "equipment",
    "materials",
    "materials_needed",
    "where_to_answer_paper_or_lined",
}

# Suggested fallback values for fields when a known exam is selected (or when user clicks "Fill Suggestions")
FIELD_SUGGESTIONS: dict[str, str] = {
    "time_allowed": "Time allowed: 1 hour 30 minutes",
    "exam_length": "1 hour 30 minutes",
    "duration": "1 hour 30 minutes",
    "materials": "Black ink or black ball-point pen, ruler, pencil, eraser",
    "materials_needed": "Black ink or black ball-point pen, ruler, pencil, eraser",
    "equipment": "Black ink or black ball-point pen, ruler, pencil, eraser",
    "instructions": (
        "Write your name, centre number and candidate number in the boxes provided. "
        "Answer all questions in the spaces provided."
    ),
}


def _normalize_version(ver: str) -> tuple[int, ...]:
    cleaned = ver.strip().lstrip("vV")
    parts = []
    for chunk in cleaned.split("."):
        digits = "".join(ch for ch in chunk if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def check_latest_github_release(timeout_sec: float = 4.0) -> tuple[bool, str, str]:
    """
    Checks GitHub Releases for a newer version.
    Returns (has_update, latest_tag, download_url).
    If offline, unreachable, or already up-to-date, returns (False, ..., ...).
    """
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
            return False, "", html_url

        has_update = _normalize_version(latest_tag) > _normalize_version(APP_VERSION)
        return has_update, latest_tag, html_url
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return False, "", RELEASES_PAGE_URL


class UpdateCheckWorker(QThread):
    """Non-blocking background worker to check GitHub for a newer release."""

    update_found = Signal(str, str)

    def run(self):
        has_update, latest_tag, download_url = check_latest_github_release()
        if has_update and latest_tag:
            self.update_found.emit(latest_tag, download_url)


class UpdateAvailableDialog(QDialog):
    """Optional, non-blocking update notification encouraging users to download a newer release."""

    def __init__(self, current_ver: str, latest_ver: str, download_url: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Update Available")
        self.setModal(True)
        self.resize(480, 220)
        self.download_url = download_url

        layout = QVBoxLayout(self)

        message = (
            "<b>A newer version of Mock Exam Maker is available!</b><br><br>"
            f"Installed version: <b>{current_ver}</b><br>"
            f"Latest release: <b>{latest_ver}</b><br><br>"
            "Updating is optional. To update, download the latest release from GitHub "
            "and replace your existing executable whenever convenient."
        )
        lbl = QLabel(message)
        lbl.setWordWrap(True)
        layout.addWidget(lbl)

        btn_row = QHBoxLayout()
        btn_download = QPushButton("Download Latest Update")
        btn_download.setStyleSheet("background-color: #2b6cb0; color: white; font-weight: bold; padding: 8px 14px;")
        btn_download.clicked.connect(self._open_download_page)
        btn_row.addWidget(btn_download)

        btn_row.addStretch()

        btn_continue = QPushButton("Continue Without Updating")
        btn_continue.clicked.connect(self.accept)
        btn_row.addWidget(btn_continue)

        layout.addLayout(btn_row)

    def _open_download_page(self):
        QDesktopServices.openUrl(QUrl(self.download_url))


EULA_RELEASE_PREFIX = "v1"


def _read_bundled_text(filename: str, empty_fallback: str) -> str:
    path = resource_path(filename)
    if os.path.exists(path):
        for enc in ("utf-8-sig", "utf-8", "cp1252"):
            try:
                with open(path, "r", encoding=enc) as f:
                    text = f.read().strip()
                return text if text else empty_fallback
            except UnicodeDecodeError:
                continue
            except OSError:
                break
    return f"{filename} not found at:\n{path}"


def get_EULA_text_and_version() -> tuple[str, str]:
    text = _read_bundled_text("EULA.txt", "Licensing notices file is empty.")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
    version = f"{EULA_RELEASE_PREFIX}:{digest}"
    return text, version


class LicenseDialog(QDialog):
    """Displays project licensing summary along with AGPL-3.0 and third-party library licenses."""

    def __init__(self, EULA_text: str | None = None, require_acceptance: bool = True, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Licensing & Third-Party Notices")
        self.resize(680, 500)
        self.setModal(True)

        summary_text = EULA_text if EULA_text is not None else _read_bundled_text(
            "EULA.txt", "Licensing notices file is empty."
        )
        agpl_text = _read_bundled_text("LICENSE.txt", "LICENSE.txt is empty.")
        third_party_text = _read_bundled_text("THIRD_PARTY_LICENSES.txt", "THIRD_PARTY_LICENSES.txt is empty.")

        layout = QVBoxLayout(self)
        if require_acceptance:
            header_lbl = QLabel(
                "<b>Please read and acknowledge the licensing notices below to continue.</b><br>"
                "The full GNU AGPL-3.0 license and third-party library licenses are included in the tabs below."
            )
        else:
            header_lbl = QLabel(
                f"<b>Mock Exam Maker ({APP_VERSION}) — Licensing & Third-Party Notices</b>"
            )
        header_lbl.setWordWrap(True)
        layout.addWidget(header_lbl)

        tabs = QTabWidget()

        viewer_summary = QTextEdit()
        viewer_summary.setReadOnly(True)
        viewer_summary.setPlainText(summary_text)
        tabs.addTab(viewer_summary, "Summary & Notices")

        viewer_agpl = QTextEdit()
        viewer_agpl.setReadOnly(True)
        viewer_agpl.setPlainText(agpl_text)
        tabs.addTab(viewer_agpl, "AGPL-3.0 License")

        viewer_tp = QTextEdit()
        viewer_tp.setReadOnly(True)
        viewer_tp.setPlainText(third_party_text)
        tabs.addTab(viewer_tp, "Third-Party Licenses")

        layout.addWidget(tabs, stretch=1)

        if require_acceptance:
            self.chk_agree = QCheckBox(
                "I have read and acknowledge the licensing terms and notices for Mock Exam Maker"
            )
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
        else:
            btns = QDialogButtonBox(QDialogButtonBox.Close)
            btns.rejected.connect(self.accept)
            layout.addWidget(btns)

    def _on_toggled(self, checked: bool):
        self.btn_accept.setEnabled(checked)


class CoverFieldsDialog(QDialog):
    """Popup allowing users to review, edit, clear, or accept auto-filled/suggested cover fields."""

    def __init__(
        self,
        title: str,
        field_names: list[str],
        initial_values: dict[str, str],
        suggested_values: dict[str, str],
        is_blank_exam: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(650, 560)
        self.field_names = field_names
        self.suggested_values = suggested_values
        self.editors: dict[str, QLineEdit | QTextEdit] = {}

        layout = QVBoxLayout(self)

        if is_blank_exam:
            info_text = (
                "<b>Blank / Custom Exam Selected:</b> Fields start blank so you can enter custom details "
                "for an unknown exam or leave fields empty as-is."
            )
        else:
            info_text = (
                "<b>Cover Sheet Fields:</b> Paper-specific defaults and guidance have been pre-filled where matched. "
                "Edit any field below or click OK to keep as-is."
            )
        lbl_info = QLabel(info_text)
        lbl_info.setWordWrap(True)
        layout.addWidget(lbl_info)

        if field_names:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            form_container = QWidget()
            form = QFormLayout(form_container)

            for fname in field_names:
                val = str(initial_values.get(fname, "") or "")
                sugg = str(suggested_values.get(fname, "") or "")
                if fname.strip().lower() in MULTILINE_COVER_FIELDS:
                    editor: QLineEdit | QTextEdit = QTextEdit()
                    editor.setPlainText(val)
                    editor.setMaximumHeight(90)
                    if sugg:
                        editor.setPlaceholderText(f"Suggested: {sugg}")
                else:
                    editor = QLineEdit(val)
                    if sugg:
                        editor.setPlaceholderText(f"Suggested: {sugg}")
                lbl = QLabel(_format_field_label(fname))
                lbl.setToolTip(f"PDF form field: {fname}")
                form.addRow(lbl, editor)
                self.editors[fname] = editor

            scroll.setWidget(form_container)
            layout.addWidget(scroll, stretch=1)
        else:
            empty_lbl = QLabel(
                "No fillable form fields were found in this cover PDF template.\n"
                "The cover PDF will still be included as-is."
            )
            empty_lbl.setWordWrap(True)
            layout.addWidget(empty_lbl, stretch=1)

        util_row = QHBoxLayout()
        if field_names:
            btn_suggest = QPushButton("Fill Suggestions")
            btn_suggest.clicked.connect(self._apply_suggestions)

            btn_clear = QPushButton("Clear All Fields")
            btn_clear.clicked.connect(self._clear_all)

            util_row.addWidget(btn_suggest)
            util_row.addWidget(btn_clear)
        util_row.addStretch()
        layout.addLayout(util_row)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _set_editor_text(self, editor: QLineEdit | QTextEdit, text: str):
        if isinstance(editor, QTextEdit):
            editor.setPlainText(text)
        else:
            editor.setText(text)

    def _get_editor_text(self, editor: QLineEdit | QTextEdit) -> str:
        if isinstance(editor, QTextEdit):
            return editor.toPlainText()
        return editor.text()

    def _apply_suggestions(self):
        for fname, editor in self.editors.items():
            if fname in self.suggested_values and self.suggested_values[fname]:
                self._set_editor_text(editor, str(self.suggested_values[fname]))

    def _clear_all(self):
        for editor in self.editors.values():
            self._set_editor_text(editor, "")

    def get_values(self) -> dict[str, str]:
        return {fname: self._get_editor_text(editor) for fname, editor in self.editors.items()}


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
    def __init__(self, label="(a)", text="", marks=2, lines=3, line_style="dotted", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Question Subpart (e.g. (a), (b), (i), (ii))")
        self.resize(500, 340)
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

        self.combo_line_style = QComboBox()
        self.combo_line_style.addItems(["Dotted", "Solid"])
        self.combo_line_style.setCurrentText("Solid" if str(line_style).lower() == "solid" else "Dotted")

        form.addRow("Subpart Label:", self.edit_label)
        form.addRow("Subpart Prompt:", self.edit_text)
        form.addRow("Marks:", self.spin_marks)
        form.addRow("Answer Lines:", self.spin_lines)
        form.addRow("Line Style:", self.combo_line_style)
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
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Diagram / Picture", "", "Images (*.png *.jpg *.jpeg *.bmp)"
        )
        if path:
            self.image_path = path
            self.lbl_file.setText(os.path.basename(path))

    def _paste(self):
        img = QApplication.clipboard().image()
        if img.isNull():
            QMessageBox.information(self, "Clipboard Empty", "No image found on clipboard.")
            return
        out_path = os.path.join(get_temp_assets_dir(), f"clip_{uuid.uuid4().hex[:8]}.png")
        img.save(out_path, "PNG")
        self.image_path = out_path
        self.lbl_file.setText(os.path.basename(out_path))

    def _validate_accept(self):
        if not self.image_path:
            QMessageBox.warning(self, "Missing Image", "Please select or paste an image first.")
            return
        self.accept()


class ImagePageDetailsDialog(QDialog):
    """Single dialog for standalone image / screenshot page details."""

    def __init__(self, title: str, caption="", marks=0, lines=0, line_style="dotted", parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Image Page Settings — {title}")
        self.resize(420, 210)
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.edit_caption = QLineEdit(caption)
        self.edit_caption.setPlaceholderText("Optional question number/title (e.g. Question 3)")

        self.spin_marks = QSpinBox()
        self.spin_marks.setRange(0, 100)
        self.spin_marks.setValue(int(marks))

        self.spin_lines = QSpinBox()
        self.spin_lines.setRange(0, 25)
        self.spin_lines.setValue(int(lines))

        self.combo_line_style = QComboBox()
        self.combo_line_style.addItems(["Dotted", "Solid"])
        self.combo_line_style.setCurrentText("Solid" if str(line_style).lower() == "solid" else "Dotted")

        form.addRow("Question Header:", self.edit_caption)
        form.addRow("Marks (0 if shown in image):", self.spin_marks)
        form.addRow("Answer Lines Below Image:", self.spin_lines)
        form.addRow("Line Style:", self.combo_line_style)
        layout.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)


class LinedPageDialog(QDialog):
    """Dialog to edit a lined writing page's header text and line style."""

    def __init__(self, header_text="Additional writing space", line_style="dotted", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Edit Lined Page")
        self.resize(400, 150)
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.edit_header = QLineEdit(header_text)
        self.combo_style = QComboBox()
        self.combo_style.addItems(["Dotted", "Solid"])
        self.combo_style.setCurrentText("Solid" if str(line_style).lower() == "solid" else "Dotted")

        form.addRow("Page Header:", self.edit_header)
        form.addRow("Line Style:", self.combo_style)
        layout.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)


class BlankPageDialog(QDialog):
    """Dialog to customize an intentional blank page's centered notice."""

    def __init__(self, label_text="BLANK PAGE", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Edit Blank Page")
        self.resize(380, 130)
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.edit_label = QLineEdit(label_text)
        self.edit_label.setPlaceholderText("e.g. BLANK PAGE (or leave completely empty)")
        form.addRow("Centered Text:", self.edit_label)
        layout.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)


class ExamBuilderWindow(QMainWindow):
    MAX_UNDO_STEPS = 40

    def __init__(self):
        super().__init__()
        self.resize(1380, 880)

        self.boards_data = self._load_boards()
        self.blocks: list[dict] = []
        self.draft_elements: list[dict] = []
        self.editing_block_ref: dict | None = None
        self._updating_inspector = False

        self._preview_mode = "block"  # "block" or "draft"
        self._preview_page_idx = 0
        self._preview_page_count = 0
        self._preview_fit_mode = True
        self._preview_zoom = 1.0

        self._undo_stack: list[list[dict]] = []
        self._redo_stack: list[list[dict]] = []
        self._inspector_undo_armed = True
        self._dirty = False
        self._current_project_path = ""
        self._theme_pref = QSettings().value("UI/theme", "System", type=str) or "System"

        self._preview_debounce = QTimer(self)
        self._preview_debounce.setSingleShot(True)
        self._preview_debounce.setInterval(50)
        self._preview_debounce.timeout.connect(self._render_current_preview)

        self._resize_preview_timer = QTimer(self)
        self._resize_preview_timer.setSingleShot(True)
        self._resize_preview_timer.setInterval(80)
        self._resize_preview_timer.timeout.connect(self._on_preview_viewport_resized)

        self._setup_ui()
        self._apply_theme_styles()
        self._populate_boards()
        self._add_default_cover()
        self._dirty = False
        self._update_window_title()
        self._update_undo_buttons()
        self._update_cover_status()

        app = QApplication.instance()
        if app is not None and hasattr(app.styleHints(), "colorSchemeChanged"):
            app.styleHints().colorSchemeChanged.connect(lambda *_: self._apply_theme_styles())

        self._update_worker: UpdateCheckWorker | None = None

    def start_background_update_check(self):
        """Checks GitHub in the background and shows an optional popup only if a newer release exists."""
        self._update_worker = UpdateCheckWorker(self)
        self._update_worker.update_found.connect(self._on_update_found)
        self._update_worker.start()

    def _on_update_found(self, latest_tag: str, download_url: str):
        dlg = UpdateAvailableDialog(APP_VERSION, latest_tag, download_url, parent=self)
        dlg.exec()

    def _show_licenses_dialog(self):
        dlg = LicenseDialog(require_acceptance=False, parent=self)
        dlg.exec()

    # --- THEME & WINDOW STATE ---
    def _on_theme_changed(self, theme_name: str):
        self._theme_pref = theme_name
        QSettings().setValue("UI/theme", theme_name)
        apply_app_theme(theme_name)
        self._apply_theme_styles()

    def _apply_theme_styles(self):
        dark = is_dark_theme_active(self._theme_pref)
        if dark:
            self.preview_scroll.setStyleSheet("QScrollArea { background-color: #22252a; border: 1px solid #3a3f47; }")
            self.preview_image_label.setStyleSheet("background-color: transparent; border: none; padding: 10px;")
            self.btn_del.setStyleSheet("color: #fc8181; font-weight: bold;")
            self.lbl_draft_banner.setStyleSheet(
                "background-color: #2c5282; color: #ebf8ff; padding: 4px 8px; border-radius: 3px; font-weight: bold;"
            )
        else:
            self.preview_scroll.setStyleSheet("QScrollArea { background-color: #d8dce2; border: 1px solid #b8bec8; }")
            self.preview_image_label.setStyleSheet("background-color: transparent; border: none; padding: 10px;")
            self.btn_del.setStyleSheet("color: #c53030; font-weight: bold;")
            self.lbl_draft_banner.setStyleSheet(
                "background-color: #ebf8ff; color: #1a365d; padding: 4px 8px; border: 1px solid #90cdf4; "
                "border-radius: 3px; font-weight: bold;"
            )
        self._update_cover_status()

    def _update_window_title(self):
        proj_name = os.path.basename(self._current_project_path) if self._current_project_path else "Untitled Exam"
        dirty_mark = "*" if self._dirty else ""
        self.setWindowTitle(f"Mock Exam Maker {APP_VERSION} — {proj_name}{dirty_mark}")

    def _mark_dirty(self, dirty: bool = True):
        self._dirty = dirty
        self._update_window_title()

    def _confirm_discard_unsaved(self, action_label: str = "closing") -> bool:
        if not self._dirty:
            return True
        resp = QMessageBox.question(
            self,
            "Unsaved Changes",
            f"You have unsaved changes. Would you like to save your project before {action_label}?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Save,
        )
        if resp == QMessageBox.Cancel:
            return False
        if resp == QMessageBox.Save:
            return self._save_project()
        return True

    def closeEvent(self, event):
        if not self._confirm_discard_unsaved("closing"):
            event.ignore()
            return
        if self._update_worker is not None and self._update_worker.isRunning():
            self._update_worker.quit()
            self._update_worker.wait(500)
        super().closeEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._preview_fit_mode:
            self._resize_preview_timer.start()

    # --- UNDO / REDO ---
    def _push_undo_state(self):
        self._undo_stack.append(copy.deepcopy(self.blocks))
        if len(self._undo_stack) > self.MAX_UNDO_STEPS:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._mark_dirty(True)
        self._update_undo_buttons()

    def _update_undo_buttons(self):
        self.btn_undo.setEnabled(bool(self._undo_stack))
        self.btn_redo.setEnabled(bool(self._redo_stack))

    def _undo(self):
        if not self._undo_stack:
            return
        self._redo_stack.append(copy.deepcopy(self.blocks))
        self.blocks = self._undo_stack.pop()
        self._composer_clear(switch_preview=False)
        self._preview_mode = "block"
        self._mark_dirty(True)
        self._update_undo_buttons()
        row = min(max(0, self.block_list.currentRow()), len(self.blocks) - 1) if self.blocks else None
        self._refresh_list(select_row=row)

    def _redo(self):
        if not self._redo_stack:
            return
        self._undo_stack.append(copy.deepcopy(self.blocks))
        self.blocks = self._redo_stack.pop()
        self._composer_clear(switch_preview=False)
        self._preview_mode = "block"
        self._mark_dirty(True)
        self._update_undo_buttons()
        row = min(max(0, self.block_list.currentRow()), len(self.blocks) - 1) if self.blocks else None
        self._refresh_list(select_row=row)

    def _handle_ctrl_z(self):
        focused = QApplication.focusWidget()
        if isinstance(focused, (QLineEdit, QTextEdit, QPlainTextEdit)):
            focused.undo()
            return
        self._undo()

    def _handle_ctrl_y(self):
        focused = QApplication.focusWidget()
        if isinstance(focused, (QLineEdit, QTextEdit, QPlainTextEdit)):
            focused.redo()
            return
        self._redo()

    # --- BOARDS LOADING ---
    def _load_boards(self) -> dict:
        data: dict = {}
        candidate_paths = [
            resource_path(os.path.join("templates", "boards.json")),
            resource_path("boards.json"),
        ]
        for path in candidate_paths:
            if os.path.exists(path):
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                        if isinstance(loaded, dict):
                            data = loaded
                            break
                except (OSError, ValueError):
                    pass

        for board, default_cover in BOARD_COVER_FILES.items():
            if board not in data or not isinstance(data[board], dict):
                data[board] = {
                    "cover_pdf": default_cover,
                    "default_suggestions": {},
                    "subjects": {},
                }
            data[board].setdefault("cover_pdf", default_cover)
            data[board].setdefault("default_suggestions", {})
            if not isinstance(data[board].get("subjects"), dict):
                data[board]["subjects"] = {}

            if OTHER_SUBJECT_LABEL not in data[board]["subjects"]:
                data[board]["subjects"][OTHER_SUBJECT_LABEL] = {
                    OTHER_PAPER_LABEL: {
                        "blank": True,
                        "cover_pdf": data[board]["cover_pdf"],
                        "fields": {},
                    }
                }

        return data

    def _get_board_field_names(self, board: str, pdf_path: str = "", custom_only: bool = False) -> list[str]:
        """Return fields for the board (plus any extra PDF widgets), or only actual PDF widgets for custom covers."""
        if custom_only:
            return get_pdf_form_fields(pdf_path) if (pdf_path and os.path.exists(pdf_path)) else []

        board = normalize_board_name(board)
        board_list = list(BOARD_FIELDS.get(board, []))
        seen = set(board_list)
        if pdf_path and os.path.exists(pdf_path):
            for pdf_fname in get_pdf_form_fields(pdf_path):
                if pdf_fname not in seen:
                    board_list.append(pdf_fname)
                    seen.add(pdf_fname)
        return board_list

    def _get_paper_entry_data(self, board: str, subject: str, paper: str) -> tuple[dict[str, str], dict[str, str], str]:
        """Extract saved paper fields, paper-level suggestions, and optional cover_pdf override from boards.json."""
        subjects_dict = self._get_board_subjects_dict(board)
        papers_obj = subjects_dict.get(subject, {})
        entry = papers_obj.get(paper, {}) if isinstance(papers_obj, dict) else {}

        saved_fields: dict[str, str] = {}
        paper_suggestions: dict[str, str] = {}
        cover_override = ""

        if isinstance(entry, dict):
            raw_fields = entry.get("fields", {})
            if isinstance(raw_fields, dict):
                for k, v in raw_fields.items():
                    if v is not None:
                        saved_fields[str(k)] = str(v)

            raw_sugg = entry.get("suggestions", {})
            if isinstance(raw_sugg, dict):
                for k, v in raw_sugg.items():
                    if v is not None:
                        paper_suggestions[str(k)] = str(v)

            cover_override = str(entry.get("cover_pdf", "") or "")

        return saved_fields, paper_suggestions, cover_override

    def _resolve_cover_path(self, board: str, raw_path: str = "") -> str:
        board = normalize_board_name(board)
        if raw_path:
            resolved = resource_path(raw_path)
            if os.path.exists(resolved):
                return resolved
        fallback_rel = BOARD_COVER_FILES.get(board, "")
        return resource_path(fallback_rel) if fallback_rel else ""

    def _is_blank_exam_selection(self, subject: str, paper: str) -> bool:
        return subject == OTHER_SUBJECT_LABEL or paper == OTHER_PAPER_LABEL

    def _build_autofill_and_suggestions(
        self,
        board: str,
        subject: str,
        paper: str,
        field_names: list[str],
    ) -> tuple[dict[str, str], dict[str, str]]:
        """
        Returns (initial_values, suggested_values) for the selected board's fields.
        For a blank/custom exam selection, initial_values start empty so the user enters custom values.
        """
        is_blank = self._is_blank_exam_selection(subject, paper)
        board_obj = self.boards_data.get(board, {})
        board_defaults = board_obj.get("default_suggestions", {}) if isinstance(board_obj, dict) else {}
        saved_fields, paper_suggestions, _ = self._get_paper_entry_data(board, subject, paper)

        known_candidates: dict[str, str] = {}
        if not is_blank:
            known_candidates["board"] = board
            known_candidates["exam_board"] = board
            known_candidates["subject"] = subject
            known_candidates["exam_subject_name"] = subject
            known_candidates["subject_name"] = subject
            known_candidates["paper"] = paper
            known_candidates["paper_title"] = paper
            known_candidates["exam_paper"] = paper
            known_candidates["exam_tier_paper-number_name"] = paper
            for k, v in saved_fields.items():
                known_candidates[k] = str(v)

        suggestion_candidates: dict[str, str] = {}
        if not is_blank:
            suggestion_candidates.update(known_candidates)
            if isinstance(board_defaults, dict):
                for k, v in board_defaults.items():
                    if v is not None:
                        suggestion_candidates.setdefault(str(k), str(v))
            for k, v in paper_suggestions.items():
                suggestion_candidates[k] = str(v)
            for k, v in FIELD_SUGGESTIONS.items():
                suggestion_candidates.setdefault(k, str(v))

        initial_values: dict[str, str] = {}
        suggested_values: dict[str, str] = {}

        for fname in field_names:
            norm = fname.strip().lower()
            if is_blank:
                initial_values[fname] = ""
                suggested_values[fname] = ""
                continue

            matched_init = ""
            if fname in known_candidates:
                matched_init = known_candidates[fname]
            elif norm in known_candidates:
                matched_init = known_candidates[norm]
            elif norm in ("subject", "subject_name", "exam_subject_name"):
                matched_init = subject
            elif norm in ("paper", "paper_name", "paper_title", "component", "exam_paper"):
                matched_init = paper
            elif norm in ("board", "exam_board", "awarding_body"):
                matched_init = board

            initial_values[fname] = matched_init

            matched_sugg = matched_init
            if fname in suggestion_candidates:
                matched_sugg = suggestion_candidates[fname]
            elif norm in suggestion_candidates:
                matched_sugg = suggestion_candidates[norm]
            suggested_values[fname] = matched_sugg

        return initial_values, suggested_values

    # --- UI SETUP ---
    def _setup_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)

        # --- TOP BAR: Exam Board / Subject / Paper Selection ---
        top_group = QGroupBox("1. Exam Board & Cover Sheet Setup")
        top_vbox = QVBoxLayout(top_group)
        top_row1 = QHBoxLayout()
        top_row2 = QHBoxLayout()

        self.combo_board = QComboBox()
        self.combo_board.currentTextChanged.connect(self._on_board_changed)

        self.combo_subject = QComboBox()
        self.combo_subject.currentTextChanged.connect(self._on_subject_changed)

        self.combo_paper = QComboBox()
        self.combo_paper.currentTextChanged.connect(self._update_cover_status)

        self.btn_apply_cover = QPushButton("Set / Fill Cover Sheet...")
        self.btn_apply_cover.setStyleSheet(
            "background-color: #2b6cb0; color: white; font-weight: bold; padding: 5px 12px;"
        )
        self.btn_apply_cover.clicked.connect(lambda: self._apply_cover_sheet(open_popup=True))

        btn_edit_fields = QPushButton("Edit Cover Fields...")
        btn_edit_fields.clicked.connect(self._edit_existing_cover_fields)

        btn_custom_cover = QPushButton("Browse Cover PDF...")
        btn_custom_cover.clicked.connect(self._browse_custom_cover)

        self.btn_school_logo = QPushButton("🏫 Insert School Logo...")
        self.btn_school_logo.setToolTip("Insert or change your school's logo on the exam cover sheet")
        self.btn_school_logo.clicked.connect(self._insert_school_logo)

        self.btn_remove_logo = QPushButton("Remove Logo")
        self.btn_remove_logo.setToolTip("Remove the school logo from the exam cover sheet")
        self.btn_remove_logo.setEnabled(False)
        self.btn_remove_logo.clicked.connect(self._remove_school_logo)

        self.lbl_cover_status = QLabel("")
        self.lbl_cover_status.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        top_row1.addWidget(QLabel("Board:"))
        top_row1.addWidget(self.combo_board)
        top_row1.addWidget(QLabel("Subject:"))
        top_row1.addWidget(self.combo_subject, stretch=1)
        top_row1.addWidget(QLabel("Paper:"))
        top_row1.addWidget(self.combo_paper)
        top_row1.addWidget(self.btn_apply_cover)

        top_row2.addWidget(btn_edit_fields)
        top_row2.addWidget(btn_custom_cover)
        top_row2.addWidget(self.btn_school_logo)
        top_row2.addWidget(self.btn_remove_logo)
        top_row2.addStretch()
        top_row2.addWidget(self.lbl_cover_status)

        top_vbox.addLayout(top_row1)
        top_vbox.addLayout(top_row2)

        root_layout.addWidget(top_group)

        # --- MIDDLE SPLITTER: Left (Structure) | Center (Add Content Tabs) | Right (Live Preview + Layout Tuner) ---
        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.splitterMoved.connect(lambda *_: self._resize_preview_timer.start() if self._preview_fit_mode else None)

        # LEFT PANEL: Exam Pages / Questions Outline
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.addWidget(QLabel("<b>2. Exam Structure (Drag to Reorder)</b>"))

        self.block_list = QListWidget()
        self.block_list.setDragDropMode(QListWidget.InternalMove)
        self.block_list.model().rowsMoved.connect(lambda *_: QTimer.singleShot(0, self._sync_order_from_list))
        self.block_list.currentRowChanged.connect(self._on_block_selected)
        self.block_list.itemClicked.connect(self._on_block_clicked)
        self.block_list.itemDoubleClicked.connect(self._on_block_double_clicked)
        left_layout.addWidget(self.block_list)

        list_btns1 = QHBoxLayout()
        btn_up = QPushButton("↑ Up")
        btn_up.clicked.connect(lambda: self._move_block(-1))
        btn_down = QPushButton("↓ Down")
        btn_down.clicked.connect(lambda: self._move_block(1))
        btn_edit_q = QPushButton("Edit")
        btn_edit_q.setToolTip("Edit selected question, lined/blank page, image details, or cover fields")
        btn_edit_q.clicked.connect(self._edit_selected_block)
        btn_dup = QPushButton("Duplicate")
        btn_dup.setToolTip("Duplicate the selected item directly below it")
        btn_dup.clicked.connect(self._duplicate_selected_block)
        self.btn_del = QPushButton("Delete")
        self.btn_del.clicked.connect(self._delete_selected_block)

        list_btns1.addWidget(btn_up)
        list_btns1.addWidget(btn_down)
        list_btns1.addWidget(btn_edit_q)
        list_btns1.addWidget(btn_dup)
        list_btns1.addWidget(self.btn_del)
        left_layout.addLayout(list_btns1)

        list_btns2 = QHBoxLayout()
        self.btn_undo = QPushButton("↶ Undo (Ctrl+Z)")
        self.btn_undo.clicked.connect(self._undo)
        self.btn_redo = QPushButton("↷ Redo (Ctrl+Y)")
        self.btn_redo.clicked.connect(self._redo)
        list_btns2.addWidget(self.btn_undo)
        list_btns2.addWidget(self.btn_redo)
        left_layout.addLayout(list_btns2)

        self.lbl_exam_summary = QLabel("<b>Pages: 0 &nbsp;|&nbsp; Total Marks: 0</b>")
        left_layout.addWidget(self.lbl_exam_summary)

        # CENTER PANEL: Tabbed Content Adder & Custom Question Composer
        center_widget = QWidget()
        center_layout = QVBoxLayout(center_widget)
        center_layout.addWidget(QLabel("<b>3. Add Content to Exam</b>"))

        self.content_tabs = QTabWidget()
        self.content_tabs.currentChanged.connect(self._on_content_tab_changed)

        # TAB 1: Quick Insert Existing Content
        tab_insert = QWidget()
        ins_layout = QVBoxLayout(tab_insert)
        ins_layout.setSpacing(10)

        pdf_group = QGroupBox("Past Papers & Existing PDFs")
        pdf_v = QVBoxLayout(pdf_group)
        btn_insert_pdf = QPushButton("📄 Insert Full Page or Crop Question from PDF...")
        btn_insert_pdf.setStyleSheet("padding: 9px; font-weight: bold;")
        btn_insert_pdf.clicked.connect(self._insert_from_pdf)
        pdf_v.addWidget(btn_insert_pdf)
        ins_layout.addWidget(pdf_group)

        img_group = QGroupBox("Screenshots & Images")
        img_row = QHBoxLayout(img_group)
        btn_insert_img = QPushButton("🖼️ Insert Image Page...")
        btn_insert_img.setStyleSheet("padding: 8px;")
        btn_insert_img.clicked.connect(self._insert_standalone_image)
        btn_paste_img = QPushButton("📋 Paste Screenshot Page (Ctrl+V)")
        btn_paste_img.setStyleSheet("padding: 8px;")
        btn_paste_img.clicked.connect(self._paste_clipboard_as_page)
        img_row.addWidget(btn_insert_img)
        img_row.addWidget(btn_paste_img)
        ins_layout.addWidget(img_group)

        pages_group = QGroupBox("Lined Writing & Blank Pages")
        pages_v = QVBoxLayout(pages_group)
        lined_row = QHBoxLayout()
        btn_add_dotted = QPushButton("📝 Insert Dotted Lined Page")
        btn_add_dotted.setStyleSheet("padding: 8px;")
        btn_add_dotted.clicked.connect(lambda: self._insert_lined_page("dotted"))
        btn_add_solid = QPushButton("📏 Insert Solid Lined Page")
        btn_add_solid.setStyleSheet("padding: 8px;")
        btn_add_solid.clicked.connect(lambda: self._insert_lined_page("solid"))
        lined_row.addWidget(btn_add_dotted)
        lined_row.addWidget(btn_add_solid)

        btn_add_blank = QPushButton("⬜ Insert Blank Page (\"BLANK PAGE\")")
        btn_add_blank.setStyleSheet("padding: 8px;")
        btn_add_blank.setToolTip("Useful for keeping double-sided exam booklets to an even page count")
        btn_add_blank.clicked.connect(self._insert_blank_page)

        pages_v.addLayout(lined_row)
        pages_v.addWidget(btn_add_blank)
        ins_layout.addWidget(pages_group)

        tip_lbl = QLabel(
            "Tip: Double-click any item on the left to edit it, drag items to reorder, "
            "or use Section 4 on the right to resize and reposition pictures, crops, and your school logo."
        )
        tip_lbl.setWordWrap(True)
        ins_layout.addWidget(tip_lbl)
        ins_layout.addStretch()

        self.content_tabs.addTab(tab_insert, "Insert Existing Content")

        # TAB 2: Custom Question Builder
        tab_composer = QWidget()
        comp_layout = QVBoxLayout(tab_composer)

        q_header_row = QHBoxLayout()
        q_header_row.addWidget(QLabel("Question #:"))
        self.edit_q_num = QLineEdit("1")
        self.edit_q_num.setFixedWidth(65)
        self.edit_q_num.textChanged.connect(self._maybe_preview_draft)
        q_header_row.addWidget(self.edit_q_num)

        self.chk_show_total = QCheckBox("Show '(Total for Question = X marks)'")
        self.chk_show_total.setChecked(True)
        self.chk_show_total.toggled.connect(self._maybe_preview_draft)
        q_header_row.addWidget(self.chk_show_total)
        q_header_row.addStretch()
        comp_layout.addLayout(q_header_row)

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
        self.draft_list.model().rowsMoved.connect(lambda *_: QTimer.singleShot(0, self._sync_draft_order))
        self.draft_list.itemDoubleClicked.connect(self._composer_edit_selected)
        comp_layout.addWidget(self.draft_list)

        draft_ctrl_row = QHBoxLayout()
        btn_d_up = QPushButton("↑")
        btn_d_up.setFixedWidth(30)
        btn_d_up.clicked.connect(lambda: self._move_draft_element(-1))
        btn_d_down = QPushButton("↓")
        btn_d_down.setFixedWidth(30)
        btn_d_down.clicked.connect(lambda: self._move_draft_element(1))
        btn_d_edit = QPushButton("Edit")
        btn_d_edit.clicked.connect(self._composer_edit_selected)
        btn_d_dup = QPushButton("Duplicate")
        btn_d_dup.clicked.connect(self._composer_duplicate_selected)
        btn_d_del = QPushButton("Remove")
        btn_d_del.clicked.connect(self._composer_delete_selected)
        btn_d_clear = QPushButton("Clear")
        btn_d_clear.clicked.connect(self._composer_clear)

        draft_ctrl_row.addWidget(btn_d_up)
        draft_ctrl_row.addWidget(btn_d_down)
        draft_ctrl_row.addWidget(btn_d_edit)
        draft_ctrl_row.addWidget(btn_d_dup)
        draft_ctrl_row.addWidget(btn_d_del)
        draft_ctrl_row.addStretch()
        draft_ctrl_row.addWidget(btn_d_clear)
        comp_layout.addLayout(draft_ctrl_row)

        self.btn_commit_question = QPushButton("➕ Add Question Page to Exam")
        self.btn_commit_question.setStyleSheet(
            "background-color: #2f855a; color: white; font-weight: bold; padding: 9px;"
        )
        self.btn_commit_question.clicked.connect(self._commit_question_page)
        comp_layout.addWidget(self.btn_commit_question)

        self.content_tabs.addTab(tab_composer, "Custom Question Builder")
        center_layout.addWidget(self.content_tabs, stretch=1)

        # RIGHT PANEL: Live A4 Page Preview + Zoom + Live Image/Layout Adjustment Panel
        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)

        preview_hdr = QHBoxLayout()
        preview_hdr.addWidget(QLabel("<b>4. Live Page Preview & Picture Adjustment</b>"))
        preview_hdr.addStretch()

        self.btn_zoom_out = QPushButton("−")
        self.btn_zoom_out.setFixedWidth(28)
        self.btn_zoom_out.setToolTip("Zoom out")
        self.btn_zoom_out.clicked.connect(lambda: self._adjust_preview_zoom(-0.15))

        self.btn_zoom_fit = QPushButton("Fit")
        self.btn_zoom_fit.setToolTip("Fit entire A4 page in preview pane")
        self.btn_zoom_fit.setCheckable(True)
        self.btn_zoom_fit.setChecked(True)
        self.btn_zoom_fit.clicked.connect(self._set_preview_fit_mode)

        self.btn_zoom_in = QPushButton("+")
        self.btn_zoom_in.setFixedWidth(28)
        self.btn_zoom_in.setToolTip("Zoom in")
        self.btn_zoom_in.clicked.connect(lambda: self._adjust_preview_zoom(0.15))

        self.lbl_zoom = QLabel("Fit")
        self.lbl_zoom.setMinimumWidth(42)
        self.lbl_zoom.setAlignment(Qt.AlignCenter)

        preview_hdr.addWidget(self.btn_zoom_out)
        preview_hdr.addWidget(self.btn_zoom_fit)
        preview_hdr.addWidget(self.btn_zoom_in)
        preview_hdr.addWidget(self.lbl_zoom)
        right_layout.addLayout(preview_hdr)

        self.lbl_draft_banner = QLabel("Live Draft Preview — Click 'Add Question Page to Exam' when ready")
        self.lbl_draft_banner.setVisible(False)
        right_layout.addWidget(self.lbl_draft_banner)

        self.preview_scroll = QScrollArea()
        self.preview_scroll.setWidgetResizable(True)
        self.preview_image_label = QLabel("Select an item on the left to preview")
        self.preview_image_label.setAlignment(Qt.AlignCenter)
        self.preview_scroll.setWidget(self.preview_image_label)
        right_layout.addWidget(self.preview_scroll, stretch=1)

        preview_nav = QHBoxLayout()
        self.btn_prev_preview_page = QPushButton("◀ Prev Page")
        self.btn_prev_preview_page.setEnabled(False)
        self.btn_prev_preview_page.clicked.connect(lambda: self._change_preview_page(-1))
        self.lbl_preview_page = QLabel("Page 1 / 1")
        self.lbl_preview_page.setAlignment(Qt.AlignCenter)
        self.btn_next_preview_page = QPushButton("Next Page ▶")
        self.btn_next_preview_page.setEnabled(False)
        self.btn_next_preview_page.clicked.connect(lambda: self._change_preview_page(1))
        preview_nav.addWidget(self.btn_prev_preview_page)
        preview_nav.addWidget(self.lbl_preview_page, stretch=1)
        preview_nav.addWidget(self.btn_next_preview_page)
        right_layout.addLayout(preview_nav)

        self.inspector_group = QGroupBox("Adjust Picture / Crop / Logo Size & Position")
        insp_form = QFormLayout(self.inspector_group)

        self.combo_target_image = QComboBox()
        self.combo_target_image.currentIndexChanged.connect(self._on_target_image_changed)

        width_row = QHBoxLayout()
        self.slider_width = QSlider(Qt.Horizontal)
        self.slider_width.setRange(5, 100)
        self.slider_width.setValue(60)
        self.slider_width.sliderPressed.connect(self._arm_inspector_undo)
        self.slider_width.valueChanged.connect(self._on_width_slider_changed)

        self.spin_width_pct = QSpinBox()
        self.spin_width_pct.setRange(5, 100)
        self.spin_width_pct.setSuffix("%")
        self.spin_width_pct.setValue(60)
        self.spin_width_pct.valueChanged.connect(self._on_width_spin_changed)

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

        self.splitter.addWidget(left_widget)
        self.splitter.addWidget(center_widget)
        self.splitter.addWidget(right_widget)
        self.splitter.setSizes([310, 490, 560])

        root_layout.addWidget(self.splitter, stretch=1)

        # --- BOTTOM BAR: Save/Load, Theme, Licenses, Export Options & Export PDF ---
        bottom_bar = QHBoxLayout()
        btn_save_proj = QPushButton("💾 Save Project")
        btn_save_proj.setToolTip("Save a portable .json exam project (embeds images, logos, and PDF pages)")
        btn_save_proj.clicked.connect(self._save_project)

        btn_load_proj = QPushButton("📂 Open Project")
        btn_load_proj.clicked.connect(self._load_project)

        btn_licenses = QPushButton("⚖️ Licenses")
        btn_licenses.setToolTip("View AGPL-3.0 and third-party library licenses")
        btn_licenses.clicked.connect(self._show_licenses_dialog)

        bottom_bar.addWidget(btn_save_proj)
        bottom_bar.addWidget(btn_load_proj)
        bottom_bar.addWidget(btn_licenses)

        bottom_bar.addWidget(QLabel("Theme:"))
        self.combo_theme = QComboBox()
        self.combo_theme.addItems(["System", "Light", "Dark"])
        idx_theme = self.combo_theme.findText(self._theme_pref, Qt.MatchFixedString)
        self.combo_theme.setCurrentIndex(idx_theme if idx_theme >= 0 else 0)
        self.combo_theme.currentTextChanged.connect(self._on_theme_changed)
        bottom_bar.addWidget(self.combo_theme)

        bottom_bar.addStretch()

        self.chk_page_numbers = QCheckBox("Page Numbers")
        self.chk_page_numbers.setChecked(True)
        self.chk_page_numbers.setToolTip("Stamp centered page numbers on exam pages (skipping the cover)")

        self.chk_turn_over = QCheckBox("'Turn over ►'")
        self.chk_turn_over.setChecked(True)
        self.chk_turn_over.setToolTip("Stamp 'Turn over ►' on odd-numbered pages before the end of the exam")

        btn_export_pdf = QPushButton("🚀 Export Complete Exam to PDF")
        btn_export_pdf.setStyleSheet(
            "background-color: #1a365d; color: white; font-size: 14px; font-weight: bold; padding: 10px 20px;"
        )
        btn_export_pdf.clicked.connect(self._export_pdf)

        bottom_bar.addWidget(self.chk_page_numbers)
        bottom_bar.addWidget(self.chk_turn_over)
        bottom_bar.addWidget(btn_export_pdf)

        root_layout.addLayout(bottom_bar)

        QShortcut(QKeySequence("Ctrl+V"), self).activated.connect(self._handle_ctrl_v)
        QShortcut(QKeySequence("Ctrl+Z"), self).activated.connect(self._handle_ctrl_z)
        QShortcut(QKeySequence("Ctrl+Y"), self).activated.connect(self._handle_ctrl_y)
        QShortcut(QKeySequence("Ctrl+Shift+Z"), self).activated.connect(self._handle_ctrl_y)
        QShortcut(QKeySequence("Ctrl+S"), self).activated.connect(self._save_project)

    # --- BOARD / COVER LOGIC ---
    def _populate_boards(self):
        self.combo_board.blockSignals(True)
        self.combo_board.clear()
        self.combo_board.addItems(list(self.boards_data.keys()))
        self.combo_board.blockSignals(False)
        if self.combo_board.count() > 0:
            self._on_board_changed(self.combo_board.currentText())

    def _get_board_subjects_dict(self, board_name: str) -> dict:
        board_name = normalize_board_name(board_name)
        board_obj = self.boards_data.get(board_name, {})
        if not isinstance(board_obj, dict):
            return {}
        subjects = board_obj.get("subjects")
        return subjects if isinstance(subjects, dict) else {}

    def _on_board_changed(self, board_name: str):
        self.combo_subject.blockSignals(True)
        self.combo_subject.clear()
        subjects_dict = self._get_board_subjects_dict(board_name)
        self.combo_subject.addItems(list(subjects_dict.keys()))
        self.combo_subject.blockSignals(False)
        if self.combo_subject.count() > 0:
            self._on_subject_changed(self.combo_subject.currentText())
        self._update_cover_status()

    def _on_subject_changed(self, subject_name: str):
        self.combo_paper.blockSignals(True)
        self.combo_paper.clear()
        board = self.combo_board.currentText()
        subjects_dict = self._get_board_subjects_dict(board)
        papers_obj = subjects_dict.get(subject_name, {})
        if isinstance(papers_obj, dict):
            papers = list(papers_obj.keys())
            if subject_name != OTHER_SUBJECT_LABEL and OTHER_PAPER_LABEL not in papers:
                papers.append(OTHER_PAPER_LABEL)
            self.combo_paper.addItems(papers)
        self.combo_paper.blockSignals(False)
        self._update_cover_status()

    def _update_cover_status(self):
        board = self.combo_board.currentText()
        subj = self.combo_subject.currentText()
        paper = self.combo_paper.currentText()
        cover_idx = self._find_cover_index()
        dark = is_dark_theme_active(self._theme_pref)

        if cover_idx is None:
            self.lbl_cover_status.setText("No cover sheet — click 'Set / Fill Cover Sheet...' to add one")
            self.lbl_cover_status.setStyleSheet(f"color: {'#fbd38d' if dark else '#b7791f'}; font-style: italic;")
            return

        cov = self.blocks[cover_idx]
        matches = (
            not cov.get("custom_cover")
            and cov.get("board") == board
            and cov.get("subject") == subj
            and cov.get("paper") == paper
        )
        if matches:
            self.lbl_cover_status.setText(f"Active cover: {cov.get('label', 'Cover')}")
            self.lbl_cover_status.setStyleSheet(f"color: {'#9ae6b4' if dark else '#276749'};")
            self.btn_apply_cover.setStyleSheet(
                "background-color: #2b6cb0; color: white; font-weight: bold; padding: 5px 12px;"
            )
        else:
            self.lbl_cover_status.setText("Selection not yet applied — click 'Set / Fill Cover Sheet...'")
            self.lbl_cover_status.setStyleSheet(f"color: {'#fbd38d' if dark else '#c05621'}; font-weight: bold;")
            self.btn_apply_cover.setStyleSheet(
                "background-color: #dd6b20; color: white; font-weight: bold; padding: 5px 12px;"
            )

    def _get_selected_cover_path(self) -> str:
        board = self.combo_board.currentText()
        subj = self.combo_subject.currentText()
        paper = self.combo_paper.currentText()

        board_obj = self.boards_data.get(board, {})
        _, _, cover_override = self._get_paper_entry_data(board, subj, paper)
        raw_path = cover_override

        if not raw_path and isinstance(board_obj, dict):
            raw_path = board_obj.get("cover_pdf", "")

        return self._resolve_cover_path(board, raw_path)

    def _find_cover_index(self) -> int | None:
        curr = self.block_list.currentRow()
        if 0 <= curr < len(self.blocks) and self.blocks[curr].get("type") == "cover":
            return curr
        for idx, block in enumerate(self.blocks):
            if block.get("type") == "cover":
                return idx
        return None

    def _get_saved_school_logo_path(self) -> str:
        saved = QSettings().value("Cover/school_logo_path", "", type=str)
        return saved if (saved and os.path.exists(saved)) else ""

    def _update_logo_buttons(self):
        cover_idx = self._find_cover_index()
        has_logo = False
        if cover_idx is not None:
            logo_cfg = self.blocks[cover_idx].get("logo")
            has_logo = isinstance(logo_cfg, dict) and bool(logo_cfg.get("image_path"))
        self.btn_remove_logo.setEnabled(has_logo)
        self.btn_school_logo.setText("🏫 Change School Logo..." if has_logo else "🏫 Insert School Logo...")

    def _carry_over_cover_logo(self, existing_block: dict | None, new_board: str) -> dict | None:
        """Preserve the school logo when switching cover sheets, adapting default placement if the board changed."""
        old_logo = existing_block.get("logo") if isinstance(existing_block, dict) else None
        if isinstance(old_logo, dict) and old_logo.get("image_path"):
            img_path = str(old_logo["image_path"])
            if existing_block and existing_block.get("board") == new_board:
                return copy.deepcopy(old_logo)
            return create_cover_logo_config(img_path, new_board)
        saved_logo = self._get_saved_school_logo_path()
        if saved_logo:
            return create_cover_logo_config(saved_logo, new_board)
        return None

    def _insert_school_logo(self):
        cover_idx = self._find_cover_index()
        if cover_idx is None:
            self._add_default_cover()
            cover_idx = self._find_cover_index()
        if cover_idx is None:
            QMessageBox.warning(self, "No Cover Sheet", "Add a cover sheet first before inserting a school logo.")
            return

        start_dir = ""
        saved = self._get_saved_school_logo_path()
        if saved:
            start_dir = os.path.dirname(saved)

        logo_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select School Logo",
            start_dir,
            "Images (*.png *.jpg *.jpeg *.bmp *.webp)",
        )
        if not logo_path:
            return

        self._push_undo_state()
        QSettings().setValue("Cover/school_logo_path", logo_path)
        block = self.blocks[cover_idx]
        block["logo"] = create_cover_logo_config(logo_path, str(block.get("board", "")))
        self._preview_mode = "block"
        self._refresh_list(select_row=cover_idx)

    def _remove_school_logo(self):
        cover_idx = self._find_cover_index()
        if cover_idx is None:
            return
        self._push_undo_state()
        self.blocks[cover_idx].pop("logo", None)
        QSettings().remove("Cover/school_logo_path")
        self._preview_mode = "block"
        self._refresh_list(select_row=cover_idx)

    def _add_default_cover(self):
        board = self.combo_board.currentText()
        subj = self.combo_subject.currentText()
        paper = self.combo_paper.currentText()
        resolved_path = self._get_selected_cover_path()
        if not resolved_path:
            return

        field_names = self._get_board_field_names(board, resolved_path)
        initial_fields, _ = self._build_autofill_and_suggestions(board, subj, paper, field_names)
        label = (
            f"Cover: {board} - Blank / Custom Exam"
            if self._is_blank_exam_selection(subj, paper)
            else f"Cover: {board} - {subj} ({paper})"
        )
        cover_block: dict = {
            "type": "cover",
            "label": label,
            "board": board,
            "subject": subj,
            "paper": paper,
            "template_path": resolved_path,
            "cover_fields": initial_fields,
        }
        saved_logo = self._get_saved_school_logo_path()
        if saved_logo:
            cover_block["logo"] = create_cover_logo_config(saved_logo, board)
        self.blocks.insert(0, cover_block)
        self._refresh_list(select_row=0)

    def _apply_cover_sheet(self, open_popup: bool = True):
        board = self.combo_board.currentText()
        subj = self.combo_subject.currentText()
        paper = self.combo_paper.currentText()
        resolved_path = self._get_selected_cover_path()
        if not resolved_path:
            QMessageBox.warning(self, "Cover Not Found", "Could not locate a cover PDF for the selected exam.")
            return

        is_blank = self._is_blank_exam_selection(subj, paper)
        field_names = self._get_board_field_names(board, resolved_path)
        auto_values, suggested_values = self._build_autofill_and_suggestions(board, subj, paper, field_names)
        final_fields = dict(auto_values)

        if open_popup:
            dlg_title = f"Cover Fields — {board} ({'Blank / Custom' if is_blank else f'{subj} - {paper}'})"
            dlg = CoverFieldsDialog(
                title=dlg_title,
                field_names=field_names,
                initial_values=auto_values,
                suggested_values=suggested_values,
                is_blank_exam=is_blank,
                parent=self,
            )
            if not dlg.exec():
                return
            final_fields = dlg.get_values()

        label = (
            f"Cover: {board} - Blank / Custom Exam"
            if is_blank
            else f"Cover: {board} - {subj} ({paper})"
        )
        cover_block = {
            "type": "cover",
            "label": label,
            "board": board,
            "subject": subj,
            "paper": paper,
            "template_path": resolved_path,
            "cover_fields": final_fields,
        }

        self._push_undo_state()
        existing_idx = self._find_cover_index()
        existing_block = self.blocks[existing_idx] if existing_idx is not None else None
        carried_logo = self._carry_over_cover_logo(existing_block, board)
        if carried_logo:
            cover_block["logo"] = carried_logo

        if existing_idx is not None:
            self.blocks[existing_idx] = cover_block
            target_row = existing_idx
        else:
            self.blocks.insert(0, cover_block)
            target_row = 0

        self._preview_mode = "block"
        self._refresh_list(select_row=target_row)

    def _edit_cover_block(self, row: int):
        if row < 0 or row >= len(self.blocks) or self.blocks[row].get("type") != "cover":
            return
        block = self.blocks[row]
        board = normalize_board_name(block.get("board", self.combo_board.currentText()))
        block["board"] = board
        subj = block.get("subject", self.combo_subject.currentText())
        paper = block.get("paper", self.combo_paper.currentText())
        is_custom = bool(block.get("custom_cover", False))
        path = block.get("template_path", "")
        if not path or not os.path.exists(path):
            if not is_custom:
                path = self._resolve_cover_path(board)
                block["template_path"] = path

        field_names = self._get_board_field_names(board, path, custom_only=is_custom)
        existing = dict(block.get("cover_fields", {}))
        is_blank = is_custom or self._is_blank_exam_selection(subj, paper)

        if is_custom:
            auto_values = {fname: "" for fname in field_names}
            suggested_values = {
                fname: FIELD_SUGGESTIONS.get(fname.strip().lower(), "") for fname in field_names
            }
        else:
            auto_values, suggested_values = self._build_autofill_and_suggestions(board, subj, paper, field_names)

        initial_values = {
            fname: existing.get(fname, auto_values.get(fname, ""))
            for fname in field_names
        }

        dlg = CoverFieldsDialog(
            title=f"Edit Cover Fields — {block.get('label', 'Cover')}",
            field_names=field_names,
            initial_values=initial_values,
            suggested_values=suggested_values,
            is_blank_exam=is_blank,
            parent=self,
        )
        if dlg.exec():
            self._push_undo_state()
            self.blocks[row]["cover_fields"] = dlg.get_values()
            self._preview_mode = "block"
            self._refresh_list(select_row=row)

    def _edit_existing_cover_fields(self):
        cover_idx = self._find_cover_index()
        if cover_idx is not None:
            self._edit_cover_block(cover_idx)
        else:
            self._apply_cover_sheet(open_popup=True)

    def _browse_custom_cover(self):
        file_path, _ = QFileDialog.getOpenFileName(self, "Select Cover PDF", "", "PDF Files (*.pdf)")
        if not file_path:
            return

        board = self.combo_board.currentText() or "Custom"
        try:
            field_names = self._get_board_field_names(board, file_path, custom_only=True)
        except Exception as e:
            QMessageBox.critical(self, "Invalid Cover PDF", f"Could not read PDF file:\n{e}")
            return

        initial_values = {fname: "" for fname in field_names}
        suggested_values = {
            fname: FIELD_SUGGESTIONS.get(fname.strip().lower(), "") for fname in field_names
        }

        final_fields = dict(initial_values)
        if field_names:
            dlg = CoverFieldsDialog(
                title=f"Cover Fields — {os.path.basename(file_path)}",
                field_names=field_names,
                initial_values=initial_values,
                suggested_values=suggested_values,
                is_blank_exam=True,
                parent=self,
            )
            if not dlg.exec():
                return
            final_fields = dlg.get_values()

        cover_block = {
            "type": "cover",
            "label": f"Custom Cover: {os.path.basename(file_path)}",
            "board": board,
            "subject": OTHER_SUBJECT_LABEL,
            "paper": OTHER_PAPER_LABEL,
            "custom_cover": True,
            "template_path": file_path,
            "cover_fields": final_fields,
        }

        self._push_undo_state()
        existing_idx = self._find_cover_index()
        existing_block = self.blocks[existing_idx] if existing_idx is not None else None
        carried_logo = self._carry_over_cover_logo(existing_block, board)
        if carried_logo:
            cover_block["logo"] = carried_logo

        if existing_idx is not None:
            self.blocks[existing_idx] = cover_block
            target_row = existing_idx
        else:
            self.blocks.insert(0, cover_block)
            target_row = 0

        self._preview_mode = "block"
        self._refresh_list(select_row=target_row)

    # --- MODULAR QUESTION COMPOSER & LIVE DRAFT PREVIEW ---
    def _on_content_tab_changed(self, tab_idx: int):
        if tab_idx == 1 and self.draft_elements:
            self._enter_draft_preview()
        elif tab_idx == 0 and self._preview_mode == "draft":
            self._preview_mode = "block"
            self._render_current_preview()

    def _build_draft_block(self) -> dict:
        return {
            "type": "question_page",
            "question_num": self.edit_q_num.text().strip() or "1",
            "elements": copy.deepcopy(self.draft_elements),
            "show_total_marks": self.chk_show_total.isChecked(),
        }

    def _enter_draft_preview(self):
        if not self.draft_elements:
            self._preview_mode = "block"
            self._render_current_preview()
            return
        self._preview_mode = "draft"
        self._preview_page_idx = 0
        self.inspector_group.setEnabled(False)
        self._render_current_preview()

    def _maybe_preview_draft(self):
        if self.content_tabs.currentIndex() == 1 and self.draft_elements:
            self._preview_mode = "draft"
            self._preview_debounce.start()

    def _get_editing_block_index(self) -> int | None:
        if self.editing_block_ref is None:
            return None
        for idx, b in enumerate(self.blocks):
            if b is self.editing_block_ref:
                return idx
        return None

    def _refresh_draft_list(self, select_row=None, preview_draft: bool = True):
        self.draft_list.blockSignals(True)
        self.draft_list.clear()
        for idx, el in enumerate(self.draft_elements):
            etype = el["type"]
            if etype == "text":
                preview = el["text"].replace("\n", " ")[:48]
                summary = f"Text: {preview}"
            elif etype == "image":
                summary = (
                    f"Picture: {os.path.basename(el['image_path'])} "
                    f"({int(el.get('width_pct', 60))}% {el.get('align', 'Center')})"
                )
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
        if preview_draft:
            if self.draft_elements:
                self._enter_draft_preview()
            elif self._preview_mode == "draft":
                self._preview_mode = "block"
                self._render_current_preview()

    def _sync_draft_order(self):
        new_els = []
        for i in range(self.draft_list.count()):
            data = self.draft_list.item(i).data(Qt.UserRole)
            if data is not None:
                new_els.append(data)
        self.draft_elements = new_els
        self._refresh_draft_list(select_row=self.draft_list.currentRow())

    def _move_draft_element(self, delta: int):
        row = self.draft_list.currentRow()
        new_row = row + delta
        if 0 <= row < len(self.draft_elements) and 0 <= new_row < len(self.draft_elements):
            self.draft_elements[row], self.draft_elements[new_row] = (
                self.draft_elements[new_row],
                self.draft_elements[row],
            )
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
                "line_style": dlg.combo_line_style.currentText().lower(),
            })
            self._refresh_draft_list(select_row=len(self.draft_elements) - 1)

    def _composer_duplicate_selected(self):
        row = self.draft_list.currentRow()
        if 0 <= row < len(self.draft_elements):
            cloned = copy.deepcopy(self.draft_elements[row])
            if cloned.get("type") == "subpart":
                suggested = self._suggest_next_subpart_label()
                if suggested:
                    cloned["label"] = suggested
            self.draft_elements.insert(row + 1, cloned)
            self._refresh_draft_list(select_row=row + 1)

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
                line_style=el.get("line_style", "dotted"),
                parent=self,
            )
            if dlg.exec():
                el["label"] = dlg.edit_label.text().strip()
                el["text"] = dlg.edit_text.toPlainText().strip()
                el["marks"] = dlg.spin_marks.value()
                el["answer_lines"] = dlg.spin_lines.value()
                el["line_style"] = dlg.combo_line_style.currentText().lower()
        self._refresh_draft_list(select_row=row)

    def _composer_delete_selected(self):
        row = self.draft_list.currentRow()
        if 0 <= row < len(self.draft_elements):
            self.draft_elements.pop(row)
            self._refresh_draft_list(select_row=min(row, len(self.draft_elements) - 1))

    def _composer_clear(self, switch_preview: bool = True):
        self.draft_elements = []
        self.editing_block_ref = None
        self.btn_commit_question.setText("➕ Add Question Page to Exam")
        self._refresh_draft_list(preview_draft=switch_preview)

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

        edit_idx = self._get_editing_block_index()
        self._push_undo_state()
        if edit_idx is not None:
            self.blocks[edit_idx] = block
            target_row = edit_idx
        else:
            self.blocks.append(block)
            target_row = len(self.blocks) - 1
            if q_num.isdigit():
                self.edit_q_num.setText(str(int(q_num) + 1))

        self._preview_mode = "block"
        self._composer_clear(switch_preview=False)
        self._refresh_list(select_row=target_row)

    def _on_block_clicked(self):
        if self._preview_mode == "draft":
            self._preview_mode = "block"
            self._on_block_selected(self.block_list.currentRow())

    def _on_block_double_clicked(self):
        self._edit_selected_block()

    def _edit_selected_block(self):
        row = self.block_list.currentRow()
        if row < 0 or row >= len(self.blocks):
            return
        block = self.blocks[row]
        b_type = block.get("type")

        if b_type == "cover":
            self._edit_cover_block(row)
            return

        if b_type == "lined_page":
            dlg = LinedPageDialog(
                header_text=block.get("header_text", "Additional writing space"),
                line_style=block.get("line_style", "dotted"),
                parent=self,
            )
            if dlg.exec():
                self._push_undo_state()
                style = dlg.combo_style.currentText().lower()
                self.blocks[row]["header_text"] = dlg.edit_header.text().strip()
                self.blocks[row]["line_style"] = style
                self.blocks[row]["label"] = f"Lined Page ({style.capitalize()})"
                self._preview_mode = "block"
                self._refresh_list(select_row=row)
            return

        if b_type == "blank_page":
            dlg = BlankPageDialog(label_text=block.get("label_text", "BLANK PAGE"), parent=self)
            if dlg.exec():
                self._push_undo_state()
                txt = dlg.edit_label.text().strip()
                self.blocks[row]["label_text"] = txt
                self.blocks[row]["label"] = f"Blank Page ({txt})" if txt else "Blank Page (Empty)"
                self._preview_mode = "block"
                self._refresh_list(select_row=row)
            return

        if b_type == "image_question":
            title = os.path.basename(block.get("image_path", "")) or "Image"
            dlg = ImagePageDetailsDialog(
                title=title,
                caption=block.get("caption", ""),
                marks=block.get("marks", 0),
                lines=block.get("answer_lines", 0),
                line_style=block.get("line_style", "dotted"),
                parent=self,
            )
            if dlg.exec():
                self._push_undo_state()
                caption = dlg.edit_caption.text().strip()
                self.blocks[row]["caption"] = caption
                self.blocks[row]["marks"] = dlg.spin_marks.value()
                self.blocks[row]["answer_lines"] = dlg.spin_lines.value()
                self.blocks[row]["line_style"] = dlg.combo_line_style.currentText().lower()
                self.blocks[row]["label"] = f"Image: {caption or title}"
                self._preview_mode = "block"
                self._refresh_list(select_row=row)
            return

        if b_type == "pdf_page":
            marks, ok = QInputDialog.getInt(
                self,
                "Edit PDF Page Marks",
                "Marks for this PDF page/crop (adjust crop size & placement under Section 4):",
                int(block.get("marks", 0)),
                0,
                100,
            )
            if ok:
                self._push_undo_state()
                self.blocks[row]["marks"] = marks
                self._preview_mode = "block"
                self._refresh_list(select_row=row)
            return

        if b_type != "question_page":
            QMessageBox.information(
                self,
                "Not Editable in Composer",
                "This legacy block cannot be opened in the modular composer.",
            )
            return

        self.editing_block_ref = block
        self.edit_q_num.setText(str(block.get("question_num", "1")))
        self.chk_show_total.setChecked(bool(block.get("show_total_marks", True)))
        self.draft_elements = copy.deepcopy(block.get("elements", []))
        self.btn_commit_question.setText(f"✔ Save Changes to Question {block.get('question_num', '')}")
        self.content_tabs.setCurrentIndex(1)
        self._refresh_draft_list(select_row=0 if self.draft_elements else None)

    # --- OTHER CONTENT BLOCKS (PDF, STANDALONE IMAGE, LINED PAGE, BLANK PAGE) ---
    def _insert_from_pdf(self):
        pdf_path, _ = QFileDialog.getOpenFileName(self, "Open Existing Exam PDF", "", "PDF Files (*.pdf)")
        if not pdf_path:
            return
        try:
            dlg = PdfPagePickerDialog(pdf_path, self)
        except Exception as e:
            QMessageBox.critical(self, "PDF Open Error", f"Could not open PDF:\n{e}")
            return

        if dlg.exec() and dlg.result_data:
            res = dlg.result_data
            mode = "Cropped" if res["crop_rect"] else "Full Page"
            marks, ok = QInputDialog.getInt(
                self, "Question Marks", "Enter marks for this PDF question (0 if none):", 0, 0, 100
            )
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
            self._push_undo_state()
            self.blocks.append(block)
            self._preview_mode = "block"
            self._refresh_list(select_row=len(self.blocks) - 1)

    def _save_clipboard_image(self):
        clipboard = QApplication.clipboard()
        img = clipboard.image()
        if img.isNull():
            return None
        out_path = os.path.join(get_temp_assets_dir(), f"clip_{uuid.uuid4().hex[:8]}.png")
        img.save(out_path, "PNG")
        return out_path

    def _handle_ctrl_v(self):
        clipboard = QApplication.clipboard()
        focused = QApplication.focusWidget()
        is_text_input = isinstance(focused, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox))

        if is_text_input:
            if clipboard.text():
                if hasattr(focused, "paste"):
                    focused.paste()
                return
            if clipboard.image().isNull():
                return

        if not clipboard.image().isNull():
            self._paste_clipboard_as_page()

    def _paste_clipboard_as_page(self):
        img_path = self._save_clipboard_image()
        if not img_path:
            QMessageBox.information(self, "Clipboard Empty", "No screenshot or image found on your clipboard.")
            return
        added = self._prompt_image_details_and_add(img_path, "Clipboard Screenshot")
        if not added and os.path.exists(img_path):
            try:
                os.remove(img_path)
            except OSError:
                pass

    def _insert_standalone_image(self):
        img_path, _ = QFileDialog.getOpenFileName(
            self, "Select Screenshot / Question Image", "", "Images (*.png *.jpg *.jpeg *.bmp)"
        )
        if img_path:
            self._prompt_image_details_and_add(img_path, os.path.basename(img_path))

    def _prompt_image_details_and_add(self, img_path: str, title: str) -> bool:
        dlg = ImagePageDetailsDialog(title=title, parent=self)
        if not dlg.exec():
            return False

        caption = dlg.edit_caption.text().strip()
        block = {
            "type": "image_question",
            "label": f"Image: {caption or title}",
            "image_path": img_path,
            "caption": caption,
            "marks": dlg.spin_marks.value(),
            "answer_lines": dlg.spin_lines.value(),
            "line_style": dlg.combo_line_style.currentText().lower(),
            "width_pct": 65,
            "align": "Center",
            "v_offset_mm": 0,
        }
        self._push_undo_state()
        self.blocks.append(block)
        self._preview_mode = "block"
        self._refresh_list(select_row=len(self.blocks) - 1)
        return True

    def _insert_lined_page(self, style="dotted"):
        block = {
            "type": "lined_page",
            "label": f"Lined Page ({style.capitalize()})",
            "header_text": "Additional writing space",
            "line_style": style,
            "marks": 0,
        }
        self._push_undo_state()
        self.blocks.append(block)
        self._preview_mode = "block"
        self._refresh_list(select_row=len(self.blocks) - 1)

    def _insert_blank_page(self):
        block = {
            "type": "blank_page",
            "label": "Blank Page (BLANK PAGE)",
            "label_text": "BLANK PAGE",
            "marks": 0,
        }
        self._push_undo_state()
        self.blocks.append(block)
        self._preview_mode = "block"
        self._refresh_list(select_row=len(self.blocks) - 1)

    # --- LIVE PREVIEW ZOOM & PICTURE INSPECTOR ---
    def _set_preview_fit_mode(self):
        self._preview_fit_mode = True
        self.btn_zoom_fit.setChecked(True)
        self.lbl_zoom.setText("Fit")
        self._render_current_preview()

    def _adjust_preview_zoom(self, delta: float):
        if self._preview_fit_mode:
            self._preview_fit_mode = False
            self.btn_zoom_fit.setChecked(False)
            self._preview_zoom = 1.0
        self._preview_zoom = max(0.50, min(2.00, round(self._preview_zoom + delta, 2)))
        self.lbl_zoom.setText(f"{int(round(self._preview_zoom * 100))}%")
        self._render_current_preview()

    def _on_preview_viewport_resized(self):
        if self._preview_fit_mode:
            self._render_current_preview()

    def _compute_preview_scale(self, page_rect: pymupdf.Rect) -> float:
        if not self._preview_fit_mode:
            return self._preview_zoom
        vp = self.preview_scroll.viewport().size()
        avail_w = max(160, vp.width() - 28)
        avail_h = max(200, vp.height() - 28)
        if page_rect.width <= 0 or page_rect.height <= 0:
            return 0.85
        scale = min(avail_w / page_rect.width, avail_h / page_rect.height)
        return max(0.35, min(2.0, scale))

    def _arm_inspector_undo(self):
        self._inspector_undo_armed = True

    def _populate_inspector_for_block(self, block: dict):
        self._updating_inspector = True
        self.combo_target_image.clear()
        b_type = block.get("type")

        if b_type == "cover":
            logo_cfg = block.get("logo")
            if isinstance(logo_cfg, dict) and logo_cfg.get("image_path"):
                self.combo_target_image.addItem(
                    f"School Logo: {os.path.basename(str(logo_cfg['image_path']))}",
                    ("logo", None),
                )
                self.inspector_group.setEnabled(True)
                self._load_target_metrics(logo_cfg)
            else:
                self.inspector_group.setEnabled(False)
        elif b_type == "image_question":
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
        self._inspector_undo_armed = True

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
        if mode == "logo" and block.get("type") == "cover":
            logo_cfg = block.get("logo")
            return logo_cfg if isinstance(logo_cfg, dict) else None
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
            self._inspector_undo_armed = True

    def _on_width_slider_changed(self, value: int):
        if self._updating_inspector:
            return
        self._updating_inspector = True
        self.spin_width_pct.setValue(value)
        self._updating_inspector = False
        self._apply_inspector_values()

    def _on_width_spin_changed(self, value: int):
        if self._updating_inspector:
            return
        self._updating_inspector = True
        self.slider_width.setValue(value)
        self._updating_inspector = False
        self._apply_inspector_values()

    def _on_inspector_value_changed(self):
        if self._updating_inspector:
            return
        self._apply_inspector_values()

    def _apply_inspector_values(self):
        target = self._get_active_inspector_target()
        if not target:
            return
        if self._inspector_undo_armed:
            self._push_undo_state()
            self._inspector_undo_armed = False
            target = self._get_active_inspector_target()
            if not target:
                return
        target["width_pct"] = self.spin_width_pct.value()
        target["align"] = self.combo_align.currentText()
        target["v_offset_mm"] = self.spin_v_offset.value()
        self._mark_dirty(True)
        self._preview_mode = "block"
        self._preview_debounce.start()

    # --- LIST REORDERING & PREVIEW RENDER ---
    def _refresh_list(self, select_row=None):
        self.block_list.blockSignals(True)
        self.block_list.clear()
        total_marks = 0
        total_pages = 0
        for idx, b in enumerate(self.blocks):
            total_marks += get_block_total_marks(b)
            total_pages += get_block_page_count(b)
            item = QListWidgetItem(f"{idx + 1}. {b.get('label', b['type'])}")
            item.setData(Qt.UserRole, b)
            self.block_list.addItem(item)
        self.block_list.blockSignals(False)

        odd_hint = " (odd — consider a Blank Page for double-sided printing)" if (total_pages > 1 and total_pages % 2 == 1) else ""
        self.lbl_exam_summary.setText(f"<b>Pages: {total_pages} &nbsp;|&nbsp; Total Marks: {total_marks}</b>")
        self.lbl_exam_summary.setToolTip(f"Total compiled A4 pages: {total_pages}{odd_hint}")
        self._update_logo_buttons()
        self._update_cover_status()

        if select_row is not None and 0 <= select_row < self.block_list.count():
            self.block_list.setCurrentRow(select_row)
            self._on_block_selected(select_row)
        elif not self.blocks:
            self.preview_image_label.setText("No pages in exam.")
            self._update_preview_nav(0, 0)
            self.inspector_group.setEnabled(False)

    def _sync_order_from_list(self):
        new_blocks = []
        for i in range(self.block_list.count()):
            data = self.block_list.item(i).data(Qt.UserRole)
            if data is not None:
                new_blocks.append(data)
        if new_blocks != self.blocks:
            self._push_undo_state()
            self.blocks = new_blocks
        self._refresh_list(select_row=self.block_list.currentRow())

    def _move_block(self, delta: int):
        row = self.block_list.currentRow()
        new_row = row + delta
        if 0 <= row < len(self.blocks) and 0 <= new_row < len(self.blocks):
            self._push_undo_state()
            self.blocks[row], self.blocks[new_row] = self.blocks[new_row], self.blocks[row]
            self._preview_mode = "block"
            self._refresh_list(select_row=new_row)

    def _duplicate_selected_block(self):
        row = self.block_list.currentRow()
        if 0 <= row < len(self.blocks):
            self._push_undo_state()
            cloned = copy.deepcopy(self.blocks[row])
            if cloned.get("type") == "question_page":
                qnum = str(cloned.get("question_num", "")).strip()
                if qnum.isdigit():
                    new_q = str(int(qnum) + 1)
                    cloned["question_num"] = new_q
                    cloned["label"] = cloned.get("label", "").replace(f"Q{qnum}:", f"Q{new_q}:", 1)
            self.blocks.insert(row + 1, cloned)
            self._preview_mode = "block"
            self._refresh_list(select_row=row + 1)

    def _delete_selected_block(self, confirm: bool = True):
        row = self.block_list.currentRow()
        if 0 <= row < len(self.blocks):
            target = self.blocks[row]
            if confirm and target.get("type") in ("question_page", "cover"):
                resp = QMessageBox.question(
                    self,
                    "Confirm Delete",
                    f"Delete \"{target.get('label', target['type'])}\"?\n\n(You can still restore it with Undo / Ctrl+Z.)",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if resp != QMessageBox.Yes:
                    return

            self._push_undo_state()
            removed = self.blocks.pop(row)
            if removed is self.editing_block_ref:
                self._composer_clear(switch_preview=False)
            next_row = min(row, len(self.blocks) - 1)
            self._preview_mode = "block"
            self._refresh_list(select_row=next_row if next_row >= 0 else None)

    def _on_block_selected(self, row: int):
        self._preview_mode = "block"
        self._preview_page_idx = 0
        self.lbl_draft_banner.setVisible(False)
        if row < 0 or row >= len(self.blocks):
            self.inspector_group.setEnabled(False)
            self._update_preview_nav(0, 0)
            return
        block = self.blocks[row]
        self._populate_inspector_for_block(block)
        self._render_preview_for_block(block)

    def _change_preview_page(self, delta: int):
        new_idx = self._preview_page_idx + delta
        if 0 <= new_idx < self._preview_page_count:
            self._preview_page_idx = new_idx
            self._render_current_preview()

    def _update_preview_nav(self, page_idx: int, total_pages: int):
        self._preview_page_count = total_pages
        if total_pages <= 0:
            self.lbl_preview_page.setText("Page 0 / 0")
            self.btn_prev_preview_page.setEnabled(False)
            self.btn_next_preview_page.setEnabled(False)
        else:
            self.lbl_preview_page.setText(f"Page {page_idx + 1} / {total_pages}")
            self.btn_prev_preview_page.setEnabled(page_idx > 0)
            self.btn_next_preview_page.setEnabled(page_idx < total_pages - 1)

    def _render_current_preview(self):
        if self._preview_mode == "draft" and self.draft_elements:
            self.lbl_draft_banner.setVisible(True)
            self._render_preview_for_block(self._build_draft_block())
            return

        self.lbl_draft_banner.setVisible(False)
        row = self.block_list.currentRow()
        if 0 <= row < len(self.blocks):
            self._render_preview_for_block(self.blocks[row])

    def _render_preview_for_block(self, block: dict):
        try:
            doc = build_block_doc(block)
            try:
                total = len(doc)
                if total > 0:
                    self._preview_page_idx = max(0, min(self._preview_page_idx, total - 1))
                    page = doc[self._preview_page_idx]
                    scale = self._compute_preview_scale(page.rect)
                    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                    img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
                    self.preview_image_label.setPixmap(QPixmap.fromImage(img))
                    self._update_preview_nav(self._preview_page_idx, total)
                else:
                    self.preview_image_label.setText("Block has no pages to preview.")
                    self._update_preview_nav(0, 0)
            finally:
                doc.close()
        except Exception as e:
            self.preview_image_label.setText(f"Preview error: {e}")
            self._update_preview_nav(0, 0)

    # --- SAVE / LOAD / EXPORT ---
    def _save_project(self) -> bool:
        default_path = self._current_project_path or os.path.join(get_default_projects_dir(), "MockExam.json")
        path, _ = QFileDialog.getSaveFileName(self, "Save Exam Project", default_path, "JSON Project (*.json)")
        if not path:
            return False
        try:
            portable_blocks = serialize_portable_blocks(self.blocks)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(portable_blocks, f, indent=2)
            self._current_project_path = path
            self._mark_dirty(False)
            QMessageBox.information(
                self,
                "Saved",
                "Mock Exam project saved successfully (including embedded images and PDF pages for portability).",
            )
            return True
        except OSError as e:
            QMessageBox.critical(self, "Save Error", f"Failed to save project:\n{e}")
            return False

    def _load_project(self):
        if not self._confirm_discard_unsaved("opening another project"):
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Exam Project", get_default_projects_dir(), "JSON Project (*.json)"
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if not isinstance(loaded, list) or not all(isinstance(b, dict) and "type" in b for b in loaded):
                raise ValueError("Project file does not contain a valid list of exam blocks.")
        except Exception as e:
            QMessageBox.critical(self, "Load Error", f"Failed to open project file:\n{e}")
            return

        assets_dir = os.path.join(get_temp_assets_dir(), "project_assets")
        loaded = hydrate_portable_blocks(loaded, assets_dir)

        # Re-resolve bundled cover paths if a project was saved on another machine or PyInstaller temp dir
        for block in loaded:
            if block.get("type") == "cover":
                if block.get("board"):
                    block["board"] = normalize_board_name(str(block["board"]))
                if not block.get("custom_cover"):
                    tpl = block.get("template_path", "")
                    if not tpl or not os.path.exists(tpl):
                        resolved = self._resolve_cover_path(block.get("board", ""))
                        if resolved and os.path.exists(resolved):
                            block["template_path"] = resolved

        self._composer_clear(switch_preview=False)
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._update_undo_buttons()
        self.blocks = loaded
        self._current_project_path = path
        self._preview_mode = "block"
        self._mark_dirty(False)
        self._refresh_list(select_row=0 if self.blocks else None)

        issues = validate_exam_blocks(self.blocks)
        if issues:
            QMessageBox.warning(
                self,
                "Missing Linked Files",
                "This project was loaded, but some linked files could not be found:\n\n"
                + "\n".join(f"• {issue}" for issue in issues[:10]),
            )

    def _export_pdf(self):
        if not self.blocks:
            QMessageBox.warning(self, "Empty Mock Exam", "Add a cover sheet or questions before exporting.")
            return

        issues = validate_exam_blocks(self.blocks)
        if issues:
            resp = QMessageBox.warning(
                self,
                "Missing Linked Files",
                "Some linked files could not be found and will appear as error placeholders:\n\n"
                + "\n".join(f"• {issue}" for issue in issues[:10])
                + "\n\nExport anyway?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if resp != QMessageBox.Yes:
                return

        default_out = os.path.join(get_default_projects_dir(), "Compiled_MockExam.pdf")
        out_path, _ = QFileDialog.getSaveFileName(self, "Export Final Exam PDF", default_out, "PDF Files (*.pdf)")
        if not out_path:
            return
        try:
            compile_exam(
                self.blocks,
                out_path,
                add_page_numbers=self.chk_page_numbers.isChecked(),
                add_turn_over=self.chk_turn_over.isChecked(),
            )
            QMessageBox.information(self, "Export Complete", f"Mock Exam PDF created successfully:\n{out_path}")
            if sys.platform == "win32":
                os.startfile(out_path)
        except Exception as e:
            QMessageBox.critical(self, "Export Error", f"Failed to compile PDF:\n{e}")


def _load_app_icon() -> QIcon:
    for candidate in ("Icon.ico", "Icon.png"):
        path = resource_path(candidate)
        if os.path.exists(path):
            return QIcon(path)
    return QIcon()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setOrganizationName("MockExamMaker")
    app.setApplicationName("MockExamMaker")

    saved_theme = QSettings().value("UI/theme", "System", type=str) or "System"
    apply_app_theme(saved_theme)

    app_icon = _load_app_icon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

    EULA_text, current_EULA_version = get_EULA_text_and_version()
    settings = QSettings()
    accepted_version = settings.value("EULA/accepted_version", "", type=str)

    if accepted_version != current_EULA_version:
        license_dlg = LicenseDialog(EULA_text=EULA_text, require_acceptance=True)
        if license_dlg.exec() != QDialog.Accepted:
            sys.exit(0)
        settings.setValue("EULA/accepted_version", current_EULA_version)

    window = ExamBuilderWindow()
    window.show()
    window.start_background_update_check()
    sys.exit(app.exec())
