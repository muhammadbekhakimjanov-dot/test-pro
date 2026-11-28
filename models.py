
from datetime import datetime

from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()


# ---------------- USERS ----------------

class User(UserMixin, db.Model):
    __tablename__ = 'users'

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(150), nullable=False)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default='student')

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


# ---------------- TESTS ----------------

class Test(db.Model):
    __tablename__ = 'tests'

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, default='')
    duration_minutes = db.Column(db.Integer, default=20)

    # Ар бир окуучуга берилүүчү суроолордун саны
    questions_per_student = db.Column(
        db.Integer,
        nullable=False,
        default=30
    )

    teacher_id = db.Column(
        db.Integer,
        db.ForeignKey('users.id'),
        nullable=False
    )

    is_published = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    questions = db.relationship(
        'Question',
        backref='test',
        cascade='all, delete-orphan',
        lazy=True
    )


# ---------------- QUESTIONS ----------------

class Question(db.Model):
    __tablename__ = 'questions'

    id = db.Column(db.Integer, primary_key=True)

    test_id = db.Column(
        db.Integer,
        db.ForeignKey('tests.id'),
        nullable=False
    )

    text = db.Column(db.Text, nullable=False)
    option_a = db.Column(db.Text, nullable=False)
    option_b = db.Column(db.Text, nullable=False)
    option_c = db.Column(db.Text, nullable=False)
    option_d = db.Column(db.Text, nullable=False)

    correct_option = db.Column(db.String(1), nullable=False)

    translations = db.relationship(
        'QuestionTranslation',
        backref='question',
        cascade='all, delete-orphan',
        lazy=True
    )


# ---------------- TRANSLATIONS ----------------

class QuestionTranslation(db.Model):
    __tablename__ = 'question_translations'

    id = db.Column(db.Integer, primary_key=True)

    question_id = db.Column(
        db.Integer,
        db.ForeignKey('questions.id'),
        nullable=False
    )

    language = db.Column(db.String(10), nullable=False)
    text = db.Column(db.Text, default='')

    option_a = db.Column(db.Text, default='')
    option_b = db.Column(db.Text, default='')
    option_c = db.Column(db.Text, default='')
    option_d = db.Column(db.Text, default='')

    __table_args__ = (
        db.UniqueConstraint(
            'question_id',
            'language',
            name='unique_question_language'
        ),
    )


# ---------------- TEST ATTEMPTS ----------------

class TestAttempt(db.Model):
    __tablename__ = 'test_attempts'

    id = db.Column(db.Integer, primary_key=True)

    student_id = db.Column(
        db.Integer,
        db.ForeignKey('users.id'),
        nullable=False
    )

    test_id = db.Column(
        db.Integer,
        db.ForeignKey('tests.id'),
        nullable=False
    )

    # Окуучуга тандалган суроолордун ID'лери
    selected_question_ids = db.Column(
        db.JSON,
        nullable=False,
        default=list
    )

    started_at = db.Column(
        db.DateTime,
        default=datetime.utcnow
    )

    submitted_at = db.Column(db.DateTime, nullable=True)

    is_submitted = db.Column(
        db.Boolean,
        default=False
    )

    student = db.relationship('User')
    test = db.relationship('Test')


# ---------------- TEST RESULTS ----------------

class TestResult(db.Model):
    __tablename__ = 'test_results'

    id = db.Column(db.Integer, primary_key=True)

    student_id = db.Column(
        db.Integer,
        db.ForeignKey('users.id'),
        nullable=False
    )

    test_id = db.Column(
        db.Integer,
        db.ForeignKey('tests.id'),
        nullable=False
    )

    correct_count = db.Column(db.Integer, default=0)
    wrong_count = db.Column(db.Integer, default=0)
    total_questions = db.Column(db.Integer, default=0)
    score_percent = db.Column(db.Float, default=0)

    submitted_at = db.Column(
        db.DateTime,
        default=datetime.utcnow
    )

    student = db.relationship('User', backref='test_results')
    test = db.relationship('Test', backref='test_results')


# ---------------- PROCTORING ALERTS ----------------

class ProctoringAlert(db.Model):
    __tablename__ = 'proctoring_alerts'

    id = db.Column(db.Integer, primary_key=True)

    student_id = db.Column(
        db.Integer,
        db.ForeignKey('users.id'),
        nullable=False
    )

    test_id = db.Column(
        db.Integer,
        db.ForeignKey('tests.id'),
        nullable=False
    )

    alert_type = db.Column(db.String(100))

    timestamp = db.Column(
        db.DateTime,
        default=datetime.utcnow
    )

    reviewed = db.Column(db.Boolean, default=False)
