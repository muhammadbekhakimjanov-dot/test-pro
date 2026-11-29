
import os
import re
import json
import uuid
from pathlib import Path

from flask import (
    Blueprint, request, render_template,
    redirect, url_for, flash, current_app
)
from flask_login import login_required, current_user
from pypdf import PdfReader
from docx import Document
from openpyxl import load_workbook

from models import db, Test, Question


file_import_bp = Blueprint("file_import", __name__)

ALLOWED_EXTENSIONS = {"pdf", "docx", "xlsx", "txt", "csv"}
MAX_FILE_SIZE = 20 * 1024 * 1024


def dashboard_redirect():
    return redirect(url_for("control_dashboard"))


def allowed_file(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


def can_manage_test(test):
    if current_user.role == "admin":
        return True

    return (
        current_user.role == "teacher"
        and test.teacher_id == current_user.id
    )


def letter(value):
    if value is None:
        return None

    value = str(value).strip().upper()

    mapping = {
        "А": "A",
        "Б": "B",
        "В": "C",
        "Г": "D",
    }

    value = mapping.get(value, value)

    if value in ("A", "B", "C", "D"):
        return value

    return None


def read_file(file_path, extension):
    if extension == "pdf":
        reader = PdfReader(file_path)
        return "\n".join(
            page.extract_text() or ""
            for page in reader.pages
        )

    if extension == "docx":
        document = Document(file_path)
        return "\n".join(
            paragraph.text
            for paragraph in document.paragraphs
        )

    if extension == "xlsx":
        workbook = load_workbook(
            file_path,
            read_only=True,
            data_only=True
        )

        rows = []

        for sheet in workbook.worksheets:
            for row in sheet.iter_rows(values_only=True):
                values = [
                    str(value).strip()
                    if value is not None else ""
                    for value in row
                ]

                if any(values):
                    rows.append("\t".join(values))

        workbook.close()
        return "\n".join(rows)

    if extension == "csv":
        import csv

        with open(
            file_path,
            "r",
            encoding="utf-8-sig",
            errors="replace"
        ) as file:
            return "\n".join(
                "\t".join(row)
                for row in csv.reader(file)
            )

    if extension == "txt":
        with open(
            file_path,
            "r",
            encoding="utf-8-sig",
            errors="replace"
        ) as file:
            return file.read()

    return ""


def parse_questions(text):
    questions = []
    current = None

    question_pattern = re.compile(
        r"^\s*\d+\s*[.)\-:]\s*(.+)$"
    )

    option_pattern = re.compile(
        r"^\s*([A-DАБВГ])\s*[.)\-:]\s*(.+)$",
        re.IGNORECASE
    )

    answer_pattern = re.compile(
        r"^\s*(?:туура жооп|жооп|answer|correct)\s*[:\-]\s*([A-DАБВГ])",
        re.IGNORECASE
    )

    for raw_line in text.splitlines():
        line = raw_line.strip()

        if not line:
            continue

        question_match = question_pattern.match(line)
        option_match = option_pattern.match(line)
        answer_match = answer_pattern.match(line)

        if question_match:
            if current:
                questions.append(current)

            current = {
                "text": question_match.group(1).strip(),
                "a": "",
                "b": "",
                "c": "",
                "d": "",
                "correct": ""
            }

        elif current and option_match:
            key = letter(option_match.group(1)).lower()
            current[key] = option_match.group(2).strip()

        elif current and answer_match:
            current["correct"] = letter(
                answer_match.group(1)
            )

        elif current:
            if not any(current[k] for k in ("a", "b", "c", "d")):
                current["text"] += " " + line

    if current:
        questions.append(current)

    return questions


def parse_excel(text):
    questions = []

    for line in text.splitlines():
        parts = line.split("\t")

        if len(parts) < 5:
            continue

        if parts[0].strip().lower() in (
            "суроо", "question", "суроо тексти"
        ):
            continue

        question = {
            "text": parts[0].strip(),
            "a": parts[1].strip(),
            "b": parts[2].strip(),
            "c": parts[3].strip(),
            "d": parts[4].strip(),
            "correct": letter(parts[5]) if len(parts) > 5 else ""
        }

        if question["text"]:
            questions.append(question)

    return questions


@file_import_bp.route(
    "/control/import/preview",
    methods=["POST"]
)
@login_required
def import_preview():

    if current_user.role not in ("admin", "teacher"):
        flash("Бул аракетке уруксат жок.")
        return dashboard_redirect()

    test_id = request.form.get("test_id", type=int)
    test = db.session.get(Test, test_id)

    if not test or not can_manage_test(test):
        flash("Тест табылган жок же уруксат жок.")
        return dashboard_redirect()

    uploaded_file = request.files.get("file")

    if not uploaded_file or not uploaded_file.filename:
        flash("Файл тандаңыз.")
        return dashboard_redirect()

    if not allowed_file(uploaded_file.filename):
        flash("PDF, DOCX, XLSX, TXT же CSV файл тандаңыз.")
        return dashboard_redirect()

    uploaded_file.stream.seek(0, os.SEEK_END)
    file_size = uploaded_file.stream.tell()
    uploaded_file.stream.seek(0)

    if file_size > MAX_FILE_SIZE:
        flash("Файлдын көлөмү 20 MB ашпашы керек.")
        return dashboard_redirect()

    extension = uploaded_file.filename.rsplit(".", 1)[1].lower()

    staging_dir = Path(current_app.instance_path) / "test_import_staging"
    staging_dir.mkdir(parents=True, exist_ok=True)

    token = uuid.uuid4().hex
    temporary_path = staging_dir / f"{token}.{extension}"

    try:
        uploaded_file.save(temporary_path)

        content = read_file(str(temporary_path), extension)

        if not content.strip():
            flash(
                "Файлдан текст табылган жок. "
                "PDF сканерленген сүрөт болушу мүмкүн."
            )
            return dashboard_redirect()

        if extension in ("xlsx", "csv"):
            questions = parse_excel(content)
        else:
            questions = parse_questions(content)

        if not questions:
            flash(
                "Суроолор табылган жок. "
                "Файлдагы суроолордун түзүлүшүн текшериңиз."
            )
            return dashboard_redirect()

        staging_file = staging_dir / f"{token}.json"

        with open(staging_file, "w", encoding="utf-8") as file:
            json.dump(questions, file, ensure_ascii=False)

        return render_template(
            "review_import.html",
            questions=questions,
            test=test,
            token=token
        )

    except Exception:
        current_app.logger.exception("Import preview error")
        flash("Файлды окууда ката кетти.")
        return dashboard_redirect()

    finally:
        if temporary_path.exists():
            temporary_path.unlink()


@file_import_bp.route(
    "/control/import/save/<token>",
    methods=["POST"]
)
@login_required
def import_save(token):

    if current_user.role not in ("admin", "teacher"):
        flash("Уруксат жок.")
        return dashboard_redirect()

    if not re.fullmatch(r"[a-f0-9]{32}", token):
        flash("Файлдын белгиси туура эмес.")
        return dashboard_redirect()

    staging_dir = Path(current_app.instance_path) / "test_import_staging"
    staging_file = staging_dir / f"{token}.json"

    if not staging_file.exists():
        flash("Импорт файлы табылган жок. Кайра жүктөңүз.")
        return dashboard_redirect()

    try:
        with open(staging_file, "r", encoding="utf-8") as file:
            questions = json.load(file)

        test_id = request.form.get("test_id", type=int)
        test = db.session.get(Test, test_id)

        if not test or not can_manage_test(test):
            flash("Тестке уруксат жок.")
            return dashboard_redirect()

        new_questions = []

        for index, original in enumerate(questions):
            text = request.form.get(f"text_{index}", "").strip()

            option_a = request.form.get(f"a_{index}", "").strip()
            option_b = request.form.get(f"b_{index}", "").strip()
            option_c = request.form.get(f"c_{index}", "").strip()
            option_d = request.form.get(f"d_{index}", "").strip()

            correct = letter(
                request.form.get(f"correct_{index}")
                or original.get("correct")
            )

            if not all([
                text,
                option_a,
                option_b,
                option_c,
                option_d,
                correct
            ]):
                flash(
                    f"{index + 1}-суроодо бош талаа бар. "
                    "Бардык жоопторду толтуруңуз."
                )
                return render_template(
                    "review_import.html",
                    questions=questions,
                    test=test,
                    token=token,
                    form_values=request.form
                )

            new_questions.append(
                Question(
                    test_id=test.id,
                    text=text,
                    option_a=option_a,
                    option_b=option_b,
                    option_c=option_c,
                    option_d=option_d,
                    correct_option=correct
                )
            )

        db.session.add_all(new_questions)
        db.session.commit()

        staging_file.unlink(missing_ok=True)

        flash(
            f"{len(new_questions)} суроо ийгиликтүү сакталды!"
        )

        return dashboard_redirect()

    except Exception:
        db.session.rollback()
        current_app.logger.exception("Import save error")
        flash("Сактоодо ката кетти. Кайра аракет кылыңыз.")
        return dashboard_redirect()
