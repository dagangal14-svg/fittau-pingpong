"""Sign-up, log-in and log-out."""
import re

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import db
import helpers

bp = Blueprint("auth", __name__)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = db.one("SELECT * FROM users WHERE email = %s", (request.form.get("email", "").strip(),))
        if user and check_password_hash(user["password_hash"], request.form.get("password", "")):
            session.clear()
            session["user_id"] = user["id_number"]
            return redirect(url_for("index"))
        flash("דוא\"ל או סיסמה שגויים.", "error")
    return render_template("auth/login.html")


@bp.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        f = request.form
        errors = helpers.person_errors(f)
        email = f.get("email", "").strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            errors.append("כתובת דוא\"ל לא תקינה.")
        if len(f.get("password", "")) < 8:
            errors.append("הסיסמה צריכה להכיל לפחות 8 תווים.")
        if not all(f.get(k, "").strip() for k in ("city", "street", "house_number")):
            errors.append("יש להזין כתובת מלאה.")
        if not errors and db.one("SELECT 1 FROM users WHERE id_number = %s OR email = %s",
                                 (f["id_number"], email)):
            errors.append("תעודת הזהות או הדוא\"ל כבר רשומים במערכת.")
        if not errors:
            try:
                # users + trainees are written together (total specialization)
                with db.transaction() as cur:
                    cur.execute(
                        "INSERT INTO users (id_number, full_name, birth_date, phone, email, "
                        "password_hash, user_type) VALUES (%s,%s,%s,%s,%s,%s,'trainee')",
                        (f["id_number"], f["full_name"].strip(), f["birth_date"], f["phone"], email,
                         generate_password_hash(f["password"])))
                    cur.execute(
                        "INSERT INTO trainees (id_number, city, street, house_number, signup_date, "
                        "health_signed) VALUES (%s,%s,%s,%s,%s,%s)",
                        (f["id_number"], f["city"].strip(), f["street"].strip(),
                         f["house_number"].strip(), db.now().date(), "health" in f))
            except helpers.pymysql.MySQLError as error:
                errors.append(helpers.db_error_message(error))
            else:
                flash("נרשמת בהצלחה! אפשר להתחבר. רכישת מנוי תיפתח אחרי אישור מנהל.", "success")
                return redirect(url_for("auth.login"))
        for message in errors:
            flash(message, "error")
    return render_template("auth/register.html", form=request.form)


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("auth.login"))
