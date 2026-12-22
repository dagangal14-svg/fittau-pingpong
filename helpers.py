"""Login guards, CSRF protection, validation and shared queries."""
import re
import secrets
from datetime import date
from functools import wraps

import pymysql
from flask import abort, flash, g, redirect, request, session, url_for

import db

DAY_NAMES = ["", "ראשון", "שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת"]

# Messages raised by the database triggers, translated for the user
DB_MESSAGES = {
    "Outside the registration window": "ההרשמה לאימון הזה סגורה.",
    "No valid subscription": "אין לך מנוי בתוקף.",
    "Session is full": "האימון מלא.",
    "Weekly limit of 3 regular sessions reached": "הגעת למכסה של 3 אימונים רגילים באותו שבוע.",
    "Trainer is assigned to a future session of this type":
        "אי אפשר להסיר הסמכה: המאמן משובץ לאימון עתידי מסוג זה. החליפו קודם את המאמן.",
    "Trainer is not certified for this type": "המאמן לא מוסמך לסוג האימון.",
    "Trainer was removed from the studio": "המאמן הוסר מהסטודיו.",
    "Session already started": "האימון כבר התחיל.",
    "Session already has active registrations": "יש לאימון הרשמות פעילות, אי אפשר לשנות את סוגו.",
    "Trainee is not approved yet": "המתאמן עדיין לא אושר.",
}


def db_error_message(error):
    """Turn a MySQL error into a readable Hebrew message."""
    code = error.args[0] if error.args else None
    if code == 1644:                                    # SIGNAL from a trigger
        return DB_MESSAGES.get(error.args[1], error.args[1])
    if code == 1062:                                    # duplicate key
        return "הרשומה כבר קיימת במערכת."
    if code in (1264, 1406, 3819):                      # out of range / too long / CHECK
        return "אחד הערכים שהוזנו אינו תקין."
    raise error


def current_user():
    if "user" not in g:
        uid = session.get("user_id")
        g.user = db.one("SELECT id_number, full_name, user_type, email FROM users "
                        "WHERE id_number = %s", (uid,)) if uid else None
    return g.user


def _guard(role):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = current_user()
            if not user:
                flash("יש להתחבר כדי להמשיך.", "info")
                return redirect(url_for("auth.login"))
            if user["user_type"] != role:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


manager_required = _guard("manager")
trainee_required = _guard("trainee")


def subscription(trainee_id):
    """Everything about a trainee's membership status, as of now."""
    info = db.one("SELECT is_approved, health_signed FROM trainees WHERE id_number = %s", (trainee_id,))
    purchases = db.query(
        """SELECT p.*, p.start_date + INTERVAL pl.duration_months MONTH - INTERVAL 1 DAY AS end_date
             FROM purchases p JOIN plans pl USING (plan_name)
            WHERE p.trainee_id = %s ORDER BY p.start_date DESC""", (trainee_id,))
    today = db.now().date()
    current = next((p for p in purchases if p["start_date"] <= today <= p["end_date"]), None)
    return {
        "approved": bool(info["is_approved"]),
        "health": bool(info["health_signed"]),
        "purchases": purchases,
        "current": current,
        "paid_until": purchases[0]["end_date"] if purchases else None,
        "valid": bool(info["is_approved"] and info["health_signed"] and current),
    }


def subscription_required(view):
    """Session-related pages are open only with a valid subscription."""
    @trainee_required
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not subscription(current_user()["id_number"])["valid"]:
            flash("הפעולה זמינה רק למנוי בתוקף (אישור מנהל, הצהרת בריאות ותשלום).", "error")
            return redirect(url_for("trainee.home"))
        return view(*args, **kwargs)
    return wrapped


def active_trainers(type_name=None):
    """Active trainers; for a special type only the certified ones."""
    if type_name:
        return db.query(
            """SELECT t.id_number, t.full_name FROM trainers t
                 JOIN certifications c ON c.trainer_id = t.id_number
                WHERE c.type_name = %s AND t.removed_on IS NULL ORDER BY t.full_name""", (type_name,))
    return db.query("SELECT id_number, full_name FROM trainers WHERE removed_on IS NULL ORDER BY full_name")


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


def check_csrf():
    if request.method == "POST":
        sent = request.form.get("csrf", "")
        if not sent or not secrets.compare_digest(sent, session.get("csrf", "")):
            abort(400)


def parse_date(text):
    try:
        return date.fromisoformat(text or "")
    except ValueError:
        return None


def person_errors(form):
    """Validation shared by trainee sign-up and adding a trainer."""
    errors = []
    if not re.fullmatch(r"[0-9]{9}", form.get("id_number", "")):
        errors.append("תעודת זהות חייבת להכיל 9 ספרות.")
    if not 2 <= len(form.get("full_name", "").strip()) <= 80:
        errors.append("יש להזין שם מלא.")
    if not re.fullmatch(r"0[0-9\-]{8,13}", form.get("phone", "")):
        errors.append("מספר טלפון לא תקין.")
    born = parse_date(form.get("birth_date"))
    if not born or not date(1900, 1, 1) <= born < db.now().date():
        errors.append("תאריך לידה לא תקין.")
    return errors


__all__ = ["pymysql"]
