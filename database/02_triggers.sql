-- FITTAU | 02 - Business rules enforced in the database
-- Run after 01_schema.sql (mysql client or Workbench, because of DELIMITER).
-- Registration checks are evaluated "as of registered_at", so historical data is validated too.
SET NAMES utf8mb4;
DELIMITER $$

-- Fixed slots can never be changed
CREATE TRIGGER trg_slot_no_update BEFORE UPDATE ON weekly_slots FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Weekly slots cannot be changed'$$
CREATE TRIGGER trg_slot_no_delete BEFORE DELETE ON weekly_slots FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Weekly slots cannot be deleted'$$

-- Purchase: approved trainee only; starts today, or the day after the last bought period
CREATE TRIGGER trg_purchase_ins BEFORE INSERT ON purchases FOR EACH ROW
BEGIN
  DECLARE v_last_end DATE;
  IF NOT EXISTS (SELECT 1 FROM trainees WHERE id_number = NEW.trainee_id AND is_approved) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Trainee is not approved yet';
  END IF;
  SELECT MAX(p.start_date + INTERVAL pl.duration_months MONTH - INTERVAL 1 DAY) INTO v_last_end
    FROM purchases p JOIN plans pl USING (plan_name)
   WHERE p.trainee_id = NEW.trainee_id;
  IF NEW.start_date <> IF(v_last_end IS NULL OR v_last_end < DATE(NEW.purchased_at),
                          DATE(NEW.purchased_at), v_last_end + INTERVAL 1 DAY) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Wrong subscription start date';
  END IF;
END$$

-- Scheduling: date must match the slot weekday, removed trainers cannot be assigned
CREATE TRIGGER trg_session_ins BEFORE INSERT ON training_sessions FOR EACH ROW
BEGIN
  IF DAYOFWEEK(NEW.session_date) <> (SELECT day_of_week FROM weekly_slots WHERE slot_id = NEW.slot_id) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Date does not match the slot weekday';
  END IF;
  IF EXISTS (SELECT 1 FROM trainers WHERE id_number = NEW.trainer_id AND removed_on IS NOT NULL) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Trainer was removed from the studio';
  END IF;
END$$

CREATE TRIGGER trg_session_upd BEFORE UPDATE ON training_sessions FOR EACH ROW
BEGIN
  DECLARE v_start TIME;
  SELECT start_time INTO v_start FROM weekly_slots WHERE slot_id = OLD.slot_id;
  IF NEW.slot_id <> OLD.slot_id OR NEW.session_date <> OLD.session_date THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'A session cannot be moved';
  END IF;
  IF NEW.trainer_id <> OLD.trainer_id THEN
    IF TIMESTAMP(OLD.session_date, v_start) <= NOW() THEN
      SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Trainer can be replaced only in future sessions';
    END IF;
    IF EXISTS (SELECT 1 FROM trainers WHERE id_number = NEW.trainer_id AND removed_on IS NOT NULL) THEN
      SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Trainer was removed from the studio';
    END IF;
    IF EXISTS (SELECT 1 FROM special_sessions ss
                WHERE ss.slot_id = OLD.slot_id AND ss.session_date = OLD.session_date
                  AND NOT EXISTS (SELECT 1 FROM certifications c
                                   WHERE c.trainer_id = NEW.trainer_id AND c.type_name = ss.type_name)) THEN
      SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Trainer is not certified for this type';
    END IF;
  END IF;
END$$

-- Special session: the assigned trainer must be certified
CREATE TRIGGER trg_special_ins BEFORE INSERT ON special_sessions FOR EACH ROW
BEGIN
  IF NOT EXISTS (SELECT 1 FROM training_sessions s JOIN certifications c ON c.trainer_id = s.trainer_id
                  WHERE s.slot_id = NEW.slot_id AND s.session_date = NEW.session_date
                    AND c.type_name = NEW.type_name) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Trainer is not certified for this type';
  END IF;
END$$

-- Special type of a session can change only while it has no active registrations
CREATE TRIGGER trg_special_upd BEFORE UPDATE ON special_sessions FOR EACH ROW
BEGIN
  IF NEW.type_name <> OLD.type_name THEN
    IF EXISTS (SELECT 1 FROM registrations r WHERE r.slot_id = OLD.slot_id
                AND r.session_date = OLD.session_date AND r.status = 'active') THEN
      SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Session already has active registrations';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM training_sessions s JOIN certifications c ON c.trainer_id = s.trainer_id
                    WHERE s.slot_id = NEW.slot_id AND s.session_date = NEW.session_date
                      AND c.type_name = NEW.type_name) THEN
      SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Trainer is not certified for this type';
    END IF;
  END IF;
END$$

-- A certification cannot be removed while a future session depends on it
CREATE TRIGGER trg_cert_del BEFORE DELETE ON certifications FOR EACH ROW
BEGIN
  IF EXISTS (SELECT 1 FROM special_sessions ss
               JOIN training_sessions s USING (slot_id, session_date)
               JOIN weekly_slots w ON w.slot_id = s.slot_id
              WHERE s.trainer_id = OLD.trainer_id AND ss.type_name = OLD.type_name
                AND TIMESTAMP(s.session_date, w.start_time) > NOW()) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Trainer is assigned to a future session of this type';
  END IF;
END$$

-- Registration rules
CREATE TRIGGER trg_reg_ins BEFORE INSERT ON registrations FOR EACH ROW
BEGIN
  DECLARE v_kind VARCHAR(10);
  DECLARE v_start DATETIME;
  DECLARE v_capacity INT DEFAULT 20;
  DECLARE v_count INT;

  SELECT s.kind, TIMESTAMP(s.session_date, w.start_time) INTO v_kind, v_start
    FROM training_sessions s JOIN weekly_slots w ON w.slot_id = s.slot_id
   WHERE s.slot_id = NEW.slot_id AND s.session_date = NEW.session_date;

  IF NEW.registered_at >= v_start OR v_start > NEW.registered_at + INTERVAL 14 DAY THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Outside the registration window';
  END IF;

  IF NOT EXISTS (SELECT 1 FROM trainees t
                   JOIN purchases p ON p.trainee_id = t.id_number
                   JOIN plans pl USING (plan_name)
                  WHERE t.id_number = NEW.trainee_id AND t.is_approved AND t.health_signed
                    AND p.purchased_at <= NEW.registered_at
                    AND DATE(NEW.registered_at) BETWEEN p.start_date
                        AND p.start_date + INTERVAL pl.duration_months MONTH - INTERVAL 1 DAY) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'No valid subscription';
  END IF;

  IF v_kind = 'special' THEN
    SELECT t.max_participants INTO v_capacity
      FROM special_sessions ss JOIN special_types t USING (type_name)
     WHERE ss.slot_id = NEW.slot_id AND ss.session_date = NEW.session_date;
  END IF;
  SELECT COUNT(*) INTO v_count FROM registrations r
   WHERE r.slot_id = NEW.slot_id AND r.session_date = NEW.session_date
     AND (r.cancelled_at IS NULL OR r.cancelled_at > NEW.registered_at);
  IF v_count >= v_capacity THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Session is full';
  END IF;

  IF v_kind = 'regular' THEN
    -- at most 3 active regular registrations per Sunday-Saturday week
    SELECT COUNT(*) INTO v_count
      FROM registrations r JOIN training_sessions s USING (slot_id, session_date)
     WHERE r.trainee_id = NEW.trainee_id AND s.kind = 'regular'
       AND (r.cancelled_at IS NULL OR r.cancelled_at > NEW.registered_at)
       AND r.session_date - INTERVAL (DAYOFWEEK(r.session_date) - 1) DAY
         = NEW.session_date - INTERVAL (DAYOFWEEK(NEW.session_date) - 1) DAY;
    IF v_count >= 3 THEN
      SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Weekly limit of 3 regular sessions reached';
    END IF;
    IF NEW.amount_paid <> 0 THEN
      SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Regular sessions are not charged';
    END IF;
  ELSE
    -- 2 free special registrations per calendar month of the SESSION date
    SELECT COUNT(*) INTO v_count
      FROM registrations r JOIN training_sessions s USING (slot_id, session_date)
     WHERE r.trainee_id = NEW.trainee_id AND s.kind = 'special' AND r.amount_paid = 0
       AND (r.cancelled_at IS NULL OR r.cancelled_at > NEW.registered_at)
       AND DATE_FORMAT(r.session_date, '%Y-%m') = DATE_FORMAT(NEW.session_date, '%Y-%m');
    IF (v_count < 2 AND NEW.amount_paid <> 0) OR (v_count >= 2 AND NEW.amount_paid = 0) THEN
      SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Wrong payment for special session';
    END IF;
  END IF;
END$$

-- The only allowed change: cancel an active registration before the session starts
CREATE TRIGGER trg_reg_upd BEFORE UPDATE ON registrations FOR EACH ROW
BEGIN
  IF OLD.status <> 'active' OR NEW.status <> 'cancelled'
     OR NEW.amount_paid <> OLD.amount_paid OR NEW.trainee_id <> OLD.trainee_id
     OR NEW.slot_id <> OLD.slot_id OR NEW.session_date <> OLD.session_date
     OR NEW.registered_at <> OLD.registered_at THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Only cancelling an active registration is allowed';
  END IF;
  IF NEW.cancelled_at >= (SELECT TIMESTAMP(OLD.session_date, start_time)
                            FROM weekly_slots WHERE slot_id = OLD.slot_id) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Session already started';
  END IF;
END$$

CREATE TRIGGER trg_reg_no_delete BEFORE DELETE ON registrations FOR EACH ROW
  SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Registrations are never deleted'$$

DELIMITER ;
