"""
==============================================================================
 SCHOOL MANAGEMENT SYSTEM
 Flask + MySQL (PyMySQL) + HTML/CSS/JavaScript
==============================================================================
 Run:   python app.py
 The database and ALL tables are created automatically on first run.
 Default admin login:  username = admin   password = admin123

 Modules
   1  User Management            12  Parent Portal
   2  Student Management         13  Teacher Portal
   3  Teacher Management         14  (Accountant / Librarian portals)
   4  Academic Management        15  Human Resource Management
   5  Examination & Results      16  Inventory Management
   6  Attendance Management      17  Reports
   7  Fees & Finance             18  Document Management
   8  Library Management         19  Dashboard
   9  Transport Management       20  Settings
  10  Hostel Management          21  PDF Report Generation
  11  Communication
==============================================================================
"""
import os
import io
import json
import csv
import secrets
import smtplib
import logging
import urllib.request
import urllib.parse
from datetime import datetime, date, timedelta
from decimal import Decimal
from email.mime.text import MIMEText
from functools import wraps

import pymysql
from pymysql.cursors import DictCursor
from flask import (Flask, render_template, request, redirect, url_for, flash,
                   session, g, abort, send_file, jsonify, Response)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

# ----------------------------------------------------------------------------
# APPLICATION CONFIGURATION
# ----------------------------------------------------------------------------
app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'change-this-secret-key-before-production')
app.config['MAX_CONTENT_LENGTH'] = 32 * 1024 * 1024

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, 'static', 'uploads')
BACKUP_DIR = os.path.join(BASE_DIR, 'backups')
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(BACKUP_DIR, exist_ok=True)

DB_HOST = os.environ.get('DB_HOST', 'localhost')
DB_PORT = int(os.environ.get('DB_PORT', '3306'))
DB_USER = os.environ.get('DB_USER', 'root')
DB_PASSWORD = os.environ.get('DB_PASSWORD', '')
DB_NAME = os.environ.get('DB_NAME', 'school_management_db')

# Optional e-mail (SMTP) settings for notifications
SMTP_HOST = os.environ.get('SMTP_HOST', '')
SMTP_PORT = int(os.environ.get('SMTP_PORT', '587'))
SMTP_USER = os.environ.get('SMTP_USER', '')
SMTP_PASSWORD = os.environ.get('SMTP_PASSWORD', '')
SMTP_FROM = os.environ.get('SMTP_FROM', SMTP_USER)

# Optional SMS settings (Africa's Talking). Without keys, SMS are only logged.
AT_USERNAME = os.environ.get('AT_USERNAME', '')
AT_API_KEY = os.environ.get('AT_API_KEY', '')

ALLOWED_EXT = {'png', 'jpg', 'jpeg', 'gif', 'pdf', 'doc', 'docx', 'xls', 'xlsx', 'txt', 'zip'}
ROLES = ['admin', 'teacher', 'student', 'parent', 'accountant', 'librarian']
DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday']
PERIOD_TIMES = [
    ('08:00', '08:40'), ('08:40', '09:20'), ('09:20', '10:00'), ('10:30', '11:10'),
    ('11:10', '11:50'), ('11:50', '12:30'), ('13:30', '14:10'), ('14:10', '14:50'),
]
PER_PAGE = 25

logging.basicConfig(level=logging.INFO)
log = logging.getLogger('school')


# ----------------------------------------------------------------------------
# DATABASE HELPERS
# ----------------------------------------------------------------------------
def connect(with_db=True):
    """Open a new MySQL connection."""
    params = dict(host=DB_HOST, port=DB_PORT, user=DB_USER, password=DB_PASSWORD,
                  charset='utf8mb4', cursorclass=DictCursor, autocommit=True)
    if with_db:
        params['database'] = DB_NAME
    return pymysql.connect(**params)


def get_db():
    """One connection per request, stored on flask.g."""
    if 'db' not in g:
        g.db = connect()
    return g.db


@app.teardown_appcontext
def close_db(exc=None):
    db = g.pop('db', None)
    if db is not None:
        try:
            db.close()
        except Exception:
            pass


def query(sql, args=None, one=False):
    """Run a SELECT and return list of dicts (or one dict)."""
    with get_db().cursor() as cur:
        cur.execute(sql, args if args else None)
        rows = cur.fetchall()
    if one:
        return rows[0] if rows else None
    return rows


def execute(sql, args=None):
    """Run INSERT/UPDATE/DELETE and return last insert id."""
    with get_db().cursor() as cur:
        cur.execute(sql, args if args else None)
        return cur.lastrowid


def scalar(sql, args=None, default=0):
    """Return the first column of the first row."""
    row = query(sql, args, one=True)
    if not row:
        return default
    val = list(row.values())[0]
    return default if val is None else val


# ----------------------------------------------------------------------------
# SMALL UTILITIES
# ----------------------------------------------------------------------------
def today():
    return date.today()


def now():
    return datetime.now()


def to_decimal(value, default=Decimal('0')):
    try:
        return Decimal(str(value))
    except Exception:
        return default


def to_int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXT


def save_upload(file_storage):
    """Save an uploaded file and return its stored file name."""
    if not file_storage or not file_storage.filename:
        return None
    if not allowed_file(file_storage.filename):
        return None
    name = secure_filename(file_storage.filename)
    stamp = datetime.now().strftime('%Y%m%d%H%M%S%f')
    stored = f'{stamp}_{name}'
    file_storage.save(os.path.join(UPLOAD_DIR, stored))
    return stored


def prettify(name):
    return name.replace('__label', '').replace('_', ' ').title()


@app.template_filter('money')
def money_filter(value):
    try:
        return 'KES {:,.2f}'.format(float(value or 0))
    except Exception:
        return value


@app.template_filter('fdate')
def fdate_filter(value):
    if isinstance(value, (date, datetime)):
        return value.strftime('%d %b %Y')
    return value or ''


@app.template_filter('pretty')
def pretty_filter(value):
    return prettify(str(value))


@app.template_filter('inputval')
def input_value_filter(value):
    """Format DB values (date, time, decimal) for HTML form inputs."""
    if value is None:
        return ''
    if isinstance(value, timedelta):
        total = int(value.total_seconds())
        return '%02d:%02d' % (total // 3600, (total % 3600) // 60)
    if isinstance(value, datetime):
        return value.strftime('%Y-%m-%d')
    if isinstance(value, Decimal):
        return str(int(value)) if value == value.to_integral() else str(value)
    return value


@app.template_filter('tshort')
def time_short_filter(value):
    """Show a TIME column as HH:MM."""
    if isinstance(value, timedelta):
        return input_value_filter(value)
    return str(value)[:5] if value else ''


def log_action(action, detail=''):
    """Write a row to the system audit log."""
    try:
        execute(
            "INSERT INTO audit_logs (user_id, username, action, detail, ip_address) "
            "VALUES (%s,%s,%s,%s,%s)",
            (session.get('user_id'), session.get('username', 'system'), action,
             str(detail)[:500], request.remote_addr if request else None))
    except Exception as exc:
        log.warning('audit log failed: %s', exc)


# ----------------------------------------------------------------------------
# E-MAIL / SMS NOTIFICATIONS
# ----------------------------------------------------------------------------
def send_email(to_addr, subject, body):
    """Send an e-mail through SMTP when configured. Returns True/False."""
    if not (SMTP_HOST and to_addr):
        return False
    try:
        msg = MIMEText(body)
        msg['Subject'] = subject
        msg['From'] = SMTP_FROM
        msg['To'] = to_addr
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as server:
            server.starttls()
            if SMTP_USER:
                server.login(SMTP_USER, SMTP_PASSWORD)
            server.sendmail(SMTP_FROM, [to_addr], msg.as_string())
        return True
    except Exception as exc:
        log.warning('email failed: %s', exc)
        return False


def send_sms(phone, message):
    """Send SMS via Africa's Talking when configured. Returns True/False."""
    if not (AT_USERNAME and AT_API_KEY and phone):
        return False
    try:
        data = urllib.parse.urlencode({'username': AT_USERNAME, 'to': phone,
                                       'message': message}).encode()
        req = urllib.request.Request(
            'https://api.africastalking.com/version1/messaging', data=data,
            headers={'apiKey': AT_API_KEY, 'Accept': 'application/json'})
        urllib.request.urlopen(req, timeout=15)
        return True
    except Exception as exc:
        log.warning('sms failed: %s', exc)
        return False


def notify(recipient, phone, email, subject, message, channel='both'):
    """Log a notification and try to deliver it by SMS and/or e-mail."""
    delivered = False
    if channel in ('sms', 'both') and phone:
        delivered = send_sms(phone, message) or delivered
    if channel in ('email', 'both') and email:
        delivered = send_email(email, subject, message) or delivered
    status = 'Sent' if delivered else 'Logged'
    execute(
        "INSERT INTO notifications (recipient, phone, email, subject, message, channel, status) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s)",
        (recipient, phone, email, subject, message, channel, status))
    return delivered


# ----------------------------------------------------------------------------
# AUTHENTICATION DECORATORS
# ----------------------------------------------------------------------------
def current_user():
    if 'user_id' not in session:
        return None
    if not hasattr(g, 'user_cache'):
        g.user_cache = query("SELECT * FROM users WHERE id=%s", (session['user_id'],), one=True)
    return g.user_cache


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if 'user_id' not in session:
            flash('Please log in to continue.', 'warning')
            return redirect(url_for('login', next=request.path))
        user = current_user()
        if not user or not user['is_active']:
            session.clear()
            flash('Your account is not active.', 'danger')
            return redirect(url_for('login'))
        return view(*args, **kwargs)
    return wrapped


def roles_required(*roles):
    """Admin always passes - 'Admin have all rights'."""
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            role = session.get('role')
            if role != 'admin' and role not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def has_role(*roles):
    role = session.get('role')
    return role == 'admin' or role in roles


@app.errorhandler(403)
def forbidden(error):
    return render_template('error.html', code=403,
                           message='You do not have permission to open this page.'), 403


@app.errorhandler(404)
def not_found(error):
    return render_template('error.html', code=404, message='Page not found.'), 404


@app.errorhandler(500)
def server_error(error):
    return render_template('error.html', code=500,
                           message='Something went wrong on the server.'), 500


# ----------------------------------------------------------------------------
# FIXED TABLE DEFINITIONS (created automatically when the app starts)
# ----------------------------------------------------------------------------
TABLE_OPTIONS = "ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"

FIXED_TABLES = [
    # ---- school profile (single row) ----
    f"""
    CREATE TABLE IF NOT EXISTS school_profile (
        id INT AUTO_INCREMENT PRIMARY KEY,
        name VARCHAR(200) NOT NULL,
        motto VARCHAR(255),
        address VARCHAR(255),
        phone VARCHAR(50),
        email VARCHAR(150),
        website VARCHAR(150),
        principal VARCHAR(150),
        logo VARCHAR(255),
        currency VARCHAR(10) DEFAULT 'KES',
        pass_mark INT DEFAULT 40,
        fine_per_day DECIMAL(10,2) DEFAULT 10.00,
        loan_days INT DEFAULT 14,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
    ) {TABLE_OPTIONS}
    """,
    # ---- users (registration, login, roles, profiles) ----
    f"""
    CREATE TABLE IF NOT EXISTS users (
        id INT AUTO_INCREMENT PRIMARY KEY,
        username VARCHAR(80) NOT NULL UNIQUE,
        email VARCHAR(150),
        password_hash VARCHAR(255) NOT NULL,
        full_name VARCHAR(150) NOT NULL,
        role VARCHAR(30) NOT NULL DEFAULT 'student',
        phone VARCHAR(50),
        photo VARCHAR(255),
        linked_id INT NULL,
        is_active TINYINT(1) NOT NULL DEFAULT 1,
        last_login DATETIME NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    ) {TABLE_OPTIONS}
    """,
    # ---- password reset tokens ----
    f"""
    CREATE TABLE IF NOT EXISTS password_resets (
        id INT AUTO_INCREMENT PRIMARY KEY,
        user_id INT NOT NULL,
        token VARCHAR(100) NOT NULL UNIQUE,
        expires_at DATETIME NOT NULL,
        used TINYINT(1) DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    ) {TABLE_OPTIONS}
    """,
    # ---- student attendance ----
    f"""
    CREATE TABLE IF NOT EXISTS student_attendance (
        id INT AUTO_INCREMENT PRIMARY KEY,
        student_id INT NOT NULL,
        att_date DATE NOT NULL,
        status VARCHAR(20) NOT NULL DEFAULT 'Present',
        remarks VARCHAR(255),
        marked_by INT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE KEY uq_student_day (student_id, att_date)
    ) {TABLE_OPTIONS}
    """,
    # ---- teacher attendance ----
    f"""
    CREATE TABLE IF NOT EXISTS teacher_attendance (
        id INT AUTO_INCREMENT PRIMARY KEY,
        teacher_id INT NOT NULL,
        att_date DATE NOT NULL,
        status VARCHAR(20) NOT NULL DEFAULT 'Present',
        time_in TIME NULL,
        remarks VARCHAR(255),
        marked_by INT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE KEY uq_teacher_day (teacher_id, att_date)
    ) {TABLE_OPTIONS}
    """,
    # ---- exam marks ----
    f"""
    CREATE TABLE IF NOT EXISTS marks (
        id INT AUTO_INCREMENT PRIMARY KEY,
        exam_id INT NOT NULL,
        student_id INT NOT NULL,
        subject_id INT NOT NULL,
        score DECIMAL(6,2) NOT NULL,
        entered_by INT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE KEY uq_mark (exam_id, student_id, subject_id)
    ) {TABLE_OPTIONS}
    """,
    # ---- fee payments ----
    f"""
    CREATE TABLE IF NOT EXISTS fee_payments (
        id INT AUTO_INCREMENT PRIMARY KEY,
        receipt_no VARCHAR(40) NOT NULL UNIQUE,
        student_id INT NOT NULL,
        amount DECIMAL(12,2) NOT NULL,
        method VARCHAR(40) DEFAULT 'Cash',
        reference VARCHAR(100),
        paid_on DATE NOT NULL,
        note VARCHAR(255),
        recorded_by INT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    ) {TABLE_OPTIONS}
    """,
    # ---- library loans ----
    f"""
    CREATE TABLE IF NOT EXISTS book_loans (
        id INT AUTO_INCREMENT PRIMARY KEY,
        book_id INT NOT NULL,
        borrower_type VARCHAR(20) NOT NULL DEFAULT 'Student',
        borrower_id INT NOT NULL,
        borrower_name VARCHAR(150),
        issue_date DATE NOT NULL,
        due_date DATE NOT NULL,
        return_date DATE NULL,
        fine DECIMAL(10,2) DEFAULT 0,
        fine_paid TINYINT(1) DEFAULT 0,
        status VARCHAR(20) DEFAULT 'Issued',
        issued_by INT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    ) {TABLE_OPTIONS}
    """,
    # ---- stock movement ----
    f"""
    CREATE TABLE IF NOT EXISTS stock_movements (
        id INT AUTO_INCREMENT PRIMARY KEY,
        item_id INT NOT NULL,
        movement VARCHAR(10) NOT NULL,
        quantity INT NOT NULL,
        movement_date DATE NOT NULL,
        reference VARCHAR(100),
        note VARCHAR(255),
        recorded_by INT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    ) {TABLE_OPTIONS}
    """,
    # ---- promotions / demotions / transfers / graduation history ----
    f"""
    CREATE TABLE IF NOT EXISTS promotions (
        id INT AUTO_INCREMENT PRIMARY KEY,
        student_id INT NOT NULL,
        from_class_id INT NULL,
        to_class_id INT NULL,
        action VARCHAR(30) NOT NULL,
        school_to VARCHAR(200),
        action_date DATE NOT NULL,
        note VARCHAR(255),
        done_by INT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    ) {TABLE_OPTIONS}
    """,
    # ---- payroll ----
    f"""
    CREATE TABLE IF NOT EXISTS payroll (
        id INT AUTO_INCREMENT PRIMARY KEY,
        person_type VARCHAR(20) NOT NULL,
        person_id INT NOT NULL,
        person_name VARCHAR(150),
        pay_month VARCHAR(7) NOT NULL,
        basic DECIMAL(12,2) DEFAULT 0,
        allowances DECIMAL(12,2) DEFAULT 0,
        deductions DECIMAL(12,2) DEFAULT 0,
        net_pay DECIMAL(12,2) DEFAULT 0,
        status VARCHAR(20) DEFAULT 'Pending',
        paid_on DATE NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE KEY uq_payroll (person_type, person_id, pay_month)
    ) {TABLE_OPTIONS}
    """,
    # ---- internal messages ----
    f"""
    CREATE TABLE IF NOT EXISTS messages (
        id INT AUTO_INCREMENT PRIMARY KEY,
        sender_id INT NOT NULL,
        receiver_id INT NOT NULL,
        subject VARCHAR(200),
        body TEXT NOT NULL,
        is_read TINYINT(1) DEFAULT 0,
        sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    ) {TABLE_OPTIONS}
    """,
    # ---- SMS / e-mail notification log ----
    f"""
    CREATE TABLE IF NOT EXISTS notifications (
        id INT AUTO_INCREMENT PRIMARY KEY,
        recipient VARCHAR(150),
        phone VARCHAR(50),
        email VARCHAR(150),
        subject VARCHAR(200),
        message TEXT,
        channel VARCHAR(10),
        status VARCHAR(20),
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    ) {TABLE_OPTIONS}
    """,
    # ---- system audit logs ----
    f"""
    CREATE TABLE IF NOT EXISTS audit_logs (
        id INT AUTO_INCREMENT PRIMARY KEY,
        user_id INT NULL,
        username VARCHAR(80),
        action VARCHAR(100),
        detail VARCHAR(500),
        ip_address VARCHAR(60),
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    ) {TABLE_OPTIONS}
    """,
]


# ----------------------------------------------------------------------------
# MODULE DEFINITIONS
# Each entry describes a table, its form fields, and who may view / edit it.
# Field tuple: (column, label, type, required, extra)
#   types: text, email, number, decimal, date, time, textarea, select, ref,
#          file, auto   (extra = options list for select / table name for ref)
# Admin always has full rights.
# ----------------------------------------------------------------------------
GENDERS = ['Male', 'Female']
YES_NO = ['Yes', 'No']

MODULES = {
    # ======================= 2. STUDENT MANAGEMENT ==========================
    'students': {
        'title': 'Students', 'group': 'Students', 'view': ['teacher', 'accountant', 'librarian'], 'edit': [],
        'list': ['student_id', 'admission_no', 'first_name', 'last_name', 'class_id', 'status'],
        'fields': [
            ('student_id', 'Student ID', 'auto', False, 'STU'),
            ('admission_no', 'Admission Number', 'text', True, None),
            ('first_name', 'First Name', 'text', True, None),
            ('last_name', 'Last Name', 'text', True, None),
            ('gender', 'Gender', 'select', True, GENDERS),
            ('dob', 'Date of Birth', 'date', False, None),
            ('class_id', 'Class', 'ref', False, 'classes'),
            ('stream_id', 'Stream', 'ref', False, 'streams'),
            ('parent_id', 'Parent / Guardian', 'ref', False, 'parents'),
            ('phone', 'Phone', 'text', False, None),
            ('address', 'Address', 'text', False, None),
            ('admission_date', 'Admission Date', 'date', False, None),
            ('previous_school', 'Previous School', 'text', False, None),
            ('photo', 'Photo', 'file', False, None),
            ('status', 'Status', 'select', True, ['Active', 'Transferred', 'Graduated', 'Suspended', 'Withdrawn']),
        ],
    },
    'parents': {
        'title': 'Parents / Guardians', 'group': 'Students', 'view': ['teacher', 'accountant'], 'edit': [],
        'list': ['full_name', 'relationship', 'phone', 'email'],
        'fields': [
            ('full_name', 'Full Name', 'text', True, None),
            ('relationship', 'Relationship', 'select', False, ['Father', 'Mother', 'Guardian', 'Other']),
            ('phone', 'Phone', 'text', False, None),
            ('email', 'Email', 'email', False, None),
            ('occupation', 'Occupation', 'text', False, None),
            ('address', 'Address', 'text', False, None),
        ],
    },
    'discipline_records': {
        'title': 'Discipline Records', 'group': 'Students', 'view': ['teacher'], 'edit': ['teacher'],
        'list': ['student_id', 'incident_date', 'offence', 'action_taken', 'status'],
        'fields': [
            ('student_id', 'Student', 'ref', True, 'students'),
            ('incident_date', 'Incident Date', 'date', True, None),
            ('offence', 'Offence', 'text', True, None),
            ('description', 'Description', 'textarea', False, None),
            ('action_taken', 'Action Taken', 'text', False, None),
            ('reported_by', 'Reported By', 'text', False, None),
            ('status', 'Status', 'select', True, ['Open', 'Resolved']),
        ],
    },
    'graduations': {
        'title': 'Graduation Records', 'group': 'Students', 'view': ['teacher'], 'edit': [],
        'list': ['student_id', 'class_id', 'graduation_year', 'certificate_no'],
        'fields': [
            ('student_id', 'Student', 'ref', True, 'students'),
            ('class_id', 'Class Completed', 'ref', False, 'classes'),
            ('graduation_year', 'Graduation Year', 'number', True, None),
            ('certificate_no', 'Certificate Number', 'text', False, None),
            ('remarks', 'Remarks', 'textarea', False, None),
        ],
    },

    # ======================= 3. TEACHER MANAGEMENT ==========================
    'teachers': {
        'title': 'Teacher Profiles', 'group': 'Teachers', 'view': ['teacher'], 'edit': [],
        'list': ['teacher_no', 'first_name', 'last_name', 'specialization', 'phone', 'status'],
        'fields': [
            ('teacher_no', 'Teacher No.', 'auto', False, 'TCH'),
            ('first_name', 'First Name', 'text', True, None),
            ('last_name', 'Last Name', 'text', True, None),
            ('gender', 'Gender', 'select', False, GENDERS),
            ('phone', 'Phone', 'text', False, None),
            ('email', 'Email', 'email', False, None),
            ('qualification', 'Qualification', 'text', False, None),
            ('specialization', 'Specialization', 'text', False, None),
            ('hire_date', 'Hire Date', 'date', False, None),
            ('salary', 'Monthly Salary', 'decimal', False, None),
            ('photo', 'Photo', 'file', False, None),
            ('status', 'Status', 'select', True, ['Active', 'On Leave', 'Resigned']),
        ],
    },
    'subject_allocations': {
        'title': 'Subject Allocation', 'group': 'Teachers', 'view': ['teacher'], 'edit': [],
        'list': ['teacher_id', 'subject_id', 'class_id', 'lessons_per_week'],
        'fields': [
            ('teacher_id', 'Teacher', 'ref', True, 'teachers'),
            ('subject_id', 'Subject', 'ref', True, 'subjects'),
            ('class_id', 'Class', 'ref', True, 'classes'),
            ('lessons_per_week', 'Lessons Per Week', 'number', True, None),
        ],
    },
    'performance_records': {
        'title': 'Teacher Performance', 'group': 'Teachers', 'view': [], 'edit': [],
        'list': ['teacher_id', 'period', 'rating', 'score'],
        'fields': [
            ('teacher_id', 'Teacher', 'ref', True, 'teachers'),
            ('period', 'Period (e.g. Term 1 2026)', 'text', True, None),
            ('rating', 'Rating', 'select', True, ['Excellent', 'Very Good', 'Good', 'Fair', 'Poor']),
            ('score', 'Score (0-100)', 'number', False, None),
            ('comments', 'Comments', 'textarea', False, None),
        ],
    },
    'leaves': {
        'title': 'Leave Management', 'group': 'Teachers', 'view': ['teacher'], 'edit': ['teacher'],
        'list': ['applicant_name', 'applicant_type', 'leave_type', 'start_date', 'end_date', 'status'],
        'fields': [
            ('applicant_type', 'Applicant Type', 'select', True, ['Teacher', 'Staff']),
            ('applicant_name', 'Applicant Name', 'text', True, None),
            ('leave_type', 'Leave Type', 'select', True, ['Annual', 'Sick', 'Maternity', 'Paternity', 'Study', 'Compassionate']),
            ('start_date', 'Start Date', 'date', True, None),
            ('end_date', 'End Date', 'date', True, None),
            ('reason', 'Reason', 'textarea', False, None),
            ('status', 'Status', 'select', True, ['Pending', 'Approved', 'Rejected']),
        ],
    },

    # ======================= 4. ACADEMIC MANAGEMENT =========================
    'classes': {
        'title': 'Classes', 'group': 'Academic', 'view': ['teacher', 'accountant', 'librarian'], 'edit': [],
        'list': ['name', 'level', 'capacity', 'class_teacher_id'],
        'fields': [
            ('name', 'Class Name', 'text', True, None),
            ('level', 'Level', 'text', False, None),
            ('capacity', 'Capacity', 'number', False, None),
            ('class_teacher_id', 'Class Teacher', 'ref', False, 'teachers'),
        ],
    },
    'streams': {
        'title': 'Streams', 'group': 'Academic', 'view': ['teacher'], 'edit': [],
        'list': ['name', 'class_id', 'capacity'],
        'fields': [
            ('name', 'Stream Name', 'text', True, None),
            ('class_id', 'Class', 'ref', True, 'classes'),
            ('capacity', 'Capacity', 'number', False, None),
        ],
    },
    'subjects': {
        'title': 'Subjects', 'group': 'Academic', 'view': ['teacher'], 'edit': [],
        'list': ['name', 'code', 'department', 'is_core'],
        'fields': [
            ('name', 'Subject Name', 'text', True, None),
            ('code', 'Code', 'text', False, None),
            ('department', 'Department', 'text', False, None),
            ('is_core', 'Core Subject?', 'select', False, YES_NO),
        ],
    },
    'timetable_entries': {
        'title': 'Timetable Entries', 'group': 'Academic', 'view': ['teacher'], 'edit': [],
        'list': ['class_id', 'day_of_week', 'period_no', 'subject_id', 'teacher_id', 'start_time'],
        'fields': [
            ('class_id', 'Class', 'ref', True, 'classes'),
            ('day_of_week', 'Day', 'select', True, DAYS),
            ('period_no', 'Period No.', 'number', True, None),
            ('subject_id', 'Subject', 'ref', True, 'subjects'),
            ('teacher_id', 'Teacher', 'ref', False, 'teachers'),
            ('start_time', 'Start Time', 'time', False, None),
            ('end_time', 'End Time', 'time', False, None),
            ('room', 'Room', 'text', False, None),
        ],
    },
    'curriculum': {
        'title': 'Curriculum', 'group': 'Academic', 'view': ['teacher'], 'edit': ['teacher'],
        'list': ['subject_id', 'class_id', 'term_id', 'topic', 'weeks'],
        'fields': [
            ('subject_id', 'Subject', 'ref', True, 'subjects'),
            ('class_id', 'Class', 'ref', True, 'classes'),
            ('term_id', 'Term', 'ref', False, 'terms'),
            ('topic', 'Topic / Unit', 'text', True, None),
            ('objectives', 'Objectives', 'textarea', False, None),
            ('weeks', 'Weeks Allocated', 'number', False, None),
        ],
    },
    'homework': {
        'title': 'Homework Tracking', 'group': 'Academic', 'view': ['teacher', 'student', 'parent'], 'edit': ['teacher'],
        'list': ['title', 'class_id', 'subject_id', 'assigned_on', 'due_date'],
        'fields': [
            ('title', 'Title', 'text', True, None),
            ('class_id', 'Class', 'ref', True, 'classes'),
            ('subject_id', 'Subject', 'ref', True, 'subjects'),
            ('description', 'Description', 'textarea', False, None),
            ('assigned_on', 'Assigned On', 'date', False, None),
            ('due_date', 'Due Date', 'date', True, None),
            ('teacher_id', 'Teacher', 'ref', False, 'teachers'),
        ],
    },
    'lesson_plans': {
        'title': 'Lesson Plans', 'group': 'Academic', 'view': ['teacher'], 'edit': ['teacher'],
        'list': ['topic', 'subject_id', 'class_id', 'lesson_date', 'status'],
        'fields': [
            ('teacher_id', 'Teacher', 'ref', False, 'teachers'),
            ('subject_id', 'Subject', 'ref', True, 'subjects'),
            ('class_id', 'Class', 'ref', True, 'classes'),
            ('lesson_date', 'Lesson Date', 'date', True, None),
            ('topic', 'Topic', 'text', True, None),
            ('objectives', 'Objectives', 'textarea', False, None),
            ('activities', 'Activities', 'textarea', False, None),
            ('resources', 'Resources', 'text', False, None),
            ('status', 'Status', 'select', True, ['Planned', 'Taught']),
        ],
    },
    'assignments': {
        'title': 'Assignments', 'group': 'Academic', 'view': ['teacher', 'student', 'parent'], 'edit': ['teacher'],
        'list': ['title', 'class_id', 'subject_id', 'due_date', 'max_score'],
        'fields': [
            ('title', 'Title', 'text', True, None),
            ('class_id', 'Class', 'ref', True, 'classes'),
            ('subject_id', 'Subject', 'ref', True, 'subjects'),
            ('instructions', 'Instructions', 'textarea', False, None),
            ('due_date', 'Due Date', 'date', True, None),
            ('max_score', 'Maximum Score', 'number', False, None),
            ('attachment', 'Attachment', 'file', False, None),
            ('teacher_id', 'Teacher', 'ref', False, 'teachers'),
        ],
    },

    # ======================= 5. EXAMINATIONS ================================
    'exams': {
        'title': 'Create Exams', 'group': 'Examinations', 'view': ['teacher'], 'edit': ['teacher'],
        'list': ['name', 'exam_type', 'term_id', 'class_id', 'exam_date', 'max_score'],
        'fields': [
            ('name', 'Exam Name', 'text', True, None),
            ('exam_type', 'Type', 'select', True, ['CAT', 'Midterm', 'End Term', 'Mock', 'Final']),
            ('term_id', 'Term', 'ref', False, 'terms'),
            ('class_id', 'Class', 'ref', False, 'classes'),
            ('exam_date', 'Exam Date', 'date', False, None),
            ('max_score', 'Maximum Score Per Subject', 'number', True, None),
        ],
    },

    # ======================= 7. FEES & FINANCE ==============================
    'fee_structures': {
        'title': 'Fee Structure Setup', 'group': 'Fees & Finance', 'view': ['accountant'], 'edit': ['accountant'],
        'list': ['name', 'fee_type', 'class_id', 'term_id', 'amount', 'due_date'],
        'fields': [
            ('name', 'Fee Name', 'text', True, None),
            ('fee_type', 'Fee Type', 'select', True, ['Tuition', 'Activity', 'Exam', 'Boarding', 'Uniform', 'Other']),
            ('class_id', 'Class (blank = all classes)', 'ref', False, 'classes'),
            ('term_id', 'Term', 'ref', False, 'terms'),
            ('amount', 'Amount', 'decimal', True, None),
            ('due_date', 'Due Date', 'date', False, None),
        ],
    },
    'expenses': {
        'title': 'Expenses Management', 'group': 'Fees & Finance', 'view': ['accountant'], 'edit': ['accountant'],
        'list': ['title', 'category', 'amount', 'expense_date', 'paid_to'],
        'fields': [
            ('title', 'Title', 'text', True, None),
            ('category', 'Category', 'select', True, ['Salaries', 'Utilities', 'Supplies', 'Maintenance', 'Transport', 'Food', 'Other']),
            ('amount', 'Amount', 'decimal', True, None),
            ('expense_date', 'Date', 'date', True, None),
            ('paid_to', 'Paid To', 'text', False, None),
            ('reference', 'Reference', 'text', False, None),
            ('description', 'Description', 'textarea', False, None),
        ],
    },

    # ======================= 8. LIBRARY =====================================
    'books': {
        'title': 'Book Catalog', 'group': 'Library', 'view': ['librarian', 'teacher', 'student'], 'edit': ['librarian'],
        'extra_cols': ['available INT DEFAULT 0'],
        'list': ['title', 'author', 'isbn', 'category', 'copies', 'available'],
        'fields': [
            ('title', 'Title', 'text', True, None),
            ('author', 'Author', 'text', True, None),
            ('isbn', 'ISBN', 'text', False, None),
            ('category', 'Category', 'text', False, None),
            ('publisher', 'Publisher', 'text', False, None),
            ('shelf', 'Shelf Location', 'text', False, None),
            ('copies', 'Number of Copies', 'number', True, None),
        ],
    },

    # ======================= 9. TRANSPORT ===================================
    'drivers': {
        'title': 'Driver Information', 'group': 'Transport', 'view': [], 'edit': [],
        'list': ['full_name', 'phone', 'license_no', 'license_expiry', 'status'],
        'fields': [
            ('full_name', 'Full Name', 'text', True, None),
            ('phone', 'Phone', 'text', False, None),
            ('license_no', 'License Number', 'text', False, None),
            ('license_expiry', 'License Expiry', 'date', False, None),
            ('address', 'Address', 'text', False, None),
            ('status', 'Status', 'select', True, ['Active', 'Inactive']),
        ],
    },
    'buses': {
        'title': 'Bus Registration', 'group': 'Transport', 'view': [], 'edit': [],
        'list': ['plate_no', 'model', 'capacity', 'driver_id', 'status'],
        'fields': [
            ('plate_no', 'Plate Number', 'text', True, None),
            ('model', 'Model', 'text', False, None),
            ('capacity', 'Seats', 'number', False, None),
            ('driver_id', 'Driver', 'ref', False, 'drivers'),
            ('status', 'Status', 'select', True, ['Active', 'Under Maintenance', 'Retired']),
        ],
    },
    'bus_routes': {
        'title': 'Route Management', 'group': 'Transport', 'view': [], 'edit': [],
        'list': ['name', 'start_point', 'end_point', 'bus_id', 'fare'],
        'fields': [
            ('name', 'Route Name', 'text', True, None),
            ('start_point', 'Start Point', 'text', False, None),
            ('end_point', 'End Point', 'text', False, None),
            ('bus_id', 'Bus', 'ref', False, 'buses'),
            ('distance_km', 'Distance (km)', 'decimal', False, None),
            ('fare', 'Fare Per Term', 'decimal', False, None),
            ('pickup_time', 'Pickup Time', 'time', False, None),
        ],
    },
    'transport_fees': {
        'title': 'Transport Fee Tracking', 'group': 'Transport', 'view': ['accountant'], 'edit': ['accountant'],
        'list': ['student_id', 'route_id', 'term_id', 'amount', 'status'],
        'fields': [
            ('student_id', 'Student', 'ref', True, 'students'),
            ('route_id', 'Route', 'ref', True, 'bus_routes'),
            ('term_id', 'Term', 'ref', False, 'terms'),
            ('amount', 'Amount', 'decimal', True, None),
            ('status', 'Status', 'select', True, ['Unpaid', 'Paid']),
        ],
    },

    # ======================= 10. HOSTEL =====================================
    'hostel_rooms': {
        'title': 'Hostel Rooms', 'group': 'Hostel', 'view': [], 'edit': [],
        'list': ['hostel_name', 'room_no', 'room_type', 'gender', 'capacity', 'status'],
        'fields': [
            ('hostel_name', 'Hostel Name', 'text', True, None),
            ('room_no', 'Room Number', 'text', True, None),
            ('room_type', 'Room Type', 'select', False, ['Single', 'Double', 'Dormitory']),
            ('gender', 'Gender', 'select', False, ['Male', 'Female']),
            ('capacity', 'Capacity (beds)', 'number', True, None),
            ('status', 'Status', 'select', True, ['Available', 'Full', 'Maintenance']),
        ],
    },
    'room_allocations': {
        'title': 'Room Allocation', 'group': 'Hostel', 'view': [], 'edit': [],
        'list': ['student_id', 'room_id', 'allocated_on', 'vacated_on', 'status'],
        'fields': [
            ('student_id', 'Student', 'ref', True, 'students'),
            ('room_id', 'Room', 'ref', True, 'hostel_rooms'),
            ('allocated_on', 'Allocated On', 'date', True, None),
            ('vacated_on', 'Vacated On', 'date', False, None),
            ('status', 'Status', 'select', True, ['Active', 'Vacated']),
        ],
    },
    'hostel_fees': {
        'title': 'Hostel Fee', 'group': 'Hostel', 'view': ['accountant'], 'edit': ['accountant'],
        'list': ['student_id', 'term_id', 'amount', 'status'],
        'fields': [
            ('student_id', 'Student', 'ref', True, 'students'),
            ('term_id', 'Term', 'ref', False, 'terms'),
            ('amount', 'Amount', 'decimal', True, None),
            ('status', 'Status', 'select', True, ['Unpaid', 'Paid']),
        ],
    },
    'hostel_visitors': {
        'title': 'Visitor Records', 'group': 'Hostel', 'view': [], 'edit': [],
        'list': ['visitor_name', 'student_id', 'visit_date', 'time_in', 'time_out'],
        'fields': [
            ('visitor_name', 'Visitor Name', 'text', True, None),
            ('id_number', 'ID Number', 'text', False, None),
            ('phone', 'Phone', 'text', False, None),
            ('student_id', 'Visiting Student', 'ref', True, 'students'),
            ('purpose', 'Purpose', 'text', False, None),
            ('visit_date', 'Visit Date', 'date', True, None),
            ('time_in', 'Time In', 'time', False, None),
            ('time_out', 'Time Out', 'time', False, None),
        ],
    },

    # ======================= 11. COMMUNICATION ==============================
    'announcements': {
        'title': 'Announcements', 'group': 'Communication', 'view': ROLES, 'edit': ['teacher'],
        'list': ['title', 'audience', 'posted_on'],
        'fields': [
            ('title', 'Title', 'text', True, None),
            ('message', 'Message', 'textarea', True, None),
            ('audience', 'Audience', 'select', True, ['All', 'Teachers', 'Parents', 'Students']),
            ('posted_on', 'Posted On', 'date', True, None),
        ],
    },
    'notices': {
        'title': 'Notice Board', 'group': 'Communication', 'view': ROLES, 'edit': [],
        'list': ['title', 'posted_on', 'expiry_date'],
        'fields': [
            ('title', 'Title', 'text', True, None),
            ('message', 'Notice', 'textarea', True, None),
            ('posted_on', 'Posted On', 'date', True, None),
            ('expiry_date', 'Expiry Date', 'date', False, None),
        ],
    },
    'events': {
        'title': 'School Events', 'group': 'Communication', 'view': ROLES, 'edit': [],
        'list': ['title', 'event_date', 'event_time', 'venue'],
        'fields': [
            ('title', 'Event Title', 'text', True, None),
            ('event_date', 'Date', 'date', True, None),
            ('event_time', 'Time', 'time', False, None),
            ('venue', 'Venue', 'text', False, None),
            ('description', 'Description', 'textarea', False, None),
        ],
    },

    # ======================= 15. HUMAN RESOURCE =============================
    'staff': {
        'title': 'Staff Records', 'group': 'Human Resource', 'view': ['accountant'], 'edit': [],
        'list': ['staff_no', 'full_name', 'position', 'department', 'phone', 'status'],
        'fields': [
            ('staff_no', 'Staff No.', 'auto', False, 'STF'),
            ('full_name', 'Full Name', 'text', True, None),
            ('position', 'Position', 'text', True, None),
            ('department', 'Department', 'text', False, None),
            ('phone', 'Phone', 'text', False, None),
            ('email', 'Email', 'email', False, None),
            ('hire_date', 'Hire Date', 'date', False, None),
            ('salary', 'Monthly Salary', 'decimal', False, None),
            ('status', 'Status', 'select', True, ['Active', 'On Leave', 'Resigned']),
        ],
    },
    'appraisals': {
        'title': 'Performance Appraisal', 'group': 'Human Resource', 'view': [], 'edit': [],
        'list': ['staff_id', 'period', 'rating', 'score', 'appraiser'],
        'fields': [
            ('staff_id', 'Staff Member', 'ref', True, 'staff'),
            ('period', 'Period', 'text', True, None),
            ('rating', 'Rating', 'select', True, ['Excellent', 'Very Good', 'Good', 'Fair', 'Poor']),
            ('score', 'Score (0-100)', 'number', False, None),
            ('appraiser', 'Appraiser', 'text', False, None),
            ('comments', 'Comments', 'textarea', False, None),
        ],
    },

    # ======================= 16. INVENTORY ==================================
    'assets': {
        'title': 'School Assets', 'group': 'Inventory', 'view': [], 'edit': [],
        'list': ['name', 'tag_no', 'category', 'location', 'item_condition', 'status'],
        'fields': [
            ('name', 'Asset Name', 'text', True, None),
            ('tag_no', 'Tag Number', 'text', False, None),
            ('category', 'Category', 'text', False, None),
            ('location', 'Location', 'text', False, None),
            ('purchase_date', 'Purchase Date', 'date', False, None),
            ('cost', 'Cost', 'decimal', False, None),
            ('item_condition', 'Condition', 'select', False, ['New', 'Good', 'Fair', 'Poor', 'Damaged']),
            ('status', 'Status', 'select', True, ['In Use', 'In Store', 'Disposed']),
        ],
    },
    'suppliers': {
        'title': 'Supplier Management', 'group': 'Inventory', 'view': [], 'edit': [],
        'list': ['name', 'contact_person', 'phone', 'email', 'items_supplied'],
        'fields': [
            ('name', 'Supplier Name', 'text', True, None),
            ('contact_person', 'Contact Person', 'text', False, None),
            ('phone', 'Phone', 'text', False, None),
            ('email', 'Email', 'email', False, None),
            ('address', 'Address', 'text', False, None),
            ('items_supplied', 'Items Supplied', 'text', False, None),
        ],
    },
    'store_items': {
        'title': 'Store Management', 'group': 'Inventory', 'view': [], 'edit': [],
        'list': ['name', 'category', 'unit', 'quantity', 'reorder_level', 'supplier_id'],
        'fields': [
            ('name', 'Item Name', 'text', True, None),
            ('category', 'Category', 'text', False, None),
            ('unit', 'Unit (pcs, kg, box)', 'text', False, None),
            ('quantity', 'Opening Quantity', 'number', True, None),
            ('reorder_level', 'Reorder Level', 'number', False, None),
            ('supplier_id', 'Supplier', 'ref', False, 'suppliers'),
        ],
    },

    # ======================= 18. DOCUMENT MANAGEMENT ========================
    'documents': {
        'title': 'Student & Staff Documents', 'group': 'Documents', 'view': ['teacher'], 'edit': [],
        'list': ['title', 'doc_type', 'student_id', 'staff_id', 'file'],
        'fields': [
            ('title', 'Document Title', 'text', True, None),
            ('doc_type', 'Type', 'select', True, ['Student Document', 'Staff Document', 'Other']),
            ('student_id', 'Student (if student document)', 'ref', False, 'students'),
            ('staff_id', 'Staff (if staff document)', 'ref', False, 'staff'),
            ('file', 'File', 'file', False, None),
            ('description', 'Description', 'textarea', False, None),
        ],
    },
    'certificates': {
        'title': 'Certificates & Letters', 'group': 'Documents', 'view': ['teacher'], 'edit': [],
        'row_actions': [('Print', 'certificate_view')],
        'list': ['ref_no', 'student_id', 'cert_type', 'issue_date'],
        'fields': [
            ('ref_no', 'Reference No.', 'auto', False, 'CRT'),
            ('student_id', 'Student', 'ref', True, 'students'),
            ('cert_type', 'Type', 'select', True, ['Certificate', 'Transfer Letter', 'Leaving Certificate']),
            ('issue_date', 'Issue Date', 'date', True, None),
            ('details', 'Details / Reason', 'textarea', False, None),
        ],
    },

    # ======================= 20. SETTINGS ===================================
    'academic_years': {
        'title': 'Academic Years', 'group': 'Settings', 'view': [], 'edit': [],
        'list': ['name', 'start_date', 'end_date', 'is_current'],
        'fields': [
            ('name', 'Academic Year (e.g. 2026)', 'text', True, None),
            ('start_date', 'Start Date', 'date', False, None),
            ('end_date', 'End Date', 'date', False, None),
            ('is_current', 'Current Year?', 'select', True, YES_NO),
        ],
    },
    'terms': {
        'title': 'Terms / Semesters', 'group': 'Settings', 'view': ['teacher'], 'edit': [],
        'list': ['name', 'academic_year_id', 'start_date', 'end_date', 'is_current'],
        'fields': [
            ('name', 'Term Name', 'text', True, None),
            ('academic_year_id', 'Academic Year', 'ref', True, 'academic_years'),
            ('start_date', 'Start Date', 'date', False, None),
            ('end_date', 'End Date', 'date', False, None),
            ('is_current', 'Current Term?', 'select', True, YES_NO),
        ],
    },
    'grading_scale': {
        'title': 'Grading System', 'group': 'Settings', 'view': ['teacher'], 'edit': [],
        'list': ['grade', 'min_score', 'max_score', 'points', 'remark'],
        'fields': [
            ('grade', 'Grade', 'text', True, None),
            ('min_score', 'Minimum % ', 'number', True, None),
            ('max_score', 'Maximum %', 'number', True, None),
            ('points', 'Points', 'number', False, None),
            ('remark', 'Remark', 'text', False, None),
        ],
    },
}

# SQL expression used to display a referenced row in lists and dropdowns.
REF_LABELS = {
    'students': "CONCAT({a}.first_name, ' ', {a}.last_name, ' (', {a}.admission_no, ')')",
    'teachers': "CONCAT({a}.first_name, ' ', {a}.last_name)",
    'parents': "{a}.full_name",
    'staff': "{a}.full_name",
    'drivers': "{a}.full_name",
    'buses': "{a}.plate_no",
    'hostel_rooms': "CONCAT({a}.hostel_name, ' - ', {a}.room_no)",
    'books': "{a}.title",
}

SQL_TYPES = {
    'text': 'VARCHAR(255)', 'email': 'VARCHAR(150)', 'number': 'INT',
    'decimal': 'DECIMAL(12,2)', 'date': 'DATE', 'time': 'TIME', 'textarea': 'TEXT',
    'select': 'VARCHAR(100)', 'ref': 'INT', 'file': 'VARCHAR(255)', 'auto': 'VARCHAR(50)',
}


def create_sql(table, module):
    """Build a CREATE TABLE statement from a module definition."""
    cols = ['`id` INT AUTO_INCREMENT PRIMARY KEY']
    for name, label, ftype, required, extra in module['fields']:
        cols.append('`%s` %s NULL' % (name, SQL_TYPES[ftype]))
    for extra_col in module.get('extra_cols', []):
        cols.append(extra_col)
    cols.append('`created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP')
    return 'CREATE TABLE IF NOT EXISTS `%s` (%s) %s' % (table, ', '.join(cols), TABLE_OPTIONS)


# ----------------------------------------------------------------------------
# DATABASE INITIALISATION  (runs automatically when app.py starts)
# ----------------------------------------------------------------------------
DEFAULT_GRADES = [
    ('A', 80, 100, 12, 'Excellent'),
    ('A-', 75, 79, 11, 'Very Good'),
    ('B+', 70, 74, 10, 'Good'),
    ('B', 65, 69, 9, 'Good'),
    ('B-', 60, 64, 8, 'Above Average'),
    ('C+', 55, 59, 7, 'Average'),
    ('C', 50, 54, 6, 'Average'),
    ('C-', 45, 49, 5, 'Below Average'),
    ('D+', 40, 44, 4, 'Weak'),
    ('D', 30, 39, 3, 'Weak'),
    ('E', 0, 29, 1, 'Poor - Needs Improvement'),
]
DEFAULT_CLASSES = ['Form 1', 'Form 2', 'Form 3', 'Form 4']
DEFAULT_SUBJECTS = [
    ('English', 'ENG'), ('Kiswahili', 'KIS'), ('Mathematics', 'MAT'),
    ('Biology', 'BIO'), ('Chemistry', 'CHE'), ('Physics', 'PHY'),
    ('History', 'HIS'), ('Geography', 'GEO'),
]


def init_db():
    """Create the database, every table, and starter data."""
    conn = connect(with_db=False)
    try:
        with conn.cursor() as cur:
            cur.execute("CREATE DATABASE IF NOT EXISTS `%s` CHARACTER SET utf8mb4 "
                        "COLLATE utf8mb4_unicode_ci" % DB_NAME)
            cur.execute("USE `%s`" % DB_NAME)
            for sql in FIXED_TABLES:
                cur.execute(sql)
            for table, module in MODULES.items():
                cur.execute(create_sql(table, module))
            log.info('All %d tables are ready.', len(FIXED_TABLES) + len(MODULES))

            cur.execute("SELECT COUNT(*) AS c FROM users")
            if cur.fetchone()['c'] == 0:
                cur.execute(
                    "INSERT INTO users (username, email, password_hash, full_name, role, is_active) "
                    "VALUES (%s,%s,%s,%s,%s,1)",
                    ('admin', 'admin@school.local', generate_password_hash('admin123'),
                     'System Administrator', 'admin'))
                log.info('Default admin created: admin / admin123')

            cur.execute("SELECT COUNT(*) AS c FROM school_profile")
            if cur.fetchone()['c'] == 0:
                cur.execute(
                    "INSERT INTO school_profile (name, motto, address, phone, email, principal) "
                    "VALUES (%s,%s,%s,%s,%s,%s)",
                    ('My School', 'Knowledge is Power', 'P.O. Box 100, Nairobi, Kenya',
                     '+254700000000', 'info@school.local', 'The Principal'))

            cur.execute("SELECT COUNT(*) AS c FROM grading_scale")
            if cur.fetchone()['c'] == 0:
                for row in DEFAULT_GRADES:
                    cur.execute("INSERT INTO grading_scale (grade, min_score, max_score, points, remark) "
                                "VALUES (%s,%s,%s,%s,%s)", row)

            cur.execute("SELECT COUNT(*) AS c FROM academic_years")
            if cur.fetchone()['c'] == 0:
                year = date.today().year
                cur.execute("INSERT INTO academic_years (name, start_date, end_date, is_current) "
                            "VALUES (%s,%s,%s,'Yes')", (str(year), '%d-01-01' % year, '%d-12-31' % year))
                year_id = cur.lastrowid
                terms = [('Term 1', '01-01', '04-10'), ('Term 2', '05-05', '08-15'), ('Term 3', '09-01', '11-30')]
                for i, (name, start, end) in enumerate(terms):
                    cur.execute("INSERT INTO terms (name, academic_year_id, start_date, end_date, is_current) "
                                "VALUES (%s,%s,%s,%s,%s)",
                                (name, year_id, '%d-%s' % (year, start), '%d-%s' % (year, end),
                                 'Yes' if i == 0 else 'No'))

            cur.execute("SELECT COUNT(*) AS c FROM classes")
            if cur.fetchone()['c'] == 0:
                for name in DEFAULT_CLASSES:
                    cur.execute("INSERT INTO classes (name, level, capacity) VALUES (%s,%s,40)", (name, 'Secondary'))

            cur.execute("SELECT COUNT(*) AS c FROM subjects")
            if cur.fetchone()['c'] == 0:
                for name, code in DEFAULT_SUBJECTS:
                    cur.execute("INSERT INTO subjects (name, code, is_core) VALUES (%s,%s,'Yes')", (name, code))
    finally:
        conn.close()


# ----------------------------------------------------------------------------
# NAVIGATION MENU
# ----------------------------------------------------------------------------
GROUP_ORDER = [
    'My Portal', 'User Management', 'Students', 'Teachers', 'Academic', 'Examinations',
    'Attendance', 'Fees & Finance', 'Library', 'Transport', 'Hostel', 'Communication',
    'Human Resource', 'Inventory', 'Reports', 'Documents', 'Settings',
]

# (group, label, endpoint, roles allowed, optional url kwargs)
SPECIAL_LINKS = [
    ('My Portal', 'Teacher Portal', 'portal_teacher', ['teacher']),
    ('My Portal', 'Parent Portal', 'portal_parent', ['parent']),
    ('My Portal', 'Student Portal', 'portal_student', ['student']),
    ('My Portal', 'Accountant Portal', 'portal_accountant', ['accountant']),
    ('My Portal', 'Librarian Portal', 'portal_librarian', ['librarian']),
    ('User Management', 'Users & Roles', 'users_page', []),
    ('Students', 'Promotion / Transfer', 'student_movements', []),
    ('Teachers', 'Teacher Attendance', 'teacher_attendance_page', ['teacher']),
    ('Academic', 'Generate Timetable', 'timetable_generate', []),
    ('Academic', 'View Timetable', 'timetable_view', ['teacher', 'student', 'parent']),
    ('Examinations', 'Marks Entry', 'marks_entry', ['teacher']),
    ('Examinations', 'Results & Ranking', 'results_page', ['teacher']),
    ('Examinations', 'Results Analysis', 'results_analysis', ['teacher']),
    ('Examinations', 'Report Cards', 'report_cards', ['teacher']),
    ('Attendance', 'Student Attendance', 'student_attendance_page', ['teacher']),
    ('Attendance', 'Attendance Reports', 'attendance_report', ['teacher']),
    ('Fees & Finance', 'Collect Fees', 'fees_collect', ['accountant']),
    ('Fees & Finance', 'Payments & Receipts', 'fees_payments', ['accountant']),
    ('Fees & Finance', 'Balance Tracking', 'fees_balances', ['accountant']),
    ('Library', 'Borrow & Return', 'library_loans', ['librarian']),
    ('Library', 'Library Reports', 'library_reports', ['librarian']),
    ('Hostel', 'Student Occupancy', 'hostel_occupancy', []),
    ('Communication', 'Messages', 'messages_inbox', ROLES),
    ('Communication', 'Send Notifications', 'notify_page', []),
    ('Human Resource', 'Leave Requests', 'module_list', ['teacher'], {'key': 'leaves'}),
    ('Human Resource', 'Payroll', 'payroll_page', ['accountant']),
    ('Inventory', 'Stock In / Stock Out', 'stock_page', []),
    ('Reports', 'All Reports', 'reports_index', ['teacher', 'accountant', 'librarian']),
    ('Settings', 'School Profile', 'settings_school', []),
    ('Settings', 'Backup & Restore', 'backup_page', []),
    ('Settings', 'System Audit Logs', 'audit_page', []),
]


def can_view(module, role=None):
    role = role or session.get('role')
    return role == 'admin' or role in module['view'] or role in module['edit']


def can_edit(module, role=None):
    role = role or session.get('role')
    return role == 'admin' or role in module['edit']


def build_menu():
    role = session.get('role')
    groups = {}
    for key, module in MODULES.items():
        if module['group'] == 'Settings' and key == 'academic_years' and role != 'admin':
            continue
        if can_view(module, role):
            groups.setdefault(module['group'], []).append(
                (module['title'], url_for('module_list', key=key)))
    for grp, label, endpoint, roles, *kw in SPECIAL_LINKS:
        if role == 'admin' or role in roles:
            if endpoint == 'module_list' and role == 'admin':
                continue
            groups.setdefault(grp, []).append((label, url_for(endpoint, **(kw[0] if kw else {}))))
    return [(name, groups[name]) for name in GROUP_ORDER if name in groups]


@app.context_processor
def inject_globals():
    ctx = {'school': None, 'menu': [], 'me': None, 'unread_count': 0, 'now': datetime.now()}
    try:
        ctx['school'] = query("SELECT * FROM school_profile LIMIT 1", one=True)
        if 'user_id' in session:
            ctx['me'] = current_user()
            ctx['menu'] = build_menu()
            ctx['unread_count'] = scalar(
                "SELECT COUNT(*) FROM messages WHERE receiver_id=%s AND is_read=0", (session['user_id'],))
    except Exception as exc:
        log.warning('context error: %s', exc)
    return ctx


# ----------------------------------------------------------------------------
# GENERIC CRUD ENGINE  (used by almost every module)
# ----------------------------------------------------------------------------
UNIQUE_FIELDS = {'students': ['admission_no'], 'classes': ['name'], 'subjects': ['name'],
                 'buses': ['plate_no'], 'academic_years': ['name']}


def ref_label(table, alias):
    return REF_LABELS.get(table, '{a}.name').format(a=alias)


def ref_options(table):
    label = ref_label(table, 'r')
    return query("SELECT r.id, %s AS label FROM `%s` r ORDER BY label LIMIT 3000" % (label, table))


def class_scope():
    """Class ids a student / parent is allowed to see (None = unrestricted)."""
    role = session.get('role')
    user = current_user()
    if role == 'student' and user and user['linked_id']:
        rows = query("SELECT class_id FROM students WHERE id=%s", (user['linked_id'],))
        return [r['class_id'] for r in rows if r['class_id']] or [0]
    if role == 'parent' and user and user['linked_id']:
        rows = query("SELECT DISTINCT class_id FROM students WHERE parent_id=%s", (user['linked_id'],))
        return [r['class_id'] for r in rows if r['class_id']] or [0]
    return None


def generate_code(prefix, table, column):
    year = date.today().year
    n = scalar("SELECT COUNT(*) FROM `%s`" % table) + 1
    while True:
        code = '%s%d%04d' % (prefix, year, n)
        if not scalar("SELECT COUNT(*) FROM `%s` WHERE `%s`=%%s" % (table, column), (code,)):
            return code
        n += 1


def module_query(key, search='', page=1, paginate=True):
    module = MODULES[key]
    selects, joins, conds, args = ['t.*'], [], [], []
    for i, (name, label, ftype, req, extra) in enumerate(module['fields']):
        if ftype == 'ref':
            alias = 'r%d' % i
            joins.append("LEFT JOIN `%s` %s ON %s.id = t.`%s`" % (extra, alias, alias, name))
            selects.append("%s AS `%s__label`" % (ref_label(extra, alias), name))
        if ftype in ('ref', 'select') and request.args.get(name):
            conds.append("t.`%s` = %%s" % name)
            args.append(request.args.get(name))
    if search:
        like = []
        for name, label, ftype, req, extra in module['fields']:
            if ftype in ('text', 'email', 'textarea', 'select', 'auto'):
                like.append("t.`%s` LIKE %%s" % name)
                args.append('%' + search + '%')
        if like:
            conds.append('(' + ' OR '.join(like) + ')')
    if key in ('homework', 'assignments'):
        scope = class_scope()
        if scope is not None:
            conds.append("t.class_id IN (%s)" % ','.join(['%s'] * len(scope)))
            args.extend(scope)
    where = ('WHERE ' + ' AND '.join(conds)) if conds else ''
    base = "FROM `%s` t %s %s" % (key, ' '.join(joins), where)
    total = scalar("SELECT COUNT(*) " + base, args)
    sql = "SELECT %s %s ORDER BY t.id DESC" % (', '.join(selects), base)
    if paginate:
        sql += " LIMIT %d OFFSET %d" % (PER_PAGE, (page - 1) * PER_PAGE)
    return query(sql, args), total


def collect_form(module, existing=None):
    """Read, validate and cast submitted form values. Returns (data, errors)."""
    data, errors = {}, []
    for name, label, ftype, required, extra in module['fields']:
        if ftype == 'auto':
            continue
        if ftype == 'file':
            upload = request.files.get(name)
            stored = save_upload(upload) if upload and upload.filename else None
            data[name] = stored or (existing.get(name) if existing else None)
            if upload and upload.filename and not stored:
                errors.append('%s: file type not allowed.' % label)
            continue
        raw = (request.form.get(name) or '').strip()
        if raw == '':
            if required:
                errors.append('%s is required.' % label)
            data[name] = None
            continue
        try:
            if ftype in ('number', 'ref'):
                data[name] = int(raw)
            elif ftype == 'decimal':
                data[name] = Decimal(raw)
            elif ftype == 'select' and extra and raw not in extra:
                errors.append('%s has an invalid choice.' % label)
                data[name] = None
            else:
                data[name] = raw
        except Exception:
            errors.append('%s has an invalid value.' % label)
            data[name] = None
    return data, errors


def validate_room_allocation(data, rid):
    room = query("SELECT * FROM hostel_rooms WHERE id=%s", (data.get('room_id'),), one=True)
    if not room or data.get('status') != 'Active':
        return None
    used = scalar("SELECT COUNT(*) FROM room_allocations WHERE room_id=%s AND status='Active' AND id<>%s",
                  (room['id'], rid or 0))
    if used >= (room['capacity'] or 0):
        return 'Room %s is already full (capacity %s).' % (room['room_no'], room['capacity'])
    return None


def after_save(key, rid, data, is_new):
    """Hooks that keep related data consistent after a save."""
    if key == 'books':
        execute("UPDATE books SET available = copies - (SELECT COUNT(*) FROM book_loans "
                "WHERE book_id=books.id AND status='Issued') WHERE id=%s", (rid,))
    if key == 'room_allocations':
        room_id = data.get('room_id')
        room = query("SELECT * FROM hostel_rooms WHERE id=%s", (room_id,), one=True)
        if room:
            used = scalar("SELECT COUNT(*) FROM room_allocations WHERE room_id=%s AND status='Active'", (room_id,))
            execute("UPDATE hostel_rooms SET status=%s WHERE id=%s",
                    ('Full' if used >= (room['capacity'] or 0) else 'Available', room_id))
    if key in ('homework', 'assignments') and is_new:
        class_id = data.get('class_id')
        for p in query("SELECT DISTINCT p.full_name, p.phone, p.email FROM students s "
                       "JOIN parents p ON p.id = s.parent_id WHERE s.class_id=%s", (class_id,)):
            notify(p['full_name'], p['phone'], p['email'], 'New %s' % key[:-1],
                   'A new %s "%s" has been posted. Due: %s.' % (key[:-1], data.get('title'), data.get('due_date')))


VALIDATORS = {'room_allocations': validate_room_allocation}


@app.route('/m/<key>')
@login_required
def module_list(key):
    module = MODULES.get(key) or abort(404)
    if not can_view(module):
        abort(403)
    search = request.args.get('q', '').strip()
    page = max(to_int(request.args.get('page'), 1), 1)
    if request.args.get('export') == 'csv':
        rows, total = module_query(key, search, paginate=False)
        return csv_response(module['title'], [f[1] for f in module['fields'] if f[2] != 'file'],
                            [[display_value(r, f) for f in module['fields'] if f[2] != 'file'] for r in rows])
    rows, total = module_query(key, search, page)
    columns = [f for f in module['fields'] if f[0] in module['list']]
    columns.sort(key=lambda f: module['list'].index(f[0]))
    pages = (total + PER_PAGE - 1) // PER_PAGE
    return render_template('module_list.html', key=key, module=module, rows=rows, columns=columns,
                           search=search, page=page, pages=pages, total=total,
                           editable=can_edit(module))


def display_value(row, field):
    name, label, ftype, req, extra = field
    if ftype == 'ref':
        return row.get(name + '__label') or ''
    value = row.get(name)
    if isinstance(value, (date, datetime)):
        return value.strftime('%Y-%m-%d')
    return '' if value is None else value


@app.route('/m/<key>/add', methods=['GET', 'POST'])
@login_required
def module_add(key):
    module = MODULES.get(key) or abort(404)
    if not can_edit(module):
        abort(403)
    values = {}
    if request.method == 'POST':
        data, errors = collect_form(module)
        values = data
        for field in UNIQUE_FIELDS.get(key, []):
            if data.get(field) and scalar("SELECT COUNT(*) FROM `%s` WHERE `%s`=%%s" % (key, field), (data[field],)):
                errors.append('%s already exists.' % field.replace('_', ' ').title())
        validator = VALIDATORS.get(key)
        if validator and not errors:
            problem = validator(data, None)
            if problem:
                errors.append(problem)
        if not errors:
            for name, label, ftype, req, extra in module['fields']:
                if ftype == 'auto':
                    data[name] = generate_code(extra, key, name)
            cols = list(data.keys())
            sql = "INSERT INTO `%s` (%s) VALUES (%s)" % (
                key, ', '.join('`%s`' % c for c in cols), ', '.join(['%s'] * len(cols)))
            rid = execute(sql, [data[c] for c in cols])
            if key == 'books':
                execute("UPDATE books SET available = copies WHERE id=%s", (rid,))
            after_save(key, rid, data, True)
            log_action('create', '%s #%s' % (key, rid))
            flash('%s saved successfully.' % module['title'], 'success')
            return redirect(url_for('module_list', key=key))
        for e in errors:
            flash(e, 'danger')
    options = {f[0]: ref_options(f[4]) for f in module['fields'] if f[2] == 'ref'}
    return render_template('module_form.html', key=key, module=module, values=values,
                           options=options, editing=False)


@app.route('/m/<key>/<int:rid>/edit', methods=['GET', 'POST'])
@login_required
def module_edit(key, rid):
    module = MODULES.get(key) or abort(404)
    if not can_edit(module):
        abort(403)
    record = query("SELECT * FROM `%s` WHERE id=%%s" % key, (rid,), one=True) or abort(404)
    if request.method == 'POST':
        data, errors = collect_form(module, record)
        for field in UNIQUE_FIELDS.get(key, []):
            if data.get(field) and scalar(
                    "SELECT COUNT(*) FROM `%s` WHERE `%s`=%%s AND id<>%%s" % (key, field), (data[field], rid)):
                errors.append('%s already exists.' % field.replace('_', ' ').title())
        validator = VALIDATORS.get(key)
        if validator and not errors:
            problem = validator(data, rid)
            if problem:
                errors.append(problem)
        if not errors:
            cols = list(data.keys())
            sql = "UPDATE `%s` SET %s WHERE id=%%s" % (key, ', '.join('`%s`=%%s' % c for c in cols))
            execute(sql, [data[c] for c in cols] + [rid])
            after_save(key, rid, data, False)
            log_action('update', '%s #%s' % (key, rid))
            flash('Changes saved.', 'success')
            return redirect(url_for('module_list', key=key))
        for e in errors:
            flash(e, 'danger')
        record.update({k: v for k, v in data.items() if v is not None})
    options = {f[0]: ref_options(f[4]) for f in module['fields'] if f[2] == 'ref'}
    return render_template('module_form.html', key=key, module=module, values=record,
                           options=options, editing=True, rid=rid)


@app.route('/m/<key>/<int:rid>/delete', methods=['POST'])
@login_required
def module_delete(key, rid):
    module = MODULES.get(key) or abort(404)
    if not can_edit(module):
        abort(403)
    try:
        execute("DELETE FROM `%s` WHERE id=%%s" % key, (rid,))
        after_save(key, rid, {}, False)
        log_action('delete', '%s #%s' % (key, rid))
        flash('Record deleted.', 'success')
    except Exception as exc:
        flash('Could not delete: %s' % exc, 'danger')
    return redirect(request.referrer or url_for('module_list', key=key))


def csv_response(title, headers, rows):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(headers)
    writer.writerows(rows)
    resp = Response(out.getvalue(), mimetype='text/csv')
    resp.headers['Content-Disposition'] = 'attachment; filename=%s.csv' % secure_filename(title or 'export')
    return resp


# ----------------------------------------------------------------------------
# 1. USER MANAGEMENT - registration, login, password reset, profiles
# ----------------------------------------------------------------------------
@app.route('/')
def index():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    return redirect(url_for('login'))


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        ident = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        user = query("SELECT * FROM users WHERE username=%s OR email=%s", (ident, ident), one=True)
        if user and check_password_hash(user['password_hash'], password):
            if not user['is_active']:
                flash('Your account is awaiting approval by the administrator.', 'warning')
                return render_template('login.html')
            session.clear()
            session['user_id'] = user['id']
            session['username'] = user['username']
            session['role'] = user['role']
            execute("UPDATE users SET last_login=NOW() WHERE id=%s", (user['id'],))
            log_action('login', user['username'])
            nxt = request.args.get('next')
            if nxt and nxt.startswith('/'):
                return redirect(nxt)
            return redirect(url_for('dashboard'))
        flash('Invalid username or password.', 'danger')
    return render_template('login.html')


@app.route('/logout')
def logout():
    log_action('logout', session.get('username', ''))
    session.clear()
    flash('You have been logged out.', 'info')
    return redirect(url_for('login'))


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        full_name = request.form.get('full_name', '').strip()
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip()
        phone = request.form.get('phone', '').strip()
        role = request.form.get('role', 'parent')
        password = request.form.get('password', '')
        confirm = request.form.get('confirm', '')
        admission_no = request.form.get('admission_no', '').strip()
        errors = []
        if role not in ('parent', 'student', 'teacher'):
            errors.append('Choose a valid account type.')
        if not (full_name and username and password):
            errors.append('Name, username and password are required.')
        if len(password) < 6:
            errors.append('Password must be at least 6 characters.')
        if password != confirm:
            errors.append('Passwords do not match.')
        if scalar("SELECT COUNT(*) FROM users WHERE username=%s", (username,)):
            errors.append('That username is already taken.')
        linked_id, active = None, 1
        if role == 'student':
            student = query("SELECT id FROM students WHERE admission_no=%s", (admission_no,), one=True)
            if not student:
                errors.append('No student found with that admission number.')
            else:
                linked_id = student['id']
        if role == 'teacher':
            active = 0
            teacher = query("SELECT id FROM teachers WHERE email=%s", (email,), one=True) if email else None
            linked_id = teacher['id'] if teacher else None
        if errors:
            for e in errors:
                flash(e, 'danger')
            return render_template('register.html', form=request.form)
        if role == 'parent':
            linked_id = execute("INSERT INTO parents (full_name, phone, email, relationship) "
                                "VALUES (%s,%s,%s,'Guardian')", (full_name, phone, email))
        execute("INSERT INTO users (username, email, password_hash, full_name, role, phone, linked_id, is_active) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                (username, email, generate_password_hash(password), full_name, role, phone, linked_id, active))
        log_action('register', '%s (%s)' % (username, role))
        if active:
            flash('Account created. You can now log in.', 'success')
        else:
            flash('Account created. An administrator must approve it before you can log in.', 'info')
        return redirect(url_for('login'))
    return render_template('register.html', form={})


@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    link = None
    if request.method == 'POST':
        ident = request.form.get('username', '').strip()
        user = query("SELECT * FROM users WHERE username=%s OR email=%s", (ident, ident), one=True)
        if user:
            token = secrets.token_urlsafe(32)
            execute("INSERT INTO password_resets (user_id, token, expires_at) VALUES (%s,%s,%s)",
                    (user['id'], token, datetime.now() + timedelta(hours=1)))
            link = url_for('reset_password', token=token, _external=True)
            send_email(user['email'], 'Password reset', 'Reset your password using this link: ' + link)
            log_action('password_reset_requested', user['username'])
        flash('If the account exists, a reset link has been generated.', 'info')
    return render_template('forgot.html', link=link)


@app.route('/reset-password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    row = query("SELECT * FROM password_resets WHERE token=%s AND used=0 AND expires_at > NOW()",
                (token,), one=True)
    if not row:
        flash('That reset link is invalid or has expired.', 'danger')
        return redirect(url_for('forgot_password'))
    if request.method == 'POST':
        password = request.form.get('password', '')
        if len(password) < 6 or password != request.form.get('confirm', ''):
            flash('Passwords must match and be at least 6 characters.', 'danger')
        else:
            execute("UPDATE users SET password_hash=%s WHERE id=%s",
                    (generate_password_hash(password), row['user_id']))
            execute("UPDATE password_resets SET used=1 WHERE id=%s", (row['id'],))
            flash('Password updated. Please log in.', 'success')
            return redirect(url_for('login'))
    return render_template('reset.html', token=token)


@app.route('/profile', methods=['GET', 'POST'])
@login_required
def profile():
    user = current_user()
    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'details':
            photo = save_upload(request.files.get('photo')) if request.files.get('photo') else None
            execute("UPDATE users SET full_name=%s, email=%s, phone=%s, photo=COALESCE(%s, photo) WHERE id=%s",
                    (request.form.get('full_name', '').strip(), request.form.get('email', '').strip(),
                     request.form.get('phone', '').strip(), photo, user['id']))
            flash('Profile updated.', 'success')
        elif action == 'password':
            if not check_password_hash(user['password_hash'], request.form.get('current', '')):
                flash('Current password is incorrect.', 'danger')
            elif len(request.form.get('new', '')) < 6 or request.form.get('new') != request.form.get('confirm'):
                flash('New passwords must match and be at least 6 characters.', 'danger')
            else:
                execute("UPDATE users SET password_hash=%s WHERE id=%s",
                        (generate_password_hash(request.form.get('new')), user['id']))
                log_action('password_changed', user['username'])
                flash('Password changed.', 'success')
        return redirect(url_for('profile'))
    return render_template('profile.html', user=user)


# ---- admin: manage users and roles -----------------------------------------
@app.route('/admin/users')
@roles_required()
def users_page():
    search = request.args.get('q', '').strip()
    role = request.args.get('role', '')
    sql, args = "SELECT * FROM users WHERE 1=1", []
    if search:
        sql += " AND (username LIKE %s OR full_name LIKE %s OR email LIKE %s)"
        args += ['%' + search + '%'] * 3
    if role:
        sql += " AND role=%s"
        args.append(role)
    users = query(sql + " ORDER BY id DESC", args)
    return render_template('users.html', users=users, roles=ROLES, search=search, role=role)


@app.route('/admin/users/new', methods=['GET', 'POST'])
@roles_required()
def user_new():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        if not username or len(password) < 6:
            flash('Username and a password of 6+ characters are required.', 'danger')
        elif scalar("SELECT COUNT(*) FROM users WHERE username=%s", (username,)):
            flash('Username already exists.', 'danger')
        else:
            execute("INSERT INTO users (username, email, password_hash, full_name, role, phone, linked_id, is_active) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,1)",
                    (username, request.form.get('email'), generate_password_hash(password),
                     request.form.get('full_name'), request.form.get('role'), request.form.get('phone'),
                     to_int(request.form.get('linked_id'))))
            log_action('user_created', username)
            flash('User created.', 'success')
            return redirect(url_for('users_page'))
    return render_template('user_form.html', roles=ROLES, user=None)


@app.route('/admin/users/<int:uid>/edit', methods=['GET', 'POST'])
@roles_required()
def user_edit(uid):
    user = query("SELECT * FROM users WHERE id=%s", (uid,), one=True) or abort(404)
    if request.method == 'POST':
        execute("UPDATE users SET email=%s, full_name=%s, role=%s, phone=%s, linked_id=%s, is_active=%s WHERE id=%s",
                (request.form.get('email'), request.form.get('full_name'), request.form.get('role'),
                 request.form.get('phone'), to_int(request.form.get('linked_id')),
                 1 if request.form.get('is_active') else 0, uid))
        if request.form.get('password'):
            execute("UPDATE users SET password_hash=%s WHERE id=%s",
                    (generate_password_hash(request.form.get('password')), uid))
        log_action('user_updated', user['username'])
        flash('User updated.', 'success')
        return redirect(url_for('users_page'))
    return render_template('user_form.html', roles=ROLES, user=user)


@app.route('/admin/users/<int:uid>/toggle', methods=['POST'])
@roles_required()
def user_toggle(uid):
    if uid == session['user_id']:
        flash('You cannot deactivate your own account.', 'warning')
    else:
        execute("UPDATE users SET is_active = 1 - is_active WHERE id=%s", (uid,))
        log_action('user_toggled', uid)
    return redirect(url_for('users_page'))


@app.route('/admin/users/<int:uid>/delete', methods=['POST'])
@roles_required()
def user_delete(uid):
    if uid == session['user_id']:
        flash('You cannot delete your own account.', 'warning')
    else:
        execute("DELETE FROM users WHERE id=%s", (uid,))
        log_action('user_deleted', uid)
        flash('User deleted.', 'success')
    return redirect(url_for('users_page'))


# ----------------------------------------------------------------------------
# 19. DASHBOARD  +  PORTALS (admin, teacher, parent, student, accountant, librarian)
# ----------------------------------------------------------------------------
def announcements_for(role):
    audience = {'teacher': 'Teachers', 'parent': 'Parents', 'student': 'Students'}.get(role)
    if audience:
        return query("SELECT * FROM announcements WHERE audience IN ('All', %s) ORDER BY id DESC LIMIT 5", (audience,))
    return query("SELECT * FROM announcements ORDER BY id DESC LIMIT 5")


def upcoming_events():
    return query("SELECT * FROM events WHERE event_date >= CURDATE() ORDER BY event_date LIMIT 5")


@app.route('/dashboard')
@login_required
def dashboard():
    role = session['role']
    if role == 'teacher':
        return redirect(url_for('portal_teacher'))
    if role == 'parent':
        return redirect(url_for('portal_parent'))
    if role == 'student':
        return redirect(url_for('portal_student'))
    if role == 'accountant':
        return redirect(url_for('portal_accountant'))
    if role == 'librarian':
        return redirect(url_for('portal_librarian'))
    billed = fees_billed_total()
    collected = scalar("SELECT COALESCE(SUM(amount),0) FROM fee_payments")
    stats = {
        'students': scalar("SELECT COUNT(*) FROM students WHERE status='Active'"),
        'boys': scalar("SELECT COUNT(*) FROM students WHERE status='Active' AND gender='Male'"),
        'girls': scalar("SELECT COUNT(*) FROM students WHERE status='Active' AND gender='Female'"),
        'teachers': scalar("SELECT COUNT(*) FROM teachers WHERE status='Active'"),
        'staff': scalar("SELECT COUNT(*) FROM staff WHERE status='Active'"),
        'classes': scalar("SELECT COUNT(*) FROM classes"),
        'parents': scalar("SELECT COUNT(*) FROM parents"),
        'collected': collected,
        'outstanding': max(billed - collected, 0),
        'expenses': scalar("SELECT COALESCE(SUM(amount),0) FROM expenses"),
        'pending_users': scalar("SELECT COUNT(*) FROM users WHERE is_active=0"),
        'overdue_books': scalar("SELECT COUNT(*) FROM book_loans WHERE status='Issued' AND due_date < CURDATE()"),
    }
    att_total = scalar("SELECT COUNT(*) FROM student_attendance WHERE att_date=CURDATE()")
    att_present = scalar("SELECT COUNT(*) FROM student_attendance WHERE att_date=CURDATE() AND status IN ('Present','Late')")
    attendance = {'total': att_total, 'present': att_present,
                  'absent': att_total - att_present,
                  'pct': round(att_present * 100.0 / att_total, 1) if att_total else 0}
    per_class = query(
        "SELECT c.name, COUNT(s.id) AS total FROM classes c "
        "LEFT JOIN students s ON s.class_id=c.id AND s.status='Active' GROUP BY c.id ORDER BY c.name")
    performance = query(
        "SELECT c.name, ROUND(AVG(m.score / e.max_score * 100),1) AS avg_pct FROM marks m "
        "JOIN exams e ON e.id=m.exam_id JOIN students s ON s.id=m.student_id "
        "JOIN classes c ON c.id=s.class_id GROUP BY c.id ORDER BY c.name")
    monthly = query(
        "SELECT CONCAT(YEAR(paid_on),'-',LPAD(MONTH(paid_on),2,'0')) AS month, SUM(amount) AS total "
        "FROM fee_payments GROUP BY month ORDER BY month DESC LIMIT 6")
    monthly.reverse()
    return render_template('dashboard.html', stats=stats, attendance=attendance, per_class=per_class,
                           performance=performance, monthly=monthly,
                           announcements=announcements_for(role), events=upcoming_events(),
                           recent_payments=query(
                               "SELECT p.*, CONCAT(s.first_name,' ',s.last_name) AS student FROM fee_payments p "
                               "JOIN students s ON s.id=p.student_id ORDER BY p.id DESC LIMIT 5"))


def fees_billed_total():
    return scalar(
        "SELECT COALESCE(SUM((SELECT COALESCE(SUM(f.amount),0) FROM fee_structures f "
        "WHERE f.class_id=s.class_id OR f.class_id IS NULL)),0) FROM students s WHERE s.status='Active'")


def my_teacher_row():
    user = current_user()
    if user and user['linked_id']:
        return query("SELECT * FROM teachers WHERE id=%s", (user['linked_id'],), one=True)
    if user and user['email']:
        return query("SELECT * FROM teachers WHERE email=%s", (user['email'],), one=True)
    return None


@app.route('/portal/teacher')
@roles_required('teacher')
def portal_teacher():
    teacher = my_teacher_row()
    allocations, lessons = [], []
    if teacher:
        allocations = query(
            "SELECT a.*, c.name AS class_name, s.name AS subject_name FROM subject_allocations a "
            "JOIN classes c ON c.id=a.class_id JOIN subjects s ON s.id=a.subject_id WHERE a.teacher_id=%s",
            (teacher['id'],))
        lessons = query(
            "SELECT t.*, c.name AS class_name, s.name AS subject_name FROM timetable_entries t "
            "JOIN classes c ON c.id=t.class_id JOIN subjects s ON s.id=t.subject_id "
            "WHERE t.teacher_id=%s AND t.day_of_week=%s ORDER BY t.period_no",
            (teacher['id'], date.today().strftime('%A')))
    return render_template('portal_teacher.html', teacher=teacher, allocations=allocations,
                           lessons=lessons, announcements=announcements_for('teacher'),
                           events=upcoming_events())


def parent_for_view():
    """Return the parent row for the logged-in parent (or chosen by admin)."""
    if session['role'] == 'admin':
        pid = to_int(request.args.get('parent_id'))
        return query("SELECT * FROM parents WHERE id=%s", (pid,), one=True) if pid else None
    user = current_user()
    return query("SELECT * FROM parents WHERE id=%s", (user['linked_id'],), one=True) if user['linked_id'] else None


def can_access_student(sid):
    role, user = session.get('role'), current_user()
    if role in ('admin', 'teacher', 'accountant'):
        return True
    student = query("SELECT * FROM students WHERE id=%s", (sid,), one=True)
    if not student:
        return False
    if role == 'parent':
        return bool(user['linked_id']) and student['parent_id'] == user['linked_id']
    if role == 'student':
        return user['linked_id'] == sid
    return False


@app.route('/portal/parent')
@roles_required('parent')
def portal_parent():
    parent = parent_for_view()
    children, parents = [], []
    if session['role'] == 'admin':
        parents = query("SELECT id, full_name FROM parents ORDER BY full_name LIMIT 500")
    if parent:
        children = query(
            "SELECT s.*, c.name AS class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id "
            "WHERE s.parent_id=%s", (parent['id'],))
        for child in children:
            child['fees'] = student_fee_summary(child['id'])
            child['attendance_pct'] = attendance_percentage(child['id'])
    return render_template('portal_parent.html', parent=parent, children=children, parents=parents,
                           announcements=announcements_for('parent'), events=upcoming_events())


@app.route('/portal/parent/child/<int:sid>')
@roles_required('parent', 'student')
def portal_child(sid):
    if not can_access_student(sid):
        abort(403)
    student = query("SELECT s.*, c.name AS class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id "
                    "WHERE s.id=%s", (sid,), one=True) or abort(404)
    attendance = query("SELECT * FROM student_attendance WHERE student_id=%s ORDER BY att_date DESC LIMIT 30", (sid,))
    exams = query("SELECT DISTINCT e.id, e.name FROM marks m JOIN exams e ON e.id=m.exam_id "
                  "WHERE m.student_id=%s ORDER BY e.id DESC", (sid,))
    payments = query("SELECT * FROM fee_payments WHERE student_id=%s ORDER BY id DESC", (sid,))
    return render_template('portal_child.html', student=student, attendance=attendance, exams=exams,
                           payments=payments, fees=student_fee_summary(sid),
                           attendance_pct=attendance_percentage(sid))


@app.route('/portal/student')
@roles_required('student')
def portal_student():
    user = current_user()
    if not user['linked_id']:
        flash('Your account is not linked to a student record yet. Ask the administrator.', 'warning')
        return render_template('portal_simple.html', title='Student Portal', cards=[], links=[])
    return redirect(url_for('portal_child', sid=user['linked_id']))


@app.route('/portal/accountant')
@roles_required('accountant')
def portal_accountant():
    collected = scalar("SELECT COALESCE(SUM(amount),0) FROM fee_payments")
    billed = fees_billed_total()
    cards = [
        ('Fees Billed', 'KES {:,.2f}'.format(float(billed))),
        ('Fees Collected', 'KES {:,.2f}'.format(float(collected))),
        ('Outstanding', 'KES {:,.2f}'.format(float(max(billed - collected, 0)))),
        ('Expenses', 'KES {:,.2f}'.format(float(scalar("SELECT COALESCE(SUM(amount),0) FROM expenses")))),
        ('Payments Today', scalar("SELECT COUNT(*) FROM fee_payments WHERE paid_on=CURDATE()")),
    ]
    links = [('Collect Fees', url_for('fees_collect')), ('Balances', url_for('fees_balances')),
             ('Receipts', url_for('fees_payments')), ('Expenses', url_for('module_list', key='expenses')),
             ('Payroll', url_for('payroll_page')), ('Fee Structure', url_for('module_list', key='fee_structures')),
             ('Income Report', url_for('report_view', key='income')),
             ('Expense Report', url_for('report_view', key='expenses'))]
    return render_template('portal_simple.html', title='Accountant Portal', cards=cards, links=links)


@app.route('/portal/librarian')
@roles_required('librarian')
def portal_librarian():
    cards = [
        ('Book Titles', scalar("SELECT COUNT(*) FROM books")),
        ('Copies Available', scalar("SELECT COALESCE(SUM(available),0) FROM books")),
        ('Books Issued', scalar("SELECT COUNT(*) FROM book_loans WHERE status='Issued'")),
        ('Overdue', scalar("SELECT COUNT(*) FROM book_loans WHERE status='Issued' AND due_date < CURDATE()")),
        ('Fines Collected', 'KES {:,.2f}'.format(float(scalar("SELECT COALESCE(SUM(fine),0) FROM book_loans WHERE fine_paid=1")))),
    ]
    links = [('Borrow & Return', url_for('library_loans')), ('Book Catalog', url_for('module_list', key='books')),
             ('Add Book', url_for('module_add', key='books')), ('Library Reports', url_for('library_reports'))]
    return render_template('portal_simple.html', title='Librarian Portal', cards=cards, links=links)


# ----------------------------------------------------------------------------
# SHARED HELPERS
# ----------------------------------------------------------------------------
def class_students(class_id):
    if not class_id:
        return []
    return query("SELECT * FROM students WHERE class_id=%s AND status='Active' "
                 "ORDER BY first_name, last_name", (class_id,))


def all_classes():
    return query("SELECT * FROM classes ORDER BY name")


def attendance_percentage(student_id):
    total = scalar("SELECT COUNT(*) FROM student_attendance WHERE student_id=%s", (student_id,))
    if not total:
        return None
    ok = scalar("SELECT COUNT(*) FROM student_attendance WHERE student_id=%s AND status IN ('Present','Late')",
                (student_id,))
    return round(ok * 100.0 / total, 1)


def student_fee_summary(student_id):
    """Billed, paid and balance for one student (fee structure + hostel + transport)."""
    student = query("SELECT * FROM students WHERE id=%s", (student_id,), one=True)
    structure = scalar("SELECT COALESCE(SUM(amount),0) FROM fee_structures WHERE class_id=%s OR class_id IS NULL",
                       (student['class_id'],)) if student else 0
    hostel = scalar("SELECT COALESCE(SUM(amount),0) FROM hostel_fees WHERE student_id=%s", (student_id,))
    transport = scalar("SELECT COALESCE(SUM(amount),0) FROM transport_fees WHERE student_id=%s", (student_id,))
    paid = scalar("SELECT COALESCE(SUM(amount),0) FROM fee_payments WHERE student_id=%s", (student_id,))
    billed = to_decimal(structure) + to_decimal(hostel) + to_decimal(transport)
    return {'structure': structure, 'hostel': hostel, 'transport': transport,
            'billed': billed, 'paid': paid, 'balance': billed - to_decimal(paid)}


# ----------------------------------------------------------------------------
# 2. STUDENT MANAGEMENT - promotion, demotion, transfer, graduation, ID card
# ----------------------------------------------------------------------------
@app.route('/students/movements', methods=['GET', 'POST'])
@roles_required()
def student_movements():
    from_class = to_int(request.values.get('from_class'))
    if request.method == 'POST':
        action = request.form.get('action')
        ids = [to_int(i) for i in request.form.getlist('student_ids') if to_int(i)]
        to_class = to_int(request.form.get('to_class'))
        note = request.form.get('note', '').strip()
        school_to = request.form.get('school_to', '').strip()
        if not ids:
            flash('Select at least one student.', 'warning')
            return redirect(url_for('student_movements', from_class=from_class))
        if action in ('promote', 'demote') and not to_class:
            flash('Choose the destination class.', 'warning')
            return redirect(url_for('student_movements', from_class=from_class))
        for sid in ids:
            student = query("SELECT * FROM students WHERE id=%s", (sid,), one=True)
            if not student:
                continue
            if action in ('promote', 'demote'):
                execute("UPDATE students SET class_id=%s, stream_id=NULL WHERE id=%s", (to_class, sid))
                execute("INSERT INTO promotions (student_id, from_class_id, to_class_id, action, action_date, note, done_by) "
                        "VALUES (%s,%s,%s,%s,CURDATE(),%s,%s)",
                        (sid, student['class_id'], to_class, 'Promotion' if action == 'promote' else 'Demotion',
                         note, session['user_id']))
            elif action == 'transfer':
                execute("UPDATE students SET status='Transferred' WHERE id=%s", (sid,))
                execute("INSERT INTO promotions (student_id, from_class_id, action, school_to, action_date, note, done_by) "
                        "VALUES (%s,%s,'Transfer',%s,CURDATE(),%s,%s)",
                        (sid, student['class_id'], school_to, note, session['user_id']))
                execute("INSERT INTO certificates (ref_no, student_id, cert_type, issue_date, details) "
                        "VALUES (%s,%s,'Transfer Letter',CURDATE(),%s)",
                        (generate_code('CRT', 'certificates', 'ref_no'), sid,
                         'Transferred to %s. %s' % (school_to or 'another school', note)))
            elif action == 'graduate':
                execute("UPDATE students SET status='Graduated' WHERE id=%s", (sid,))
                execute("INSERT INTO graduations (student_id, class_id, graduation_year, certificate_no, remarks) "
                        "VALUES (%s,%s,%s,%s,%s)",
                        (sid, student['class_id'], date.today().year,
                         generate_code('GRD', 'graduations', 'certificate_no'), note))
                execute("INSERT INTO promotions (student_id, from_class_id, action, action_date, note, done_by) "
                        "VALUES (%s,%s,'Graduation',CURDATE(),%s,%s)",
                        (sid, student['class_id'], note, session['user_id']))
        log_action('student_movement', '%s x%d' % (action, len(ids)))
        flash('%d student(s) processed: %s.' % (len(ids), action), 'success')
        return redirect(url_for('student_movements', from_class=from_class))
    history = query(
        "SELECT p.*, CONCAT(s.first_name,' ',s.last_name) AS student, c1.name AS from_name, c2.name AS to_name "
        "FROM promotions p JOIN students s ON s.id=p.student_id "
        "LEFT JOIN classes c1 ON c1.id=p.from_class_id LEFT JOIN classes c2 ON c2.id=p.to_class_id "
        "ORDER BY p.id DESC LIMIT 20")
    return render_template('movements.html', classes=all_classes(), from_class=from_class,
                           students=class_students(from_class), history=history)


@app.route('/students/<int:sid>/id-card')
@roles_required('teacher')
def student_id_card(sid):
    student = query("SELECT s.*, c.name AS class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id "
                    "WHERE s.id=%s", (sid,), one=True) or abort(404)
    return render_template('id_card.html', student=student)


# ----------------------------------------------------------------------------
# 6. ATTENDANCE MANAGEMENT
# ----------------------------------------------------------------------------
@app.route('/attendance/students', methods=['GET', 'POST'])
@roles_required('teacher')
def student_attendance_page():
    class_id = to_int(request.values.get('class_id'))
    att_date = request.values.get('att_date') or date.today().isoformat()
    students = class_students(class_id)
    if request.method == 'POST' and students:
        count = 0
        for s in students:
            status = request.form.get('status_%d' % s['id'], 'Present')
            remark = request.form.get('remark_%d' % s['id'], '').strip()
            previous = query("SELECT status FROM student_attendance WHERE student_id=%s AND att_date=%s",
                             (s['id'], att_date), one=True)
            execute("INSERT INTO student_attendance (student_id, att_date, status, remarks, marked_by) "
                    "VALUES (%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE status=VALUES(status), "
                    "remarks=VALUES(remarks), marked_by=VALUES(marked_by)",
                    (s['id'], att_date, status, remark, session['user_id']))
            count += 1
            if status == 'Absent' and not (previous and previous['status'] == 'Absent') and s['parent_id']:
                parent = query("SELECT * FROM parents WHERE id=%s", (s['parent_id'],), one=True)
                if parent:
                    notify(parent['full_name'], parent['phone'], parent['email'], 'Absence notification',
                           '%s %s was marked absent on %s.' % (s['first_name'], s['last_name'], att_date))
        log_action('attendance_marked', 'class %s on %s' % (class_id, att_date))
        flash('Attendance saved for %d students. Parents of absentees were notified.' % count, 'success')
        return redirect(url_for('student_attendance_page', class_id=class_id, att_date=att_date))
    existing = {r['student_id']: r for r in query(
        "SELECT * FROM student_attendance WHERE att_date=%s AND student_id IN (SELECT id FROM students WHERE class_id=%s)",
        (att_date, class_id))} if class_id else {}
    return render_template('attendance_mark.html', classes=all_classes(), class_id=class_id,
                           att_date=att_date, students=students, existing=existing)


@app.route('/attendance/teachers', methods=['GET', 'POST'])
@roles_required('teacher')
def teacher_attendance_page():
    att_date = request.values.get('att_date') or date.today().isoformat()
    teachers = query("SELECT * FROM teachers WHERE status='Active' ORDER BY first_name")
    if request.method == 'POST':
        for t in teachers:
            execute("INSERT INTO teacher_attendance (teacher_id, att_date, status, time_in, remarks, marked_by) "
                    "VALUES (%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE status=VALUES(status), "
                    "time_in=VALUES(time_in), remarks=VALUES(remarks), marked_by=VALUES(marked_by)",
                    (t['id'], att_date, request.form.get('status_%d' % t['id'], 'Present'),
                     request.form.get('time_%d' % t['id']) or None,
                     request.form.get('remark_%d' % t['id'], '').strip(), session['user_id']))
        log_action('teacher_attendance', att_date)
        flash('Teacher attendance saved.', 'success')
        return redirect(url_for('teacher_attendance_page', att_date=att_date))
    existing = {r['teacher_id']: r for r in query("SELECT * FROM teacher_attendance WHERE att_date=%s", (att_date,))}
    return render_template('teacher_attendance.html', teachers=teachers, att_date=att_date, existing=existing)


def period_range(period, ref):
    """Return start/end dates for a daily, weekly or monthly report."""
    try:
        d = datetime.strptime(ref, '%Y-%m-%d').date()
    except Exception:
        d = date.today()
    if period == 'weekly':
        start = d - timedelta(days=d.weekday())
        return start, start + timedelta(days=6)
    if period == 'monthly':
        start = d.replace(day=1)
        nxt = (start + timedelta(days=32)).replace(day=1)
        return start, nxt - timedelta(days=1)
    return d, d


@app.route('/attendance/report')
@roles_required('teacher')
def attendance_report():
    kind = request.args.get('kind', 'student')
    period = request.args.get('period', 'daily')
    ref = request.args.get('ref') or date.today().isoformat()
    class_id = to_int(request.args.get('class_id'))
    start, end = period_range(period, ref)
    if kind == 'teacher':
        rows = query(
            "SELECT CONCAT(t.first_name,' ',t.last_name) AS name, COUNT(a.id) AS days_recorded, "
            "SUM(a.status='Present') AS present, SUM(a.status='Absent') AS absent, SUM(a.status='Late') AS late, "
            "SUM(a.status='Excused') AS excused FROM teachers t LEFT JOIN teacher_attendance a "
            "ON a.teacher_id=t.id AND a.att_date BETWEEN %s AND %s GROUP BY t.id ORDER BY name", (start, end))
    else:
        sql = ("SELECT CONCAT(s.first_name,' ',s.last_name) AS name, s.admission_no, c.name AS class_name, "
               "COUNT(a.id) AS days_recorded, SUM(a.status='Present') AS present, SUM(a.status='Absent') AS absent, "
               "SUM(a.status='Late') AS late, SUM(a.status='Excused') AS excused FROM students s "
               "LEFT JOIN classes c ON c.id=s.class_id LEFT JOIN student_attendance a "
               "ON a.student_id=s.id AND a.att_date BETWEEN %s AND %s WHERE s.status='Active' ")
        args = [start, end]
        if class_id:
            sql += "AND s.class_id=%s "
            args.append(class_id)
        rows = query(sql + "GROUP BY s.id ORDER BY c.name, name", args)
    for r in rows:
        total = r['days_recorded'] or 0
        good = (r['present'] or 0) + (r['late'] or 0)
        r['percentage'] = round(good * 100.0 / total, 1) if total else '-'
    headers = list(rows[0].keys()) if rows else []
    if request.args.get('format') in ('csv', 'pdf'):
        return table_response('%s %s attendance report' % (period.title(), kind), headers,
                              [[r[h] for h in headers] for r in rows], request.args.get('format'),
                              '%s to %s' % (start, end))
    return render_template('attendance_report.html', rows=rows, headers=headers, kind=kind, period=period,
                           ref=ref, class_id=class_id, classes=all_classes(), start=start, end=end)


# ----------------------------------------------------------------------------
# 4. ACADEMIC - timetable generation and viewing
# ----------------------------------------------------------------------------
def generate_timetable(class_id, periods_per_day, clear=True):
    allocations = query("SELECT * FROM subject_allocations WHERE class_id=%s", (class_id,))
    if not allocations:
        return 0, 0
    periods_per_day = max(1, min(periods_per_day, len(PERIOD_TIMES)))
    if clear:
        execute("DELETE FROM timetable_entries WHERE class_id=%s", (class_id,))
    busy = {(r['teacher_id'], r['day_of_week'], r['period_no']) for r in query(
        "SELECT teacher_id, day_of_week, period_no FROM timetable_entries WHERE teacher_id IS NOT NULL")}
    remaining = {a['id']: a['lessons_per_week'] or 1 for a in allocations}
    lessons = []
    while any(v > 0 for v in remaining.values()):
        for a in allocations:
            if remaining[a['id']] > 0:
                lessons.append(a)
                remaining[a['id']] -= 1
    free = [(day, p) for p in range(1, periods_per_day + 1) for day in DAYS]
    subject_days, placed, skipped = set(), 0, 0
    for lesson in lessons:
        choice = None
        for day, p in free:
            if (lesson['teacher_id'], day, p) in busy or (lesson['subject_id'], day) in subject_days:
                continue
            choice = (day, p)
            break
        if choice is None:
            for day, p in free:
                if (lesson['teacher_id'], day, p) not in busy:
                    choice = (day, p)
                    break
        if choice is None:
            skipped += 1
            continue
        free.remove(choice)
        day, p = choice
        start, end = PERIOD_TIMES[p - 1]
        execute("INSERT INTO timetable_entries (class_id, day_of_week, period_no, subject_id, teacher_id, "
                "start_time, end_time) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (class_id, day, p, lesson['subject_id'], lesson['teacher_id'], start, end))
        busy.add((lesson['teacher_id'], day, p))
        subject_days.add((lesson['subject_id'], day))
        placed += 1
    return placed, skipped


@app.route('/timetable/generate', methods=['GET', 'POST'])
@roles_required()
def timetable_generate():
    if request.method == 'POST':
        class_id = to_int(request.form.get('class_id'))
        periods = to_int(request.form.get('periods'), 6)
        if not class_id:
            flash('Select a class.', 'warning')
        else:
            placed, skipped = generate_timetable(class_id, periods, bool(request.form.get('clear')))
            if not placed and not skipped:
                flash('Add subject allocations for this class first (Teachers > Subject Allocation).', 'warning')
            else:
                log_action('timetable_generated', 'class %s' % class_id)
                flash('Timetable generated: %d lessons placed, %d could not fit.' % (placed, skipped), 'success')
                return redirect(url_for('timetable_view', class_id=class_id))
    return render_template('timetable_generate.html', classes=all_classes(), max_periods=len(PERIOD_TIMES))


@app.route('/timetable')
@login_required
def timetable_view():
    class_id = to_int(request.args.get('class_id'))
    teacher_id = to_int(request.args.get('teacher_id'))
    scope = class_scope()
    if scope and (not class_id or class_id not in scope):
        class_id = scope[0] or None
    if session['role'] == 'teacher' and not class_id and not teacher_id:
        mine = my_teacher_row()
        teacher_id = mine['id'] if mine else None
    sql = ("SELECT t.*, s.name AS subject_name, c.name AS class_name, "
           "CONCAT(tc.first_name,' ',tc.last_name) AS teacher_name FROM timetable_entries t "
           "JOIN subjects s ON s.id=t.subject_id JOIN classes c ON c.id=t.class_id "
           "LEFT JOIN teachers tc ON tc.id=t.teacher_id WHERE ")
    entries = []
    if class_id:
        entries = query(sql + "t.class_id=%s", (class_id,))
    elif teacher_id:
        entries = query(sql + "t.teacher_id=%s", (teacher_id,))
    grid = {}
    for e in entries:
        grid.setdefault(e['period_no'], {})[e['day_of_week']] = e
    periods = sorted(grid.keys())
    return render_template('timetable.html', grid=grid, periods=periods, days=DAYS, class_id=class_id,
                           teacher_id=teacher_id, classes=all_classes() if not scope else [],
                           teachers=query("SELECT id, first_name, last_name FROM teachers ORDER BY first_name"),
                           times=PERIOD_TIMES, restricted=scope is not None)


# ----------------------------------------------------------------------------
# 5. EXAMINATIONS & RESULTS
# ----------------------------------------------------------------------------
def grading_scale():
    if not hasattr(g, 'grading'):
        g.grading = query("SELECT * FROM grading_scale ORDER BY min_score DESC")
    return g.grading


def grade_for(percent):
    """Automatic grading from the configurable grading scale."""
    value = round(float(percent or 0))
    for row in grading_scale():
        if row['min_score'] <= value <= row['max_score']:
            return row['grade'], row['remark'], row['points']
    return '-', '', 0


@app.route('/exams/marks', methods=['GET', 'POST'])
@roles_required('teacher')
def marks_entry():
    exam_id = to_int(request.values.get('exam_id'))
    class_id = to_int(request.values.get('class_id'))
    subject_id = to_int(request.values.get('subject_id'))
    exam = query("SELECT * FROM exams WHERE id=%s", (exam_id,), one=True) if exam_id else None
    students = class_students(class_id)
    if request.method == 'POST' and exam and subject_id and students:
        saved, bad = 0, 0
        for s in students:
            raw = request.form.get('score_%d' % s['id'], '').strip()
            if raw == '':
                continue
            try:
                score = Decimal(raw)
            except Exception:
                bad += 1
                continue
            if score < 0 or score > exam['max_score']:
                bad += 1
                continue
            execute("INSERT INTO marks (exam_id, student_id, subject_id, score, entered_by) VALUES (%s,%s,%s,%s,%s) "
                    "ON DUPLICATE KEY UPDATE score=VALUES(score), entered_by=VALUES(entered_by)",
                    (exam_id, s['id'], subject_id, score, session['user_id']))
            saved += 1
        log_action('marks_entered', 'exam %s subject %s class %s' % (exam_id, subject_id, class_id))
        flash('%d marks saved.%s' % (saved, ' %d invalid entries ignored.' % bad if bad else ''),
              'success' if not bad else 'warning')
        return redirect(url_for('marks_entry', exam_id=exam_id, class_id=class_id, subject_id=subject_id))
    existing = {}
    if exam and subject_id:
        existing = {r['student_id']: r['score'] for r in query(
            "SELECT student_id, score FROM marks WHERE exam_id=%s AND subject_id=%s", (exam_id, subject_id))}
    return render_template('marks_entry.html', exams=query("SELECT * FROM exams ORDER BY id DESC"),
                           classes=all_classes(), subjects=query("SELECT * FROM subjects ORDER BY name"),
                           exam=exam, exam_id=exam_id, class_id=class_id, subject_id=subject_id,
                           students=students, existing=existing)


def compute_results(exam_id, class_id=None):
    """Totals, averages, automatic grades and class positions for an exam."""
    exam = query("SELECT * FROM exams WHERE id=%s", (exam_id,), one=True)
    if not exam:
        return None, [], []
    sql = ("SELECT m.student_id, m.subject_id, m.score, sb.name AS subject_name, s.admission_no, "
           "CONCAT(s.first_name,' ',s.last_name) AS name, s.class_id FROM marks m "
           "JOIN students s ON s.id=m.student_id JOIN subjects sb ON sb.id=m.subject_id WHERE m.exam_id=%s")
    args = [exam_id]
    if class_id:
        sql += " AND s.class_id=%s"
        args.append(class_id)
    rows = query(sql + " ORDER BY sb.name", args)
    students, subject_names = {}, []
    for r in rows:
        if r['subject_name'] not in subject_names:
            subject_names.append(r['subject_name'])
        entry = students.setdefault(r['student_id'], {
            'student_id': r['student_id'], 'name': r['name'], 'admission_no': r['admission_no'],
            'total': Decimal('0'), 'count': 0, 'subjects': {}})
        pct = float(r['score']) * 100.0 / exam['max_score']
        entry['subjects'][r['subject_name']] = (r['score'], grade_for(pct)[0])
        entry['total'] += r['score']
        entry['count'] += 1
    results = list(students.values())
    for r in results:
        r['average'] = round(float(r['total']) / (r['count'] * exam['max_score']) * 100.0, 1) if r['count'] else 0
        r['grade'], r['remark'], r['points'] = grade_for(r['average'])
    results.sort(key=lambda r: r['total'], reverse=True)
    last_total, last_rank = None, 0
    for i, r in enumerate(results, 1):
        if r['total'] != last_total:
            last_rank, last_total = i, r['total']
        r['rank'] = last_rank
    return exam, results, subject_names


@app.route('/exams/results')
@roles_required('teacher')
def results_page():
    exam_id = to_int(request.args.get('exam_id'))
    class_id = to_int(request.args.get('class_id'))
    exam, results, subjects = compute_results(exam_id, class_id) if exam_id else (None, [], [])
    if request.args.get('format') in ('csv', 'pdf') and exam:
        headers = ['Position', 'Admission No', 'Student'] + subjects + ['Total', 'Average %', 'Grade']
        rows = [[r['rank'], r['admission_no'], r['name']] +
                [r['subjects'].get(s, ('-', ''))[0] for s in subjects] +
                [r['total'], r['average'], r['grade']] for r in results]
        return table_response('Results - %s' % exam['name'], headers, rows, request.args.get('format'))
    return render_template('results.html', exams=query("SELECT * FROM exams ORDER BY id DESC"),
                           classes=all_classes(), exam=exam, exam_id=exam_id, class_id=class_id,
                           results=results, subjects=subjects)


@app.route('/exams/analysis')
@roles_required('teacher')
def results_analysis():
    exam_id = to_int(request.args.get('exam_id'))
    class_id = to_int(request.args.get('class_id'))
    exam, results, subjects = compute_results(exam_id, class_id) if exam_id else (None, [], [])
    subject_stats, distribution = [], {}
    if exam and results:
        pass_mark = scalar("SELECT pass_mark FROM school_profile LIMIT 1", default=40)
        for name in subjects:
            scores = [float(r['subjects'][name][0]) for r in results if name in r['subjects']]
            pcts = [s * 100.0 / exam['max_score'] for s in scores]
            subject_stats.append({
                'subject': name, 'entries': len(scores), 'mean': round(sum(pcts) / len(pcts), 1),
                'highest': max(scores), 'lowest': min(scores),
                'pass_rate': round(sum(1 for p in pcts if p >= pass_mark) * 100.0 / len(pcts), 1)})
        for r in results:
            distribution[r['grade']] = distribution.get(r['grade'], 0) + 1
    return render_template('analysis.html', exams=query("SELECT * FROM exams ORDER BY id DESC"),
                           classes=all_classes(), exam=exam, exam_id=exam_id, class_id=class_id,
                           stats=subject_stats, distribution=distribution, top=results[:5],
                           class_mean=round(sum(r['average'] for r in results) / len(results), 1) if results else 0)


@app.route('/exams/report-cards')
@roles_required('teacher')
def report_cards():
    exam_id = to_int(request.args.get('exam_id'))
    class_id = to_int(request.args.get('class_id'))
    exam, results, subjects = compute_results(exam_id, class_id) if exam_id and class_id else (None, [], [])
    return render_template('report_cards.html', exams=query("SELECT * FROM exams ORDER BY id DESC"),
                           classes=all_classes(), exam=exam, exam_id=exam_id, class_id=class_id, results=results)


def report_card_data(student_id, exam_id):
    student = query("SELECT s.*, c.name AS class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id "
                    "WHERE s.id=%s", (student_id,), one=True)
    if not student:
        return None
    exam, results, subjects = compute_results(exam_id, student['class_id'])
    mine = next((r for r in results if r['student_id'] == student_id), None)
    if not exam or not mine:
        return {'student': student, 'exam': exam, 'rows': [], 'summary': None, 'class_size': len(results)}
    rows = []
    for name in subjects:
        if name in mine['subjects']:
            score = mine['subjects'][name][0]
            pct = float(score) * 100.0 / exam['max_score']
            grade, remark, points = grade_for(pct)
            rows.append({'subject': name, 'score': score, 'percent': round(pct, 1), 'grade': grade, 'remark': remark})
    return {'student': student, 'exam': exam, 'rows': rows, 'summary': mine, 'class_size': len(results)}


@app.route('/exams/report-card/<int:sid>/<int:eid>')
@login_required
def report_card(sid, eid):
    if not can_access_student(sid):
        abort(403)
    data = report_card_data(sid, eid) or abort(404)
    if request.args.get('format') == 'pdf':
        s, ex, summ = data['student'], data['exam'], data['summary']
        blocks = [('kv', [('Student', '%s %s' % (s['first_name'], s['last_name'])),
                          ('Admission No', s['admission_no']), ('Class', s['class_name']),
                          ('Exam', ex['name'] if ex else '')])]
        blocks.append(('table', ['Subject', 'Score', '%', 'Grade', 'Remark'],
                       [[r['subject'], r['score'], r['percent'], r['grade'], r['remark']] for r in data['rows']]))
        if summ:
            blocks.append(('kv', [('Total', summ['total']), ('Average', '%s%%' % summ['average']),
                                  ('Overall Grade', summ['grade']),
                                  ('Position', '%s of %s' % (summ['rank'], data['class_size']))]))
        return pdf_document('Report Card', blocks, 'report_card_%s' % s['admission_no'])
    return render_template('report_card.html', **data)


@app.route('/exams/transcript/<int:sid>')
@login_required
def transcript(sid):
    if not can_access_student(sid):
        abort(403)
    student = query("SELECT s.*, c.name AS class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id "
                    "WHERE s.id=%s", (sid,), one=True) or abort(404)
    exam_ids = query("SELECT DISTINCT e.id FROM marks m JOIN exams e ON e.id=m.exam_id "
                     "WHERE m.student_id=%s ORDER BY e.id", (sid,))
    cards = [report_card_data(sid, e['id']) for e in exam_ids]
    if request.args.get('format') == 'pdf':
        blocks = [('kv', [('Student', '%s %s' % (student['first_name'], student['last_name'])),
                          ('Admission No', student['admission_no']), ('Class', student['class_name'])])]
        for card in cards:
            blocks.append(('para', 'Exam: %s' % card['exam']['name']))
            blocks.append(('table', ['Subject', 'Score', '%', 'Grade'],
                           [[r['subject'], r['score'], r['percent'], r['grade']] for r in card['rows']]))
            if card['summary']:
                blocks.append(('para', 'Average %s%% | Grade %s | Position %s of %s' % (
                    card['summary']['average'], card['summary']['grade'], card['summary']['rank'], card['class_size'])))
        return pdf_document('Academic Transcript', blocks, 'transcript_%s' % student['admission_no'])
    return render_template('transcript.html', student=student, cards=cards)


# ----------------------------------------------------------------------------
# 7. FEES & FINANCE - payments, receipts, balances
# ----------------------------------------------------------------------------
def next_receipt_no():
    stamp = date.today().strftime('%Y%m%d')
    n = scalar("SELECT COUNT(*) FROM fee_payments") + 1
    while True:
        code = 'RCT-%s-%04d' % (stamp, n)
        if not scalar("SELECT COUNT(*) FROM fee_payments WHERE receipt_no=%s", (code,)):
            return code
        n += 1


@app.route('/fees/collect', methods=['GET', 'POST'])
@roles_required('accountant')
def fees_collect():
    q = request.args.get('q', '').strip()
    sid = to_int(request.values.get('student_id'))
    matches = []
    if q:
        matches = query("SELECT s.*, c.name AS class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id "
                        "WHERE s.status='Active' AND (s.admission_no LIKE %s OR s.first_name LIKE %s OR s.last_name LIKE %s) "
                        "LIMIT 15", ['%' + q + '%'] * 3)
    if request.method == 'POST':
        amount = to_decimal(request.form.get('amount'))
        student = query("SELECT * FROM students WHERE id=%s", (sid,), one=True)
        if not student or amount <= 0:
            flash('Choose a student and enter a valid amount.', 'danger')
        else:
            receipt_no = next_receipt_no()
            pid = execute(
                "INSERT INTO fee_payments (receipt_no, student_id, amount, method, reference, paid_on, note, recorded_by) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                (receipt_no, sid, amount, request.form.get('method', 'Cash'), request.form.get('reference'),
                 request.form.get('paid_on') or date.today().isoformat(), request.form.get('note'), session['user_id']))
            balance = student_fee_summary(sid)['balance']
            if student['parent_id']:
                parent = query("SELECT * FROM parents WHERE id=%s", (student['parent_id'],), one=True)
                if parent:
                    notify(parent['full_name'], parent['phone'], parent['email'], 'Fee payment received',
                           'Received KES %s for %s %s. Receipt %s. Balance: KES %s.' % (
                               amount, student['first_name'], student['last_name'], receipt_no, balance))
            log_action('fee_payment', '%s KES %s' % (receipt_no, amount))
            flash('Payment recorded. Receipt %s generated.' % receipt_no, 'success')
            return redirect(url_for('fee_receipt', pid=pid))
    student, summary = None, None
    if sid:
        student = query("SELECT s.*, c.name AS class_name FROM students s LEFT JOIN classes c ON c.id=s.class_id "
                        "WHERE s.id=%s", (sid,), one=True)
        summary = student_fee_summary(sid) if student else None
    return render_template('fees_collect.html', q=q, matches=matches, student=student, summary=summary,
                           today=date.today().isoformat())


@app.route('/fees/payments')
@roles_required('accountant')
def fees_payments():
    q = request.args.get('q', '').strip()
    sql = ("SELECT p.*, CONCAT(s.first_name,' ',s.last_name) AS student, s.admission_no FROM fee_payments p "
           "JOIN students s ON s.id=p.student_id")
    args = []
    if q:
        sql += " WHERE s.admission_no LIKE %s OR s.first_name LIKE %s OR s.last_name LIKE %s OR p.receipt_no LIKE %s"
        args = ['%' + q + '%'] * 4
    payments = query(sql + " ORDER BY p.id DESC LIMIT 200", args)
    if request.args.get('format') in ('csv', 'pdf'):
        return table_response('Fee payments', ['Receipt', 'Admission No', 'Student', 'Amount', 'Method', 'Date'],
                              [[p['receipt_no'], p['admission_no'], p['student'], p['amount'], p['method'], p['paid_on']]
                               for p in payments], request.args.get('format'))
    return render_template('fees_payments.html', payments=payments, q=q)


@app.route('/fees/receipt/<int:pid>')
@login_required
def fee_receipt(pid):
    payment = query("SELECT p.*, CONCAT(s.first_name,' ',s.last_name) AS student, s.admission_no, s.id AS sid, "
                    "c.name AS class_name FROM fee_payments p JOIN students s ON s.id=p.student_id "
                    "LEFT JOIN classes c ON c.id=s.class_id WHERE p.id=%s", (pid,), one=True) or abort(404)
    if not can_access_student(payment['sid']):
        abort(403)
    summary = student_fee_summary(payment['sid'])
    if request.args.get('format') == 'pdf':
        blocks = [('kv', [('Receipt No', payment['receipt_no']), ('Date', payment['paid_on']),
                          ('Student', payment['student']), ('Admission No', payment['admission_no']),
                          ('Class', payment['class_name']), ('Payment Method', payment['method']),
                          ('Reference', payment['reference'] or '-'), ('Amount Paid', 'KES {:,.2f}'.format(payment['amount'])),
                          ('Balance', 'KES {:,.2f}'.format(summary['balance']))])]
        return pdf_document('Fee Receipt', blocks, payment['receipt_no'])
    return render_template('receipt.html', payment=payment, summary=summary)


@app.route('/fees/balances')
@roles_required('accountant')
def fees_balances():
    class_id = to_int(request.args.get('class_id'))
    owing_only = request.args.get('owing') == '1'
    sql = ("SELECT s.id, s.admission_no, CONCAT(s.first_name,' ',s.last_name) AS name, c.name AS class_name, "
           "(SELECT COALESCE(SUM(f.amount),0) FROM fee_structures f WHERE f.class_id=s.class_id OR f.class_id IS NULL) "
           "+ (SELECT COALESCE(SUM(h.amount),0) FROM hostel_fees h WHERE h.student_id=s.id) "
           "+ (SELECT COALESCE(SUM(t.amount),0) FROM transport_fees t WHERE t.student_id=s.id) AS billed, "
           "(SELECT COALESCE(SUM(p.amount),0) FROM fee_payments p WHERE p.student_id=s.id) AS paid "
           "FROM students s LEFT JOIN classes c ON c.id=s.class_id WHERE s.status='Active'")
    args = []
    if class_id:
        sql += " AND s.class_id=%s"
        args.append(class_id)
    rows = query(sql + " ORDER BY c.name, s.first_name", args)
    for r in rows:
        r['balance'] = to_decimal(r['billed']) - to_decimal(r['paid'])
    if owing_only:
        rows = [r for r in rows if r['balance'] > 0]
    totals = {'billed': sum(to_decimal(r['billed']) for r in rows), 'paid': sum(to_decimal(r['paid']) for r in rows),
              'balance': sum(r['balance'] for r in rows)}
    if request.args.get('format') in ('csv', 'pdf'):
        return table_response('Fee balances', ['Admission No', 'Student', 'Class', 'Billed', 'Paid', 'Balance'],
                              [[r['admission_no'], r['name'], r['class_name'], r['billed'], r['paid'], r['balance']]
                               for r in rows], request.args.get('format'))
    return render_template('fees_balances.html', rows=rows, totals=totals, classes=all_classes(),
                           class_id=class_id, owing_only=owing_only)


@app.route('/fees/reminders', methods=['POST'])
@roles_required('accountant')
def fee_reminders():
    """Send a balance reminder to every parent whose child owes fees."""
    sent = 0
    for s in query("SELECT s.id, s.first_name, s.last_name, s.parent_id FROM students s "
                   "WHERE s.status='Active' AND s.parent_id IS NOT NULL"):
        balance = student_fee_summary(s['id'])['balance']
        if balance > 0:
            parent = query("SELECT * FROM parents WHERE id=%s", (s['parent_id'],), one=True)
            if parent:
                notify(parent['full_name'], parent['phone'], parent['email'], 'Fee balance reminder',
                       'Dear %s, %s %s has an outstanding fee balance of KES %s.' % (
                           parent['full_name'], s['first_name'], s['last_name'], balance))
                sent += 1
    log_action('fee_reminders', sent)
    flash('%d reminders queued.' % sent, 'success')
    return redirect(url_for('fees_balances', owing=1))


# ----------------------------------------------------------------------------
# 8. LIBRARY - borrowing, returns, fines, reports
# ----------------------------------------------------------------------------
@app.route('/library/loans', methods=['GET', 'POST'])
@roles_required('librarian')
def library_loans():
    profile = query("SELECT * FROM school_profile LIMIT 1", one=True)
    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'issue':
            book = query("SELECT * FROM books WHERE id=%s", (to_int(request.form.get('book_id')),), one=True)
            btype = request.form.get('borrower_type', 'Student')
            bid = to_int(request.form.get('student_id' if btype == 'Student' else 'teacher_id'))
            if not book or not bid:
                flash('Select a book and a borrower.', 'danger')
            elif (book['available'] or 0) < 1:
                flash('No copies of "%s" are available.' % book['title'], 'warning')
            else:
                if btype == 'Student':
                    who = query("SELECT CONCAT(first_name,' ',last_name) AS n FROM students WHERE id=%s", (bid,), one=True)
                else:
                    who = query("SELECT CONCAT(first_name,' ',last_name) AS n FROM teachers WHERE id=%s", (bid,), one=True)
                days = to_int(request.form.get('days'), profile['loan_days'] or 14)
                execute("INSERT INTO book_loans (book_id, borrower_type, borrower_id, borrower_name, issue_date, due_date, issued_by) "
                        "VALUES (%s,%s,%s,%s,CURDATE(),DATE_ADD(CURDATE(), INTERVAL %s DAY),%s)",
                        (book['id'], btype, bid, who['n'] if who else '', days, session['user_id']))
                execute("UPDATE books SET available = available - 1 WHERE id=%s", (book['id'],))
                log_action('book_issued', book['title'])
                flash('Book issued. Due in %d days.' % days, 'success')
        elif action == 'return':
            loan = query("SELECT * FROM book_loans WHERE id=%s AND status='Issued'",
                         (to_int(request.form.get('loan_id')),), one=True)
            if loan:
                late = max((date.today() - loan['due_date']).days, 0)
                fine = Decimal(late) * to_decimal(profile['fine_per_day'])
                execute("UPDATE book_loans SET status='Returned', return_date=CURDATE(), fine=%s WHERE id=%s",
                        (fine, loan['id']))
                execute("UPDATE books SET available = available + 1 WHERE id=%s", (loan['book_id'],))
                log_action('book_returned', loan['id'])
                flash('Book returned.%s' % (' Fine: KES %s for %d late day(s).' % (fine, late) if fine else ''),
                      'success' if not fine else 'warning')
        elif action == 'pay_fine':
            execute("UPDATE book_loans SET fine_paid=1 WHERE id=%s", (to_int(request.form.get('loan_id')),))
            flash('Fine marked as paid.', 'success')
        return redirect(url_for('library_loans'))
    status = request.args.get('status', 'Issued')
    loans = query("SELECT l.*, b.title FROM book_loans l JOIN books b ON b.id=l.book_id "
                  "WHERE l.status=%s ORDER BY l.due_date", (status,))
    for l in loans:
        l['late_days'] = max((date.today() - l['due_date']).days, 0) if l['status'] == 'Issued' else 0
        l['fine_now'] = Decimal(l['late_days']) * to_decimal(profile['fine_per_day']) if l['status'] == 'Issued' else l['fine']
    return render_template('library.html', loans=loans, status=status, profile=profile,
                           books=query("SELECT * FROM books WHERE available > 0 ORDER BY title"),
                           students=query("SELECT id, first_name, last_name, admission_no FROM students "
                                          "WHERE status='Active' ORDER BY first_name LIMIT 2000"),
                           teachers=query("SELECT id, first_name, last_name FROM teachers ORDER BY first_name"))


@app.route('/library/reports')
@roles_required('librarian')
def library_reports():
    sections = [
        ('Overdue Books', ['Title', 'Borrower', 'Due Date', 'Days Late'],
         [[r['title'], r['borrower_name'], r['due_date'], r['late']] for r in query(
             "SELECT b.title, l.borrower_name, l.due_date, DATEDIFF(CURDATE(), l.due_date) AS late FROM book_loans l "
             "JOIN books b ON b.id=l.book_id WHERE l.status='Issued' AND l.due_date < CURDATE() ORDER BY late DESC")]),
        ('Most Borrowed Books', ['Title', 'Times Borrowed'],
         [[r['title'], r['n']] for r in query(
             "SELECT b.title, COUNT(*) AS n FROM book_loans l JOIN books b ON b.id=l.book_id "
             "GROUP BY b.id ORDER BY n DESC LIMIT 10")]),
        ('Fines Summary', ['Borrower', 'Book', 'Fine', 'Paid'],
         [[r['borrower_name'], r['title'], r['fine'], 'Yes' if r['fine_paid'] else 'No'] for r in query(
             "SELECT l.borrower_name, b.title, l.fine, l.fine_paid FROM book_loans l JOIN books b ON b.id=l.book_id "
             "WHERE l.fine > 0 ORDER BY l.id DESC LIMIT 50")]),
    ]
    return render_template('sections.html', title='Library Reports', sections=sections)


# ----------------------------------------------------------------------------
# 10. HOSTEL - occupancy
# ----------------------------------------------------------------------------
@app.route('/hostel/occupancy')
@roles_required()
def hostel_occupancy():
    rooms = query("SELECT r.*, (SELECT COUNT(*) FROM room_allocations a WHERE a.room_id=r.id AND a.status='Active') AS used "
                  "FROM hostel_rooms r ORDER BY r.hostel_name, r.room_no")
    occupants = query("SELECT a.room_id, CONCAT(s.first_name,' ',s.last_name) AS name FROM room_allocations a "
                      "JOIN students s ON s.id=a.student_id WHERE a.status='Active'")
    by_room = {}
    for o in occupants:
        by_room.setdefault(o['room_id'], []).append(o['name'])
    return render_template('occupancy.html', rooms=rooms, by_room=by_room)


# ----------------------------------------------------------------------------
# 15. HUMAN RESOURCE - payroll
# ----------------------------------------------------------------------------
@app.route('/hr/payroll', methods=['GET', 'POST'])
@roles_required('accountant')
def payroll_page():
    month = request.values.get('month') or date.today().strftime('%Y-%m')
    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'generate':
            added = 0
            people = [('Teacher', t['id'], '%s %s' % (t['first_name'], t['last_name']), t['salary']) for t in
                      query("SELECT * FROM teachers WHERE status='Active' AND salary > 0")]
            people += [('Staff', s['id'], s['full_name'], s['salary']) for s in
                       query("SELECT * FROM staff WHERE status='Active' AND salary > 0")]
            for ptype, pid, name, salary in people:
                if not scalar("SELECT COUNT(*) FROM payroll WHERE person_type=%s AND person_id=%s AND pay_month=%s",
                              (ptype, pid, month)):
                    execute("INSERT INTO payroll (person_type, person_id, person_name, pay_month, basic, net_pay) "
                            "VALUES (%s,%s,%s,%s,%s,%s)", (ptype, pid, name, month, salary, salary))
                    added += 1
            flash('Payroll generated for %s: %d new entries.' % (month, added), 'success')
        elif action == 'adjust':
            row = query("SELECT * FROM payroll WHERE id=%s", (to_int(request.form.get('pid')),), one=True)
            if row and row['status'] != 'Paid':
                allow = to_decimal(request.form.get('allowances'))
                deduct = to_decimal(request.form.get('deductions'))
                execute("UPDATE payroll SET allowances=%s, deductions=%s, net_pay=%s WHERE id=%s",
                        (allow, deduct, row['basic'] + allow - deduct, row['id']))
                flash('Payroll entry updated.', 'success')
        elif action == 'pay':
            row = query("SELECT * FROM payroll WHERE id=%s", (to_int(request.form.get('pid')),), one=True)
            if row and row['status'] != 'Paid':
                execute("UPDATE payroll SET status='Paid', paid_on=CURDATE() WHERE id=%s", (row['id'],))
                execute("INSERT INTO expenses (title, category, amount, expense_date, paid_to, reference) "
                        "VALUES (%s,'Salaries',%s,CURDATE(),%s,%s)",
                        ('Salary %s' % row['pay_month'], row['net_pay'], row['person_name'], 'PAYROLL-%s' % row['id']))
                log_action('salary_paid', row['person_name'])
                flash('Marked as paid and recorded in expenses.', 'success')
        return redirect(url_for('payroll_page', month=month))
    rows = query("SELECT * FROM payroll WHERE pay_month=%s ORDER BY person_type, person_name", (month,))
    total = sum(to_decimal(r['net_pay']) for r in rows)
    return render_template('payroll.html', rows=rows, month=month, total=total)


@app.route('/hr/payslip/<int:pid>')
@roles_required('accountant')
def payslip(pid):
    row = query("SELECT * FROM payroll WHERE id=%s", (pid,), one=True) or abort(404)
    blocks = [('kv', [('Name', row['person_name']), ('Type', row['person_type']), ('Month', row['pay_month']),
                      ('Basic Salary', 'KES {:,.2f}'.format(row['basic'])),
                      ('Allowances', 'KES {:,.2f}'.format(row['allowances'])),
                      ('Deductions', 'KES {:,.2f}'.format(row['deductions'])),
                      ('Net Pay', 'KES {:,.2f}'.format(row['net_pay'])), ('Status', row['status'])])]
    return pdf_document('Payslip', blocks, 'payslip_%s' % pid)


# ----------------------------------------------------------------------------
# 16. INVENTORY - stock in / stock out
# ----------------------------------------------------------------------------
@app.route('/inventory/stock', methods=['GET', 'POST'])
@roles_required()
def stock_page():
    if request.method == 'POST':
        item = query("SELECT * FROM store_items WHERE id=%s", (to_int(request.form.get('item_id')),), one=True)
        qty = to_int(request.form.get('quantity'), 0)
        movement = request.form.get('movement', 'IN')
        if not item or qty <= 0:
            flash('Choose an item and a quantity above zero.', 'danger')
        elif movement == 'OUT' and qty > (item['quantity'] or 0):
            flash('Not enough stock. Only %s %s available.' % (item['quantity'], item['unit'] or ''), 'danger')
        else:
            delta = qty if movement == 'IN' else -qty
            execute("UPDATE store_items SET quantity = quantity + %s WHERE id=%s", (delta, item['id']))
            execute("INSERT INTO stock_movements (item_id, movement, quantity, movement_date, reference, note, recorded_by) "
                    "VALUES (%s,%s,%s,CURDATE(),%s,%s,%s)",
                    (item['id'], movement, qty, request.form.get('reference'), request.form.get('note'), session['user_id']))
            log_action('stock_%s' % movement.lower(), '%s x%d' % (item['name'], qty))
            flash('Stock %s recorded for %s.' % ('in' if movement == 'IN' else 'out', item['name']), 'success')
        return redirect(url_for('stock_page'))
    items = query("SELECT i.*, s.name AS supplier FROM store_items i LEFT JOIN suppliers s ON s.id=i.supplier_id ORDER BY i.name")
    moves = query("SELECT m.*, i.name FROM stock_movements m JOIN store_items i ON i.id=m.item_id ORDER BY m.id DESC LIMIT 30")
    return render_template('stock.html', items=items, moves=moves)


# ----------------------------------------------------------------------------
# 11. COMMUNICATION - internal messages and bulk SMS / e-mail notifications
# ----------------------------------------------------------------------------
def message_recipients():
    role = session['role']
    if role == 'parent':
        sql = "SELECT id, full_name, role FROM users WHERE role IN ('teacher','admin') AND is_active=1"
    elif role == 'student':
        sql = "SELECT id, full_name, role FROM users WHERE role IN ('teacher') AND is_active=1"
    else:
        sql = "SELECT id, full_name, role FROM users WHERE is_active=1"
    return [u for u in query(sql + " ORDER BY role, full_name") if u['id'] != session['user_id']]


@app.route('/messages')
@login_required
def messages_inbox():
    box = request.args.get('box', 'inbox')
    if box == 'sent':
        rows = query("SELECT m.*, u.full_name AS other FROM messages m JOIN users u ON u.id=m.receiver_id "
                     "WHERE m.sender_id=%s ORDER BY m.id DESC LIMIT 100", (session['user_id'],))
    else:
        rows = query("SELECT m.*, u.full_name AS other FROM messages m JOIN users u ON u.id=m.sender_id "
                     "WHERE m.receiver_id=%s ORDER BY m.id DESC LIMIT 100", (session['user_id'],))
    return render_template('messages.html', rows=rows, box=box)


@app.route('/messages/new', methods=['GET', 'POST'])
@login_required
def message_compose():
    recipients = message_recipients()
    if request.method == 'POST':
        rid = to_int(request.form.get('receiver_id'))
        body = request.form.get('body', '').strip()
        if rid not in [r['id'] for r in recipients] or not body:
            flash('Choose a recipient and write a message.', 'danger')
        else:
            execute("INSERT INTO messages (sender_id, receiver_id, subject, body) VALUES (%s,%s,%s,%s)",
                    (session['user_id'], rid, request.form.get('subject', '').strip(), body))
            flash('Message sent.', 'success')
            return redirect(url_for('messages_inbox', box='sent'))
    return render_template('message_compose.html', recipients=recipients, to=to_int(request.args.get('to')),
                           subject=request.args.get('subject', ''))


@app.route('/messages/<int:mid>')
@login_required
def message_view(mid):
    msg = query("SELECT m.*, s.full_name AS sender_name, r.full_name AS receiver_name FROM messages m "
                "JOIN users s ON s.id=m.sender_id JOIN users r ON r.id=m.receiver_id WHERE m.id=%s", (mid,), one=True) or abort(404)
    if session['user_id'] not in (msg['sender_id'], msg['receiver_id']):
        abort(403)
    if msg['receiver_id'] == session['user_id'] and not msg['is_read']:
        execute("UPDATE messages SET is_read=1 WHERE id=%s", (mid,))
    return render_template('message_view.html', msg=msg)


@app.route('/communication/notify', methods=['GET', 'POST'])
@roles_required()
def notify_page():
    if request.method == 'POST':
        audience = request.form.get('audience')
        channel = request.form.get('channel', 'both')
        subject = request.form.get('subject', '').strip()
        message = request.form.get('message', '').strip()
        class_id = to_int(request.form.get('class_id'))
        if not message:
            flash('Write the message first.', 'danger')
            return redirect(url_for('notify_page'))
        if audience == 'parents':
            people = query("SELECT full_name, phone, email FROM parents")
        elif audience == 'class_parents' and class_id:
            people = query("SELECT DISTINCT p.full_name, p.phone, p.email FROM students s JOIN parents p "
                           "ON p.id=s.parent_id WHERE s.class_id=%s", (class_id,))
        elif audience == 'teachers':
            people = [{'full_name': '%s %s' % (t['first_name'], t['last_name']), 'phone': t['phone'], 'email': t['email']}
                      for t in query("SELECT * FROM teachers WHERE status='Active'")]
        else:
            people = query("SELECT full_name, phone, email FROM staff WHERE status='Active'")
        for p in people:
            notify(p['full_name'], p['phone'], p['email'], subject or 'School notice', message, channel)
        log_action('bulk_notification', '%s x%d' % (audience, len(people)))
        flash('Notification sent to %d recipients.' % len(people), 'success')
        return redirect(url_for('notify_page'))
    history = query("SELECT * FROM notifications ORDER BY id DESC LIMIT 30")
    return render_template('notify.html', classes=all_classes(), history=history)


# ----------------------------------------------------------------------------
# 21. PDF REPORT GENERATION  (ReportLab) + CSV export helpers
# ----------------------------------------------------------------------------
def pdf_document(title, blocks, filename='document'):
    """Build a branded PDF. blocks = [('para', text) | ('kv', [(k, v)]) | ('table', headers, rows)]"""
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib.units import cm
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    except ImportError:
        abort(501, description='ReportLab is not installed. Run: pip install reportlab')
    school = query("SELECT * FROM school_profile LIMIT 1", one=True) or {}
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.5 * cm, rightMargin=1.5 * cm,
                            topMargin=1.5 * cm, bottomMargin=1.5 * cm, title=title)
    styles = getSampleStyleSheet()
    story = [Paragraph('<b>%s</b>' % (school.get('name') or 'School'), styles['Title'])]
    if school.get('address'):
        story.append(Paragraph('%s | %s' % (school.get('address'), school.get('phone') or ''), styles['Normal']))
    story += [Spacer(1, 0.4 * cm), Paragraph('<b>%s</b>' % title, styles['Heading2']), Spacer(1, 0.2 * cm)]
    for block in blocks:
        kind = block[0]
        if kind == 'para':
            story += [Paragraph(str(block[1]), styles['Normal']), Spacer(1, 0.3 * cm)]
        elif kind == 'kv':
            data = [[Paragraph('<b>%s</b>' % k, styles['Normal']), Paragraph(str(v), styles['Normal'])]
                    for k, v in block[1]]
            table = Table(data, colWidths=[5 * cm, 12 * cm])
            table.setStyle(TableStyle([('GRID', (0, 0), (-1, -1), 0.25, colors.grey),
                                       ('BACKGROUND', (0, 0), (0, -1), colors.whitesmoke)]))
            story += [table, Spacer(1, 0.4 * cm)]
        elif kind == 'table':
            headers, rows = block[1], block[2]
            data = [[Paragraph('<b>%s</b>' % h, styles['Normal']) for h in headers]]
            for row in rows:
                data.append([Paragraph('' if c is None else str(c), styles['Normal']) for c in row])
            table = Table(data, repeatRows=1)
            table.setStyle(TableStyle([('GRID', (0, 0), (-1, -1), 0.25, colors.grey),
                                       ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#dbeafe')),
                                       ('VALIGN', (0, 0), (-1, -1), 'TOP')]))
            story += [table, Spacer(1, 0.4 * cm)]
    story.append(Paragraph('Generated on %s' % datetime.now().strftime('%d %b %Y %H:%M'), styles['Italic']))
    doc.build(story)
    buf.seek(0)
    return send_file(buf, mimetype='application/pdf', as_attachment=False,
                     download_name='%s.pdf' % secure_filename(filename))


def table_response(title, headers, rows, fmt, subtitle=None):
    """Return a CSV or PDF download for any tabular data."""
    if fmt == 'csv':
        return csv_response(title, headers, rows)
    blocks = []
    if subtitle:
        blocks.append(('para', subtitle))
    blocks.append(('table', [prettify(h) for h in headers], rows))
    return pdf_document(title, blocks, title)


# ----------------------------------------------------------------------------
# 17. REPORTS
# ----------------------------------------------------------------------------
def financial_summary():
    billed = fees_billed_total()
    collected = scalar("SELECT COALESCE(SUM(amount),0) FROM fee_payments")
    expenses = scalar("SELECT COALESCE(SUM(amount),0) FROM expenses")
    return [{'item': 'Total fees billed', 'amount': billed},
            {'item': 'Total fees collected', 'amount': collected},
            {'item': 'Outstanding fees', 'amount': max(billed - collected, 0)},
            {'item': 'Total expenses', 'amount': expenses},
            {'item': 'Net position (collected - expenses)', 'amount': to_decimal(collected) - to_decimal(expenses)}]


REPORTS = {
    'admission': ('Admission Report',
                  "SELECT s.admission_no, CONCAT(s.first_name,' ',s.last_name) AS student, s.gender, "
                  "c.name AS class_name, s.admission_date, s.previous_school, s.status FROM students s "
                  "LEFT JOIN classes c ON c.id=s.class_id ORDER BY s.admission_date DESC"),
    'attendance': ('Attendance Summary Report',
                   "SELECT c.name AS class_name, COUNT(a.id) AS records, SUM(a.status='Present') AS present, "
                   "SUM(a.status='Absent') AS absent, SUM(a.status='Late') AS late, "
                   "ROUND(100 * SUM(a.status IN ('Present','Late')) / COUNT(a.id), 1) AS attendance_percent "
                   "FROM student_attendance a JOIN students s ON s.id=a.student_id "
                   "JOIN classes c ON c.id=s.class_id GROUP BY c.id ORDER BY c.name"),
    'academic': ('Academic Performance Report',
                 "SELECT e.name AS exam, c.name AS class_name, COUNT(DISTINCT m.student_id) AS students, "
                 "ROUND(AVG(m.score / e.max_score * 100), 1) AS mean_percent, "
                 "ROUND(MAX(m.score / e.max_score * 100), 1) AS highest_percent, "
                 "ROUND(MIN(m.score / e.max_score * 100), 1) AS lowest_percent FROM marks m "
                 "JOIN exams e ON e.id=m.exam_id JOIN students s ON s.id=m.student_id "
                 "JOIN classes c ON c.id=s.class_id GROUP BY e.id, c.id ORDER BY e.id DESC"),
    'staff': ('Staff Report',
              "SELECT 'Teacher' AS type, teacher_no AS number, CONCAT(first_name,' ',last_name) AS name, phone, email, status "
              "FROM teachers UNION ALL SELECT 'Staff', staff_no, full_name, phone, email, status FROM staff"),
    'financial': ('Financial Report', financial_summary),
    'income': ('Income Report',
               "SELECT CONCAT(YEAR(paid_on),'-',LPAD(MONTH(paid_on),2,'0')) AS month, COUNT(*) AS payments, "
               "SUM(amount) AS total_collected FROM fee_payments GROUP BY month ORDER BY month DESC"),
    'expenses': ('Expenses Report',
                 "SELECT category, COUNT(*) AS entries, SUM(amount) AS total_spent FROM expenses "
                 "GROUP BY category ORDER BY total_spent DESC"),
    'inventory': ('Inventory Report',
                  "SELECT name, category, unit, quantity, reorder_level, "
                  "CASE WHEN quantity <= COALESCE(reorder_level,0) THEN 'LOW STOCK' ELSE 'OK' END AS stock_status "
                  "FROM store_items ORDER BY name"),
}


@app.route('/reports')
@roles_required('teacher', 'accountant', 'librarian')
def reports_index():
    return render_template('reports_index.html', reports={k: v[0] for k, v in REPORTS.items()})


@app.route('/reports/<key>')
@roles_required('teacher', 'accountant', 'librarian')
def report_view(key):
    if key not in REPORTS:
        abort(404)
    title, source = REPORTS[key]
    rows = source() if callable(source) else query(source)
    headers = list(rows[0].keys()) if rows else []
    if request.args.get('format') in ('csv', 'pdf'):
        return table_response(title, headers, [[r[h] for h in headers] for r in rows], request.args.get('format'))
    return render_template('table.html', title=title, headers=headers, rows=rows, export_key=key)


@app.route('/reports/custom', methods=['GET', 'POST'])
@roles_required('teacher', 'accountant', 'librarian')
def report_custom():
    available = {k: m for k, m in MODULES.items() if can_view(m)}
    table = request.values.get('table')
    module = available.get(table)
    selected = request.values.getlist('cols')
    if module and selected and request.method == 'POST':
        fields = [f for f in module['fields'] if f[0] in selected and f[2] != 'file']
        rows, total = module_query(table, request.form.get('q', '').strip(), paginate=False)
        headers = [f[1] for f in fields]
        data = [[display_value(r, f) for f in fields] for r in rows]
        fmt = request.form.get('format', 'html')
        if fmt in ('csv', 'pdf'):
            return table_response('Custom report - %s' % module['title'], headers, data, fmt)
        return render_template('table.html', title='Custom report - %s' % module['title'],
                               headers=headers, rows=[dict(zip(headers, d)) for d in data], export_key=None)
    return render_template('report_custom.html', available=available, table=table, module=module)


# ----------------------------------------------------------------------------
# 18. DOCUMENT MANAGEMENT - printable certificates and letters
# ----------------------------------------------------------------------------
@app.route('/documents/certificate/<int:cid>')
@roles_required('teacher')
def certificate_view(cid):
    cert = query("SELECT c.*, CONCAT(s.first_name,' ',s.last_name) AS student, s.admission_no, "
                 "cl.name AS class_name FROM certificates c JOIN students s ON s.id=c.student_id "
                 "LEFT JOIN classes cl ON cl.id=s.class_id WHERE c.id=%s", (cid,), one=True) or abort(404)
    if request.args.get('format') == 'pdf':
        blocks = [('kv', [('Reference', cert['ref_no']), ('Type', cert['cert_type']), ('Student', cert['student']),
                          ('Admission No', cert['admission_no']), ('Class', cert['class_name']),
                          ('Issued', cert['issue_date'])]),
                  ('para', cert['details'] or '')]
        return pdf_document(cert['cert_type'], blocks, cert['ref_no'])
    return render_template('certificate.html', cert=cert)


# ----------------------------------------------------------------------------
# 20. SETTINGS - school profile, backup & restore, audit logs
# ----------------------------------------------------------------------------
@app.route('/settings/school', methods=['GET', 'POST'])
@roles_required()
def settings_school():
    profile = query("SELECT * FROM school_profile LIMIT 1", one=True)
    if request.method == 'POST':
        logo = save_upload(request.files.get('logo')) if request.files.get('logo') else None
        execute("UPDATE school_profile SET name=%s, motto=%s, address=%s, phone=%s, email=%s, website=%s, "
                "principal=%s, pass_mark=%s, fine_per_day=%s, loan_days=%s, logo=COALESCE(%s, logo) WHERE id=%s",
                (request.form.get('name'), request.form.get('motto'), request.form.get('address'),
                 request.form.get('phone'), request.form.get('email'), request.form.get('website'),
                 request.form.get('principal'), to_int(request.form.get('pass_mark'), 40),
                 to_decimal(request.form.get('fine_per_day'), Decimal('10')),
                 to_int(request.form.get('loan_days'), 14), logo, profile['id']))
        log_action('settings_updated', 'school profile')
        flash('School profile saved.', 'success')
        return redirect(url_for('settings_school'))
    return render_template('settings_school.html', profile=profile)


def all_table_names():
    return ['school_profile', 'users', 'student_attendance', 'teacher_attendance', 'marks', 'fee_payments',
            'book_loans', 'stock_movements', 'promotions', 'payroll', 'messages', 'notifications'] + list(MODULES)


@app.route('/settings/backup', methods=['GET', 'POST'])
@roles_required()
def backup_page():
    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'create':
            dump = {t: query("SELECT * FROM `%s`" % t) for t in all_table_names()}
            name = 'backup_%s.json' % datetime.now().strftime('%Y%m%d_%H%M%S')
            with open(os.path.join(BACKUP_DIR, name), 'w', encoding='utf-8') as fh:
                json.dump(dump, fh, default=str)
            log_action('backup_created', name)
            flash('Backup created: %s' % name, 'success')
        elif action == 'restore':
            upload = request.files.get('file')
            if not upload or not upload.filename.endswith('.json'):
                flash('Upload a .json backup file.', 'danger')
            elif request.form.get('confirm') != 'RESTORE':
                flash('Type RESTORE to confirm.', 'danger')
            else:
                try:
                    dump = json.load(upload)
                    restored = 0
                    for table in all_table_names():
                        rows = dump.get(table)
                        if rows is None:
                            continue
                        columns = {c['Field'] for c in query("SHOW COLUMNS FROM `%s`" % table)}
                        execute("DELETE FROM `%s`" % table)
                        for row in rows:
                            cols = [c for c in row if c in columns]
                            if cols:
                                execute("INSERT INTO `%s` (%s) VALUES (%s)" % (
                                    table, ', '.join('`%s`' % c for c in cols), ', '.join(['%s'] * len(cols))),
                                    [row[c] for c in cols])
                        restored += 1
                    session.clear()
                    flash('Restore complete (%d tables). Please log in again.' % restored, 'success')
                    return redirect(url_for('login'))
                except Exception as exc:
                    flash('Restore failed: %s' % exc, 'danger')
        return redirect(url_for('backup_page'))
    files = sorted(os.listdir(BACKUP_DIR), reverse=True)
    return render_template('backup.html', files=[f for f in files if f.endswith('.json')])


@app.route('/settings/backup/<name>')
@roles_required()
def backup_download(name):
    path = os.path.join(BACKUP_DIR, secure_filename(name))
    if not os.path.isfile(path):
        abort(404)
    return send_file(path, as_attachment=True)


@app.route('/settings/audit')
@roles_required()
def audit_page():
    q = request.args.get('q', '').strip()
    sql, args = "SELECT * FROM audit_logs", []
    if q:
        sql += " WHERE username LIKE %s OR action LIKE %s OR detail LIKE %s"
        args = ['%' + q + '%'] * 3
    logs = query(sql + " ORDER BY id DESC LIMIT 300", args)
    return render_template('audit.html', logs=logs, q=q)


@app.route('/api/class/<int:class_id>/students')
@login_required
def api_class_students(class_id):
    """Small JSON endpoint used by dropdowns in the UI."""
    if not has_role('teacher', 'accountant', 'librarian'):
        abort(403)
    return jsonify([{'id': s['id'], 'name': '%s %s' % (s['first_name'], s['last_name']),
                     'admission_no': s['admission_no']} for s in class_students(class_id)])


# ----------------------------------------------------------------------------
# APPLICATION ENTRY POINT
# ----------------------------------------------------------------------------
if __name__ == '__main__':
    try:
        init_db()
    except Exception as exc:
        print('\nCould not connect to MySQL: %s' % exc)
        print('Check DB_HOST / DB_USER / DB_PASSWORD at the top of app.py (or set them as environment variables).')
        raise SystemExit(1)
    print('\nSchool Management System running on http://127.0.0.1:5000')
    print('Login: admin / admin123\n')
    app.run(host='0.0.0.0', port=5000, debug=True)
