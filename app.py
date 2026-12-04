
import os
import io
import socket
import random
import time
from datetime import datetime
from functools import wraps

from flask import (
    Flask, render_template, render_template_string, request, redirect,
    url_for, flash, jsonify, send_file
)
from flask_login import (
    LoginManager, login_user, logout_user,
    login_required, current_user
)
from flask_socketio import SocketIO, emit, join_room
from sqlalchemy import inspect, text

import openpyxl
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import KeepTogether, SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
from deep_translator import GoogleTranslator

from models import (
    db, User, Test, Question,
    QuestionTranslation, TestResult,
    ProctoringAlert, TestAttempt
)
from file_import import file_import_bp

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get(
    'SECRET_KEY', 'testpro-super-secret-key-2026'
)

database_url = os.environ.get('DATABASE_URL', 'sqlite:///testpro.db')
if database_url.startswith('postgres://'):
    database_url = database_url.replace('postgres://', 'postgresql://', 1)

app.config['SQLALCHEMY_DATABASE_URI'] = database_url
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {'pool_pre_ping': True}

POINTS_PER_QUESTION = 2   # ҳар бир тўғри жавоб = 2 балл
PASS_POINTS = 40          # 40 баллдан паст — ўтмайди

_AR = {  # letter: (isolated, final, initial, medial)
    'ء': (0xFE80,), 'آ': (0xFE81, 0xFE82), 'أ': (0xFE83, 0xFE84), 'ؤ': (0xFE85, 0xFE86),
    'إ': (0xFE87, 0xFE88), 'ئ': (0xFE89, 0xFE8A, 0xFE8B, 0xFE8C), 'ا': (0xFE8D, 0xFE8E),
    'ب': (0xFE8F, 0xFE90, 0xFE91, 0xFE92), 'ة': (0xFE93, 0xFE94),
    'ت': (0xFE95, 0xFE96, 0xFE97, 0xFE98), 'ث': (0xFE99, 0xFE9A, 0xFE9B, 0xFE9C),
    'ج': (0xFE9D, 0xFE9E, 0xFE9F, 0xFEA0), 'ح': (0xFEA1, 0xFEA2, 0xFEA3, 0xFEA4),
    'خ': (0xFEA5, 0xFEA6, 0xFEA7, 0xFEA8), 'د': (0xFEA9, 0xFEAA), 'ذ': (0xFEAB, 0xFEAC),
    'ر': (0xFEAD, 0xFEAE), 'ز': (0xFEAF, 0xFEB0),
    'س': (0xFEB1, 0xFEB2, 0xFEB3, 0xFEB4), 'ش': (0xFEB5, 0xFEB6, 0xFEB7, 0xFEB8),
    'ص': (0xFEB9, 0xFEBA, 0xFEBB, 0xFEBC), 'ض': (0xFEBD, 0xFEBE, 0xFEBF, 0xFEC0),
    'ط': (0xFEC1, 0xFEC2, 0xFEC3, 0xFEC4), 'ظ': (0xFEC5, 0xFEC6, 0xFEC7, 0xFEC8),
    'ع': (0xFEC9, 0xFECA, 0xFECB, 0xFECC), 'غ': (0xFECD, 0xFECE, 0xFECF, 0xFED0),
    'ف': (0xFED1, 0xFED2, 0xFED3, 0xFED4), 'ق': (0xFED5, 0xFED6, 0xFED7, 0xFED8),
    'ك': (0xFED9, 0xFEDA, 0xFEDB, 0xFEDC), 'ل': (0xFEDD, 0xFEDE, 0xFEDF, 0xFEE0),
    'م': (0xFEE1, 0xFEE2, 0xFEE3, 0xFEE4), 'ن': (0xFEE5, 0xFEE6, 0xFEE7, 0xFEE8),
    'ه': (0xFEE9, 0xFEEA, 0xFEEB, 0xFEEC), 'و': (0xFEED, 0xFEEE), 'ى': (0xFEEF, 0xFEF0),
    'ي': (0xFEF1, 0xFEF2, 0xFEF3, 0xFEF4),
}
_LAM_ALEF = {'ا': (0xFEFB, 0xFEFC), 'أ': (0xFEF7, 0xFEF8),
             'إ': (0xFEF9, 0xFEFA), 'آ': (0xFEF5, 0xFEF6)}


def _is_ar(ch):
    return '\u0600' <= ch <= '\u06ff'


def _shape_arabic_run(run):
    """Join Arabic letters and return them in visual (right-to-left) order."""
    run = ''.join(c for c in run if not ('\u064b' <= c <= '\u0652'))
    out = []
    i = 0
    prev_joins = False
    while i < len(run):
        ch = run[i]
        forms = _AR.get(ch)
        if forms is None:
            out.append(ch)
            prev_joins = False
            i += 1
            continue
        if ch == 'ل' and i + 1 < len(run) and run[i + 1] in _LAM_ALEF:
            iso, fin = _LAM_ALEF[run[i + 1]]
            out.append(chr(fin if prev_joins else iso))
            prev_joins = False
            i += 2
            continue
        dual = len(forms) == 4
        nxt = run[i + 1] if i + 1 < len(run) else ''
        next_joins = nxt in _AR and len(_AR[nxt]) > 1
        if dual and prev_joins and next_joins:
            code = forms[3]
        elif dual and next_joins:
            code = forms[2]
        elif prev_joins and len(forms) > 1:
            code = forms[1]
        else:
            code = forms[0]
        out.append(chr(code))
        prev_joins = dual
        i += 1
    return ''.join(out[::-1])


def pdf_text(value):
    """Text for the PDF: escape markup, join Arabic letters and write them right-to-left."""
    from xml.sax.saxutils import escape
    value = '' if value is None else str(value)
    if not any(_is_ar(c) for c in value):
        return escape(value)
    runs, cur, cur_ar = [], '', None
    for c in value:
        is_ar = _is_ar(c) or (c == ' ' and bool(cur_ar))
        if cur_ar is None:
            cur, cur_ar = c, is_ar
        elif is_ar == cur_ar:
            cur += c
        else:
            runs.append((cur, cur_ar))
            cur, cur_ar = c, is_ar
    runs.append((cur, cur_ar))
    has_other = any(c.isalpha() and not _is_ar(c) for c in value)
    shaped = [_shape_arabic_run(r) if ar else r for r, ar in runs]
    if not has_other:                 # only Arabic -> whole line right-to-left
        shaped = shaped[::-1]
    return escape(''.join(shaped))


db.init_app(app)

# TESTPRO файлдан суроо импорттоо системасы
app.register_blueprint(file_import_bp)

socketio = SocketIO(
    app,
    cors_allowed_origins="*",
    async_mode='threading'
)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'


# ---------------- IP ADDRESS ----------------

def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


# ---------------- DATABASE ----------------

@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


def init_db():
    """Create missing tables and safely add columns without deleting data."""
    with app.app_context():
        db.create_all()

        additions = {
            'tests': {
                'questions_per_student': 'INTEGER NOT NULL DEFAULT 30',
            },
            'test_attempts': {
                'retake_allowed': 'BOOLEAN NOT NULL DEFAULT FALSE',
                'retake_allowed_by_id': 'INTEGER NULL',
                'retake_allowed_at': 'TIMESTAMP NULL',
                'retake_consumed_at': 'TIMESTAMP NULL',
            },
        }

        inspector = inspect(db.engine)
        with db.engine.begin() as connection:
            for table_name, columns_to_add in additions.items():
                existing = {c['name'] for c in inspector.get_columns(table_name)}
                for column_name, column_type in columns_to_add.items():
                    if column_name not in existing:
                        connection.execute(text(
                            f'ALTER TABLE {table_name} ADD COLUMN {column_name} {column_type}'
                        ))

        if not User.query.filter_by(username='admin').first():
            admin = User(full_name='Башкы Администратор', username='admin', role='admin')
            admin.set_password('admin123')
            teacher = User(full_name='Асанов Улан (Мугалим)', username='teacher', role='teacher')
            teacher.set_password('teacher123')
            student = User(full_name='Кадырова Айгерим (Окуучу)', username='student', role='student')
            student.set_password('student123')
            db.session.add_all([admin, teacher, student])
            db.session.commit()


try:
    init_db()
except Exception:
    app.logger.exception('DATABASE INITIALIZATION ERROR')


# ---------------- ROLE CHECK ----------------

def role_required(*roles):
    def wrapper(fn):
        @wraps(fn)
        def decorated_view(*args, **kwargs):
            if (
                not current_user.is_authenticated
                or current_user.role not in roles
            ):
                flash('Бул бөлүмгө кирүүгө уруксатыңыз жок!', 'danger')
                return redirect(url_for('login'))
            return fn(*args, **kwargs)
        return decorated_view
    return wrapper


def redirect_by_role(role):
    if role in ('admin', 'teacher'):
        return redirect(url_for('control_dashboard'))
    return redirect(url_for('student_dashboard'))


def can_manage_test(test):
    return current_user.role == 'admin' or test.teacher_id == current_user.id


def visible_test_ids():
    """None = all tests (admin). Teachers only see their own tests."""
    if current_user.role == 'admin':
        return None
    return [t.id for t in Test.query.filter_by(teacher_id=current_user.id).all()]


# ---------------- LOGIN ----------------

@app.route('/', methods=['GET', 'POST'])
@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect_by_role(current_user.role)

    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        user = User.query.filter_by(username=username).first()

        if user and user.check_password(password):
            login_user(user)
            return redirect_by_role(user.role)

        flash('Логин же пароль туура эмес!', 'danger')

    return render_template('login.html')


@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))


# ---------------- ADMIN / TEACHER DASHBOARD ----------------

@app.route('/control')
@app.route('/admin')
@app.route('/teacher')
@login_required
@role_required('admin', 'teacher')
def control_dashboard():
    students = User.query.filter_by(role='student').all()
    teachers = User.query.filter_by(role='teacher').all()
    ids = visible_test_ids()

    tests_q = Test.query
    results_q = TestResult.query
    alerts_q = ProctoringAlert.query
    attempts_q = TestAttempt.query
    if ids is not None:
        tests_q = tests_q.filter(Test.id.in_(ids))
        results_q = results_q.filter(TestResult.test_id.in_(ids))
        alerts_q = alerts_q.filter(ProctoringAlert.test_id.in_(ids))
        attempts_q = attempts_q.filter(TestAttempt.test_id.in_(ids))

    tests = tests_q.order_by(Test.created_at.desc()).all()
    results = results_q.order_by(TestResult.submitted_at.desc()).all()
    alerts = alerts_q.order_by(ProctoringAlert.timestamp.desc()).limit(50).all()
    attempts = attempts_q.order_by(TestAttempt.started_at.desc()).all()

    avg_score = (
        round(sum(r.score_percent or 0 for r in results) / len(results), 1)
        if results else 0
    )

    stats = {
        'students_count': len(students),
        'teachers_count': len(teachers),
        'tests_count': len(tests),
        'completed_count': len(results),
        'avg_score': avg_score
    }

    local_ip = get_local_ip()
    share_links = {
        'localhost_url': request.host_url.rstrip('/'),
        'mobile_lan_url': f'http://{local_ip}:5000'
    }

    return render_template(
        'unified_dashboard.html',
        stats=stats,
        students=students,
        teachers=teachers,
        tests=tests,
        results=results,
        attempts=attempts,
        alerts=alerts,
        share_links=share_links
    )


# ---------------- USERS ----------------

@app.route('/control/user/add', methods=['POST'])
@login_required
@role_required('admin', 'teacher')
def add_user():
    full_name = (request.form.get('full_name') or '').strip()
    username = (request.form.get('username') or '').strip()
    password = request.form.get('password') or ''
    role = request.form.get('role') or 'student'

    if current_user.role != 'admin':
        role = 'student'

    if role not in ('admin', 'teacher', 'student'):
        role = 'student'

    if not full_name or not username or not password:
        flash('Аты-жөнү, логин жана пароль толтурулушу керек!', 'danger')
    elif User.query.filter_by(username=username).first():
        flash('Мындай логин мурунтан бар!', 'danger')
    else:
        user = User(full_name=full_name, username=username, role=role)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        flash('Колдонуучу ийгиликтүү кошулду!', 'success')

    return redirect(url_for('control_dashboard'))


@app.route('/control/user/delete/<int:user_id>', methods=['POST'])
@login_required
@role_required('admin')
def delete_user(user_id):
    user = db.get_or_404(User, user_id)

    if user.id == current_user.id:
        flash('Өз аккаунтуңузду өчүрө албайсыз!', 'warning')
        return redirect(url_for('control_dashboard'))

    if user.role in ('teacher', 'admin') and Test.query.filter_by(teacher_id=user.id).count():
        flash('Бул мугалимдин тесттери бар. Адегенде тесттерди өчүрүңүз.', 'warning')
        return redirect(url_for('control_dashboard'))

    # Remove references that would break the foreign key on PostgreSQL.
    TestAttempt.query.filter_by(retake_allowed_by_id=user.id).update(
        {'retake_allowed_by_id': None}, synchronize_session=False
    )

    # Delete dependent records before deleting the user.
    TestAttempt.query.filter_by(student_id=user.id).delete(
        synchronize_session=False
    )
    TestResult.query.filter_by(student_id=user.id).delete(
        synchronize_session=False
    )
    ProctoringAlert.query.filter_by(student_id=user.id).delete(
        synchronize_session=False
    )

    db.session.delete(user)
    db.session.commit()
    flash('Колдонуучу өчүрүлдү.', 'info')
    return redirect(url_for('control_dashboard'))


# ---------------- TESTS ----------------

@app.route('/control/test/create', methods=['POST'])
@login_required
@role_required('admin', 'teacher')
def create_test():
    title = (request.form.get('title') or '').strip()
    description = (request.form.get('description') or '').strip()

    try:
        duration = int(request.form.get('duration', 20))
    except (ValueError, TypeError):
        duration = 20

    try:
        questions_count = int(
            request.form.get('questions_per_student', 30)
        )
    except (ValueError, TypeError):
        questions_count = 30

    if not title:
        flash('Тесттин аталышын жазыңыз!', 'danger')
        return redirect(url_for('control_dashboard'))

    if duration < 1 or questions_count < 1:
        flash('Убакыт жана суроолордун саны 1ден кем болбошу керек!', 'danger')
        return redirect(url_for('control_dashboard'))

    new_test = Test(
        title=title,
        description=description,
        duration_minutes=duration,
        questions_per_student=questions_count,
        teacher_id=current_user.id,
        is_published=True
    )
    db.session.add(new_test)
    db.session.commit()

    flash(
        f'Тест түзүлдү! Ар бир окуучуга {questions_count} суроо берилет.',
        'success'
    )
    return redirect(url_for('control_dashboard'))


# This endpoint is used by unified_dashboard.html.
@app.route(
    '/control/test/update_questions_count/<int:test_id>',
    methods=['POST']
)
@login_required
@role_required('admin', 'teacher')
def update_test_questions_count(test_id):
    test = db.get_or_404(Test, test_id)

    if not can_manage_test(test):
        flash('Бул тестти өзгөртүүгө уруксатыңыз жок!', 'danger')
        return redirect(url_for('control_dashboard'))

    try:
        new_count = int(request.form.get('questions_per_student', ''))
    except (ValueError, TypeError):
        new_count = 0

    if new_count < 1:
        flash('Суроолордун саны 1ден кем болбошу керек!', 'danger')
    else:
        test.questions_per_student = new_count
        db.session.commit()
        flash(
            f'«{test.title}» тестине ар бир окуучу үчүн '
            f'{new_count} суроо коюлду.',
            'success'
        )

    return redirect(url_for('control_dashboard'))


@app.route('/control/test/toggle/<int:test_id>', methods=['POST'])
@login_required
@role_required('admin', 'teacher')
def toggle_test(test_id):
    test = db.get_or_404(Test, test_id)

    if not can_manage_test(test):
        flash('Бул тестти өзгөртүүгө уруксатыңыз жок!', 'danger')
        return redirect(url_for('control_dashboard'))

    test.is_published = not test.is_published
    db.session.commit()
    flash(f'«{test.title}» тестинин абалы өзгөртүлдү.', 'info')
    return redirect(url_for('control_dashboard'))


@app.route('/control/test/delete/<int:test_id>', methods=['POST'])
@login_required
@role_required('admin')
def delete_test(test_id):
    test = db.get_or_404(Test, test_id)

    try:
        TestAttempt.query.filter_by(test_id=test.id).delete(
            synchronize_session=False
        )
        TestResult.query.filter_by(test_id=test.id).delete(
            synchronize_session=False
        )
        ProctoringAlert.query.filter_by(test_id=test.id).delete(
            synchronize_session=False
        )
        db.session.delete(test)
        db.session.commit()
        flash('Тест, суроолор, жыйынтыктар жана эскертүүлөр өчүрүлдү!', 'success')
    except Exception:
        db.session.rollback()
        app.logger.exception('TEST DELETE ERROR')
        flash('Тестти өчүрүүдө ката чыкты!', 'danger')

    return redirect(url_for('control_dashboard'))


@app.route('/control/test/update_time/<int:test_id>', methods=['POST'])
@login_required
@role_required('admin', 'teacher')
def update_test_time(test_id):
    test = db.get_or_404(Test, test_id)

    if not can_manage_test(test):
        flash('Бул тестти өзгөртүүгө уруксатыңыз жок!', 'danger')
        return redirect(url_for('control_dashboard'))

    try:
        new_duration = int(
            request.form.get('duration', test.duration_minutes)
        )
    except (ValueError, TypeError):
        new_duration = test.duration_minutes

    if new_duration < 1:
        flash('Тесттин убактысы 1 мүнөттөн кем болбошу керек!', 'danger')
    else:
        test.duration_minutes = new_duration
        db.session.commit()
        flash(f'«{test.title}» тестинин убактысы өзгөртүлдү!', 'success')

    return redirect(url_for('control_dashboard'))


# ---------------- ADD QUESTION ----------------

@app.route('/control/question/add', methods=['POST'])
@login_required
@role_required('admin', 'teacher')
def add_question():
    try:
        test_id = int(request.form.get('test_id'))
        test = db.get_or_404(Test, test_id)

        if not can_manage_test(test):
            flash('Бул тестти өзгөртүүгө уруксатыңыз жок!', 'danger')
            return redirect(url_for('control_dashboard'))

        q = Question(
            test_id=test_id,
            text=(request.form.get('text') or '').strip(),
            option_a=(request.form.get('option_a') or '').strip(),
            option_b=(request.form.get('option_b') or '').strip(),
            option_c=(request.form.get('option_c') or '').strip(),
            option_d=(request.form.get('option_d') or '').strip(),
            correct_option=(request.form.get('correct_option') or 'A').strip().upper()
        )

        if not all([q.text, q.option_a, q.option_b, q.option_c, q.option_d]):
            flash('Суроо жана бардык жооптор толтурулушу керек!', 'danger')
            return redirect(url_for('control_dashboard'))

        if q.correct_option not in ('A', 'B', 'C', 'D'):
            flash('Туура жооп A, B, C же D болушу керек!', 'danger')
            return redirect(url_for('control_dashboard'))

        db.session.add(q)
        db.session.commit()
        flash('Суроо ийгиликтүү кошулду!', 'success')

    except Exception:
        db.session.rollback()
        app.logger.exception('ADD QUESTION ERROR')
        flash('Суроо кошууда ката чыкты!', 'danger')

    return redirect(url_for('control_dashboard'))


# ---------------- AUTOMATIC TRANSLATION ----------------

_UZ_APOS = "\u02bb\u02bc\u2018\u2019`\u00b4\u02b9'"


def uz_latin_to_cyrillic(text_value):
    """Own Uzbek Latin -> Cyrillic converter (does not depend on cyrtranslit)."""
    for ch in _UZ_APOS:
        text_value = text_value.replace(ch, "'")

    pairs = [
        ("O'", "\u040e"), ("o'", "\u045e"), ("G'", "\u0492"), ("g'", "\u0493"),
        ("Sh", "\u0428"), ("SH", "\u0428"), ("sh", "\u0448"),
        ("Ch", "\u0427"), ("CH", "\u0427"), ("ch", "\u0447"),
        ("Yo", "\u0401"), ("yo", "\u0451"), ("Yu", "\u042e"), ("yu", "\u044e"),
        ("Ya", "\u042f"), ("ya", "\u044f"), ("Ts", "\u0426"), ("ts", "\u0446"),
    ]
    single = {
        "a": "\u0430", "b": "\u0431", "d": "\u0434", "e": "\u0435", "f": "\u0444",
        "g": "\u0433", "h": "\u04b3", "i": "\u0438", "j": "\u0436", "k": "\u043a",
        "l": "\u043b", "m": "\u043c", "n": "\u043d", "o": "\u043e", "p": "\u043f",
        "q": "\u049b", "r": "\u0440", "s": "\u0441", "t": "\u0442", "u": "\u0443",
        "v": "\u0432", "x": "\u0445", "y": "\u0439", "z": "\u0437", "'": "\u044a",
    }
    out = []
    i = 0
    n = len(text_value)
    while i < n:
        two = text_value[i:i + 2]
        hit = next((c for l, c in pairs if two == l), None)
        if hit in ("\u0401", "\u0451") and text_value[i + 2:i + 3] == "'":
            hit = None   # yo' = й + ў, not ё
        if hit:
            out.append(hit)
            i += 2
            continue
        ch = text_value[i]
        low = ch.lower()
        if low in single:
            prev_is_letter = i > 0 and text_value[i - 1].isalpha()
            if low == "e" and not prev_is_letter:
                mapped = "\u044d"          # word-initial e -> э
            else:
                mapped = single[low]
            out.append(mapped.upper() if ch.isupper() else mapped)
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def translate_text(text_value, language):
    if not text_value:
        return ''

    if language not in ('uz', 'ar'):
        raise ValueError('Тил туура эмес тандалды.')

    last_error = None
    translated = None
    for attempt in range(6):
        try:
            time.sleep(0.5)    # Google allows only ~5 requests per second
            translated = GoogleTranslator(
                source='auto', target=language
            ).translate(text_value[:4900])
            break
        except Exception as exc:
            last_error = exc
            time.sleep(2 + attempt * 2)   # back off: 2,4,6,8,10 sec
    else:
        raise last_error

    if translated is None:
        translated = ''

    if language == 'uz':
        translated = uz_latin_to_cyrillic(translated)

    return translated


TRANSLATE_BATCH = 2   # questions per request (keeps each request short)


@app.route('/control/test/<int:test_id>/translate', methods=['POST'])
@login_required
@role_required('admin', 'teacher')
def translate_test(test_id):
    test = db.get_or_404(Test, test_id)

    if not can_manage_test(test):
        return jsonify({
            'status': 'error',
            'message': 'Бул тестти которууга уруксатыңыз жок!'
        }), 403

    language = request.form.get('language') or ''
    if language not in ('uz', 'ar'):
        return jsonify({
            'status': 'error',
            'message': 'Тил туура эмес тандалды.'
        }), 400

    if not test.questions:
        return jsonify({
            'status': 'error',
            'message': 'Тестте суроолор жок.'
        }), 400

    fields = ('text', 'option_a', 'option_b', 'option_c', 'option_d')

    def needs_work(q, translation):
        for field in fields:
            original = (getattr(q, field, '') or '').strip()
            existing = (getattr(translation, field, '') or '').strip() if translation else ''
            if original and not existing:
                return True
        return False

    translations = {
        t.question_id: t for t in QuestionTranslation.query.filter(
            QuestionTranslation.question_id.in_([q.id for q in test.questions]),
            QuestionTranslation.language == language
        ).all()
    }
    pending = [q for q in test.questions if needs_work(q, translations.get(q.id))]
    total = len(test.questions)

    translated_now = 0
    try:
        for q in pending[:TRANSLATE_BATCH]:
            translation = translations.get(q.id)
            if translation is None:
                translation = QuestionTranslation(question_id=q.id, language=language)
                db.session.add(translation)

            for field in fields:
                original_text = getattr(q, field, '') or ''
                existing_text = getattr(translation, field, '') or ''
                if not original_text.strip() or existing_text.strip():
                    continue
                setattr(translation, field, translate_text(original_text, language))
                db.session.commit()      # save every field right away

            translated_now += 1

        remaining = max(len(pending) - translated_now, 0)
        return jsonify({
            'status': 'success',
            'translated_now': translated_now,
            'remaining': remaining,
            'total': total,
            'done': total - remaining,
            'message': (
                'Бардык суроолор которулду!' if remaining == 0
                else f'{total - remaining}/{total} суроо которулду...'
            )
        })

    except Exception:
        db.session.rollback()
        app.logger.exception('TRANSLATION ERROR')
        return jsonify({
            'status': 'error',
            'retry': True,
            'message': (
                'Google которгуч бир аз тыным сурады. '
                'Бир аз күтүп, кайра басыңыз - даяр котормолор сакталган.'
            )
        }), 500


# ---------------- ALERTS ----------------

@app.route('/control/alert/review/<int:alert_id>', methods=['POST'])
@login_required
@role_required('admin', 'teacher')
def review_alert(alert_id):
    alert = db.get_or_404(ProctoringAlert, alert_id)
    if not can_manage_test(alert.test):
        return jsonify({'status': 'error'}), 403
    alert.reviewed = True
    db.session.commit()
    return jsonify({'status': 'ok'})




# ---------------- RETAKE PERMISSIONS ----------------

@app.route('/control/retakes')
@login_required
@role_required('admin', 'teacher')
def retake_management():
    query = TestAttempt.query.order_by(TestAttempt.started_at.desc())
    if current_user.role == 'teacher':
        query = query.join(Test, TestAttempt.test_id == Test.id).filter(
            Test.teacher_id == current_user.id
        )
    seen = set()
    attempts = []
    for a in query.all():       # newest first -> keep only the latest per student+test
        key = (a.student_id, a.test_id)
        if a.is_submitted and key not in seen:
            seen.add(key)
            attempts.append(a)
    return render_template_string("""
    <!doctype html><html lang="ky"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>TESTPRO — Кайра тапшыруу уруксаты</title>
    <style>
    body{font-family:Arial,sans-serif;background:#f4f6fb;margin:0;padding:20px;color:#172033}
    .wrap{max-width:1100px;margin:auto;background:white;padding:22px;border-radius:14px;box-shadow:0 5px 24px #0001}
    h2{margin-top:0} .back{display:inline-block;margin-bottom:18px;color:#2457c5}
    .tablewrap{overflow-x:auto}table{width:100%;border-collapse:collapse;min-width:760px}
    th,td{padding:11px;border-bottom:1px solid #e5e8ef;text-align:left;font-size:14px}
    th{background:#f2f5fa}button{border:0;background:#176b45;color:white;padding:9px 13px;border-radius:8px;cursor:pointer}
    .yes{color:#087443;font-weight:bold}.no{color:#a33}.muted{color:#667085}
    </style></head><body><div class="wrap">
    <a class="back" href="{{ url_for('control_dashboard') }}">← Башкаруу панелине кайтуу</a>
    <h2>Окуучулардын тестти кайра тапшыруу уруксаты</h2>
    <p class="muted">Тестти кайра тапшырууга уруксат берүү үчүн тиешелүү баскычты басыңыз.</p>
    <div class="tablewrap"><table><thead><tr><th>Окуучу</th><th>Тест</th><th>Аракет</th><th>Тапшырган убакыт</th><th>Уруксат</th><th>Аракет</th></tr></thead><tbody>
    {% for a in attempts %}{% if a.is_submitted %}<tr>
    <td>{{ a.student.full_name if a.student else '—' }}</td>
    <td>{{ a.test.title if a.test else '—' }}</td><td>#{{ a.id }}</td>
    <td>{{ a.submitted_at.strftime('%d.%m.%Y %H:%M') if a.submitted_at else '—' }}</td>
    <td>{% if a.retake_allowed %}<span class="yes">Уруксат берилген</span>{% else %}<span class="no">Уруксат жок</span>{% endif %}</td>
    <td>{% if a.retake_allowed %}Күтүүдө{% else %}<form method="post" action="{{ url_for('allow_retake', attempt_id=a.id) }}" onsubmit="return confirm('Бул окуучуга кайра тапшырууга уруксат бересизби?')"><button type="submit">Уруксат берүү</button></form>{% endif %}</td>
    </tr>{% endif %}{% else %}<tr><td colspan="6">Азырынча тапшырылган тест жок.</td></tr>{% endfor %}
    </tbody></table></div></div></body></html>
    """, attempts=attempts)


@app.route('/control/attempt/<int:attempt_id>/allow-retake', methods=['POST'])
@login_required
@role_required('admin', 'teacher')
def allow_retake(attempt_id):
    attempt = db.get_or_404(TestAttempt, attempt_id)
    latest = TestAttempt.query.filter_by(
        student_id=attempt.student_id, test_id=attempt.test_id, is_submitted=True
    ).order_by(TestAttempt.submitted_at.desc(), TestAttempt.id.desc()).first()
    if latest is not None:
        attempt = latest
    if not can_manage_test(attempt.test):
        flash('Бул тестке уруксат берүү укугуңуз жок.', 'danger')
        return redirect(url_for('retake_management'))
    if not attempt.is_submitted:
        flash('Окуучу тестти али тапшыра элек.', 'warning')
        return redirect(url_for('retake_management'))
    attempt.retake_allowed = True
    attempt.retake_allowed_by_id = current_user.id
    attempt.retake_allowed_at = datetime.utcnow()
    attempt.retake_consumed_at = None
    db.session.commit()
    flash('Окуучуга тестти кайра тапшырууга уруксат берилди.', 'success')
    return redirect(url_for('retake_management'))


# ---------------- STUDENT DASHBOARD ----------------

@app.route('/student')
@login_required
@role_required('student')
def student_dashboard():
    tests = Test.query.filter_by(
        is_published=True
    ).order_by(Test.created_at.desc()).all()

    my_results = TestResult.query.filter_by(
        student_id=current_user.id
    ).order_by(TestResult.submitted_at.desc()).all()

    done = {}
    for a in TestAttempt.query.filter_by(
        student_id=current_user.id, is_submitted=True
    ).order_by(TestAttempt.submitted_at.asc(), TestAttempt.id.asc()).all():
        done[a.test_id] = bool(a.retake_allowed)   # last one wins = latest attempt
    in_progress = {
        a.test_id for a in TestAttempt.query.filter_by(
            student_id=current_user.id, is_submitted=False
        ).all()
    }
    # locked = already submitted, no retake permission, nothing in progress
    locked_ids = {
        tid for tid, allowed in done.items()
        if not allowed and tid not in in_progress
    }

    return render_template(
        'student_dashboard.html',
        tests=tests,
        results=my_results,
        locked_ids=locked_ids
    )


# ---------------- TAKE TEST ----------------

@app.route('/student/test/<int:test_id>')
@login_required
@role_required('student')
def take_test(test_id):
    test = db.get_or_404(Test, test_id)

    if not test.is_published:
        flash('Бул тест учурда активдүү эмес.', 'warning')
        return redirect(url_for('student_dashboard'))

    language = request.args.get('lang', 'ky')
    if language not in ('ky', 'uz', 'ar'):
        language = 'ky'

    # If an unfinished attempt exists, resume it without changing questions.
    attempt = TestAttempt.query.filter_by(
        student_id=current_user.id, test_id=test.id, is_submitted=False
    ).order_by(TestAttempt.started_at.desc()).first()

    if attempt is None:
        latest_submitted = TestAttempt.query.filter_by(
            student_id=current_user.id, test_id=test.id, is_submitted=True
        ).order_by(TestAttempt.submitted_at.desc(), TestAttempt.id.desc()).first()

        if latest_submitted is not None:
            if not latest_submitted.retake_allowed:
                flash('Сиз бул тестти мурда тапшыргансыз. Кайра тапшыруу үчүн мугалимден уруксат алыңыз.', 'warning')
                return redirect(url_for('student_dashboard'))
            # Consume the one-time permission, retaining approver and timestamp for audit.
            latest_submitted.retake_allowed = False
            latest_submitted.retake_consumed_at = datetime.utcnow()
            db.session.flush()

        available_questions = list(test.questions)
        requested_count = max(int(test.questions_per_student or 30), 1)
        if len(available_questions) < requested_count:
            flash(
                f'Бул тестте {len(available_questions)} суроо бар. Ар бир окуучуга {requested_count} суроо керек. Суроолорду көбөйтүңүз же тесттин санын азайтыңыз.',
                'warning'
            )
            db.session.rollback()
            return redirect(url_for('student_dashboard'))

        selected_questions = random.sample(available_questions, requested_count)
        attempt = TestAttempt(
            student_id=current_user.id,
            test_id=test.id,
            selected_question_ids=[q.id for q in selected_questions],
            is_submitted=False
        )
        db.session.add(attempt)
        db.session.commit()

    selected_ids = attempt.selected_question_ids or []
    if not selected_ids:
        flash('Бул аракетте суроолор сакталган эмес. Мугалимге кайрылыңыз.', 'danger')
        return redirect(url_for('student_dashboard'))

    questions_by_id = {
        q.id: q for q in Question.query.filter(
            Question.id.in_(selected_ids), Question.test_id == test.id
        ).all()
    }
    selected_questions = [questions_by_id[qid] for qid in selected_ids if qid in questions_by_id]
    if len(selected_questions) != len(selected_ids):
        flash('Тесттин айрым суроолору табылган жок. Мугалимге кайрылыңыз.', 'danger')
        return redirect(url_for('student_dashboard'))

    localized_questions, _missing = localize_questions(selected_questions, language)

    duration_seconds = int(test.duration_minutes or 20) * 60
    elapsed = (datetime.utcnow() - attempt.started_at).total_seconds()
    remaining_seconds = max(int(duration_seconds - elapsed), 0)

    return render_template(
        'take_test.html', test=test, questions=localized_questions,
        language=language, text_direction='rtl' if language == 'ar' else 'ltr',
        remaining_seconds=remaining_seconds
    )


def localize_questions(questions, language):
    """Return (list of dicts, number of questions that have no translation)."""
    translations = {}
    if language != 'ky' and questions:
        translations = {
            t.question_id: t for t in QuestionTranslation.query.filter(
                QuestionTranslation.question_id.in_([q.id for q in questions]),
                QuestionTranslation.language == language
            ).all()
        }

    result = []
    missing = 0
    for q in questions:
        tr = translations.get(q.id)
        if language != 'ky' and not (tr and tr.text):
            missing += 1
        result.append({
            'id': q.id,
            'text': tr.text if tr and tr.text else q.text,
            'option_a': tr.option_a if tr and tr.option_a else q.option_a,
            'option_b': tr.option_b if tr and tr.option_b else q.option_b,
            'option_c': tr.option_c if tr and tr.option_c else q.option_c,
            'option_d': tr.option_d if tr and tr.option_d else q.option_d,
        })
    return result, missing


@app.route('/student/test/<int:test_id>/questions')
@login_required
@role_required('student')
def test_questions_json(test_id):
    """Lets the page switch language WITHOUT reloading (camera keeps running)."""
    test = db.get_or_404(Test, test_id)
    language = request.args.get('lang', 'ky')
    if language not in ('ky', 'uz', 'ar'):
        language = 'ky'

    attempt = TestAttempt.query.filter_by(
        student_id=current_user.id, test_id=test.id, is_submitted=False
    ).order_by(TestAttempt.started_at.desc()).first()
    if attempt is None:
        return jsonify({'status': 'error', 'message': 'Активдүү аракет жок.'}), 400

    ids = attempt.selected_question_ids or []
    by_id = {q.id: q for q in Question.query.filter(
        Question.id.in_(ids), Question.test_id == test.id).all()}
    ordered = [by_id[i] for i in ids if i in by_id]
    items, missing = localize_questions(ordered, language)
    return jsonify({
        'status': 'success', 'language': language,
        'questions': items, 'missing': missing, 'total': len(items)
    })

# ---------------- SUBMIT TEST ----------------

@app.route('/student/test/<int:test_id>/submit', methods=['POST'])
@login_required
@role_required('student')
def submit_test(test_id):
    test = db.get_or_404(Test, test_id)

    if not test.is_published:
        return jsonify({
            'status': 'error',
            'message': 'Бул тест активдүү эмес.'
        }), 403

    attempt = TestAttempt.query.filter_by(
        student_id=current_user.id,
        test_id=test.id,
        is_submitted=False
    ).order_by(TestAttempt.started_at.desc()).first()

    if attempt is None:
        return jsonify({
            'status': 'error',
            'message': 'Активдүү тест аракети табылган жок же тест мурда тапшырылган.'
        }), 400

    data = request.get_json(silent=True) or {}
    answers = data.get('answers', {})

    if not isinstance(answers, dict):
        return jsonify({
            'status': 'error',
            'message': 'Жооптордун форматы туура эмес.'
        }), 400

    selected_ids = attempt.selected_question_ids or []
    if not selected_ids:
        return jsonify({
            'status': 'error',
            'message': 'Тандалган суроолор табылган жок.'
        }), 400

    selected_questions = Question.query.filter(
        Question.id.in_(selected_ids),
        Question.test_id == test.id
    ).all()

    questions_by_id = {q.id: q for q in selected_questions}
    if len(questions_by_id) != len(selected_ids):
        return jsonify({
            'status': 'error',
            'message': 'Тесттин суроолору өзгөртүлгөн. Мугалимге кайрылыңыз.'
        }), 400

    correct_count = 0
    total = len(selected_ids)

    for question_id in selected_ids:
        question = questions_by_id[question_id]
        user_answer = answers.get(str(question.id))
        if (
            isinstance(user_answer, str)
            and user_answer.upper() in ('A', 'B', 'C', 'D')
            and user_answer.upper() == question.correct_option
        ):
            correct_count += 1

    wrong_count = total - correct_count
    score_percent = round((correct_count / total) * 100, 1) if total else 0

    # Mark attempt submitted and save its result in one transaction.
    attempt.is_submitted = True
    attempt.submitted_at = datetime.utcnow()

    result = TestResult(
        student_id=current_user.id,
        test_id=test.id,
        correct_count=correct_count,
        wrong_count=wrong_count,
        total_questions=total,
        score_percent=score_percent
    )
    db.session.add(result)
    db.session.commit()

    points = correct_count * POINTS_PER_QUESTION
    return jsonify({
        'status': 'success',
        'correct': correct_count,
        'wrong': wrong_count,
        'total': total,
        'percent': score_percent,
        'points': points,
        'passed': points >= PASS_POINTS,
        'pass_mark': PASS_POINTS
    })


# ---------------- EXPORT EXCEL ----------------

@app.route('/export/excel')
@login_required
@role_required('admin', 'teacher')
def export_excel():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Тест Жыйынтыктары'
    ws.append([
        'Окуучунун аты-жөнү',
        'Тесттин аталышы',
        'Туура жооп',
        'Туура эмес',
        'Жалпы суроо',
        'Процент (%)',
        'Баллы (2 балл/туура жооп)',
        'Жыйынтык',
        'Убактысы',
        'Эскертүүлөр саны'
    ])

    ids = visible_test_ids()
    results_q = TestResult.query
    if ids is not None:
        results_q = results_q.filter(TestResult.test_id.in_(ids))
    results = results_q.all()
    for result in results:
        alert_count = ProctoringAlert.query.filter_by(
            student_id=result.student_id,
            test_id=result.test_id
        ).count()

        ws.append([
            result.student.full_name if result.student else f'ID:{result.student_id}',
            result.test.title if result.test else f'ID:{result.test_id}',
            result.correct_count,
            result.wrong_count,
            result.total_questions,
            result.score_percent,
            (result.correct_count or 0) * POINTS_PER_QUESTION,
            'Ўтди' if (result.correct_count or 0) * POINTS_PER_QUESTION >= PASS_POINTS else 'Ўтмади',
            result.submitted_at.strftime('%Y-%m-%d %H:%M') if result.submitted_at else '',
            alert_count
        ])

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return send_file(
        output,
        download_name='TESTPRO_Otchet.xlsx',
        as_attachment=True
    )


# ---------------- EXPORT PDF ----------------

@app.route('/export/pdf')
@login_required
@role_required('admin', 'teacher')
def export_pdf():
    output = io.BytesIO()
    base_dir = os.path.dirname(os.path.abspath(__file__))
    font_candidates = [
        os.path.join(base_dir, 'DejaVuSans.ttf'),
        '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',   # Linux / Render
        os.path.join(os.environ.get('WINDIR', 'C:/Windows'), 'Fonts', 'arial.ttf'),
    ]
    # An empty/corrupt file must not be used (that caused the PDF error).
    font_path = next(
        (p for p in font_candidates if os.path.exists(p) and os.path.getsize(p) > 10000),
        None
    )
    if not font_path:
        flash('PDF үчүн DejaVuSans.ttf шрифти табылган жок. Аны app.py менен бир папкага коюңуз.', 'danger')
        return redirect(url_for('control_dashboard'))

    try:
        pdfmetrics.registerFont(TTFont('TESTPRO_KY', font_path))
    except Exception:
        # A font may already be registered in a long-running worker.
        pass

    doc = SimpleDocTemplate(
        output, pagesize=A4, rightMargin=15*mm, leftMargin=15*mm,
        topMargin=14*mm, bottomMargin=16*mm
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        'KyTitle', parent=styles['Title'], fontName='TESTPRO_KY',
        fontSize=13, leading=19, alignment=TA_CENTER, spaceAfter=4
    )
    normal = ParagraphStyle(
        'KyNormal', parent=styles['Normal'], fontName='TESTPRO_KY',
        fontSize=8, leading=11
    )
    small = ParagraphStyle(
        'KySmall', parent=normal, fontSize=8, leading=10
    )
    center_small = ParagraphStyle(
        'KyCenterSmall', parent=normal, alignment=TA_CENTER
    )

    ids = visible_test_ids()
    results_q = TestResult.query
    if ids is not None:
        results_q = results_q.filter(TestResult.test_id.in_(ids))
    results = results_q.order_by(TestResult.submitted_at.asc()).all()
    story = [
        Paragraph(
            'Имам Аль-Бухарий медресеси окуучуларынын логика сабагынан '
            'тапшырган тесттеринин жыйынтыгы', title_style
        ),
        Spacer(1, 6*mm)
    ]
    data = [[
        Paragraph('№', small), Paragraph('Окуучунун аты-жөнү', small),
        Paragraph('Тест', small), Paragraph('Туура', small),
        Paragraph('Жалпы', small), Paragraph('Балл', small),
        Paragraph('Жыйынтык', small), Paragraph('Датасы', small)
    ]]
    passed_count = 0
    failed_count = 0
    for i, r in enumerate(results, 1):
        points = (r.correct_count or 0) * POINTS_PER_QUESTION
        passed = points >= PASS_POINTS
        passed_count += int(passed)
        failed_count += int(not passed)
        data.append([
            str(i),
            Paragraph(pdf_text(r.student.full_name if r.student else '—'), small),
            Paragraph(pdf_text(r.test.title if r.test else '—'), small),
            str(r.correct_count or 0), str(r.total_questions or 0),
            str(points),
            Paragraph(
                '<font color="#15803d">Өттү</font>' if passed
                else '<font color="#b91c1c">Өткөн жок</font>', small
            ),
            r.submitted_at.strftime('%d.%m.%Y') if r.submitted_at else '—'
        ])

    table = Table(data, repeatRows=1, colWidths=[8*mm, 42*mm, 36*mm, 14*mm, 16*mm, 13*mm, 23*mm, 22*mm])
    table.setStyle(TableStyle([
        ('FONTNAME', (0,0), (-1,-1), 'TESTPRO_KY'),
        ('FONTSIZE', (0,0), (-1,-1), 8),
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#e8edf5')),
        ('TEXTCOLOR', (0,0), (-1,0), colors.HexColor('#172033')),
        ('GRID', (0,0), (-1,-1), 0.35, colors.HexColor('#aab3c2')),
        ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('ALIGN', (0,0), (0,-1), 'CENTER'),
        ('ALIGN', (3,1), (5,-1), 'CENTER'),
        ('ALIGN', (6,1), (7,-1), 'CENTER'),
        ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, colors.HexColor('#f8f9fc')]),
        ('LEFTPADDING', (0,0), (-1,-1), 4),
        ('RIGHTPADDING', (0,0), (-1,-1), 4),
        ('TOPPADDING', (0,0), (-1,-1), 5),
        ('BOTTOMPADDING', (0,0), (-1,-1), 5),
    ]))
    story.extend([table, Spacer(1, 6*mm)])
    story.append(Paragraph(
        f'Тест тапшыргандар: {len(results)}. '
        f'Өткөндөр: {passed_count}. Өтпөгөндөр: {failed_count}. '
        f'(Ар бир туура жооп — {POINTS_PER_QUESTION} балл, '
        f'өтүү чеги — {PASS_POINTS} балл.)', normal
    ))

    sign_style = ParagraphStyle(
        'KySign', parent=normal, fontSize=10, leading=14
    )
    signatures = [
        [Paragraph('Мудир: <b>Султанов Жамалиддин</b>', sign_style)],
        [Paragraph('Кол тамгасы: ______________________', sign_style)],
        [Paragraph('Мугалим: <b>Абдиллажанов Сирожиддин</b>', sign_style)],
        [Paragraph('Кол тамгасы: ______________________', sign_style)],
        [Paragraph('Датасы: ____ / ____ / ________', sign_style)],
    ]
    sign_table = Table(
        signatures, colWidths=[130*mm],
        rowHeights=[9*mm, 14*mm, 20*mm, 14*mm, 10*mm], hAlign='LEFT'
    )
    sign_table.setStyle(TableStyle([
        ('FONTNAME', (0,0), (-1,-1), 'TESTPRO_KY'),
        ('VALIGN', (0,0), (-1,-1), 'BOTTOM'),
        ('LEFTPADDING', (0,0), (-1,-1), 4),
    ]))
    story.append(Spacer(1, 25*mm))
    story.append(KeepTogether(sign_table))
    doc.build(story)
    output.seek(0)
    return send_file(output, download_name='TESTPRO_Natija_A4.pdf', as_attachment=True, mimetype='application/pdf')


# ---------------- CAMERA / WEBRTC ----------------

active_streams = {}
supervisor_sids = set()


def is_supervisor():
    return (
        current_user.is_authenticated
        and current_user.role in ('admin', 'teacher')
    )


@socketio.on('join_admin_room')
def handle_admin_join():
    if is_supervisor():
        join_room('supervisors')
        supervisor_sids.add(request.sid)
        join_room('admins')
        emit('active_students_list', active_streams)


@socketio.on('student_stream_ready')
def handle_student_ready(data):
    if current_user.is_authenticated and current_user.role == 'student':
        data = data or {}
        active_streams[request.sid] = {
            'student_id': current_user.id,
            'student_name': current_user.full_name,
            'test_id': data.get('test_id'),
            'test_title': data.get('test_title')
        }
        emit(
            'new_student_stream',
            {
                'sid': request.sid,
                'student_name': current_user.full_name,
                'test_title': data.get('test_title')
            },
            room='supervisors'
        )


@socketio.on('webrtc_offer')
def handle_webrtc_offer(data):
    """Student sends the offer to the supervisor who requested the stream."""
    data = data or {}
    if not current_user.is_authenticated or 'offer' not in data:
        return

    target_sid = data.get('target_sid')
    if not target_sid:
        return

    # Only a student that is registered as streaming may send an offer,
    # and only to a supervisor socket.
    if request.sid not in active_streams or target_sid not in supervisor_sids:
        return

    emit(
        'webrtc_offer',
        {
            'offer': data['offer'],
            'sender_sid': request.sid,
            'student_name': current_user.full_name
        },
        to=target_sid
    )


@socketio.on('webrtc_answer')
def handle_webrtc_answer(data):
    data = data or {}
    if not current_user.is_authenticated:
        return

    target_sid = data.get('target_sid')
    if target_sid:
        emit(
            'webrtc_answer',
            {
                'answer': data.get('answer'),
                'sender_sid': request.sid
            },
            to=target_sid
        )


@socketio.on('webrtc_ice_candidate')
def handle_ice_candidate(data):
    data = data or {}
    if not current_user.is_authenticated:
        return

    target_sid = data.get('target_sid')
    if target_sid:
        emit(
            'webrtc_ice_candidate',
            {
                'candidate': data.get('candidate'),
                'sender_sid': request.sid
            },
            to=target_sid
        )


@socketio.on('request_stream')
def handle_request_stream(data):
    data = data or {}
    if is_supervisor():
        student_sid = data.get('student_sid')
        if student_sid in active_streams:
            emit(
                'admin_requests_stream',
                {'admin_sid': request.sid},
                to=student_sid
            )


@socketio.on('proctoring_alert')
def handle_proctoring_alert(data):
    if not (current_user.is_authenticated and current_user.role == 'student'):
        return

    data = data or {}
    try:
        test_id = int(data.get('test_id'))
    except (ValueError, TypeError):
        return

    # Only accept alerts for an existing attempt belonging to this student.
    attempt = TestAttempt.query.filter_by(
        student_id=current_user.id,
        test_id=test_id,
        is_submitted=False
    ).first()
    if not attempt:
        return

    alert = ProctoringAlert(
        student_id=current_user.id,
        test_id=test_id,
        alert_type=str(data.get('alert_type', 'Белгисиз'))[:100]
    )
    db.session.add(alert)
    db.session.commit()

    emit(
        'new_alert_notification',
        {
            'student_name': current_user.full_name,
            'alert_type': alert.alert_type,
            'timestamp': datetime.now().strftime('%H:%M:%S')
        },
        room='supervisors'
    )


@socketio.on('disconnect')
def handle_disconnect():
    supervisor_sids.discard(request.sid)
    if request.sid in active_streams:
        info = active_streams.pop(request.sid)
        emit(
            'student_stream_disconnected',
            {
                'sid': request.sid,
                'student_name': info['student_name']
            },
            room='supervisors'
        )


# ---------------- START SERVER ----------------

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    socketio.run(
        app,
        host='0.0.0.0',
        port=port,
        debug=False
    )

