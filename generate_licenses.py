"""Collects the licence texts of all third-party libraries bundled into MockExamMaker.exe
and writes them to a single UTF-8 text file (default: THIRD_PARTY_LICENSES.txt).

Uses only Python's standard library (importlib.metadata) and never writes local
machine paths or usernames into the output.

Usage: python generate_licenses.py [output_path]
"""
import importlib.metadata as md
import os
import re
import sys

# Python packages bundled into MockExamMaker.exe
PACKAGES = [
    "PySide6",
    "PySide6_Essentials",
    "PySide6_Addons",
    "shiboken6",
    "pymupdf",
    "reportlab",
    "pillow",
    "charset-normalizer",
    "pyinstaller",
]

QT_LGPL_PACKAGES = {"pyside6", "pyside6_essentials", "pyside6_addons", "shiboken6"}
LICENSE_FILE = re.compile(r"(^|[\\/])(licen[sc]e|copying|notice)[^\\/]*$", re.IGNORECASE)
BAR = "=" * 78

# Patterns that could accidentally leak local machine paths
LOCAL_PATH_PATTERNS = [
    re.compile(r"[A-Za-z]:\\Users\\[^\s\"']+"),
    re.compile(r"[A-Za-z]:/Users/[^\s\"']+"),
    re.compile(r"/Users/[^\s\"']+"),
    re.compile(r"/home/[^\s\"']+"),
]


def read_text(path: str) -> str:
    with open(path, "rb") as f:
        raw = f.read()
    for enc in ("utf-8-sig", "utf-8", "cp1252"):
        try:
            return raw.decode(enc).strip()
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace").strip()


def sanitize_text(text: str) -> str:
    """Remove any accidental local machine paths or current username from collected text."""
    cleaned = text
    for pat in LOCAL_PATH_PATTERNS:
        cleaned = pat.sub("[local path omitted]", cleaned)
    username = os.environ.get("USERNAME") or os.environ.get("USER") or ""
    if username and len(username) >= 3:
        cleaned = re.sub(
            rf"(?i)[A-Za-z]:[\\/][^\r\n]*?{re.escape(username)}[^\r\n]*",
            "[local path omitted]",
            cleaned,
        )
    return cleaned


def unique_texts(items: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Drop entries with identical normalized text."""
    seen: set[str] = set()
    result: list[tuple[str, str]] = []
    for label, text in items:
        key = re.sub(r"\s+", " ", text)
        if text and key not in seen:
            seen.add(key)
            result.append((label, text))
    return result


def _load_local_lgpl3() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    lgpl_path = os.path.join(here, "licenses", "LGPL-3.0.txt")
    if os.path.isfile(lgpl_path):
        return read_text(lgpl_path)
    return ""


def package_section(name: str, include_lgpl_full: bool = False) -> tuple[str, bool]:
    """Returns (section_text, found_license_text)."""
    try:
        dist = md.distribution(name)
    except md.PackageNotFoundError:
        return f"{BAR}\n{name}\n{BAR}\nNOT INSTALLED - licence could not be collected.\n", False

    meta = dist.metadata
    pkg_title = f"{meta.get('Name', name)} {meta.get('Version', '')}".strip()
    lines = [BAR, pkg_title, BAR]

    homepage = meta.get("Home-page")
    if not homepage:
        for url in meta.get_all("Project-URL") or []:
            homepage = url.split(",", 1)[-1].strip()
            break
    if homepage:
        lines.append(f"Homepage: {homepage}")

    author = meta.get("Author") or meta.get("Author-email")
    if author:
        lines.append(f"Author: {author.strip()}")

    declared = meta.get("License-Expression") or meta.get("License") or ""
    if declared:
        first_line = declared.strip().splitlines()[0]
        if len(first_line) < 140:
            lines.append(f"Declared licence: {first_line}")
    lines.append("")

    items: list[tuple[str, str]] = []
    for f in dist.files or []:
        rel = str(f).replace("\\", "/")
        if LICENSE_FILE.search(rel):
            path = str(dist.locate_file(f))
            if os.path.isfile(path):
                items.append((rel, read_text(path)))

    norm_name = name.lower().replace("-", "_")
    if norm_name in QT_LGPL_PACKAGES:
        if include_lgpl_full:
            lgpl_text = _load_local_lgpl3()
            if lgpl_text:
                items.insert(0, ("GNU Lesser General Public License v3.0 (LGPL-3.0-only)", lgpl_text))
        else:
            items.insert(
                0,
                (
                    "Open-Source Licence Notice",
                    "Used under GNU LGPL-3.0-only / GPL-3.0-only. See the full GNU LGPL-3.0 text "
                    "included under the PySide6 section above and https://www.gnu.org/licenses/gpl-3.0.txt.",
                ),
            )
    elif norm_name == "pymupdf":
        items.append(
            (
                "GNU AGPL-3.0 Reference",
                "PyMuPDF / MuPDF is used under the GNU Affero General Public License v3.0 (AGPL-3.0). "
                "The full verbatim text of the GNU AGPL-3.0 is included in LICENSE.txt "
                "(and in the AGPL-3.0 License tab of Mock Exam Maker).",
            )
        )

    items = unique_texts(items)
    if not items:
        lines.append("NO LICENCE FILE FOUND in the installed package - add the licence text manually.")
        return "\n".join(lines) + "\n", False

    for label, text in items:
        lines.append(f"--- {label} ---")
        lines.append(text)
        lines.append("")
    return "\n".join(lines), True


def python_section() -> tuple[str, bool]:
    path = os.path.join(sys.base_prefix, "LICENSE.txt")
    header = [
        BAR,
        f"Python {sys.version.split()[0]}",
        BAR,
        "Homepage: https://www.python.org",
        "",
    ]
    if os.path.isfile(path):
        return "\n".join(header + [read_text(path), ""]), True
    return "\n".join(header + ["LICENSE.txt not found in the Python install - add the licence text manually.", ""]), False


def main(output_path: str = "THIRD_PARTY_LICENSES.txt", packages: list[str] | None = None) -> int:
    sections: list[str] = []
    problems: list[str] = []

    target_pkgs = packages or PACKAGES
    lgpl_included = False
    for name in target_pkgs:
        is_qt = name.lower().replace("-", "_") in QT_LGPL_PACKAGES
        text, ok = package_section(name, include_lgpl_full=(is_qt and not lgpl_included))
        if is_qt and not lgpl_included:
            lgpl_included = True
        sections.append(text)
        if not ok:
            problems.append(name)

    py_text, py_ok = python_section()
    sections.append(py_text)
    if not py_ok:
        problems.append("Python")

    intro = (
        "THIRD-PARTY LICENSES\n"
        "Mock Exam Maker includes the following third-party open-source components.\n"
        "Each component is governed by its respective licence reproduced below.\n\n"
    )
    final_output = sanitize_text(intro + "\n".join(sections))

    out_dir = os.path.dirname(os.path.abspath(output_path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(final_output)

    print(f"Wrote {output_path} ({len(final_output):,} chars)")
    if problems:
        print("WARNING: licence text missing for: " + ", ".join(problems))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "THIRD_PARTY_LICENSES.txt"))
