"""Management dashboard: key figures, charts and the five SQL reports."""
import re
from pathlib import Path

from flask import Blueprint, abort, render_template

import db
import helpers

bp = Blueprint("reports", __name__, url_prefix="/manager/reports")

# The report queries live in one place: database/04_reports.sql
_SQL = (Path(__file__).resolve().parent.parent / "database" / "04_reports.sql").read_text(encoding="utf-8")
QUERIES = [q.strip().rstrip(";") for q in re.split(r"-- ===== Report \d.*=====", _SQL)[1:]]

# title, Hebrew column names, (label column, value column) for the bar chart
REPORTS = [
    ("תפוסה לפי מועד קבוע",
     ["יום", "שעה", "סוג", "אימונים שהתקיימו", "ממוצע משתתפים"], ((0, 1), 4)),
    ("העדפות לפי קבוצת גיל",
     ["קבוצת גיל", "מתאמנים", "הרשמות", "מיוחדים", "בוקר", "צהריים", "ערב", "תשלומים (₪)"], ((0,), 2)),
    ("פעילות מאמנים",
     ["מאמן", "רגילים", "הרשמות לרגילים", "מיוחדים", "הרשמות למיוחדים", "סה\"כ אימונים"], ((0,), 5)),
    ("ניצול זכאות לאימונים מיוחדים",
     ["מתאמן", "חודש", "הרשמות פעילות", "ללא תשלום", "בתשלום (כולל בוטלו)", "שולם (₪)"], None),
    ("סיכום יומי",
     ["תאריך", "אימונים", "הרשמות פעילות", "בוטלו", "תשלומים נוספים (₪)"], ((0,), 2)),
]


def key_figures():
    today, now = db.now().date(), db.now()
    members = db.one(
        """SELECT COALESCE(SUM(state = 'active'), 0) AS active,
                  COALESCE(SUM(state = 'inactive'), 0) AS inactive,
                  COALESCE(SUM(state = 'pending'), 0) AS pending
             FROM (SELECT CASE WHEN NOT t.is_approved THEN 'pending'
                     WHEN t.health_signed AND EXISTS (
                          SELECT 1 FROM purchases p JOIN plans pl USING (plan_name)
                           WHERE p.trainee_id = t.id_number AND %s BETWEEN p.start_date
                             AND p.start_date + INTERVAL pl.duration_months MONTH - INTERVAL 1 DAY)
                     THEN 'active' ELSE 'inactive' END AS state FROM trainees t) x""", (today,))
    regs = db.one("""SELECT COUNT(*) AS total, COALESCE(SUM(status = 'cancelled'), 0) AS cancelled,
                            COALESCE(SUM(amount_paid), 0) AS extra FROM registrations""")
    occupancy = db.one(
        """SELECT AVG(taken / capacity) * 100 AS pct FROM (
             SELECT COALESCE(st.max_participants, 20) AS capacity,
                    (SELECT COUNT(*) FROM registrations r WHERE r.slot_id = s.slot_id
                        AND r.session_date = s.session_date AND r.status = 'active') AS taken
               FROM training_sessions s JOIN weekly_slots w ON w.slot_id = s.slot_id
               LEFT JOIN special_sessions ss ON ss.slot_id = s.slot_id AND ss.session_date = s.session_date
               LEFT JOIN special_types st ON st.type_name = ss.type_name
              WHERE TIMESTAMP(s.session_date, w.start_time) + INTERVAL 60 MINUTE <= %s) x""", (now,))
    revenue = db.one("SELECT COALESCE(SUM(amount_paid), 0) AS total FROM purchases")["total"]
    monthly = db.query(
        """SELECT month, SUM(subs) AS subs, SUM(extra) AS extra FROM (
             SELECT DATE_FORMAT(purchased_at, '%Y-%m') AS month, amount_paid AS subs, 0 AS extra FROM purchases
             UNION ALL
             SELECT DATE_FORMAT(registered_at, '%Y-%m'), 0, amount_paid FROM registrations) x
           GROUP BY month ORDER BY month""")
    return {**members, **regs, "occupancy": occupancy["pct"] or 0, "revenue": revenue, "monthly": monthly}


@bp.route("/")
@helpers.manager_required
def dashboard():
    kpi = key_figures()
    top = max((m["subs"] + m["extra"] for m in kpi["monthly"]), default=1) or 1
    return render_template("manager/dashboard.html", k=kpi, top=top,
                           titles=[r[0] for r in REPORTS])


@bp.route("/<int:number>")
@helpers.manager_required
def report(number):
    if not 1 <= number <= len(REPORTS):
        abort(404)
    title, columns, chart = REPORTS[number - 1]
    rows = [list(r.values()) for r in db.query(QUERIES[number - 1])]
    bars = []
    if chart and rows:
        labels, value = chart
        data = rows[-21:] if number == 5 else rows     # daily chart: last three weeks
        top = max(float(r[value]) for r in data) or 1
        bars = [(" ".join(str(r[i]) for i in labels), r[value], 100 * float(r[value]) / top) for r in data]
    return render_template("manager/report.html", title=title, columns=columns, rows=rows, bars=bars,
                           number=number, value_name=columns[chart[1]] if chart else "",
                           sql=QUERIES[number - 1])
