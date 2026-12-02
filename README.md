# School Management System (Flask + MySQL)

1. Install Python 3.9+ and MySQL (XAMPP/WAMP MySQL works).
2. `pip install -r requirements.txt`
3. Set your MySQL login at the top of `app.py` (DB_USER / DB_PASSWORD) or via environment variables.
4. `python app.py`  -> database `school_management_db` and ALL tables are created automatically.
5. Open http://127.0.0.1:5000  and log in:  **admin / admin123**  (change it in Profile).

Roles: admin (all rights), teacher, student, parent, accountant, librarian.
Create users in Admin > Users & Roles, or people self-register (parents/students active; teachers need approval).
Link a student/teacher login to its record using "Linked record ID" in the user form.
Optional: SMTP_* and AT_USERNAME/AT_API_KEY environment variables enable real email/SMS.
