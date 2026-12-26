# Mock Exam Maker (v2.1.0)

A desktop application for teachers to assemble custom mock exam papers and export them as unified, print-ready A4 PDFs.

## Features
- **Sanitized Exam Board Cover Sheets:** Supports **AQA (GCSE)**, **Cambridge (IGCSE & AS-Level)**, and **Pearson Edexcel (IGCSE)** using fillable, trademark-free mock exam cover templates (plus custom/blank cover PDFs). Paper-specific guidance, codes, and official durations pre-fill automatically and can be edited freely before applying.
- **School Logo Inserter:** Insert your school's logo onto the exam cover sheet with automatic board-aware header sizing and live position/size adjustment.
- **Insert Pages or Cropped Questions from Existing PDFs:** Browse any past paper PDF, preview pages, and insert either a full page or drag a selection box to crop a single question.
- **Modular Custom Question Builder (with Live Draft Preview):** Build multi-part questions combining text blocks, diagrams, and auto-labelled subparts (`(a)`, `(b)`, `(i)`...) with marks and dotted/solid answer lines, previewed live while drafting.
- **Screenshots & Clipboard Paste:** Paste screenshots directly from your clipboard (`Ctrl+V`) or insert image files.
- **Lined & Blank Pages:** Insert dotted/solid lined writing pages or intentional `"BLANK PAGE"` sheets for double-sided exam booklets, with live **Total Pages** and **Total Marks** tracking.
- **Live A4 Preview & Layout Inspector:** Fit-to-Page and manual zoom controls (`−` / `Fit` / `+`), multi-page block preview, and live width %, alignment, and vertical shift sliders.
- **Teacher-Friendly Polish:** **System / Light / Dark** theme selector, **Undo / Redo** (`Ctrl+Z` / `Ctrl+Y`), duplicate blocks & subparts, export toggles for page numbers and `"Turn over ►"`, unsaved-changes prompts, and portable `.json` project saves (embedding images, logos, and PDF pages).

## Running from Source
```bash
pip install -r requirements.txt
python main.py
```

## Building Windows Executable
Run `build_mock-exam-maker_app.bat` to collect third-party licenses via `generate_licenses.py` and compile `dist/MockExamMaker.exe` using PyInstaller.

## License
Licensed under the **GNU Affero General Public License v3.0 (AGPL-3.0)**. See `LICENSE` (`LICENSE.txt`), `EULA.txt`, and `THIRD_PARTY_LICENSES.txt` for full licensing details and third-party component notices.
