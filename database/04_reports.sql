-- FITTAU | 04 - The five management reports (no VIEWs)
-- "Held" session = its end time (start + 60 minutes) has already passed.
SET NAMES utf8mb4;

-- ===== Report 1: occupancy by fixed weekly slot =====
WITH per_session AS (
  SELECT s.slot_id, s.session_date, COUNT(r.registration_id) AS participants
    FROM training_sessions s
    JOIN weekly_slots w ON w.slot_id = s.slot_id
    LEFT JOIN registrations r ON r.slot_id = s.slot_id AND r.session_date = s.session_date
                             AND r.status = 'active'
   WHERE TIMESTAMP(s.session_date, w.start_time) + INTERVAL 60 MINUTE <= NOW()
   GROUP BY s.slot_id, s.session_date
)
SELECT ELT(w.day_of_week,'ראשון','שני','שלישי','רביעי','חמישי','שישי','שבת') AS day_name,
       TIME_FORMAT(w.start_time,'%H:%i')                    AS start_time,
       IF(w.kind='regular','רגיל','מיוחד')                  AS kind,
       COUNT(p.session_date)                                AS sessions_held,
       ROUND(COALESCE(AVG(p.participants),0),2)             AS avg_participants
  FROM weekly_slots w
  LEFT JOIN per_session p ON p.slot_id = w.slot_id
 GROUP BY w.slot_id, w.day_of_week, w.start_time, w.kind
 ORDER BY avg_participants DESC, w.day_of_week, w.start_time;

-- ===== Report 2: preferences by age group (age on the session date) =====
WITH age_groups AS (
  SELECT 1 AS g, 'עד 25' AS label, 0 AS lo, 25 AS hi
  UNION ALL SELECT 2,'26-35',26,35 UNION ALL SELECT 3,'36-45',36,45
  UNION ALL SELECT 4,'46-55',46,55 UNION ALL SELECT 5,'56 ומעלה',56,200
),
held AS (
  SELECT r.registration_id, r.trainee_id, r.amount_paid, s.kind, w.start_time,
         TIMESTAMPDIFF(YEAR, u.birth_date, s.session_date) AS age
    FROM registrations r
    JOIN training_sessions s ON s.slot_id = r.slot_id AND s.session_date = r.session_date
    JOIN weekly_slots w      ON w.slot_id = s.slot_id
    JOIN users u             ON u.id_number = r.trainee_id
   WHERE r.status = 'active'
     AND TIMESTAMP(s.session_date, w.start_time) + INTERVAL 60 MINUTE <= NOW()
)
SELECT a.label                                                      AS age_group,
       COUNT(DISTINCT h.trainee_id)                                 AS trainees,
       COUNT(h.registration_id)                                     AS registrations,
       COALESCE(SUM(h.kind = 'special'),0)                          AS special_regs,
       COALESCE(SUM(h.start_time < '12:00'),0)                      AS morning,
       COALESCE(SUM(h.start_time >= '12:00' AND h.start_time < '17:00'),0) AS noon,
       COALESCE(SUM(h.start_time >= '17:00'),0)                     AS evening,
       COALESCE(SUM(h.amount_paid),0)                               AS extra_payments
  FROM age_groups a
  LEFT JOIN held h ON h.age BETWEEN a.lo AND a.hi
 GROUP BY a.g, a.label
 ORDER BY a.g;

-- ===== Report 3: trainer activity =====
WITH held AS (
  SELECT s.slot_id, s.session_date, s.trainer_id, s.kind, COUNT(r.registration_id) AS regs
    FROM training_sessions s
    JOIN weekly_slots w ON w.slot_id = s.slot_id
    LEFT JOIN registrations r ON r.slot_id = s.slot_id AND r.session_date = s.session_date
                             AND r.status = 'active'
   WHERE TIMESTAMP(s.session_date, w.start_time) + INTERVAL 60 MINUTE <= NOW()
   GROUP BY s.slot_id, s.session_date, s.trainer_id, s.kind
)
SELECT t.full_name                                   AS trainer,
       SUM(h.kind='regular')                         AS regular_sessions,
       SUM(IF(h.kind='regular', h.regs, 0))          AS regular_regs,
       SUM(h.kind='special')                         AS special_sessions,
       SUM(IF(h.kind='special', h.regs, 0))          AS special_regs,
       COUNT(*)                                      AS total_sessions
  FROM held h
  JOIN trainers t ON t.id_number = h.trainer_id
 GROUP BY t.id_number, t.full_name
 ORDER BY total_sessions DESC, trainer;

-- ===== Report 4: use of the free special-session entitlement =====
-- Includes upcoming sessions: they already consume the month's entitlement.
SELECT u.full_name                                                   AS trainee,
       DATE_FORMAT(r.session_date,'%Y-%m')                           AS month,
       SUM(r.status='active')                                        AS active_special,
       SUM(r.status='active' AND r.amount_paid = 0)                  AS active_free,
       SUM(r.amount_paid > 0)                                        AS paid_regs_incl_cancelled,
       SUM(r.amount_paid)                                            AS extra_paid
  FROM registrations r
  JOIN training_sessions s ON s.slot_id = r.slot_id AND s.session_date = r.session_date
  JOIN users u             ON u.id_number = r.trainee_id
 WHERE s.kind = 'special'
 GROUP BY r.trainee_id, u.full_name, DATE_FORMAT(r.session_date,'%Y-%m')
 ORDER BY month, extra_paid DESC, trainee;

-- ===== Report 5: daily summary =====
WITH held AS (
  SELECT s.slot_id, s.session_date
    FROM training_sessions s
    JOIN weekly_slots w ON w.slot_id = s.slot_id
   WHERE TIMESTAMP(s.session_date, w.start_time) + INTERVAL 60 MINUTE <= NOW()
)
SELECT h.session_date                                        AS day,
       COUNT(DISTINCT h.slot_id)                             AS sessions_held,
       COALESCE(SUM(r.status = 'active'),0)                  AS active_regs,
       COALESCE(SUM(r.status = 'cancelled'),0)               AS cancelled_regs,
       COALESCE(SUM(r.amount_paid),0)                        AS extra_payments
  FROM held h
  LEFT JOIN registrations r ON r.slot_id = h.slot_id AND r.session_date = h.session_date
 GROUP BY h.session_date
 ORDER BY h.session_date;
