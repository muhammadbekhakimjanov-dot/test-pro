import os

# Папкаларды түзүү
os.makedirs("static/css", exist_ok=True)
os.makedirs("static/js", exist_ok=True)
os.makedirs("templates", exist_ok=True)

files = {
    "requirements.txt": """Flask==3.0.3
Flask-SQLAlchemy==3.1.1
Flask-Login==0.6.3
Flask-SocketIO==5.3.6
eventlet==0.36.1
openpyxl==3.1.2
reportlab==4.2.0
Werkzeug==3.0.3
""",

    "models.py": """from datetime import datetime
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()

class User(UserMixin, db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(150), nullable=False)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(20), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Test(db.Model):
    __tablename__ = 'tests'
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)
    duration_minutes = db.Column(db.Integer, default=30)
    is_published = db.Column(db.Boolean, default=False)
    teacher_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    teacher = db.relationship('User', backref='created_tests')
    questions = db.relationship('Question', backref='test', cascade='all, delete-orphan')

class Question(db.Model):
    __tablename__ = 'questions'
    id = db.Column(db.Integer, primary_key=True)
    test_id = db.Column(db.Integer, db.ForeignKey('tests.id'), nullable=False)
    text = db.Column(db.Text, nullable=False)
    option_a = db.Column(db.String(300), nullable=False)
    option_b = db.Column(db.String(300), nullable=False)
    option_c = db.Column(db.String(300), nullable=False)
    option_d = db.Column(db.String(300), nullable=False)
    correct_option = db.Column(db.String(1), nullable=False)

class TestResult(db.Model):
    __tablename__ = 'test_results'
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    test_id = db.Column(db.Integer, db.ForeignKey('tests.id'), nullable=False)
    correct_count = db.Column(db.Integer, default=0)
    wrong_count = db.Column(db.Integer, default=0)
    total_questions = db.Column(db.Integer, default=0)
    score_percent = db.Column(db.Float, default=0.0)
    submitted_at = db.Column(db.DateTime, default=datetime.utcnow)

    student = db.relationship('User', backref='results')
    test = db.relationship('Test', backref='results')

class ProctoringAlert(db.Model):
    __tablename__ = 'proctoring_alerts'
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    test_id = db.Column(db.Integer, db.ForeignKey('tests.id'), nullable=False)
    alert_type = db.Column(db.String(250), nullable=False)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)
    reviewed = db.Column(db.Boolean, default=False)

    student = db.relationship('User', backref='alerts')
    test = db.relationship('Test', backref='alerts')
""",

    "app.py": """import io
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
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='eventlet')

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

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

@app.route('/', methods=['GET', 'POST'])
@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect_by_role(current_user.role)
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            login_user(user)
            return redirect_by_role(user.role)
        flash("Логин же пароль туура эмес!", "danger")
    return render_template('login.html')

def redirect_by_role(role):
    if role == 'admin':
        return redirect(url_for('admin_dashboard'))
    elif role == 'teacher':
        return redirect(url_for('teacher_dashboard'))
    return redirect(url_for('student_dashboard'))

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))

@app.route('/admin')
@login_required
@role_required('admin')
def admin_dashboard():
    students = User.query.filter_by(role='student').all()
    teachers = User.query.filter_by(role='teacher').all()
    tests = Test.query.all()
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
    return render_template('admin_dashboard.html', stats=stats, students=students,
                           teachers=teachers, tests=tests, results=results, alerts=alerts)

@app.route('/admin/user/add', methods=['POST'])
@login_required
@role_required('admin')
def admin_add_user():
    full_name = request.form.get('full_name')
    username = request.form.get('username')
    password = request.form.get('password')
    role = request.form.get('role')
    if User.query.filter_by(username=username).first():
        flash("Мындай логин мурунтан бар!", "danger")
    else:
        u = User(full_name=full_name, username=username, role=role)
        u.set_password(password)
        db.session.add(u)
        db.session.commit()
        flash("Колдонуучу ийгиликтүү кошулду!", "success")
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/user/delete/<int:user_id>', methods=['POST'])
@login_required
@role_required('admin')
def admin_delete_user(user_id):
    user = User.query.get_or_404(user_id)
    if user.id != current_user.id:
        db.session.delete(user)
        db.session.commit()
        flash("Колдонуучу өчүрүлдү.", "info")
    return redirect(url_for('admin_dashboard'))

@app.route('/teacher')
@login_required
@role_required('teacher', 'admin')
def teacher_dashboard():
    if current_user.role == 'admin':
        tests = Test.query.all()
        results = TestResult.query.all()
        alerts = ProctoringAlert.query.order_by(ProctoringAlert.timestamp.desc()).all()
    else:
        tests = Test.query.filter_by(teacher_id=current_user.id).all()
        test_ids = [t.id for t in tests]
        results = TestResult.query.filter(TestResult.test_id.in_(test_ids)).all() if test_ids else []
        alerts = ProctoringAlert.query.filter(ProctoringAlert.test_id.in_(test_ids)).order_by(ProctoringAlert.timestamp.desc()).all() if test_ids else []
    return render_template('teacher_dashboard.html', tests=tests, results=results, alerts=alerts)

@app.route('/teacher/test/create', methods=['POST'])
@login_required
@role_required('teacher', 'admin')
def create_test():
    title = request.form.get('title')
    duration = int(request.form.get('duration', 20))
    new_test = Test(title=title, duration_minutes=duration, teacher_id=current_user.id, is_published=True)
    db.session.add(new_test)
    db.session.commit()
    flash("Жаңы тест түзүлдү! Эми суроолорду кошуңуз.", "success")
    return redirect(url_for('teacher_dashboard'))

@app.route('/teacher/question/add', methods=['POST'])
@login_required
@role_required('teacher', 'admin')
def add_question():
    test_id = int(request.form.get('test_id'))
    q = Question(
        test_id=test_id,
        text=request.form.get('text'),
        option_a=request.form.get('option_a'),
        option_b=request.form.get('option_b'),
        option_c=request.form.get('option_c'),
        option_d=request.form.get('option_d'),
        correct_option=request.form.get('correct_option')
    )
    db.session.add(q)
    db.session.commit()
    flash("Суроо кошулду!", "success")
    return redirect(url_for('teacher_dashboard'))

@app.route('/teacher/alert/review/<int:alert_id>', methods=['POST'])
@login_required
@role_required('teacher', 'admin')
def review_alert(alert_id):
    alert = ProctoringAlert.query.get_or_404(alert_id)
    alert.reviewed = True
    db.session.commit()
    return jsonify({'status': 'ok'})

@app.route('/student')
@login_required
@role_required('student')
def student_dashboard():
    tests = Test.query.filter_by(is_published=True).all()
    my_results = TestResult.query.filter_by(student_id=current_user.id).order_by(TestResult.submitted_at.desc()).all()
    return render_template('student_dashboard.html', tests=tests, results=my_results)

@app.route('/student/test/<int:test_id>')
@login_required
@role_required('student')
def take_test(test_id):
    test = Test.query.get_or_404(test_id)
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
        line = f"Okuuchu ID:{r.student_id} | Test ID:{r.test_id} | Tuura:{r.correct_count}/{r.total_questions} ({r.score_percent}%) | Eskertuu:{alert_count}"
        p.drawString(50, y, line)
        y -= 20
        if y < 50:
            p.showPage()
            y = 750
    p.save()
    output.seek(0)
    return send_file(output, download_name="TESTPRO_Otchet.pdf", as_attachment=True)

active_streams = {}

@socketio.on('join_admin_room')
def handle_admin_join():
    if current_user.is_authenticated and current_user.role == 'admin':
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
        }, room='admins')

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
        }, room='admins')

@socketio.on('disconnect')
def handle_disconnect():
    if request.sid in active_streams:
        info = active_streams.pop(request.sid)
        emit('student_stream_disconnected', {
            'sid': request.sid,
            'student_name': info['student_name']
        }, room='admins')

if __name__ == '__main__':
    init_db()
    socketio.run(app, host='0.0.0.0', port=5000, debug=True)
""",

    "static/css/style.css": """:root {
    --dark-blue: #0f172a;
    --navy-blue: #1e3a8a;
    --light-blue: #0284c7;
    --sky-accent: #38bdf8;
    --bg-light: #f1f5f9;
    --white: #ffffff;
    --text-main: #1e293b;
    --danger: #ef4444;
    --success: #10b981;
}

* { box-sizing: border-box; margin: 0; padding: 0; font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; }
body { background-color: var(--bg-light); color: var(--text-main); display: flex; min-height: 100vh; }

.sidebar {
    width: 260px; background: var(--dark-blue); color: var(--white);
    display: flex; flex-direction: column; position: fixed; height: 100vh; z-index: 100;
    transition: transform 0.3s ease;
}
.sidebar-header {
    padding: 24px; font-size: 24px; font-weight: 800; letter-spacing: 1px;
    border-bottom: 1px solid rgba(255,255,255,0.1); color: var(--sky-accent);
}
.sidebar-menu { list-style: none; padding: 15px 0; flex: 1; overflow-y: auto; }
.sidebar-menu li a {
    display: flex; align-items: center; gap: 12px; padding: 14px 24px;
    color: #cbd5e1; text-decoration: none; transition: 0.2s; font-size: 15px;
}
.sidebar-menu li a:hover, .sidebar-menu li a.active {
    background: var(--navy-blue); color: var(--white); border-left: 4px solid var(--sky-accent);
}

.main-content { margin-left: 260px; flex: 1; padding: 25px; width: calc(100% - 260px); }
.topbar {
    display: flex; justify-content: space-between; align-items: center;
    background: var(--white); padding: 15px 25px; border-radius: 12px;
    box-shadow: 0 2px 10px rgba(0,0,0,0.04); margin-bottom: 25px;
}
.menu-toggle { display: none; background: var(--navy-blue); color: white; border: none; padding: 8px 12px; border-radius: 6px; font-size: 18px; }

.stats-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 20px; margin-bottom: 25px; }
.stat-card {
    background: var(--white); padding: 20px; border-radius: 12px;
    box-shadow: 0 4px 12px rgba(0,0,0,0.04); border-top: 4px solid var(--light-blue);
}
.stat-card h3 { font-size: 14px; color: #64748b; margin-bottom: 8px; }
.stat-card .value { font-size: 28px; font-weight: 700; color: var(--dark-blue); }

.panel { background: var(--white); padding: 22px; border-radius: 12px; box-shadow: 0 4px 12px rgba(0,0,0,0.04); margin-bottom: 25px; }
.panel-title { font-size: 18px; font-weight: 700; color: var(--dark-blue); margin-bottom: 16px; display: flex; justify-content: space-between; align-items: center; }

.table-responsive { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; }
th, td { padding: 12px 15px; text-align: left; border-bottom: 1px solid #e2e8f0; font-size: 14px; }
th { background: #f8fafc; color: var(--dark-blue); font-weight: 600; }

.btn {
    padding: 10px 18px; border: none; border-radius: 8px; cursor: pointer;
    font-weight: 600; font-size: 14px; text-decoration: none; display: inline-block; transition: 0.2s;
}
.btn-primary { background: var(--navy-blue); color: var(--white); }
.btn-primary:hover { background: var(--light-blue); }
.btn-success { background: var(--success); color: var(--white); }
.btn-danger { background: var(--danger); color: var(--white); }
.btn-sm { padding: 6px 12px; font-size: 12px; }

input, select, textarea {
    width: 100%; padding: 10px 12px; border: 1px solid #cbd5e1; border-radius: 8px; margin-bottom: 12px; font-size: 14px;
}

.camera-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 20px; }
.cam-box { background: var(--dark-blue); border-radius: 12px; overflow: hidden; color: white; position: relative; }
.cam-box video { width: 100%; height: 210px; object-fit: cover; background: #000; display: block; }
.cam-label { padding: 10px 15px; font-size: 14px; font-weight: 600; display: flex; justify-content: space-between; }

.badge-alert { background: #fee2e2; color: #b91c1c; padding: 4px 10px; border-radius: 20px; font-size: 12px; font-weight: 600; }
.badge-ok { background: #dcfce7; color: #15803d; padding: 4px 10px; border-radius: 20px; font-size: 12px; font-weight: 600; }

@media (max-width: 768px) {
    .sidebar { transform: translateX(-100%); }
    .sidebar.open { transform: translateX(0); }
    .main-content { margin-left: 0; width: 100%; padding: 15px; }
    .menu-toggle { display: inline-block; }
}
""",

    "static/js/proctoring.js": """const socket = io();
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
        localStream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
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
        alert("Камерага уруксат берилген жок! Тестти баштоо үчүн камераны иштетиңиз.");
    }
});

socket.on('admin_requests_stream', async (data) => {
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
""",

    "static/js/admin_cam.js": """const socket = io();
const peerConnections = {};
const rtcConfig = { iceServers: [{ urls: 'stun:stun.l.google.com:19302' }] };

socket.emit('join_admin_room');

socket.on('active_students_list', (streams) => {
    for (const [sid, info] of Object.entries(streams)) {
        createCameraBox(sid, info.student_name, info.test_title);
        socket.emit('request_stream', { student_sid: sid });
    }
    updateCamCount();
});

socket.on('new_student_stream', (data) => {
    createCameraBox(data.sid, data.student_name, data.test_title);
    socket.emit('request_stream', { student_sid: data.sid });
    updateCamCount();
});

socket.on('webrtc_offer', async (data) => {
    const studentSid = data.sender_sid;
    const pc = new RTCPeerConnection(rtcConfig);
    peerConnections[studentSid] = pc;

    pc.ontrack = (event) => {
        const videoEl = document.getElementById(`video-${studentSid}`);
        if (videoEl) videoEl.srcObject = event.streams[0];
    };

    pc.onicecandidate = (event) => {
        if (event.candidate) {
            socket.emit('webrtc_ice_candidate', { target_sid: studentSid, candidate: event.candidate });
        }
    };

    await pc.setRemoteDescription(new RTCSessionDescription(data.offer));
    const answer = await pc.createAnswer();
    await pc.setLocalDescription(answer);
    socket.emit('webrtc_answer', { target_sid: studentSid, answer: answer });
});

socket.on('webrtc_ice_candidate', async (data) => {
    const pc = peerConnections[data.sender_sid];
    if (pc) await pc.addIceCandidate(new RTCIceCandidate(data.candidate));
});

socket.on('student_stream_disconnected', (data) => {
    const box = document.getElementById(`cam-box-${data.sid}`);
    if (box) box.remove();
    if (peerConnections[data.sid]) {
        peerConnections[data.sid].close();
        delete peerConnections[data.sid];
    }
    updateCamCount();
    addAlertRow(new Date().toLocaleTimeString(), data.student_name, "Камера же интернет байланышы үзүлдү");
});

socket.on('new_alert_notification', (data) => {
    addAlertRow(data.timestamp, data.student_name, data.alert_type);
});

function createCameraBox(sid, name, testTitle) {
    if (document.getElementById(`cam-box-${sid}`)) return;
    const grid = document.getElementById('admin-camera-grid');
    const div = document.createElement('div');
    div.className = 'cam-box';
    div.id = `cam-box-${sid}`;
    div.innerHTML = `
        <video id="video-${sid}" autoplay playsinline></video>
        <div class="cam-label">
            <span>${name}</span>
            <span style="color:#38bdf8; font-size:12px;">${testTitle}</span>
        </div>
    `;
    grid.appendChild(div);
}

function addAlertRow(time, name, type) {
    const tbody = document.getElementById('alerts-table-body');
    if (!tbody) return;
    const tr = document.createElement('tr');
    tr.innerHTML = `<td>${time}</td><td>${name}</td><td><span class="badge-alert">${type}</span></td><td>Жаңы</td>`;
    tbody.prepend(tr);
}

function updateCamCount() {
    const countEl = document.getElementById('live-cam-count');
    if (countEl) countEl.innerText = document.querySelectorAll('.cam-box').length;
}
""",

    "templates/base.html": """<!DOCTYPE html>
<html lang="ky">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>TESTPRO — Онлайн Тест Системеси</title>
    <link rel="stylesheet" href="{{ url_for('static', filename='css/style.css') }}">
    <script src="https://cdn.socket.io/4.7.5/socket.io.min.js"></script>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
</head>
<body>
    {% if current_user.is_authenticated %}
    <aside class="sidebar" id="sidebar">
        <div class="sidebar-header">TESTPRO</div>
        <ul class="sidebar-menu">
            {% if current_user.role == 'admin' %}
                <li><a href="#sec-home" class="active">Башкы бет</a></li>
                <li><a href="#sec-students">Окуучулар</a></li>
                <li><a href="#sec-teachers">Мугалимдер</a></li>
                <li><a href="#sec-tests">Тесттер</a></li>
                <li><a href="#sec-results">Тест жыйынтыктары</a></li>
                <li><a href="#sec-cameras">Камера көзөмөлү</a></li>
                <li><a href="#sec-alerts">Шектүү аракеттер</a></li>
                <li><a href="#sec-reports">Отчёттор</a></li>
                <li><a href="#sec-settings">Жөндөөлөр</a></li>
            {% elif current_user.role == 'teacher' %}
                <li><a href="#sec-create" class="active">Тест түзүү</a></li>
                <li><a href="#sec-questions">Суроолорду кошуу</a></li>
                <li><a href="#sec-t-results">Жыйынтыктар</a></li>
                <li><a href="#sec-t-alerts">Камера эскертүүлөрү</a></li>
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
""",

    "templates/login.html": """{% extends "base.html" %}
{% block content %}
<div style="max-width: 420px; margin: 70px auto; background: white; padding: 35px; border-radius: 16px; box-shadow: 0 10px 30px rgba(15,23,42,0.1);">
    <h1 style="color: #0f172a; text-align: center; margin-bottom: 8px;">TESTPRO</h1>
    <p style="text-align: center; color: #64748b; margin-bottom: 25px;">Онлайн тест жана көзөмөл системасы</p>
    <form method="POST">
        <label>Логин</label>
        <input type="text" name="username" placeholder="Логиниңизди жазыңыз" required>
        <label>Пароль</label>
        <input type="password" name="password" placeholder="Паролуңузду жазыңыз" required>
        <button type="submit" class="btn btn-primary" style="width: 100%; margin-top: 10px;">Системага кирүү</button>
    </form>
    <div style="margin-top: 20px; font-size: 12px; color: #64748b; background: #f8fafc; padding: 12px; border-radius: 8px;">
        <strong>Тесттик кирүү маалыматтары:</strong><br>
        Админ: <code>admin</code> / <code>admin123</code><br>
        Мугалим: <code>teacher</code> / <code>teacher123</code><br>
        Окуучу: <code>student</code> / <code>student123</code>
    </div>
</div>
{% endblock %}
""",

    "templates/admin_dashboard.html": """{% extends "base.html" %}
{% block content %}
<div id="sec-home" class="stats-grid">
    <div class="stat-card"><h3>Окуучулардын саны</h3><div class="value">{{ stats.students_count }}</div></div>
    <div class="stat-card"><h3>Мугалимдердин саны</h3><div class="value">{{ stats.teachers_count }}</div></div>
    <div class="stat-card"><h3>Тесттердин саны</h3><div class="value">{{ stats.tests_count }}</div></div>
    <div class="stat-card"><h3>Тапшырылган тесттер</h3><div class="value">{{ stats.completed_count }}</div></div>
    <div class="stat-card"><h3>Орточо балл</h3><div class="value">{{ stats.avg_score }}%</div></div>
    <div class="stat-card" style="border-top-color: #10b981;"><h3>Учурда камерада</h3><div class="value" id="live-cam-count">0</div></div>
</div>

<div id="sec-cameras" class="panel">
    <div class="panel-title">
        <span>Камера көзөмөлү — Түз эфир (WebRTC)</span>
        <span class="badge-ok">Түз байланыш активдүү</span>
    </div>
    <div class="camera-grid" id="admin-camera-grid"></div>
</div>

<div id="sec-alerts" class="panel">
    <div class="panel-title">Шектүү аракеттер боюнча эскертүүлөр</div>
    <div class="table-responsive">
        <table>
            <thead>
                <tr><th>Убактысы</th><th>Окуучунун аты-жөнү</th><th>Эскертүүнүн түрү</th><th>Абалы</th></tr>
            </thead>
            <tbody id="alerts-table-body">
                {% for a in alerts %}
                <tr>
                    <td>{{ a.timestamp.strftime('%H:%M:%S') }}</td>
                    <td>{{ a.student.full_name }}</td>
                    <td><span class="badge-alert">{{ a.alert_type }}</span></td>
                    <td>{{ "Текшерилди" if a.reviewed else "Жаңы" }}</td>
                </tr>
                {% endfor %}
            </tbody>
        </table>
    </div>
</div>

<div class="panel">
    <div class="panel-title">Жалпы жетишкендик графиги</div>
    <canvas id="resultsChart" height="90"></canvas>
</div>

<div id="sec-students" class="panel">
    <div class="panel-title">Жаңы окуучу же мугалим кошуу</div>
    <form action="{{ url_for('admin_add_user') }}" method="POST" style="display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px;">
        <input type="text" name="full_name" placeholder="Аты-жөнү (Толук)" required>
        <input type="text" name="username" placeholder="Логин" required>
        <input type="password" name="password" placeholder="Пароль" required>
        <select name="role">
            <option value="student">Окуучу</option>
            <option value="teacher">Мугалим</option>
        </select>
        <button type="submit" class="btn btn-primary" style="height: 40px;">Кошуу</button>
    </form>

    <div class="table-responsive" style="margin-top: 20px;">
        <table>
            <thead><tr><th>ID</th><th>Аты-жөнү</th><th>Логин</th><th>Ролу</th><th>Аракет</th></tr></thead>
            <tbody>
                {% for u in students + teachers %}
                <tr>
                    <td>{{ u.id }}</td>
                    <td>{{ u.full_name }}</td>
                    <td>{{ u.username }}</td>
                    <td>{{ "Окуучу" if u.role == 'student' else "Мугалим" }}</td>
                    <td>
                        <form action="{{ url_for('admin_delete_user', user_id=u.id) }}" method="POST" style="display:inline;">
                            <button class="btn btn-danger btn-sm">Өчүрүү</button>
                        </form>
                    </td>
                </tr>
                {% endfor %}
            </tbody>
        </table>
    </div>
</div>

<div id="sec-reports" class="panel">
    <div class="panel-title">
        <span>Тест жыйынтыктары жана Отчёттор</span>
        <div>
            <a href="{{ url_for('export_excel') }}" class="btn btn-success btn-sm">Excel экспорт (.xlsx)</a>
            <a href="{{ url_for('export_pdf') }}" class="btn btn-primary btn-sm">PDF экспорт (.pdf)</a>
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

<script src="{{ url_for('static', filename='js/admin_cam.js') }}"></script>
<script>
    const ctx = document.getElementById('resultsChart');
    new Chart(ctx, {
        type: 'bar',
        data: {
            labels: [{% for r in results[:10] %}'{{ r.student.full_name }}',{% endfor %}],
            datasets: [{
                label: 'Тест жыйынтыгы (%)',
                data: [{% for r in results[:10] %}{{ r.score_percent }},{% endfor %}],
                backgroundColor: '#0284c7'
            }]
        }
    });
</script>
{% endblock %}
""",

    "templates/teacher_dashboard.html": """{% extends "base.html" %}
{% block content %}
<div id="sec-create" class="panel">
    <div class="panel-title">Жаңы тест түзүү</div>
    <form action="{{ url_for('create_test') }}" method="POST" style="display: grid; grid-template-columns: 2fr 1fr 1fr; gap: 12px;">
        <input type="text" name="title" placeholder="Тесттин аталышы" required>
        <input type="number" name="duration" placeholder="Убактысы (мүнөт)" value="20" required>
        <button type="submit" class="btn btn-primary" style="height: 42px;">Тестти жарыялоо</button>
    </form>
</div>

<div id="sec-questions" class="panel">
    <div class="panel-title">Тестке суроо кошуу</div>
    <form action="{{ url_for('add_question') }}" method="POST">
        <label>Тестти тандаңыз:</label>
        <select name="test_id" required>
            {% for t in tests %}
                <option value="{{ t.id }}">{{ t.title }} ({{ t.questions|length }} суроо)</option>
            {% endfor %}
        </select>
        <textarea name="text" rows="2" placeholder="Суроонун текстин жазыңыз..." required></textarea>
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px;">
            <input type="text" name="option_a" placeholder="А варианты" required>
            <input type="text" name="option_b" placeholder="Б варианты" required>
            <input type="text" name="option_c" placeholder="В варианты" required>
            <input type="text" name="option_d" placeholder="Г варианты" required>
        </div>
        <label>Туура жооп:</label>
        <select name="correct_option">
            <option value="A">А варианты</option>
            <option value="B">Б варианты</option>
            <option value="C">В варианты</option>
            <option value="D">Г варианты</option>
        </select>
        <button type="submit" class="btn btn-success">Суроону сактоо</button>
    </form>
</div>

<div id="sec-t-alerts" class="panel">
    <div class="panel-title">Камера көзөмөлүндөгү эскертүүлөрдү карап чыгуу</div>
    <div class="table-responsive">
        <table>
            <thead><tr><th>Убактысы</th><th>Окуучу</th><th>Тест</th><th>Эскертүү</th><th>Текшерүү</th></tr></thead>
            <tbody>
                {% for a in alerts %}
                <tr>
                    <td>{{ a.timestamp.strftime('%Y-%m-%d %H:%M:%S') }}</td>
                    <td>{{ a.student.full_name }}</td>
                    <td>{{ a.test.title }}</td>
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

<div id="sec-t-results" class="panel">
    <div class="panel-title">
        <span>Окуучулардын жыйынтыктары</span>
        <a href="{{ url_for('export_excel') }}" class="btn btn-success btn-sm">Excel жүктөө</a>
    </div>
    <table>
        <thead><tr><th>Окуучу</th><th>Тест</th><th>Туура / Жалпы</th><th>Процент</th></tr></thead>
        <tbody>
            {% for r in results %}
            <tr>
                <td>{{ r.student.full_name }}</td>
                <td>{{ r.test.title }}</td>
                <td>{{ r.correct_count }} / {{ r.total_questions }}</td>
                <td><strong>{{ r.score_percent }}%</strong></td>
            </tr>
            {% endfor %}
        </tbody>
    </table>
</div>

<script>
function markReviewed(id, btn) {
    fetch(`/teacher/alert/review/${id}`, { method: 'POST' })
        .then(() => { btn.outerHTML = '<span class="badge-ok">Текшерилген</span>'; });
}
</script>
{% endblock %}
""",

    "templates/student_dashboard.html": """{% extends "base.html" %}
{% block content %}
<div class="panel">
    <div class="panel-title">Мага берилген тесттер</div>
    <div class="stats-grid">
        {% for t in tests %}
        <div class="stat-card">
            <h3>{{ t.title }}</h3>
            <p style="font-size: 13px; color: #64748b; margin: 8px 0;">
                Суроолор: {{ t.questions|length }} | Убакыт: {{ t.duration_minutes }} мүнөт
            </p>
            <a href="{{ url_for('take_test', test_id=t.id) }}" class="btn btn-primary btn-sm">Тестти баштоо</a>
        </div>
        {% endfor %}
    </div>
</div>

<div class="panel">
    <div class="panel-title">Менин мурдагы жыйынтыктарым</div>
    <table>
        <thead><tr><th>Тесттин аталышы</th><th>Туура жооптор</th><th>Балл (%)</th><th>Тапшырылган убакыт</th></tr></thead>
        <tbody>
            {% for r in results %}
            <tr>
                <td>{{ r.test.title }}</td>
                <td>{{ r.correct_count }} / {{ r.total_questions }}</td>
                <td><strong>{{ r.score_percent }}%</strong></td>
                <td>{{ r.submitted_at.strftime('%Y-%m-%d %H:%M') }}</td>
            </tr>
            {% endfor %}
        </tbody>
    </table>
</div>
{% endblock %}
""",

    "templates/take_test.html": """{% extends "base.html" %}
{% block content %}
<script src="https://cdn.jsdelivr.net/npm/@tensorflow/tfjs"></script>
<script src="https://cdn.jsdelivr.net/npm/@tensorflow-models/blazeface"></script>

<div id="camera-permission-modal" class="panel" style="text-align: center; max-width: 550px; margin: 40px auto;">
    <h2 style="color: #0f172a; margin-bottom: 12px;">Камера көзөмөлүнө уруксат</h2>
    <p style="color: #475569; margin-bottom: 20px; font-size: 14px;">
        <strong>"{{ test.title }}"</strong> тестин баштоо үчүн камераңызды күйгүзүүгө уруксат беришиңиз керек. Видео жазылбайт.
    </p>
    <button id="start-cam-btn" class="btn btn-primary">Камерага уруксат берүү жана Тестти баштоо</button>
</div>

<div id="test-workspace" style="display: none;">
    <div class="topbar">
        <div><strong>{{ test.title }}</strong> | Суроолор: {{ test.questions|length }}</div>
        <div style="font-size: 18px; font-weight: bold; color: #ef4444;">
            Калган убакыт: <span id="timer">{{ test.duration_minutes }}:00</span>
        </div>
    </div>

    <div style="display: grid; grid-template-columns: 3fr 1fr; gap: 20px;">
        <div class="panel">
            <div id="question-nav" style="display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 20px;">
                {% for q in test.questions %}
                <button type="button" class="btn btn-sm q-nav-btn" id="nav-btn-{{ loop.index0 }}"
                        onclick="showQuestion({{ loop.index0 }})" style="background: #e2e8f0; color: #0f172a;">
                    {{ loop.index }}
                </button>
                {% endfor %}
            </div>

            {% for q in test.questions %}
            <div class="question-slide" id="q-slide-{{ loop.index0 }}" style="display: {% if loop.index0 == 0 %}block{% else %}none{% endif %};">
                <h3 style="margin-bottom: 16px;">{{ loop.index }}. {{ q.text }}</h3>
                <div style="display: flex; flex-direction: column; gap: 10px;">
                    {% for opt, text in [('A', q.option_a), ('B', q.option_b), ('C', q.option_c), ('D', q.option_d)] %}
                    <label style="padding: 12px; border: 1px solid #cbd5e1; border-radius: 8px; cursor: pointer; display: flex; align-items: center; gap: 10px;">
                        <input type="radio" name="q_{{ q.id }}" value="{{ opt }}" style="width: auto; margin: 0;"
                               onchange="saveAnswer({{ q.id }}, '{{ opt }}', {{ loop.parent.index0 }})">
                        <span><strong>{{ opt }})</strong> {{ text }}</span>
                    </label>
                    {% endfor %}
                </div>
            </div>
            {% endfor %}

            <div style="display: flex; justify-content: space-between; margin-top: 25px;">
                <button type="button" class="btn btn-primary" onclick="prevQuestion()">← Мурунку</button>
                <button type="button" class="btn btn-primary" onclick="nextQuestion()">Кийинки →</button>
                <button type="button" class="btn btn-success" onclick="finishTest()">Тестти аяктоо</button>
            </div>
        </div>

        <div class="panel" style="padding: 12px;">
            <h4 style="margin-bottom: 8px; font-size: 14px;">Сиздин камераңыз (Түз эфир)</h4>
            <video id="localVideo" autoplay muted playsinline style="width: 100%; border-radius: 8px; background: #000;"></video>
            <div id="proctor-status" style="margin-top: 10px; font-size: 12px; color: #15803d;">
                ● Камера активдүү, бет аныкталды.
            </div>
        </div>
    </div>
</div>

<div id="result-modal" class="panel" style="display: none; text-align: center; max-width: 500px; margin: 40px auto;">
    <h2 style="color: #10b981; margin-bottom: 10px;">Тест аяктады!</h2>
    <p id="result-summary" style="font-size: 18px; margin-bottom: 20px;"></p>
    <a href="{{ url_for('student_dashboard') }}" class="btn btn-primary">Башкы бетке кайтуу</a>
</div>

<script>
    const TEST_ID = {{ test.id }};
    const TEST_TITLE = "{{ test.title }}";
    const TOTAL_QUESTIONS = {{ test.questions|length }};
    let timeRemaining = {{ test.duration_minutes }} * 60;
</script>
<script src="{{ url_for('static', filename='js/proctoring.js') }}"></script>
{% endblock %}
"""
}

for filepath, content in files.items():
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"Түзүлдү: {filepath}")

print("\nБАРДЫК ФАЙЛДАР ИЙГИЛИКТҮҮ ТҮЗҮЛДҮ!")