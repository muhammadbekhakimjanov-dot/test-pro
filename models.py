from datetime import datetime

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
    role = db.Column(db.String(20), nullable=False, default='student')

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Test(db.Model):
    __tablename__ = 'tests'

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, default='')
    duration_minutes = db.Column(db.Integer, nullable=False, default=20)
    questions_per_student = db.Column(db.Integer, nullable=False, default=30)
    teacher_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    is_published = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    questions = db.relationship(
        'Question', backref='test', lazy=True,
        cascade='all, delete-orphan'
    )


class Question(db.Model):
    __tablename__ = 'questions'

    id = db.Column(db.Integer, primary_key=True)
    test_id = db.Column(db.Integer, db.ForeignKey('tests.id'), nullable=False)
    text = db.Column(db.Text, nullable=False)
    option_a = db.Column(db.Text, nullable=False)
    option_b = db.Column(db.Text, nullable=False)
    option_c = db.Column(db.Text, nullable=False)
    option_d = db.Column(db.Text, nullable=False)
    correct_option = db.Column(db.String(1), nullable=False)

    translations = db.relationship(
        'QuestionTranslation', backref='question', lazy=True,
        cascade='all, delete-orphan'
    )


class QuestionTranslation(db.Model):
    __tablename__ = 'question_translations'

    id = db.Column(db.Integer, primary_key=True)
    question_id = db.Column(db.Integer, db.ForeignKey('questions.id'), nullable=False)
    language = db.Column(db.String(10), nullable=False)
    text = db.Column(db.Text, default='')
    option_a = db.Column(db.Text, default='')
    option_b = db.Column(db.Text, default='')
    option_c = db.Column(db.Text, default='')
    option_d = db.Column(db.Text, default='')

    __table_args__ = (
        db.UniqueConstraint('question_id', 'language', name='unique_question_language'),
    )


class TestAttempt(db.Model):
    __tablename__ = 'test_attempts'

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    test_id = db.Column(db.Integer, db.ForeignKey('tests.id'), nullable=False)
    selected_question_ids = db.Column(db.JSON, nullable=False, default=list)
    started_at = db.Column(db.DateTime, default=datetime.utcnow)
    submitted_at = db.Column(db.DateTime, nullable=True)
    is_submitted = db.Column(db.Boolean, default=False)

    # Retake permission audit fields. Existing records default to no permission.
    retake_allowed = db.Column(db.Boolean, nullable=False, default=False)
    retake_allowed_by_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    retake_allowed_at = db.Column(db.DateTime, nullable=True)
    retake_consumed_at = db.Column(db.DateTime, nullable=True)

    student = db.relationship('User', foreign_keys=[student_id], backref='test_attempts')
    test = db.relationship('Test', backref='test_attempts')
    retake_approver = db.relationship('User', foreign_keys=[retake_allowed_by_id])


class TestResult(db.Model):
    __tablename__ = 'test_results'

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    test_id = db.Column(db.Integer, db.ForeignKey('tests.id'), nullable=False)
    correct_count = db.Column(db.Integer, default=0)
    wrong_count = db.Column(db.Integer, default=0)
    total_questions = db.Column(db.Integer, default=0)
    score_percent = db.Column(db.Float, default=0)
    submitted_at = db.Column(db.DateTime, default=datetime.utcnow)

    student = db.relationship('User', backref='test_results')
    test = db.relationship('Test', backref='test_results')

    @property
    def points(self):
        return int(self.correct_count or 0) * 2

    @property
    def passed(self):
        return self.points >= 40


class ProctoringAlert(db.Model):
    __tablename__ = 'proctoring_alerts'

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    test_id = db.Column(db.Integer, db.ForeignKey('tests.id'), nullable=False)
    alert_type = db.Column(db.String(100), nullable=False)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)
    reviewed = db.Column(db.Boolean, default=False)

    student = db.relationship('User', backref='proctoring_alerts')
    test = db.relationship('Test', backref='proctoring_alerts')
