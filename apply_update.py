import os

os.makedirs("templates", exist_ok=True)
os.makedirs("static/js", exist_ok=True)
os.makedirs("static/css", exist_ok=True)

# 1. app.py жаңыртуу
with open("app.py", "w", encoding="utf-8") as f:
    f.write("""import io
import socket
from datetime import datetime
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, send_file
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from flask_socketio import SocketIO, emit, join_room
import openpyxl
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from models import db, User, Test, Question, TestResult, ProctoringAlert

app = Flask(__name__)
app.config['SECRET_KEY'] = 'testpro-super-secret-key-2026'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///testpro.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db.init_app(app)
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading', transports=['polling'])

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
    return User.query.get(int(user_id))


def role_required(*roles):
    def wrapper(fn):
        @wraps(fn)
        def decorated_view(*args, **kwargs):
            if not current_user.is_authenticated or current_user.role not in roles:
                flash("Бул бөлүмгө кирүүгө уруксатыңыз жок!", "danger")
                return redirect(url_for('login'))
            return fn(*args, **kwargs)
        return decorated_view
    return wrapper


def init_db():
    with app.app_context():
        db.create_all()
        if not User.query.filter_by(username='admin').first():
            admin = User(full_name="Башкы Администратор", username="admin", role="admin")
            admin.set_password("admin123")
            teacher = User(full_name="Асанов Улан (Мугалим)", username="teacher", role="teacher")
            teacher.set_password("teacher123")
            student = User(full_name="Кадырова Айгерим (Окуучу)", username="student", role="student")
            student.set_password("student123")
            db.session.add_all([admin, teacher, student])
            db.session.commit()


def redirect_by_role(role):
    if role in ('admin', 'teacher'):
        return redirect(url_for('control_dashboard'))
    return redirect(url_for('student_dashboard'))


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
    alerts = ProctoringAlert.query.order_by(ProctoringAlert.timestamp.desc()).limit(50).all()

    avg_score = round(sum(r.score_percent for r in results) / len(results), 1) if results else 0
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

    if User.query.filter_by(username=username).first():
        flash("Мындай логин мурунтан бар!", "danger")
    else:
        u = User(full_name=full_name, username=username, role=role)
        u.set_password(password)
        db.session.add(u)
        db.session.commit()
        flash("Колдонуучу ийгиликтүү кошулду!", "success")
    return redirect(url_for('control_dashboard'))


@app.route('/control/user/delete/<int:user_id>', methods=['POST'])
@login_required
@role_required('admin')
def delete_user(user_id):
    user = User.query.get_or_404(user_id)
    if user.id != current_user.id:
        db.session.delete(user)
        db.session.commit()
        flash("Колдонуучу өчүрүлдү.", "info")
    return redirect(url_for('control_dashboard'))


@app.route('/control/test/create', methods=['POST'])
@login_required
@role_required('admin', 'teacher')
def create_test():
    title = (request.form.get('title') or '').strip()
    description = (request.form.get('description') or '').strip()
    duration = int(request.form.get('duration', 20))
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
    test = Test.query.get_or_404(test_id)
    test.is_published = not test.is_published
    db.session.commit()
    flash(f"«{test.title}» тестинин абалы өзгөртүлдү.", "info")
    return redirect(url_for('control_dashboard'))


@app.route('/control/test/delete/<int:test_id>', methods=['POST'])
@login_required
@role_required('admin', 'teacher')
def delete_test(test_id):
    test = Test.query.get_or_404(test_id)
    db.session.delete(test)
    db.session.commit()
    flash("Тест өчүрүлдү.", "info")
    return redirect(url_for('control_dashboard'))


@app.route('/control/question/add', methods=['POST'])
@login_required
@role_required('admin', 'teacher')
def add_question():
    test_id = int(request.form.get('test_id'))
    q = Question(
        test_id=test_id,
        text=(request.form.get('text') or '').strip(),
        option_a=(request.form.get('option_a') or '').strip(),
        option_b=(request.form.get('option_b') or '').strip(),
        option_c=(request.form.get('option_c') or '').strip(),
        option_d=(request.form.get('option_d') or '').strip(),
        correct_option=request.form.get('correct_option')
    )
    db.session.add(q)
    db.session.commit()
    flash("Суроо кошулду!", "success")
    return redirect(url_for('control_dashboard'))


@app.route('/control/alert/review/<int:alert_id>', methods=['POST'])
@login_required
@role_required('admin', 'teacher')
def review_alert(alert_id):
    alert = ProctoringAlert.query.get_or_404(alert_id)
    alert.reviewed = True
    db.session.commit()
    return jsonify({'status': 'ok'})


@app.route('/student')
@login_required
@role_required('student')
def student_dashboard():
    tests = Test.query.filter_by(is_published=True).order_by(Test.created_at.desc()).all()
    my_results = TestResult.query.filter_by(student_id=current_user.id).order_by(TestResult.submitted_at.desc()).all()
    return render_template('student_dashboard.html', tests=tests, results=my_results)


@app.route('/student/test/<int:test_id>')
@login_required
@role_required('student')
def take_test(test_id):
    test = Test.query.get_or_404(test_id)
    if not test.is_published:
        flash("Бул тест учурда активдүү эмес.", "warning")
        return redirect(url_for('student_dashboard'))
    if not test.questions:
        flash("Бул тестте азырынча суроолор жок.", "warning")
        return redirect(url_for('student_dashboard'))
    return render_template('take_test.html', test=test)


@app.route('/student/test/<int:test_id>/submit', methods=['POST'])
@login_required
@role_required('student')
def submit_test(test_id):
    test = Test.query.get_or_404(test_id)
    data = request.json or {}
    answers = data.get('answers', {})

    correct_count = 0
    total = len(test.questions)
    for q in test.questions:
        user_ans = answers.get(str(q.id))
        if user_ans == q.correct_option:
            correct_count += 1

    wrong_count = total - correct_count
    score_percent = round((correct_count / total) * 100, 1) if total > 0 else 0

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


@app.route('/export/excel')
@login_required
@role_required('admin', 'teacher')
def export_excel():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Тест Жыйынтыктары"
    ws.append(["Окуучунун аты-жөнү", "Тесттин аталышы", "Туура жооп", "Туура эмес", "Процент (%)", "Убактысы", "Эскертүүлөр саны"])

    results = TestResult.query.all()
    for r in results:
        alert_count = ProctoringAlert.query.filter_by(student_id=r.student_id, test_id=r.test_id).count()
        ws.append([
            r.student.full_name,
            r.test.title,
            r.correct_count,
            r.wrong_count,
            r.score_percent,
            r.submitted_at.strftime("%Y-%m-%d %H:%M"),
            alert_count
        ])

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return send_file(output, download_name="TESTPRO_Otchet.xlsx", as_attachment=True)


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
        alert_count = ProctoringAlert.query.filter_by(student_id=r.student_id, test_id=r.test_id).count()
        line = f"Student ID:{r.student_id} | Test ID:{r.test_id} | Correct:{r.correct_count}/{r.total_questions} ({r.score_percent}%) | Alerts:{alert_count}"
        p.drawString(50, y, line)
        y -= 20
        if y < 50:
            p.showPage()
            y = 750
    p.save()
    output.seek(0)
    return send_file(output, download_name="TESTPRO_Otchet.pdf", as_attachment=True)


active_streams = {}


def is_supervisor():
    return current_user.is_authenticated and current_user.role in ('admin', 'teacher')


@socketio.on('join_admin_room')
def handle_admin_join():
    if is_supervisor():
        join_room('supervisors')
        join_room('admins')
        emit('active_students_list', active_streams)


@socketio.on('student_stream_ready')
def handle_student_ready(data):
    if current_user.is_authenticated and current_user.role == 'student':
        active_streams[request.sid] = {
            'student_id': current_user.id,
            'student_name': current_user.full_name,
            'test_id': data.get('test_id'),
            'test_title': data.get('test_title')
        }
        emit('new_student_stream', {
            'sid': request.sid,
            'student_name': current_user.full_name,
            'test_title': data.get('test_title')
        }, room='supervisors')


@socketio.on('webrtc_offer')
def handle_webrtc_offer(data):
    emit('webrtc_offer', {
        'offer': data['offer'],
        'sender_sid': request.sid,
        'student_name': active_streams.get(request.sid, {}).get('student_name', 'Окуучу')
    }, to=data['target_sid'])


@socketio.on('webrtc_answer')
def handle_webrtc_answer(data):
    emit('webrtc_answer', {
        'answer': data['answer'],
        'sender_sid': request.sid
    }, to=data['target_sid'])


@socketio.on('webrtc_ice_candidate')
def handle_ice_candidate(data):
    emit('webrtc_ice_candidate', {
        'candidate': data['candidate'],
        'sender_sid': request.sid
    }, to=data['target_sid'])


@socketio.on('request_stream')
def handle_request_stream(data):
    emit('admin_requests_stream', {'admin_sid': request.sid}, to=data['student_sid'])


@socketio.on('proctoring_alert')
def handle_proctoring_alert(data):
    if current_user.is_authenticated and current_user.role == 'student':
        alert = ProctoringAlert(
            student_id=current_user.id,
            test_id=data.get('test_id'),
            alert_type=data.get('alert_type')
        )
        db.session.add(alert)
        db.session.commit()

        emit('new_alert_notification', {
            'student_name': current_user.full_name,
            'alert_type': data.get('alert_type'),
            'timestamp': datetime.now().strftime("%H:%M:%S")
        }, room='supervisors')


@socketio.on('disconnect')
def handle_disconnect():
    if request.sid in active_streams:
        info = active_streams.pop(request.sid)
        emit('student_stream_disconnected', {
            'sid': request.sid,
            'student_name': info['student_name']
        }, room='supervisors')


if __name__ == '__main__':
    init_db()
    socketio.run(app, host='0.0.0.0', port=5000, debug=True)
""")

# 2. templates/base.html
with open("templates/base.html", "w", encoding="utf-8") as f:
    f.write("""<!DOCTYPE html>
<html lang="ky">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>TESTPRO — Бирдиктүү Башкаруу Панели</title>
    <link rel="stylesheet" href="{{ url_for('static', filename='css/style.css') }}">
    <script src="https://cdn.socket.io/4.7.5/socket.io.min.js"></script>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
</head>
<body>
    {% if current_user.is_authenticated %}
    <aside class="sidebar" id="sidebar">
        <div class="sidebar-header">TESTPRO</div>
        <ul class="sidebar-menu">
            {% if current_user.role in ('admin', 'teacher') %}
                <li><a href="#sec-home" class="active">Жалпы көрүнүш</a></li>
                <li><a href="#sec-tests">Тест жана суроолор</a></li>
                <li><a href="#sec-cameras">Түз камера</a></li>
                <li><a href="#sec-alerts">Шектүү аракеттер</a></li>
                <li><a href="#sec-users">Окуучулар жана шилтеме</a></li>
                <li><a href="#sec-reports">Жыйынтыктар</a></li>
            {% else %}
                <li><a href="{{ url_for('student_dashboard') }}" class="active">Менин тесттерим</a></li>
            {% endif %}
            <li><a href="{{ url_for('logout') }}" style="color: #f87171;">Системадан чыгуу</a></li>
        </ul>
    </aside>
    {% endif %}

    <main class="main-content" style="{% if not current_user.is_authenticated %}margin-left:0; width:100%;{% endif %}">
        {% if current_user.is_authenticated %}
        <div class="topbar">
            <button class="menu-toggle" onclick="document.getElementById('sidebar').classList.toggle('open')">☰</button>
            <div><strong>Колдонуучу:</strong> {{ current_user.full_name }} ({{ current_user.role|upper }})</div>
            <a href="{{ url_for('logout') }}" class="btn btn-danger btn-sm">Чыгуу</a>
        </div>
        {% endif %}

        {% with messages = get_flashed_messages(with_categories=true) %}
            {% if messages %}
                {% for category, message in messages %}
                    <div class="panel" style="border-left: 5px solid #0284c7; padding: 12px 20px;">{{ message }}</div>
                {% endfor %}
            {% endif %}
        {% endwith %}

        {% block content %}{% endblock %}
    </main>
</body>
</html>
""")

# 3. templates/unified_dashboard.html
with open("templates/unified_dashboard.html", "w", encoding="utf-8") as f:
    f.write("""{% extends "base.html" %}
{% block content %}

<div id="sec-home" class="stats-grid">
    <div class="stat-card"><h3>Окуучулар</h3><div class="value">{{ stats.students_count }}</div></div>
    <div class="stat-card"><h3>Тесттер</h3><div class="value">{{ stats.tests_count }}</div></div>
    <div class="stat-card"><h3>Тапшырылды</h3><div class="value">{{ stats.completed_count }}</div></div>
    <div class="stat-card"><h3>Орточо балл</h3><div class="value">{{ stats.avg_score }}%</div></div>
    <div class="stat-card" style="border-top-color: #10b981;"><h3>Түз камера</h3><div class="value" id="live-cam-count">0</div></div>
</div>

<div class="panel">
    <div class="panel-title">Окуучуларга жөнөтүү шилтемеси (Телефон жана Браузер)</div>
    <p style="font-size: 13px; color: #475569; margin-bottom: 12px;">
        Окуучунун телефону сиздин компьютер менен бир Wi-Fi тармагында болсо, <strong>Телефон (Wi-Fi)</strong> шилтемесин жөнөтүңүз:
    </p>
    <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 12px;">
        <div>
            <label style="font-size: 12px; color: #64748b;">Телефон (Wi-Fi) дареги:</label>
            <div style="display: flex; gap: 8px;">
                <input type="text" id="lanLinkInput" value="{{ share_links.mobile_lan_url }}" readonly style="margin-bottom: 0;">
                <button type="button" class="btn btn-primary btn-sm" onclick="copyLink('lanLinkInput')">Көчүрүү</button>
            </div>
        </div>
        <div>
            <label style="font-size: 12px; color: #64748b;">Компьютер дареги:</label>
            <div style="display: flex; gap: 8px;">
                <input type="text" id="localLinkInput" value="{{ share_links.localhost_url }}" readonly style="margin-bottom: 0;">
                <button type="button" class="btn btn-primary btn-sm" onclick="copyLink('localLinkInput')">Көчүрүү</button>
            </div>
        </div>
    </div>
</div>

<div id="sec-cameras" class="panel">
    <div class="panel-title">
        <span>Камера көзөмөлү — Түз эфир (WebRTC)</span>
        <span class="badge-ok">Активдүү</span>
    </div>
    <div class="camera-grid" id="admin-camera-grid"></div>
</div>

<div id="sec-alerts" class="panel">
    <div class="panel-title">Шектүү аракеттер боюнча эскертүүлөр</div>
    <div class="table-responsive">
        <table>
            <thead>
                <tr><th>Убактысы</th><th>Окуучу</th><th>Эскертүү</th><th>Абалы</th></tr>
            </thead>
            <tbody id="alerts-table-body">
                {% for a in alerts %}
                <tr>
                    <td>{{ a.timestamp.strftime('%H:%M:%S') }}</td>
                    <td>{{ a.student.full_name }}</td>
                    <td><span class="badge-alert">{{ a.alert_type }}</span></td>
                    <td>
                        {% if not a.reviewed %}
                        <button onclick="markReviewed({{ a.id }}, this)" class="btn btn-primary btn-sm">Текшерилди</button>
                        {% else %}
                        <span class="badge-ok">Текшерилген</span>
                        {% endif %}
                    </td>
                </tr>
                {% endfor %}
            </tbody>
        </table>
    </div>
</div>

<div id="sec-tests" class="panel">
    <div class="panel-title">1) Жаңы тест түзүү</div>
    <form action="{{ url_for('create_test') }}" method="POST" style="display: grid; grid-template-columns: 2fr 2fr 1fr 1fr; gap: 12px;">
        <input type="text" name="title" placeholder="Тесттин аталышы" required>
        <input type="text" name="description" placeholder="Кыскача маалымат (милдеттүү эмес)">
        <input type="number" name="duration" placeholder="Мүнөт" value="20" min="1" required>
        <button type="submit" class="btn btn-primary" style="height: 42px;">Түзүү</button>
    </form>

    <div class="table-responsive" style="margin-top: 18px;">
        <table>
            <thead>
                <tr><th>Тест</th><th>Суроолор</th><th>Убакыт</th><th>Абалы</th><th>Башкаруу</th></tr>
            </thead>
            <tbody>
                {% for t in tests %}
                <tr>
                    <td><strong>{{ t.title }}</strong></td>
                    <td>{{ t.questions|length }}</td>
                    <td>{{ t.duration_minutes }} мүн</td>
                    <td>
                        {% if t.is_published %}
                        <span class="badge-ok">Жарыяланган</span>
                        {% else %}
                        <span class="badge-alert">Токтотулган</span>
                        {% endif %}
                    </td>
                    <td style="display: flex; gap: 6px; flex-wrap: wrap;">
                        <form action="{{ url_for('toggle_test', test_id=t.id) }}" method="POST" style="display:inline;">
                            <button class="btn btn-primary btn-sm">{{ "Өчүрүү" if t.is_published else "Жарыялоо" }}</button>
                        </form>
                        <form action="{{ url_for('delete_test', test_id=t.id) }}" method="POST" style="display:inline;" onsubmit="return confirm('Өчүрөсүзбү?')">
                            <button class="btn btn-danger btn-sm">Өчүрүү</button>
                        </form>
                    </td>
                </tr>
                {% endfor %}
            </tbody>
        </table>
    </div>
</div>

<div class="panel">
    <div class="panel-title">2) Тестке суроо жана жооп варианттарын кошуу</div>
    <form action="{{ url_for('add_question') }}" method="POST">
        <label>Тестти тандаңыз:</label>
        <select name="test_id" required>
            {% for t in tests %}
                <option value="{{ t.id }}">{{ t.title }} ({{ t.questions|length }} суроо)</option>
            {% endfor %}
        </select>

        <label>Суроонун тексти:</label>
        <textarea name="text" rows="2" placeholder="Суроону жазыңыз..." required></textarea>

        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px;">
            <input type="text" name="option_a" placeholder="А варианты" required>
            <input type="text" name="option_b" placeholder="Б варианты" required>
            <input type="text" name="option_c" placeholder="В варианты" required>
            <input type="text" name="option_d" placeholder="Г варианты" required>
        </div>

        <label>Туура жооп:</label>
        <select name="correct_option" required>
            <option value="A">А варианты</option>
            <option value="B">Б варианты</option>
            <option value="C">В варианты</option>
            <option value="D">Г варианты</option>
        </select>

        <button type="submit" class="btn btn-success">Суроону сактоо</button>
    </form>
</div>

<div id="sec-users" class="panel">
    <div class="panel-title">Окуучу кошуу жана тизме</div>
    <form action="{{ url_for('add_user') }}" method="POST" style="display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px;">
        <input type="text" name="full_name" placeholder="Аты-жөнү" required>
        <input type="text" name="username" placeholder="Логин" required>
        <input type="password" name="password" placeholder="Пароль" required>
        {% if current_user.role == 'admin' %}
        <select name="role">
            <option value="student">Окуучу</option>
            <option value="teacher">Мугалим</option>
        </select>
        {% else %}
        <input type="hidden" name="role" value="student">
        {% endif %}
        <button type="submit" class="btn btn-primary" style="height: 40px;">Кошуу</button>
    </form>

    <div class="table-responsive" style="margin-top: 18px;">
        <table>
            <thead><tr><th>ID</th><th>Аты-жөнү</th><th>Логин</th><th>Ролу</th><th>Аракет</th></tr></thead>
            <tbody>
                {% for u in students + (teachers if current_user.role == 'admin' else []) %}
                <tr>
                    <td>{{ u.id }}</td>
                    <td>{{ u.full_name }}</td>
                    <td><code>{{ u.username }}</code></td>
                    <td>{{ "Окуучу" if u.role == 'student' else "Мугалим" }}</td>
                    <td>
                        {% if current_user.role == 'admin' and u.id != current_user.id %}
                        <form action="{{ url_for('delete_user', user_id=u.id) }}" method="POST" style="display:inline;">
                            <button class="btn btn-danger btn-sm">Өчүрүү</button>
                        </form>
                        {% endif %}
                    </td>
                </tr>
                {% endfor %}
            </tbody>
        </table>
    </div>
</div>

<div id="sec-reports" class="panel">
    <div class="panel-title">
        <span>Тест жыйынтыктары</span>
        <div style="display: flex; gap: 8px;">
            <a href="{{ url_for('export_excel') }}" class="btn btn-success btn-sm">Excel (.xlsx)</a>
            <a href="{{ url_for('export_pdf') }}" class="btn btn-primary btn-sm">PDF (.pdf)</a>
        </div>
    </div>
    <div class="table-responsive">
        <table>
            <thead>
                <tr><th>Окуучу</th><th>Тест</th><th>Туура</th><th>Туура эмес</th><th>Процент</th><th>Убактысы</th></tr>
            </thead>
            <tbody>
                {% for r in results %}
                <tr>
                    <td>{{ r.student.full_name }}</td>
                    <td>{{ r.test.title }}</td>
                    <td>{{ r.correct_count }}</td>
                    <td>{{ r.wrong_count }}</td>
                    <td><strong>{{ r.score_percent }}%</strong></td>
                    <td>{{ r.submitted_at.strftime('%Y-%m-%d %H:%M') }}</td>
                </tr>
                {% endfor %}
            </tbody>
        </table>
    </div>
</div>

<div class="panel">
    <div class="panel-title">Жетишкендик графиги</div>
    <canvas id="resultsChart" height="85"></canvas>
</div>

<script src="{{ url_for('static', filename='js/admin_cam.js') }}"></script>
<script>
function copyLink(inputId) {
    const el = document.getElementById(inputId);
    el.select();
    navigator.clipboard?.writeText(el.value);
    alert("Шилтеме көчүрүлдү: " + el.value);
}

function markReviewed(id, btn) {
    fetch(`/control/alert/review/${id}`, { method: 'POST' })
        .then(() => { btn.outerHTML = '<span class="badge-ok">Текшерилген</span>'; });
}

const ctx = document.getElementById('resultsChart');
if (ctx) {
    new Chart(ctx, {
        type: 'bar',
        data: {
            labels: [{% for r in results[:10] %}'{{ r.student.full_name }}',{% endfor %}],
            datasets: [{
                label: 'Жыйынтык (%)',
                data: [{% for r in results[:10] %}{{ r.score_percent }},{% endfor %}],
                backgroundColor: '#0284c7'
            }]
        }
    });
}
</script>
{% endblock %}
""")

# 4. static/js/proctoring.js
with open("static/js/proctoring.js", "w", encoding="utf-8") as f:
    f.write("""const socket = io();
let localStream = null;
let peerConnections = {};
let currentQuestion = 0;
let savedAnswers = JSON.parse(localStorage.getItem(`testpro_ans_${TEST_ID}`)) || {};
let testActive = false;
let faceModel = null;
let lastAlertTime = 0;

const rtcConfig = { iceServers: [{ urls: 'stun:stun.l.google.com:19302' }] };

document.getElementById('start-cam-btn').addEventListener('click', async () => {
    try {
        const constraints = {
            video: { facingMode: { ideal: 'user' }, width: { ideal: 640 }, height: { ideal: 480 } },
            audio: false
        };
        localStream = await navigator.mediaDevices.getUserMedia(constraints);
        const videoEl = document.getElementById('localVideo');
        videoEl.srcObject = localStream;

        document.getElementById('camera-permission-modal').style.display = 'none';
        document.getElementById('test-workspace').style.display = 'block';
        testActive = true;

        localStream.getVideoTracks()[0].onended = () => {
            sendAlert("Камера өчүрүлдү же уруксат токтотулду");
        };

        socket.emit('student_stream_ready', { test_id: TEST_ID, test_title: TEST_TITLE });

        startTimer();
        restoreSavedAnswers();
        initFaceDetection(videoEl);
    } catch (err) {
        alert("Камерага уруксат берилген жок! Телефон браузеринде камерага уруксат бериңиз.");
    }
});

socket.on('admin_requests_stream', async (data) => {
    if (!localStream) return;
    const adminSid = data.admin_sid;
    const pc = new RTCPeerConnection(rtcConfig);
    peerConnections[adminSid] = pc;

    localStream.getTracks().forEach(track => pc.addTrack(track, localStream));

    pc.onicecandidate = (event) => {
        if (event.candidate) {
            socket.emit('webrtc_ice_candidate', { target_sid: adminSid, candidate: event.candidate });
        }
    };

    const offer = await pc.createOffer();
    await pc.setLocalDescription(offer);
    socket.emit('webrtc_offer', { target_sid: adminSid, offer: offer });
});

socket.on('webrtc_answer', async (data) => {
    const pc = peerConnections[data.sender_sid];
    if (pc) await pc.setRemoteDescription(new RTCSessionDescription(data.answer));
});

socket.on('webrtc_ice_candidate', async (data) => {
    const pc = peerConnections[data.sender_sid];
    if (pc) await pc.addIceCandidate(new RTCIceCandidate(data.candidate));
});

async function initFaceDetection(videoEl) {
    if (typeof blazeface === 'undefined') return;
    faceModel = await blazeface.load();
    setInterval(async () => {
        if (!testActive || !faceModel) return;
        const predictions = await faceModel.estimateFaces(videoEl, false);
        const statusEl = document.getElementById('proctor-status');

        if (predictions.length === 0) {
            statusEl.style.color = '#ef4444';
            statusEl.innerText = "⚠ Камерада адам көрүнбөй жатат!";
            sendAlert("Камерада адам көрүнбөй калды");
        } else if (predictions.length > 1) {
            statusEl.style.color = '#ef4444';
            statusEl.innerText = "⚠ Камерадан бир нече адам көрүндү!";
            sendAlert("Камерадан бир нече адам көрүндү");
        } else {
            statusEl.style.color = '#15803d';
            statusEl.innerText = "● Камера активдүү, 1 адам аныкталды.";
        }
    }, 4000);
}

document.addEventListener('visibilitychange', () => {
    if (testActive && document.hidden) {
        sendAlert("Окуучу тест баракчасынан башка өтмөккө (Tab) өттү");
    }
});

window.addEventListener('blur', () => {
    if (testActive) {
        sendAlert("Браузер терезеси фокусту жоготту");
    }
});

window.addEventListener('offline', () => {
    if (testActive) {
        alert("Интернет байланышы үзүлдү!");
    }
});

function sendAlert(message) {
    const now = Date.now();
    if (now - lastAlertTime < 5000) return;
    lastAlertTime = now;
    socket.emit('proctoring_alert', { test_id: TEST_ID, alert_type: message });
}

function showQuestion(index) {
    document.querySelectorAll('.question-slide').forEach(el => el.style.display = 'none');
    document.getElementById(`q-slide-${index}`).style.display = 'block';
    currentQuestion = index;
}
function nextQuestion() { if (currentQuestion < TOTAL_QUESTIONS - 1) showQuestion(currentQuestion + 1); }
function prevQuestion() { if (currentQuestion > 0) showQuestion(currentQuestion - 1); }

function saveAnswer(qId, option, qIndex) {
    savedAnswers[qId] = option;
    localStorage.setItem(`testpro_ans_${TEST_ID}`, JSON.stringify(savedAnswers));
    document.getElementById(`nav-btn-${qIndex}`).style.background = '#38bdf8';
    document.getElementById(`nav-btn-${qIndex}`).style.color = '#fff';
}

function restoreSavedAnswers() {
    for (const [qId, opt] of Object.entries(savedAnswers)) {
        const radio = document.querySelector(`input[name="q_${qId}"][value="${opt}"]`);
        if (radio) radio.checked = true;
    }
}

function startTimer() {
    const interval = setInterval(() => {
        if (!testActive) { clearInterval(interval); return; }
        timeRemaining--;
        let m = Math.floor(timeRemaining / 60);
        let s = timeRemaining % 60;
        document.getElementById('timer').innerText = `${m}:${s < 10 ? '0' : ''}${s}`;
        if (timeRemaining <= 0) {
            clearInterval(interval);
            finishTest(true);
        }
    }, 1000);
}

function finishTest(auto = false) {
    if (!auto && !confirm("Тестти аяктоону каалайсызбы?")) return;
    testActive = false;

    fetch(`/student/test/${TEST_ID}/submit`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ answers: savedAnswers })
    })
    .then(res => res.json())
    .then(data => {
        localStorage.removeItem(`testpro_ans_${TEST_ID}`);
        if (localStream) localStream.getTracks().forEach(t => t.stop());
        document.getElementById('test-workspace').style.display = 'none';
        document.getElementById('result-modal').style.display = 'block';
        document.getElementById('result-summary').innerHTML =
            `Туура жооптор: <strong>${data.correct} / ${data.total}</strong><br>Жыйынтык: <strong>${data.percent}%</strong>`;
    });
}
""")

print("БАРДЫК ФАЙЛДАР ИЙГИЛИКТҮҮ ЖАҢЫЛАНДЫ!")