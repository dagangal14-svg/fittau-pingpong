"""Trainee area: membership, purchases, timetable and registrations."""
from calendar import monthrange
from datetime import timedelta
from decimal import Decimal

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

import config
import db
import helpers

bp = Blueprint("trainee", __name__, url_prefix="/me")

# One row per session with everything the screens need.  %(me)s = current trainee
SESSION_SQL = """
SELECT s.slot_id, s.session_date, s.kind,
       TIMESTAMP(s.session_date, w.start_time) AS starts_at,
       TIMESTAMP(s.session_date, w.start_time) + INTERVAL %(minutes)s MINUTE AS ends_at,
       t.full_name AS trainer, ss.type_name, st.difficulty, st.price,
       COALESCE(st.max_participants, %(regular)s) AS capacity,
       (SELECT COUNT(*) FROM registrations r WHERE r.slot_id = s.slot_id
           AND r.session_date = s.session_date AND r.status = 'active') AS taken,
       mine.status AS my_status
  FROM training_sessions s
  JOIN weekly_slots w ON w.slot_id = s.slot_id
  JOIN trainers t ON t.id_number = s.trainer_id
  LEFT JOIN special_sessions ss ON ss.slot_id = s.slot_id AND ss.session_date = s.session_date
  LEFT JOIN special_types st ON st.type_name = ss.type_name
  LEFT JOIN registrations mine ON mine.slot_id = s.slot_id AND mine.session_date = s.session_date
                              AND mine.trainee_id = %(me)s
"""


def session_params(**extra):
    return {"me": helpers.current_user()["id_number"], "minutes": config.SESSION_MINUTES,
            "regular": config.REGULAR_CAPACITY, **extra}


def add_months(day, months):
    """Same rule as MySQL's INTERVAL n MONTH."""
    year, month = divmod(day.month - 1 + months, 12)
    year, month = day.year + year, month + 1
    return day.replace(year=year, month=month, day=min(day.day, monthrange(year, month)[1]))


def next_start(status):
    """New period starts today, or the day after the last purchased period."""
    today = db.now().date()
    last = status["paid_until"]
    return today if not last or last < today else last + timedelta(days=1)


@bp.route("/")
@helpers.trainee_required
def home():
    status = helpers.subscription(helpers.current_user()["id_number"])
    return render_template("trainee/home.html", status=status, plans=db.query(
        "SELECT * FROM plans ORDER BY duration_months"), start=next_start(status))


@bp.route("/health", methods=["POST"])
@helpers.trainee_required
def sign_health():
    if "agree" in request.form:
        db.execute("UPDATE trainees SET health_signed = TRUE WHERE id_number = %s",
                   (helpers.current_user()["id_number"],))
        flash("הצהרת הבריאות נחתמה.", "success")
    else:
        flash("יש לסמן את תיבת האישור.", "error")
    return redirect(url_for("trainee.home"))


@bp.route("/buy/<plan_name>", methods=["GET", "POST"])
@helpers.trainee_required
def buy(plan_name):
    me = helpers.current_user()["id_number"]
    plan = db.one("SELECT * FROM plans WHERE plan_name = %s", (plan_name,)) or abort(404)
    status = helpers.subscription(me)
    if not status["approved"]:
        flash("רכישת מנוי תיפתח אחרי אישור מנהל.", "error")
        return redirect(url_for("trainee.home"))
    if request.method == "POST":
        if request.form.get("price") != str(plan["price"]):
            flash("המחיר התעדכן. בדקו ואשרו שוב.", "info")
            return redirect(url_for("trainee.buy", plan_name=plan_name))
        try:
            with db.transaction() as cur:
                cur.execute("SELECT 1 FROM trainees WHERE id_number = %s FOR UPDATE", (me,))
                cur.execute("INSERT INTO purchases (trainee_id, plan_name, purchased_at, start_date, "
                            "amount_paid) VALUES (%s,%s,%s,%s,%s)",
                            (me, plan_name, db.now(), next_start(helpers.subscription(me)), plan["price"]))
            flash("המנוי נרכש בהצלחה.", "success")
        except helpers.pymysql.MySQLError as error:
            flash(helpers.db_error_message(error), "error")
        return redirect(url_for("trainee.home"))
    start = next_start(status)
    end = add_months(start, plan["duration_months"]) - timedelta(days=1)
    return render_template("trainee/buy.html", plan=plan, start=start, end=end)


@bp.route("/schedule")
@helpers.subscription_required
def schedule():
    """Only sessions inside the 14-day window that have not started yet."""
    sessions = db.query(SESSION_SQL + """
        WHERE TIMESTAMP(s.session_date, w.start_time) > %(now)s
          AND TIMESTAMP(s.session_date, w.start_time) <= %(now)s + INTERVAL %(window)s DAY
        ORDER BY starts_at""",
        session_params(now=db.now(), window=config.REGISTRATION_WINDOW_DAYS))
    days = {}
    for row in sessions:
        days.setdefault(row["session_date"], []).append(row)
    return render_template("trainee/schedule.html", days=days)


def price_for(cur, me, session):
    """0 while the trainee still has a free special session in that month."""
    if session["kind"] == "regular":
        return Decimal(0)
    cur.execute(
        """SELECT COUNT(*) AS n FROM registrations r
             JOIN training_sessions s USING (slot_id, session_date)
            WHERE r.trainee_id = %s AND s.kind = 'special' AND r.status = 'active'
              AND r.amount_paid = 0 AND YEAR(r.session_date) = %s AND MONTH(r.session_date) = %s""",
        (me, session["session_date"].year, session["session_date"].month))
    return Decimal(0) if cur.fetchone()["n"] < config.MONTHLY_FREE_SPECIALS else session["price"]


@bp.route("/schedule/<int:slot_id>/<day>/register", methods=["POST"])
@helpers.subscription_required
def register(slot_id, day):
    me = helpers.current_user()["id_number"]
    day = helpers.parse_date(day) or abort(404)
    try:
        with db.transaction() as cur:
            # lock the trainee (quotas) and then the session (capacity)
            cur.execute("SELECT 1 FROM trainees WHERE id_number = %s FOR UPDATE", (me,))
            cur.execute("SELECT 1 FROM training_sessions WHERE slot_id = %s AND session_date = %s "
                        "FOR UPDATE", (slot_id, day))
            cur.execute(SESSION_SQL + " WHERE s.slot_id = %(slot)s AND s.session_date = %(day)s",
                        session_params(slot=slot_id, day=day))
            session = cur.fetchone() or abort(404)
            if session["my_status"]:
                flash("כבר נרשמת לאימון הזה." if session["my_status"] == "active"
                      else "ביטלת הרשמה לאימון הזה ולכן אי אפשר להירשם אליו שוב.", "error")
                return redirect(url_for("trainee.schedule"))
            price = price_for(cur, me, session)
            # a paid registration needs an explicit confirmation of the shown price
            if price > 0 and request.form.get("price") != str(price):
                return render_template("trainee/confirm_payment.html", s=session, price=price)
            cur.execute("INSERT INTO registrations (trainee_id, slot_id, session_date, registered_at, "
                        "amount_paid) VALUES (%s,%s,%s,%s,%s)", (me, slot_id, day, db.now(), price))
        flash("נרשמת לאימון!" + (f" שולמו ₪{price:.0f}." if price else ""), "success")
    except helpers.pymysql.MySQLError as error:
        flash(helpers.db_error_message(error), "error")
    return redirect(url_for("trainee.schedule"))


@bp.route("/registrations")
@helpers.subscription_required
def my_registrations():
    rows = db.query(
        """SELECT r.*, s.kind, ss.type_name, t.full_name AS trainer,
                  TIMESTAMP(r.session_date, w.start_time) AS starts_at
             FROM registrations r
             JOIN training_sessions s USING (slot_id, session_date)
             JOIN weekly_slots w ON w.slot_id = r.slot_id
             JOIN trainers t ON t.id_number = s.trainer_id
             LEFT JOIN special_sessions ss ON ss.slot_id = r.slot_id AND ss.session_date = r.session_date
            WHERE r.trainee_id = %s ORDER BY starts_at DESC""", (helpers.current_user()["id_number"],))
    return render_template("trainee/registrations.html", rows=rows, now=db.now())


@bp.route("/registrations/<int:registration_id>/cancel", methods=["POST"])
@helpers.subscription_required
def cancel(registration_id):
    try:
        changed = db.execute(
            "UPDATE registrations SET status = 'cancelled', cancelled_at = %s "
            "WHERE registration_id = %s AND trainee_id = %s AND status = 'active'",
            (db.now(), registration_id, helpers.current_user()["id_number"]))
        flash("ההרשמה בוטלה. תשלום ששולם אינו מוחזר." if changed else "לא נמצאה הרשמה פעילה.",
              "success" if changed else "error")
    except helpers.pymysql.MySQLError as error:
        flash(helpers.db_error_message(error), "error")
    return redirect(url_for("trainee.my_registrations"))
