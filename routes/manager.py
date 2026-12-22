"""Manager area: members, trainers, special types, plans and scheduling."""
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

import config
import db
import helpers

bp = Blueprint("manager", __name__, url_prefix="/manager")

MEMBERS_SQL = """
SELECT u.id_number, u.full_name, u.email, u.phone, u.birth_date, t.city, t.street, t.house_number,
       t.signup_date, t.health_signed, t.is_approved,
       (SELECT MAX(p.start_date + INTERVAL pl.duration_months MONTH - INTERVAL 1 DAY)
          FROM purchases p JOIN plans pl USING (plan_name) WHERE p.trainee_id = t.id_number) AS paid_until,
       CASE WHEN NOT t.is_approved THEN 'pending'
            WHEN t.health_signed AND EXISTS (
                 SELECT 1 FROM purchases p JOIN plans pl USING (plan_name)
                  WHERE p.trainee_id = t.id_number AND %(today)s BETWEEN p.start_date
                        AND p.start_date + INTERVAL pl.duration_months MONTH - INTERVAL 1 DAY)
            THEN 'active' ELSE 'inactive' END AS state
  FROM trainees t JOIN users u ON u.id_number = t.id_number
"""


def run(action, success):
    """Execute a change and report the result; trigger errors become messages."""
    try:
        action()
        flash(success, "success")
        return True
    except helpers.pymysql.MySQLError as error:
        flash(helpers.db_error_message(error), "error")
        return False


# ------------------------------------------------------------------ members
@bp.route("/members")
@helpers.manager_required
def members():
    rows = db.query(MEMBERS_SQL + " ORDER BY state = 'pending' DESC, u.full_name",
                    {"today": db.now().date()})
    counts = {k: sum(r["state"] == k for r in rows) for k in ("active", "inactive", "pending")}
    state = request.args.get("state", "")
    search = request.args.get("q", "").strip()
    rows = [r for r in rows if (not state or r["state"] == state)
            and (not search or search in r["full_name"] or search in r["id_number"] or search in r["email"])]
    return render_template("manager/members.html", rows=rows, counts=counts, state=state, search=search)


@bp.route("/members/<trainee_id>")
@helpers.manager_required
def member(trainee_id):
    row = db.one(MEMBERS_SQL + " WHERE t.id_number = %(id)s",
                 {"today": db.now().date(), "id": trainee_id}) or abort(404)
    registrations = db.query(
        """SELECT r.*, s.kind, ss.type_name, TIMESTAMP(r.session_date, w.start_time) AS starts_at
             FROM registrations r JOIN training_sessions s USING (slot_id, session_date)
             JOIN weekly_slots w ON w.slot_id = r.slot_id
             LEFT JOIN special_sessions ss ON ss.slot_id = r.slot_id AND ss.session_date = r.session_date
            WHERE r.trainee_id = %s ORDER BY starts_at DESC""", (trainee_id,))
    return render_template("manager/member.html", m=row, registrations=registrations,
                           purchases=helpers.subscription(trainee_id)["purchases"])


@bp.route("/members/<trainee_id>/approve", methods=["POST"])
@helpers.manager_required
def approve(trainee_id):
    run(lambda: db.execute("UPDATE trainees SET is_approved = TRUE WHERE id_number = %s", (trainee_id,)),
        "המתאמן אושר.")
    return redirect(url_for("manager.members", state="pending"))


# ------------------------------------------------------------------ trainers
@bp.route("/trainers", methods=["GET", "POST"])
@helpers.manager_required
def trainers():
    if request.method == "POST":
        f = request.form
        errors = helpers.person_errors(f)
        for message in errors:
            flash(message, "error")
        if not errors:
            def add():
                with db.transaction() as cur:
                    cur.execute("INSERT INTO trainers (id_number, full_name, phone, birth_date) "
                                "VALUES (%s,%s,%s,%s)",
                                (f["id_number"], f["full_name"].strip(), f["phone"], f["birth_date"]))
                    for type_name in f.getlist("types"):
                        cur.execute("INSERT INTO certifications VALUES (%s,%s)", (f["id_number"], type_name))
            run(add, "המאמן נוסף.")
        return redirect(url_for("manager.trainers"))
    certified = {}
    for row in db.query("SELECT * FROM certifications"):
        certified.setdefault(row["trainer_id"], set()).add(row["type_name"])
    return render_template(
        "manager/trainers.html", certified=certified,
        trainers=db.query("SELECT * FROM trainers ORDER BY removed_on IS NOT NULL, full_name"),
        types=db.query("SELECT type_name FROM special_types ORDER BY type_name"))


@bp.route("/trainers/<trainer_id>/certifications", methods=["POST"])
@helpers.manager_required
def certifications(trainer_id):
    wanted = set(request.form.getlist("types"))

    def save():
        with db.transaction() as cur:
            cur.execute("SELECT type_name FROM certifications WHERE trainer_id = %s", (trainer_id,))
            current = {r["type_name"] for r in cur.fetchall()}
            for type_name in current - wanted:      # blocked by a trigger if still needed
                cur.execute("DELETE FROM certifications WHERE trainer_id = %s AND type_name = %s",
                            (trainer_id, type_name))
            for type_name in wanted - current:
                cur.execute("INSERT INTO certifications VALUES (%s,%s)", (trainer_id, type_name))
    run(save, "ההסמכות עודכנו.")
    return redirect(url_for("manager.trainers"))


@bp.route("/trainers/<trainer_id>/remove", methods=["POST"])
@helpers.manager_required
def remove_trainer(trainer_id):
    run(lambda: db.execute("UPDATE trainers SET removed_on = %s WHERE id_number = %s AND removed_on IS NULL",
                           (db.now().date(), trainer_id)),
        "המאמן הוסר. אימונים שכבר שובצו אליו נשארים; אפשר להחליף מאמן בלוח האימונים.")
    return redirect(url_for("manager.trainers"))


# ------------------------------------------------------------------ special types & plans
def type_form():
    """Validated (difficulty, capacity, price) or None."""
    try:
        difficulty = int(request.form["difficulty"])
        capacity = int(request.form["max_participants"])
        price = Decimal(request.form["price"])
    except (KeyError, ValueError, InvalidOperation):
        difficulty, capacity, price = 0, 0, Decimal(0)
    if 1 <= difficulty <= 5 and 1 <= capacity <= 20 and 0 < price < 100000:
        return difficulty, capacity, price
    flash("קושי בין 1 ל-5, משתתפים בין 1 ל-20, ומחיר חיובי.", "error")
    return None


@bp.route("/types", methods=["GET", "POST"])
@helpers.manager_required
def types():
    if request.method == "POST":
        name, values = request.form.get("type_name", "").strip(), type_form()
        if not name or len(name) > 60:
            flash("יש להזין שם (עד 60 תווים).", "error")
        elif values:
            run(lambda: db.execute("INSERT INTO special_types VALUES (%s,%s,%s,%s)", (name, *values)),
                "סוג האימון נוצר. כדי לשבץ אותו צריך לפחות מאמן מוסמך אחד.")
        return redirect(url_for("manager.types"))
    return render_template("manager/types.html", types=db.query(
        """SELECT st.*, (SELECT COUNT(*) FROM certifications c JOIN trainers t ON t.id_number = c.trainer_id
                          WHERE c.type_name = st.type_name AND t.removed_on IS NULL) AS certified
             FROM special_types st ORDER BY type_name"""))


@bp.route("/types/update", methods=["POST"])
@helpers.manager_required
def update_type():
    name, values = request.form.get("type_name", ""), type_form()
    if values:
        busiest = db.one(
            """SELECT MAX(n) AS n FROM (SELECT COUNT(*) AS n FROM registrations r
                 JOIN special_sessions ss USING (slot_id, session_date)
                 JOIN weekly_slots w ON w.slot_id = r.slot_id
                WHERE ss.type_name = %s AND r.status = 'active'
                  AND TIMESTAMP(r.session_date, w.start_time) > %s
                GROUP BY r.slot_id, r.session_date) x""", (name, db.now()))["n"] or 0
        if values[1] < busiest:
            flash(f"יש אימון עתידי עם {busiest} נרשמים, אי אפשר להקטין מתחת למספר הזה.", "error")
        else:
            run(lambda: db.execute("UPDATE special_types SET difficulty=%s, max_participants=%s, price=%s "
                                   "WHERE type_name=%s", (*values, name)), "סוג האימון עודכן.")
    return redirect(url_for("manager.types"))


@bp.route("/plans", methods=["GET", "POST"])
@helpers.manager_required
def plans():
    if request.method == "POST":
        try:
            price = Decimal(request.form.get("price", ""))
        except InvalidOperation:
            price = Decimal(0)
        if 0 < price < 100000:
            run(lambda: db.execute("UPDATE plans SET price = %s WHERE plan_name = %s",
                                   (price, request.form.get("plan_name"))), "המחיר עודכן.")
        else:
            flash("המחיר חייב להיות מספר חיובי.", "error")
        return redirect(url_for("manager.plans"))
    return render_template("manager/plans.html", plans=db.query("SELECT * FROM plans ORDER BY duration_months"))


# ------------------------------------------------------------------ scheduling
SCHEDULE_SQL = """
SELECT s.slot_id, s.session_date, s.kind, s.trainer_id, ss.type_name, t.full_name AS trainer,
       t.removed_on, m.full_name AS manager,
       TIMESTAMP(s.session_date, w.start_time) AS starts_at,
       TIMESTAMP(s.session_date, w.start_time) + INTERVAL %(minutes)s MINUTE AS ends_at,
       COALESCE(st.max_participants, %(regular)s) AS capacity, st.difficulty,
       (SELECT COUNT(*) FROM registrations r WHERE r.slot_id = s.slot_id
           AND r.session_date = s.session_date AND r.status = 'active') AS taken
  FROM training_sessions s
  JOIN weekly_slots w ON w.slot_id = s.slot_id
  JOIN trainers t ON t.id_number = s.trainer_id
  JOIN users m ON m.id_number = s.manager_id
  LEFT JOIN special_sessions ss ON ss.slot_id = s.slot_id AND ss.session_date = s.session_date
  LEFT JOIN special_types st ON st.type_name = ss.type_name
"""


def schedule_params(**extra):
    return {"minutes": config.SESSION_MINUTES, "regular": config.REGULAR_CAPACITY, **extra}


@bp.route("/schedule")
@helpers.manager_required
def schedule():
    start = helpers.parse_date(request.args.get("from")) or db.now().date()
    end = start + timedelta(days=13)
    rows = db.query(SCHEDULE_SQL + " WHERE s.session_date BETWEEN %(start)s AND %(end)s ORDER BY starts_at",
                    schedule_params(start=start, end=end))
    days = {}
    for row in rows:
        days.setdefault(row["session_date"], []).append(row)
    return render_template("manager/schedule.html", days=days, start=start, end=end, now=db.now(),
                           previous=start - timedelta(days=14), following=start + timedelta(days=14))


@bp.route("/schedule/new", methods=["GET", "POST"])
@helpers.manager_required
def new_session():
    """Step by step: date -> fixed slot -> (special type) -> trainer."""
    data = request.form if request.method == "POST" else request.args
    day = helpers.parse_date(data.get("date"))
    slots, slot, types, type_name, trainers = [], None, [], None, []
    if day:
        weekday = day.isoweekday() % 7 + 1            # 1 = Sunday
        slots = db.query(
            """SELECT w.slot_id, w.kind, TIME_FORMAT(w.start_time, '%%H:%%i') AS start
                 FROM weekly_slots w
                WHERE w.day_of_week = %s AND TIMESTAMP(%s, w.start_time) > %s
                  AND NOT EXISTS (SELECT 1 FROM training_sessions s
                                   WHERE s.slot_id = w.slot_id AND s.session_date = %s)
                ORDER BY w.start_time""", (weekday, day, db.now(), day))
        slot = next((s for s in slots if str(s["slot_id"]) == data.get("slot_id")), None)
    if slot and slot["kind"] == "special":
        types = db.query(
            """SELECT DISTINCT c.type_name FROM certifications c
                 JOIN trainers t ON t.id_number = c.trainer_id AND t.removed_on IS NULL
                ORDER BY c.type_name""")
        type_name = next((t["type_name"] for t in types if t["type_name"] == data.get("type_name")), None)
    if slot and (slot["kind"] == "regular" or type_name):
        trainers = helpers.active_trainers(type_name)

    if request.method == "POST":
        trainer_id = data.get("trainer_id")
        if not slot or trainer_id not in {t["id_number"] for t in trainers}:
            flash("בחרו תאריך עתידי, מועד פנוי ומאמן מתאים.", "error")
        else:
            def create():
                with db.transaction() as cur:
                    cur.execute("INSERT INTO training_sessions VALUES (%s,%s,%s,%s,%s)",
                                (slot["slot_id"], day, slot["kind"], trainer_id,
                                 helpers.current_user()["id_number"]))
                    if type_name:
                        cur.execute("INSERT INTO special_sessions (slot_id, session_date, type_name) "
                                    "VALUES (%s,%s,%s)", (slot["slot_id"], day, type_name))
                    else:
                        cur.execute("INSERT INTO regular_sessions (slot_id, session_date) VALUES (%s,%s)",
                                    (slot["slot_id"], day))
            if run(create, "האימון נוסף ללוח."):
                return redirect(url_for("manager.new_session", date=day))
    return render_template("manager/new_session.html", day=day, slots=slots, slot=slot, types=types,
                           type_name=type_name, trainers=trainers, today=db.now().date())


@bp.route("/schedule/<int:slot_id>/<day>", methods=["GET", "POST"])
@helpers.manager_required
def edit_session(slot_id, day):
    """Replace the trainer and/or the special type of a future session."""
    day = helpers.parse_date(day) or abort(404)
    s = db.one(SCHEDULE_SQL + " WHERE s.slot_id = %(slot)s AND s.session_date = %(day)s",
               schedule_params(slot=slot_id, day=day)) or abort(404)
    if s["starts_at"] <= db.now():
        flash("אימון שכבר התחיל אינו ניתן לשינוי.", "error")
        return redirect(url_for("manager.schedule", **{"from": day}))
    can_change_type = s["kind"] == "special" and s["taken"] == 0
    types = [t["type_name"] for t in db.query("SELECT type_name FROM special_types ORDER BY type_name")
             if helpers.active_trainers(t["type_name"])] if can_change_type else []
    chosen = request.values.get("type_name") if can_change_type else None
    type_name = chosen if chosen in types else s["type_name"]
    trainers = helpers.active_trainers(type_name)

    if request.method == "POST":
        trainer_id = request.form.get("trainer_id")
        me = helpers.current_user()["id_number"]
        if trainer_id not in {t["id_number"] for t in trainers}:
            flash("בחרו מאמן פעיל ומתאים.", "error")
        elif type_name == s["type_name"] and trainer_id == s["trainer_id"]:
            flash("לא בוצע שינוי.", "info")
        else:
            def save():
                with db.transaction() as cur:
                    cur.execute("SELECT 1 FROM training_sessions WHERE slot_id=%s AND session_date=%s "
                                "FOR UPDATE", (slot_id, day))
                    new_type = type_name != s["type_name"]
                    if new_type:
                        cur.execute("SELECT COUNT(*) AS n FROM registrations WHERE slot_id=%s "
                                    "AND session_date=%s AND status='active'", (slot_id, day))
                        if cur.fetchone()["n"]:
                            raise helpers.pymysql.OperationalError(
                                1644, "Session already has active registrations")
                        # re-created below so the certification check sees the new trainer
                        cur.execute("DELETE FROM special_sessions WHERE slot_id=%s AND session_date=%s",
                                    (slot_id, day))
                    cur.execute("UPDATE training_sessions SET trainer_id=%s, manager_id=%s "
                                "WHERE slot_id=%s AND session_date=%s", (trainer_id, me, slot_id, day))
                    if new_type:
                        cur.execute("INSERT INTO special_sessions (slot_id, session_date, type_name) "
                                    "VALUES (%s,%s,%s)", (slot_id, day, type_name))
            if run(save, "האימון עודכן."):
                return redirect(url_for("manager.schedule", **{"from": day}))
    return render_template("manager/edit_session.html", s=s, types=types, type_name=type_name,
                           trainers=trainers, can_change_type=can_change_type)
