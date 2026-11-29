
import os
import io
import socket
import random
from datetime import datetime
from functools import wraps

from flask import (
    Flask, render_template, request, redirect,
    url_for, flash, jsonify, send_file
)
from flask_login import (
    LoginManager, login_user, logout_user,
    login_required, current_user
)
from flask_socketio import SocketIO, emit, join_room
from sqlalchemy import inspect, text

import openpyxl
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from deep_translator import GoogleTranslator
import cyrtranslit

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
    """Create missing tables and safely add the new test setting column."""
    with app.app_context():
        db.create_all()

        # db.create_all() does not add columns to an existing table.
        test_columns = {
            column['name']
            for column in inspect(db.engine).get_columns('tests')
        }

        if 'questions_per_student' not in test_columns:
            with db.engine.begin() as connection:
                connection.execute(text(
                    'ALTER TABLE tests '
                    'ADD COLUMN questions_per_student '
                    'INTEGER NOT NULL DEFAULT 30'
                ))

        # Ensure the default accounts exist. Do not overwrite existing passwords.
        if not User.query.filter_by(username='admin').first():
            admin = User(
                full_name='Башкы Администратор',
                username='admin',
                role='admin'
            )
            admin.set_password('admin123')

            teacher = User(
                full_name='Асанов Улан (Мугалим)',
                username='teacher',
                role='teacher'
            )
            teacher.set_password('teacher123')

            student = User(
                full_name='Кадырова Айгерим (Окуучу)',
                username='student',
                role='student'
            )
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
    tests = Test.query.order_by(Test.created_at.desc()).all()
    results = TestResult.query.order_by(TestResult.submitted_at.desc()).all()
    alerts = ProctoringAlert.query.order_by(
        ProctoringAlert.timestamp.desc()
    ).limit(50).all()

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

def translate_text(text_value, language):
    if not text_value:
        return ''

    if language not in ('uz', 'ar'):
        raise ValueError('Тил туура эмес тандалды.')

    translated = GoogleTranslator(
        source='auto',
        target=language
    ).translate(text_value)

    if language == 'uz':
        translated = cyrtranslit.to_cyrillic(translated, 'uz')

    return translated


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

    translated_count = 0
    fields = ('text', 'option_a', 'option_b', 'option_c', 'option_d')

    try:
        for q in test.questions:
            translation = QuestionTranslation.query.filter_by(
                question_id=q.id,
                language=language
            ).first()

            if translation is None:
                translation = QuestionTranslation(
                    question_id=q.id,
                    language=language
                )
                db.session.add(translation)

            changed = False

            for field in fields:
                original_text = getattr(q, field, '') or ''
                existing_text = getattr(translation, field, '') or ''

                # Бош талааны которбойбуз жана даяр котормону сактайбыз.
                if not original_text.strip() or existing_text.strip():
                    continue

                translated_text = translate_text(original_text, language)
                setattr(translation, field, translated_text)
                changed = True

            # Ар бир суроонун котормосун өзүнчө сактайбыз.
            if changed:
                db.session.commit()
                translated_count += 1

        language_name = 'Өзбекче (кирилл)' if language == 'uz' else 'Арабча'
        return jsonify({
            'status': 'success',
            'message': (
                f'{translated_count} суроо {language_name} тилине которулду!'
            )
        })

    except Exception:
        db.session.rollback()
        app.logger.exception('TRANSLATION ERROR')
        return jsonify({
            'status': 'error',
            'message': (
                'Которуу убактылуу токтоду. '
                f'{translated_count} суроо ийгиликтүү сакталды. '
                'Бир аз убакыттан кийин кайра басыңыз.'
            )
        }), 500
# ---------------- ALERTS ----------------

@app.route('/control/alert/review/<int:alert_id>', methods=['POST'])
@login_required
@role_required('admin', 'teacher')
def review_alert(alert_id):
    alert = db.get_or_404(ProctoringAlert, alert_id)
    alert.reviewed = True
    db.session.commit()
    return jsonify({'status': 'ok'})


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

    return render_template(
        'student_dashboard.html',
        tests=tests,
        results=my_results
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

    # Reuse the student's unfinished attempt; never randomize on refresh.
    attempt = TestAttempt.query.filter_by(
        student_id=current_user.id,
        test_id=test.id,
        is_submitted=False
    ).order_by(TestAttempt.started_at.desc()).first()

    if attempt is None:
        available_questions = list(test.questions)
        requested_count = max(int(test.questions_per_student or 30), 1)

        if len(available_questions) < requested_count:
            flash(
                f'Бул тестте {len(available_questions)} суроо бар. '
                f'Ар бир окуучуга {requested_count} суроо керек. '
                'Суроолорду көбөйтүңүз же тесттин санын азайтыңыз.',
                'warning'
            )
            return redirect(url_for('student_dashboard'))

        selected_questions = random.sample(
            available_questions,
            requested_count
        )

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
        q.id: q
        for q in Question.query.filter(
            Question.id.in_(selected_ids),
            Question.test_id == test.id
        ).all()
    }

    # Preserve the originally assigned order.
    selected_questions = [
        questions_by_id[qid]
        for qid in selected_ids
        if qid in questions_by_id
    ]

    if len(selected_questions) != len(selected_ids):
        flash(
            'Тесттин айрым суроолору табылган жок. Мугалимге кайрылыңыз.',
            'danger'
        )
        return redirect(url_for('student_dashboard'))

    localized_questions = []
    for q in selected_questions:
        translation = None
        if language != 'ky':
            translation = QuestionTranslation.query.filter_by(
                question_id=q.id,
                language=language
            ).first()

        localized_questions.append({
            'id': q.id,
            'text': (translation.text if translation and translation.text else q.text),
            'option_a': (translation.option_a if translation and translation.option_a else q.option_a),
            'option_b': (translation.option_b if translation and translation.option_b else q.option_b),
            'option_c': (translation.option_c if translation and translation.option_c else q.option_c),
            'option_d': (translation.option_d if translation and translation.option_d else q.option_d)
        })

    return render_template(
        'take_test.html',
        test=test,
        questions=localized_questions,
        language=language,
        text_direction='rtl' if language == 'ar' else 'ltr'
    )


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

    return jsonify({
        'status': 'success',
        'correct': correct_count,
        'wrong': wrong_count,
        'total': total,
        'percent': score_percent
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
        'Убактысы',
        'Эскертүүлөр саны'
    ])

    results = TestResult.query.all()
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
    pdf = canvas.Canvas(output, pagesize=letter)
    pdf.setFont('Helvetica-Bold', 14)
    pdf.drawString(50, 750, 'TESTPRO - Test Results Report')
    pdf.setFont('Helvetica', 9)

    y = 720
    for result in TestResult.query.all():
        alert_count = ProctoringAlert.query.filter_by(
            student_id=result.student_id,
            test_id=result.test_id
        ).count()

        line = (
            f'Student ID:{result.student_id} | Test ID:{result.test_id} | '
            f'Correct:{result.correct_count}/{result.total_questions} '
            f'({result.score_percent}%) | Alerts:{alert_count}'
        )
        pdf.drawString(40, y, line[:115])
        y -= 18
        if y < 45:
            pdf.showPage()
            pdf.setFont('Helvetica', 9)
            y = 750

    pdf.save()
    output.seek(0)
    return send_file(
        output,
        download_name='TESTPRO_Otchet.pdf',
        as_attachment=True
    )


# ---------------- CAMERA / WEBRTC ----------------

active_streams = {}


def is_supervisor():
    return (
        current_user.is_authenticated
        and current_user.role in ('admin', 'teacher')
    )


@socketio.on('join_admin_room')
def handle_admin_join():
    if is_supervisor():
        join_room('supervisors')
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
    data = data or {}
    if not is_supervisor():
        return

    target_sid = data.get('target_sid')
    if target_sid not in active_streams or 'offer' not in data:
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
        test_id=test_id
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

