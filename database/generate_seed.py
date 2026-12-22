"""Builds 03_seed.sql for the FITTAU ping-pong studio.

Usage:  python generate_seed.py                       (as of 2026-12-22 12:00)
        python generate_seed.py "2027-01-10 12:00"    (refresh before submitting)

The script simulates registrations in chronological order and obeys every
business rule, so the database triggers accept the whole file.
"""
import random
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

from werkzeug.security import generate_password_hash

AS_OF = datetime.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else datetime(2026, 12, 22, 12, 0)
FIRST_DAY, LAST_DAY = date(2026, 11, 29), date(2027, 1, 30)   # Sunday .. Saturday
rnd = random.Random(1100)   # table-tennis: first to 11 ...

# Demo logins (test data only) - put these in the submission file
MANAGER_PASSWORD = "Manager!2027"
TRAINEE_PASSWORD = "PingPong!2027"


def israeli_id(n):
    """9-digit id with a valid check digit."""
    body = f"{n:08d}"
    total = 0
    for i, ch in enumerate(body):
        v = int(ch) * (1 + i % 2)
        total += v - 9 if v > 9 else v
    return body + str((10 - total % 10) % 10)


def q(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)):
        return str(v)
    return "'" + str(v).replace("'", "''") + "'"


out = []


def insert(table, cols, rows):
    if rows:
        body = ",\n".join("  (" + ", ".join(q(v) for v in r) + ")" for r in rows)
        out.append(f"INSERT INTO {table} ({cols}) VALUES\n{body};\n")


# ---------------------------------------------------------------- managers
MANAGERS = [
    (israeli_id(90000001), "רוני שפיגל", "1988-03-14", "050-0001101", "roni@fittau.example"),
    (israeli_id(90000002), "אמיר דהאן", "1992-11-02", "050-0001102", "amir@fittau.example"),
    (israeli_id(90000003), "מיכל ברק-לוי", "1984-07-29", "050-0001103", "michal@fittau.example"),
]

# ---------------------------------------------------------------- trainers
T = {name: israeli_id(80000001 + i) for i, name in enumerate(
    ["לב גרינשטיין", "נועה אלבז", "יונתן מזרחי", "שירה קפלן",
     "ארז טנא", "מאיה פרידמן", "תומר ביטון", "גיל אדרי"])}
TRAINER_BIRTH = ["1969-05-11", "1996-02-23", "1990-09-05", "1999-12-17",
                 "1981-04-30", "1994-08-08", "2001-01-19", "1987-06-26"]
REMOVED, REMOVED_ON = T["גיל אדרי"], date(2026, 12, 15)
ASSIGNED_UNTIL = date(2026, 12, 29)   # sessions booked for him before he was removed

# ---------------------------------------------------------------- special types
# name: (difficulty, max participants, current price, previous price)
TYPES = {
    "אמנות ההגשה":                (2, 12, 55, 55),
    "מכונת הטופספין":             (4, 8, 75, 65),
    "חומת ההגנה: צ'ופ ובלוק":      (3, 10, 60, 60),
    "ריקוד הרגליים":              (3, 14, 50, 50),
    "זוגות: כימיה על השולחן":      (2, 16, 45, 45),
    "10:10 - משחק מנטלי":         (5, 6, 90, 80),
    "פינג-פונג זוהר בחושך":        (1, 20, 40, 40),
    "מלך השולחן":                 (4, 16, 65, 65),
    "סדנת יד חלשה":               (5, 8, 70, 70),   # new: no certified trainer yet
}
PRICE_CHANGE = datetime(2026, 12, 13, 8, 0)

CERTS = {
    "לב גרינשטיין": ["אמנות ההגשה", "חומת ההגנה: צ'ופ ובלוק", "10:10 - משחק מנטלי", "מלך השולחן"],
    "נועה אלבז":    ["אמנות ההגשה", "ריקוד הרגליים", "פינג-פונג זוהר בחושך"],
    "יונתן מזרחי":  ["מכונת הטופספין", "ריקוד הרגליים", "מלך השולחן"],
    "שירה קפלן":    ["זוגות: כימיה על השולחן", "פינג-פונג זוהר בחושך"],
    "ארז טנא":      ["מכונת הטופספין", "10:10 - משחק מנטלי", "חומת ההגנה: צ'ופ ובלוק"],
    "מאיה פרידמן":  ["זוגות: כימיה על השולחן", "אמנות ההגשה", "ריקוד הרגליים"],
    "תומר ביטון":   [],     # regular sessions only
    "גיל אדרי":     ["מלך השולחן", "מכונת הטופספין"],
}

# ---------------------------------------------------------------- weekly slots
# (day 1=Sunday, kind, start, popularity weight)
SLOTS = []
for d in (1, 3, 5):
    for start, w in (("07:00", 0.25), ("10:00", 0.8), ("13:00", 0.6), ("17:30", 2.0), ("19:30", 2.6)):
        SLOTS.append((d, "regular", start, w * (1.25 if d == 5 else 1)))
for d in (2, 4):
    for kind, start, w in (("regular", "08:00", 0.7), ("regular", "16:00", 1.1),
                           ("special", "18:30", 1.0), ("special", "20:00", 1.3)):
        SLOTS.append((d, kind, start, w))
SLOTS += [(6, "regular", "09:00", 1.6), (6, "regular", "11:00", 1.0), (7, "regular", "20:30", 1.8)]
SLOTS.sort(key=lambda s: (s[0], s[2]))
assert sum(s[1] == "regular" for s in SLOTS) == 22 and sum(s[1] == "special" for s in SLOTS) == 4

# ---------------------------------------------------------------- sessions
sessions = []
type_cycle = [t for t in TYPES if t != "סדנת יד חלשה"]
special_i, load = 0, {tid: 0 for tid in T.values()}
day = FIRST_DAY
while day <= LAST_DAY:
    dow = day.isoweekday() % 7 + 1
    for slot_id, (d, kind, start, weight) in enumerate(SLOTS, 1):
        if d != dow:
            continue
        type_name = None
        allowed = [t for n, t in T.items()
                   if t != REMOVED or day <= ASSIGNED_UNTIL]
        if kind == "special":
            type_name = type_cycle[special_i % len(type_cycle)]
            special_i += 1
            allowed = [t for n, t in T.items() if type_name in CERTS[n] and t in allowed]
        trainer = min(allowed, key=lambda t: load[t] + rnd.random() * 4)
        load[trainer] += 1
        start_dt = datetime.combine(day, time.fromisoformat(start))
        sessions.append(dict(slot=slot_id, date=day, kind=kind, type=type_name, start=start_dt,
                             weight=weight, trainer=trainer,
                             manager=rnd.choice(MANAGERS)[0],
                             cap=TYPES[type_name][1] if type_name else 20))
    day += timedelta(days=1)

# ---------------------------------------------------------------- trainees
FIRST = ("איתי נועם אורי עידו יובל אריאל דניאל רון עומר אלון גיא טל ליאור שחר מתן הילה נטע רותם "
         "ענבר יעל תמר אביגיל מאיה ליה שני עדן רוני אופיר דור קרן").split()
LAST = ("כהן לוי מזרחי פרץ ביטון אברהם פרידמן אזולאי מלכה דהן שפירא חדד גבאי קליין אוחיון סגל "
        "ברוך הראל נחום רוזן שחם אלקיים ויס טובול").split()
PLACES = [("תל אביב", ["אבן גבירול", "דיזנגוף", "לה גוורדיה"]), ("רמת גן", ["ביאליק", "ז'בוטינסקי"]),
          ("גבעתיים", ["כצנלסון", "ויצמן"]), ("הרצליה", ["סוקולוב", "בן גוריון"]),
          ("פתח תקווה", ["רוטשילד", "ההגנה"]), ("חולון", ["סוקולוב", "אילת"])]
# 55 active, 12 inactive, 4 waiting for approval
GROUPS = (["annual"] * 33 + ["monthly"] * 22 + ["expired"] * 8 + ["never"] * 2
          + ["unsigned"] * 2 + ["pending"] * 4)
AGE_BANDS = [(16, 25, 0.28), (26, 35, 0.27), (36, 45, 0.19), (46, 55, 0.14), (56, 72, 0.12)]

names = rnd.sample([f"{f} {l}" for f in FIRST for l in LAST], len(GROUPS))
trainees, purchases = [], []


def add_months(d, m):
    y, mo = divmod(d.month - 1 + m, 12)
    y, mo = d.year + y, mo + 1
    last = (date(y + mo // 12, mo % 12 + 1, 1) - timedelta(days=1)).day
    return date(y, mo, min(d.day, last))


def buy(tr, plan, when):
    """Apply the start-date rule and record the purchase."""
    last_end = tr["cover"][-1][1] if tr["cover"] else None
    start = when.date() if last_end is None or last_end < when.date() else last_end + timedelta(days=1)
    months = 12 if plan == "annual" else 1
    old = when < datetime(2026, 11, 1)          # prices went up on 1.11.2026
    price = {"annual": (2690, 2890), "monthly": (279, 299)}[plan][0 if old else 1]
    end = add_months(start, months) - timedelta(days=1)
    tr["cover"].append((start, end, when))
    purchases.append((tr["id"], "שנתי" if plan == "annual" else "חודשי",
                      when.strftime("%Y-%m-%d %H:%M:%S"), start.isoformat(), price))


def rand_dt(a, b):
    return a + timedelta(seconds=rnd.randint(0, int((b - a).total_seconds())))


for i, group in enumerate(GROUPS):
    lo, hi, _ = rnd.choices(AGE_BANDS, weights=[b[2] for b in AGE_BANDS])[0]
    age = rnd.randint(lo, hi)
    birth = date(2026 - age, rnd.randint(1, 12), rnd.randint(1, 28))
    city, streets = rnd.choice(PLACES)
    tr = dict(id=israeli_id(30000001 + i * 7), name=names[i], birth=birth, group=group, age=age,
              city=city, street=rnd.choice(streets), house=str(rnd.randint(1, 90)), cover=[],
              phone=f"05{rnd.choice('0248')}-000{2000 + i}", email=f"player{i + 1:02d}@fittau.example",
              signed=group not in ("unsigned",) and not (group == "pending" and i % 2),
              approved=group != "pending",
              eager=rnd.choice([0.5, 0.8, 1.0, 1.0, 1.3, 1.6]),
              fan=rnd.random() < 0.28)        # "fans" love special sessions and pay extra
    if group == "annual":
        first = rand_dt(datetime(2026, 4, 1, 8), datetime(2026, 11, 10, 21))
        buy(tr, "annual", first)
    elif group in ("monthly", "unsigned"):
        first = rand_dt(datetime(2026, 10, 20, 8), datetime(2026, 11, 14, 21))
        buy(tr, "monthly", first)
        while tr["cover"][-1][1] < AS_OF.date() + timedelta(days=75):   # renewals
            due = datetime.combine(tr["cover"][-1][1], time(20)) - timedelta(days=rnd.randint(1, 6))
            when = min(due, rand_dt(AS_OF - timedelta(days=3), AS_OF))
            buy(tr, "monthly", max(when, tr["cover"][-1][2] + timedelta(minutes=3)))
    elif group == "expired":
        first = rand_dt(datetime(2026, 10, 25, 8), datetime(2026, 11, 18, 21))
        buy(tr, "monthly", first)
    else:
        first = AS_OF - timedelta(days=rnd.randint(1, 9))
    tr["signup"] = (first - timedelta(days=rnd.randint(1, 20))).date()
    if group in ("never", "pending"):
        tr["signup"] = first.date()
    trainees.append(tr)

# ---------------------------------------------------------------- registrations
past = [s for s in sessions if s["start"] < AS_OF and s["slot"] in (1, 6, 11)]
empty = {(s["slot"], s["date"]) for s in rnd.sample(past, 3)}   # nobody shows up at 07:00
target = next(s for s in sessions                     # one full special session for demos
              if s["kind"] == "special" and s["start"] > AS_OF + timedelta(days=2) and s["cap"] <= 14)


def age_taste(age, s):
    h = s["start"].hour
    if age >= 46:
        return 2.2 if h < 12 else (1.0 if h < 17 else 0.6)
    if age <= 25:
        return 0.35 if h < 12 else (1.0 if h < 17 else 1.8)
    return 0.6 if h < 12 else (0.7 if h < 17 else 1.6)


def pick(pool, weights, k):
    keyed = sorted(zip(pool, weights), key=lambda p: rnd.random() ** (1 / p[1]), reverse=True)
    return [p[0] for p in keyed[:k]]


def covered(tr, when):
    return any(a <= when.date() <= b and bought <= when for a, b, bought in tr["cover"])


def sign_time(s):
    lead = min(rnd.expovariate(1 / 3.5), 13.8)          # days before the session
    return (s["start"] - timedelta(days=lead, minutes=rnd.randint(20, 90))).replace(microsecond=0)


events = []   # (when, order, trainee, session)
weeks = sorted({s["date"] - timedelta(days=s["date"].isoweekday() % 7) for s in sessions})
players = [t for t in trainees if t["approved"] and t["signed"] and t["cover"]]
for tr in players:
    for wk in weeks:
        week = [s for s in sessions if 0 <= (s["date"] - wk).days < 7
                and (s["slot"], s["date"]) not in empty]
        for kind, n in (("regular", min(3, round(rnd.uniform(0.9, 3.4) * tr["eager"]))),
                        ("special", rnd.choice([1, 2, 2, 3]) if tr["fan"]
                         else rnd.choice([0, 0, 0, 1]))):
            pool = [s for s in week if s["kind"] == kind]
            for s in pick(pool, [s["weight"] * age_taste(tr["age"], s) for s in pool], n):
                when = sign_time(s)
                if when <= AS_OF and covered(tr, when):
                    events.append((when, rnd.random(), tr, s))
for tr in rnd.sample([p for p in players if p["group"] in ("annual", "monthly")], 30):
    events.append((AS_OF - timedelta(minutes=rnd.randint(1, 600)), 2.0, tr, target))
events.sort(key=lambda e: (e[0], e[1]))

regs, seen = [], set()


def active_at(r, when):
    return r["cancel"] is None or r["cancel"] > when


for when, _, tr, s in events:
    key = (tr["id"], s["slot"], s["date"])
    if key in seen or not covered(tr, when):
        continue
    if sum(r["s"] is s and active_at(r, when) for r in regs) >= s["cap"]:
        continue
    mine = [r for r in regs if r["t"] == tr["id"] and r["s"]["kind"] == s["kind"] and active_at(r, when)]
    paid = 0
    if s["kind"] == "regular":
        week_of = lambda d: d - timedelta(days=d.isoweekday() % 7)
        if sum(week_of(r["s"]["date"]) == week_of(s["date"]) for r in mine) >= 3:
            continue
    else:
        free = sum(r["paid"] == 0 and (r["s"]["date"].year, r["s"]["date"].month)
                   == (s["date"].year, s["date"].month) for r in mine)
        if free >= 2:
            if not tr["fan"] and rnd.random() < 0.6:     # declined to pay
                continue
            _, _, new_price, old_price = TYPES[s["type"]]
            paid = old_price if when < PRICE_CHANGE else new_price
    cancel = None
    latest = min(s["start"] - timedelta(minutes=5), AS_OF)
    if s is not target and latest > when + timedelta(minutes=10) and rnd.random() < 0.11:
        cancel = rand_dt(when + timedelta(minutes=5), latest)
    seen.add(key)
    regs.append(dict(t=tr["id"], s=s, when=when, cancel=cancel, paid=paid))

# ---------------------------------------------------------------- write SQL
manager_hash = generate_password_hash(MANAGER_PASSWORD)
trainee_hash = generate_password_hash(TRAINEE_PASSWORD)

out.append(f"""-- FITTAU | 03 - Seed data (generated by generate_seed.py, as of {AS_OF:%Y-%m-%d %H:%M})
-- Demo logins (test data only):
--   managers: roni@fittau.example / amir@fittau.example   password: {MANAGER_PASSWORD}
--   trainees: player01@fittau.example, player02@...       password: {TRAINEE_PASSWORD}
SET NAMES utf8mb4;
START TRANSACTION;
""")
insert("users", "id_number, full_name, birth_date, phone, email, password_hash, user_type",
       [(m[0], m[1], m[2], m[3], m[4], manager_hash, "manager") for m in MANAGERS]
       + [(t["id"], t["name"], t["birth"].isoformat(), t["phone"], t["email"], trainee_hash, "trainee")
          for t in trainees])
insert("managers", "id_number", [(m[0],) for m in MANAGERS])
insert("trainees", "id_number, city, street, house_number, signup_date, health_signed, is_approved",
       [(t["id"], t["city"], t["street"], t["house"], t["signup"].isoformat(), t["signed"], t["approved"])
        for t in trainees])
insert("plans", "plan_name, duration_months, price", [("חודשי", 1, 299), ("שנתי", 12, 2890)])
purchases.sort(key=lambda p: (p[2], p[3]))
insert("purchases", "trainee_id, plan_name, purchased_at, start_date, amount_paid", purchases)
insert("trainers", "id_number, full_name, phone, birth_date",
       [(tid, n, f"052-000{3000 + i}", TRAINER_BIRTH[i]) for i, (n, tid) in enumerate(T.items())])
insert("special_types", "type_name, difficulty, max_participants, price",
       [(n, v[0], v[1], v[2]) for n, v in TYPES.items()])
insert("certifications", "trainer_id, type_name", [(T[n], t) for n, ts in CERTS.items() for t in ts])
insert("weekly_slots", "slot_id, day_of_week, kind, start_time",
       [(i, s[0], s[1], s[2]) for i, s in enumerate(SLOTS, 1)])
insert("training_sessions", "slot_id, session_date, kind, trainer_id, manager_id",
       [(s["slot"], s["date"].isoformat(), s["kind"], s["trainer"], s["manager"]) for s in sessions])
insert("regular_sessions", "slot_id, session_date",
       [(s["slot"], s["date"].isoformat()) for s in sessions if s["kind"] == "regular"])
insert("special_sessions", "slot_id, session_date, type_name",
       [(s["slot"], s["date"].isoformat(), s["type"]) for s in sessions if s["kind"] == "special"])
insert("registrations",
       "trainee_id, slot_id, session_date, registered_at, status, cancelled_at, amount_paid",
       [(r["t"], r["s"]["slot"], r["s"]["date"].isoformat(), f"{r['when']:%Y-%m-%d %H:%M:%S}",
         "cancelled" if r["cancel"] else "active",
         f"{r['cancel']:%Y-%m-%d %H:%M:%S}" if r["cancel"] else None, r["paid"]) for r in regs])
out.append("-- removed only after his past assignments were loaded\n"
           f"UPDATE trainers SET removed_on = '{REMOVED_ON}' WHERE id_number = '{REMOVED}';\nCOMMIT;\n")

Path(__file__).with_name("03_seed.sql").write_text("\n".join(out), encoding="utf-8")
print(f"trainees={len(trainees)} purchases={len(purchases)} sessions={len(sessions)} "
      f"registrations={len(regs)} cancelled={sum(r['cancel'] is not None for r in regs)} "
      f"paid={sum(r['paid'] > 0 for r in regs)}")
