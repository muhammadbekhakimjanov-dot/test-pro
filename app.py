
import os
import io
import socket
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

import openpyxl
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from deep_translator import GoogleTranslator
import cyrtranslit

from models import (
    db, User, Test, Question,
    QuestionTranslation, TestResult, ProctoringAlert
)


app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get(
    'SECRET_KEY', 'testpro-super-secret-key-2026'
)

database_url = os.environ.get('DATABASE_URL', 'sqlite:///testpro.db')

if database_url.startswith('postgres://'):
    database_url = database_url.replace(
        'postgres://', 'postgresql://', 1
    )

app.config['SQLALCHEMY_DATABASE_URI'] = database_url
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db.init_app(app)

socketio = SocketIO(
    app,
    cors_allowed_origins="*",
    async_mode='threading'
)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'


def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


def role_required(*roles):
    def wrapper(fn):
        @wraps(fn)
        def decorated_view(*args, **kwargs):
            if (
                not current_user.is_authenticated
                or current_user.role not in roles
            ):
                flash(
                    "Бул бөлүмгө кирүүгө уруксатыңыз жок!",
                    "danger"
                )
                return redirect(url_for('login'))

            return fn(*args, **kwargs)

        return decorated_view

    return wrapper


def init_db():
    with app.app_context():
        db.create_all()

        if not User.query.filter_by(username='admin').first():
            admin = User(
                full_name="Башкы Администратор",
                username="admin",
                role="admin"
            )
            admin.set_password("admin123")

            teacher = User(
                full_name="Асанов Улан (Мугалим)",
                username="teacher",
                role="teacher"
            )
            teacher.set_password("teacher123")

            student = User(
                full_name="Кадырова Айгерим (Окуучу)",
                username="student",
                role="student"
            )
            student.set_password("student123")

            db.session.add_all([admin, teacher, student])
            db.session.commit()


try:
    init_db()
except Exception as e:
    print(f"init_db warning: {e}")


def redirect_by_role(role):
    if role in ('admin', 'teacher'):
        return redirect(url_for('control_dashboard'))

    return redirect(url_for('student_dashboard'))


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

        flash("Логин же пароль туура эмес!", "danger")

    return render_template('login.html')


@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))


# ---------------- ADMIN DASHBOARD ----------------

@app.route('/control')
@app.route('/admin')
@app.route('/teacher')
@login_required
@role_required('admin', 'teacher')
def control_dashboard():

    students = User.query.filter_by(role='student').all()
    teachers = User.query.filter_by(role='teacher').all()

    tests = Test.query.order_by(Test.created_at.desc()).all()

    results = TestResult.query.order_by(
        TestResult.submitted_at.desc()
    ).all()

    alerts = ProctoringAlert.query.order_by(
        ProctoringAlert.timestamp.desc()
    ).limit(50).all()

    avg_score = (
        round(sum(r.score_percent for r in results) / len(results), 1)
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
        'mobile_lan_url': f"http://{local_ip}:5000"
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

    if current_user.role != 'admin' and role != 'student':
        role = 'student'

    if not username or not password:
        flash("Логин жана пароль бош болбошу керек!", "danger")

    elif User.query.filter_by(username=username).first():
        flash("Мындай логин мурунтан бар!", "danger")

    else:
        u = User(
            full_name=full_name,
            username=username,
            role=role
        )

        u.set_password(password)

        db.session.add(u)
        db.session.commit()

        flash("Колдонуучу ийгиликтүү кошулду!", "success")

    return redirect(url_for('control_dashboard'))


@app.route('/control/user/delete/<int:user_id>', methods=['POST'])
@login_required
@role_required('admin')
def delete_user(user_id):

    user = db.get_or_404(User, user_id)

    if user.id != current_user.id:
        db.session.delete(user)
        db.session.commit()
        flash("Колдонуучу өчүрүлдү.", "info")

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

    duration = max(duration, 1)

    new_test = Test(
        title=title,
        description=description,
        duration_minutes=duration,
        teacher_id=current_user.id,
        is_published=True
    )

    db.session.add(new_test)
    db.session.commit()

    flash("Жаңы тест түзүлдү! Эми суроолорду кошуңуз.", "success")

    return redirect(url_for('control_dashboard'))


@app.route('/control/test/toggle/<int:test_id>', methods=['POST'])
@login_required
@role_required('admin', 'teacher')
def toggle_test(test_id):

    test = db.get_or_404(Test, test_id)

    test.is_published = not test.is_published

    db.session.commit()

    flash(f"«{test.title}» тестинин абалы өзгөртүлдү.", "info")

    return redirect(url_for('control_dashboard'))


@app.route('/control/test/delete/<int:test_id>', methods=['POST'])
@login_required
@role_required('admin')
def delete_test(test_id):

    test = db.get_or_404(Test, test_id)

    try:
        TestResult.query.filter_by(
            test_id=test.id
        ).delete(synchronize_session=False)

        ProctoringAlert.query.filter_by(
            test_id=test.id
        ).delete(synchronize_session=False)

        db.session.delete(test)
        db.session.commit()

        flash(
            "Тест, суроолор, жыйынтыктар жана эскертүүлөр өчүрүлдү!",
            "success"
        )

    except Exception:
        db.session.rollback()
        app.logger.exception("TEST DELETE ERROR")
        flash("Тестти өчүрүүдө ката чыкты!", "danger")

    return redirect(url_for('control_dashboard'))


@app.route('/control/test/update_time/<int:test_id>', methods=['POST'])
@login_required
@role_required('admin', 'teacher')
def update_test_time(test_id):

    test = db.get_or_404(Test, test_id)

    try:
        new_duration = int(
            request.form.get('duration', test.duration_minutes)
        )
    except (ValueError, TypeError):
        new_duration = test.duration_minutes

    test.duration_minutes = max(new_duration, 1)

    db.session.commit()

    flash(
        f"«{test.title}» тестинин убактысы өзгөртүлдү!",
        "success"
    )

    return redirect(url_for('control_dashboard'))


# ---------------- ADD QUESTION ----------------

@app.route('/control/question/add', methods=['POST'])
@login_required
@role_required('admin', 'teacher')
def add_question():

    try:
        test_id = int(request.form.get('test_id'))

        test = db.get_or_404(Test, test_id)

        if current_user.role == 'teacher' and test.teacher_id != current_user.id:
            flash("Бул тестти өзгөртүүгө уруксатыңыз жок!", "danger")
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

        if not all([
            q.text, q.option_a, q.option_b,
            q.option_c, q.option_d
        ]):
            flash("Суроо жана бардык жооптор толтурулушу керек!", "danger")
            return redirect(url_for('control_dashboard'))

        if q.correct_option not in ('A', 'B', 'C', 'D'):
            flash("Туура жооп A, B, C же D болушу керек!", "danger")
            return redirect(url_for('control_dashboard'))

        db.session.add(q)
        db.session.commit()

        flash("Суроо ийгиликтүү кошулду!", "success")

    except Exception:
        db.session.rollback()
        app.logger.exception("ADD QUESTION ERROR")
        flash("Суроо кошууда ката чыкты!", "danger")

    return redirect(url_for('control_dashboard'))


# ---------------- AUTOMATIC TRANSLATION ----------------

def translate_text(text, language):

    if not text:
        return ""

    target_language = {
        'uz': 'uz',
        'ar': 'ar'
    }.get(language)

    if not target_language:
        raise ValueError("Тил туура эмес тандалды.")

    translated = GoogleTranslator(
        source='auto',
        target=target_language
    ).translate(text)

    # Өзбек тилин кирилл тамгасына өткөрүү
    if language == 'uz':
        translated = cyrtranslit.to_cyrillic(
            translated,
            'uz'
        )

    return translated


@app.route('/control/test/<int:test_id>/translate', methods=['POST'])
@login_required
@role_required('admin', 'teacher')
def translate_test(test_id):

    test = db.get_or_404(Test, test_id)

    if current_user.role == 'teacher' and test.teacher_id != current_user.id:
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

    questions = test.questions

    if not questions:
        return jsonify({
            'status': 'error',
            'message': 'Тестте суроолор жок.'
        }), 400

    try:
        for q in questions:

            translation = QuestionTranslation.query.filter_by(
                question_id=q.id,
                language=language
            ).first()

            if translation is None:
                translation = QuestionTranslation(
                    question_id=q.id,
                    language=language,
                    text='',
                    option_a='',
                    option_b='',
                    option_c='',
                    option_d=''
                )
                db.session.add(translation)

            translation.text = translate_text(q.text, language)
            translation.option_a = translate_text(q.option_a, language)
            translation.option_b = translate_text(q.option_b, language)
            translation.option_c = translate_text(q.option_c, language)
            translation.option_d = translate_text(q.option_d, language)

        db.session.commit()

        language_name = 'Өзбекче (кирилл)' if language == 'uz' else 'Арабча'

        return jsonify({
            'status': 'success',
            'message': f'Тест {language_name} тилине которулду!'
        })

    except Exception:
        db.session.rollback()
        app.logger.exception("TRANSLATION ERROR")

        return jsonify({
            'status': 'error',
            'message': 'Которууда ката чыкты. Интернетти жана котормо кызматын текшериңиз.'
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


# ---------------- STUDENT ----------------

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


@app.route('/student/test/<int:test_id>')
@login_required
@role_required('student')
def take_test(test_id):

    test = db.get_or_404(Test, test_id)

    if not test.is_published:
        flash("Бул тест учурда активдүү эмес.", "warning")
        return redirect(url_for('student_dashboard'))

    if not test.questions:
        flash("Бул тестте азырынча суроолор жок.", "warning")
        return redirect(url_for('student_dashboard'))

    language = request.args.get('lang', 'ky')

    if language not in ('ky', 'uz', 'ar'):
        language = 'ky'

    localized_questions = []

    for q in test.questions:

        translation = None

        if language != 'ky':
            translation = QuestionTranslation.query.filter_by(
                question_id=q.id,
                language=language
            ).first()

        if translation:
            localized_questions.append({
                'id': q.id,
                'text': translation.text,
                'option_a': translation.option_a,
                'option_b': translation.option_b,
                'option_c': translation.option_c,
                'option_d': translation.option_d
            })
        else:
            localized_questions.append({
                'id': q.id,
                'text': q.text,
                'option_a': q.option_a,
                'option_b': q.option_b,
                'option_c': q.option_c,
                'option_d': q.option_d
            })

    return render_template(
        'take_test.html',
        test=test,
        questions=localized_questions,
        language=language,
        text_direction='rtl' if language == 'ar' else 'ltr'
    )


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

    data = request.json or {}
    answers = data.get('answers', {})

    correct_count = 0
    total = len(test.questions)

    for q in test.questions:
        user_ans = answers.get(str(q.id))

        if user_ans == q.correct_option:
            correct_count += 1

    wrong_count = total - correct_count

    score_percent = (
        round((correct_count / total) * 100, 1)
        if total > 0 else 0
    )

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
    ws.title = "Тест Жыйынтыктары"

    ws.append([
        "Окуучунун аты-жөнү",
        "Тесттин аталышы",
        "Туура жооп",
        "Туура эмес",
        "Процент (%)",
        "Убактысы",
        "Эскертүүлөр саны"
    ])

    results = TestResult.query.all()

    for r in results:

        alert_count = ProctoringAlert.query.filter_by(
            student_id=r.student_id,
            test_id=r.test_id
        ).count()

        student_name = (
            r.student.full_name
            if r.student else f"ID:{r.student_id}"
        )

        test_title = (
            r.test.title
            if r.test else f"ID:{r.test_id}"
        )

        submitted_str = (
            r.submitted_at.strftime("%Y-%m-%d %H:%M")
            if r.submitted_at else ""
        )

        ws.append([
            student_name,
            test_title,
            r.correct_count,
            r.wrong_count,
            r.score_percent,
            submitted_str,
            alert_count
        ])

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)

    return send_file(
        output,
        download_name="TESTPRO_Otchet.xlsx",
        as_attachment=True
    )


# ---------------- EXPORT PDF ----------------

@app.route('/export/pdf')
@login_required
@role_required('admin', 'teacher')
def export_pdf():

    output = io.BytesIO()

    p = canvas.Canvas(output, pagesize=letter)

    p.setFont("Helvetica-Bold", 14)
    p.drawString(50, 750, "TESTPRO - Test Jyiintyktary Otchetu")

    p.setFont("Helvetica", 10)

    y = 720

    results = TestResult.query.all()

    for r in results:

        alert_count = ProctoringAlert.query.filter_by(
            student_id=r.student_id,
            test_id=r.test_id
        ).count()

        line = (
            f"Student ID:{r.student_id} | "
            f"Test ID:{r.test_id} | "
            f"Correct:{r.correct_count}/{r.total_questions} "
            f"({r.score_percent}%) | Alerts:{alert_count}"
        )

        p.drawString(50, y, line)

        y -= 20

        if y < 50:
            p.showPage()
            y = 750

    p.save()
    output.seek(0)

    return send_file(
        output,
        download_name="TESTPRO_Otchet.pdf",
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

    emit(
        'webrtc_offer',
        {
            'offer': data['offer'],
            'sender_sid': request.sid,
            'student_name': active_streams.get(
                request.sid, {}
            ).get('student_name', 'Окуучу')
        },
        to=data['target_sid']
    )


@socketio.on('webrtc_answer')
def handle_webrtc_answer(data):

    emit(
        'webrtc_answer',
        {
            'answer': data['answer'],
            'sender_sid': request.sid
        },
        to=data['target_sid']
    )


@socketio.on('webrtc_ice_candidate')
def handle_ice_candidate(data):

    emit(
        'webrtc_ice_candidate',
        {
            'candidate': data['candidate'],
            'sender_sid': request.sid
        },
        to=data['target_sid']
    )


@socketio.on('request_stream')
def handle_request_stream(data):

    if is_supervisor():
        emit(
            'admin_requests_stream',
            {'admin_sid': request.sid},
            to=data['student_sid']
        )


@socketio.on('proctoring_alert')
def handle_proctoring_alert(data):

    if current_user.is_authenticated and current_user.role == 'student':

        data = data or {}

        alert = ProctoringAlert(
            student_id=current_user.id,
            test_id=data.get('test_id'),
            alert_type=data.get('alert_type')
        )

        db.session.add(alert)
        db.session.commit()

        emit(
            'new_alert_notification',
            {
                'student_name': current_user.full_name,
                'alert_type': data.get('alert_type'),
                'timestamp': datetime.now().strftime("%H:%M:%S")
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
