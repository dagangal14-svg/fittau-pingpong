-- FITTAU Ping-Pong Studio | 01 - Schema (MySQL 8.0)
-- Running this file again DROPS and rebuilds these tables.
SET NAMES utf8mb4;

DROP TABLE IF EXISTS registrations, special_sessions, regular_sessions, training_sessions,
  weekly_slots, certifications, special_types, trainers, purchases, plans,
  trainees, managers, users;

-- ---------------- Users (disjoint + total specialization) ----------------
CREATE TABLE users (
  id_number     CHAR(9)      NOT NULL,
  full_name     VARCHAR(80)  NOT NULL,
  birth_date    DATE         NOT NULL,
  phone         VARCHAR(15)  NOT NULL,
  email         VARCHAR(120) NOT NULL,
  password_hash VARCHAR(255) NOT NULL,
  user_type     ENUM('trainee','manager') NOT NULL,
  PRIMARY KEY (id_number),
  UNIQUE KEY uq_users_email (email),
  UNIQUE KEY uq_users_type (id_number, user_type),
  CONSTRAINT chk_users_id CHECK (id_number REGEXP '^[0-9]{9}$')
);

CREATE TABLE managers (
  id_number CHAR(9) NOT NULL,
  user_type ENUM('trainee','manager') NOT NULL DEFAULT 'manager',
  PRIMARY KEY (id_number),
  CONSTRAINT chk_managers_type CHECK (user_type = 'manager'),
  CONSTRAINT fk_managers_user FOREIGN KEY (id_number, user_type)
    REFERENCES users (id_number, user_type)
);

CREATE TABLE trainees (
  id_number         CHAR(9)     NOT NULL,
  user_type         ENUM('trainee','manager') NOT NULL DEFAULT 'trainee',
  city              VARCHAR(50) NOT NULL,
  street            VARCHAR(60) NOT NULL,
  house_number      VARCHAR(10) NOT NULL,
  signup_date       DATE        NOT NULL,
  health_signed     BOOLEAN     NOT NULL DEFAULT FALSE,
  is_approved       BOOLEAN     NOT NULL DEFAULT FALSE,
  PRIMARY KEY (id_number),
  CONSTRAINT chk_trainees_type CHECK (user_type = 'trainee'),
  CONSTRAINT fk_trainees_user FOREIGN KEY (id_number, user_type)
    REFERENCES users (id_number, user_type)
);

-- ---------------- Subscriptions ----------------
CREATE TABLE plans (
  plan_name       VARCHAR(20)  NOT NULL,
  duration_months TINYINT      NOT NULL,
  price           DECIMAL(8,2) NOT NULL,
  PRIMARY KEY (plan_name),
  CONSTRAINT chk_plans CHECK (duration_months > 0 AND price > 0)
);

-- end date is a derived attribute: start_date + duration_months - 1 day
CREATE TABLE purchases (
  purchase_id  INT          NOT NULL AUTO_INCREMENT,
  trainee_id   CHAR(9)      NOT NULL,
  plan_name    VARCHAR(20)  NOT NULL,
  purchased_at DATETIME     NOT NULL,
  start_date   DATE         NOT NULL,
  amount_paid  DECIMAL(8,2) NOT NULL,
  PRIMARY KEY (purchase_id),
  UNIQUE KEY uq_purchase_start (trainee_id, start_date),
  CONSTRAINT chk_purchases CHECK (amount_paid >= 0 AND start_date >= DATE(purchased_at)),
  CONSTRAINT fk_purchases_trainee FOREIGN KEY (trainee_id) REFERENCES trainees (id_number),
  CONSTRAINT fk_purchases_plan    FOREIGN KEY (plan_name)  REFERENCES plans (plan_name)
);

-- ---------------- Trainers & special types ----------------
CREATE TABLE trainers (
  id_number  CHAR(9)     NOT NULL,
  full_name  VARCHAR(80) NOT NULL,
  phone      VARCHAR(15) NOT NULL,
  birth_date DATE        NOT NULL,
  removed_on DATE            NULL,          -- NULL = active trainer
  PRIMARY KEY (id_number)
);

CREATE TABLE special_types (
  type_name        VARCHAR(60)  NOT NULL,
  difficulty       TINYINT      NOT NULL,
  max_participants TINYINT      NOT NULL,
  price            DECIMAL(8,2) NOT NULL,
  PRIMARY KEY (type_name),
  CONSTRAINT chk_type_difficulty CHECK (difficulty BETWEEN 1 AND 5),
  CONSTRAINT chk_type_capacity   CHECK (max_participants BETWEEN 1 AND 20),
  CONSTRAINT chk_type_price      CHECK (price > 0)
);

CREATE TABLE certifications (          -- M:N trainer <-> special type
  trainer_id CHAR(9)     NOT NULL,
  type_name  VARCHAR(60) NOT NULL,
  PRIMARY KEY (trainer_id, type_name),
  CONSTRAINT fk_cert_trainer FOREIGN KEY (trainer_id) REFERENCES trainers (id_number),
  CONSTRAINT fk_cert_type    FOREIGN KEY (type_name)  REFERENCES special_types (type_name)
);

-- ---------------- Weekly timetable & sessions ----------------
CREATE TABLE weekly_slots (
  slot_id     TINYINT NOT NULL,
  day_of_week TINYINT NOT NULL,        -- 1 = Sunday ... 7 = Saturday (like DAYOFWEEK)
  kind        ENUM('regular','special') NOT NULL,
  start_time  TIME    NOT NULL,        -- every session lasts 60 minutes
  PRIMARY KEY (slot_id),
  UNIQUE KEY uq_slot_time (day_of_week, start_time),
  UNIQUE KEY uq_slot_kind (slot_id, kind),
  CONSTRAINT chk_slot_day CHECK (day_of_week BETWEEN 1 AND 7)
);

-- weak entity: identified by the fixed slot + date
CREATE TABLE training_sessions (
  slot_id      TINYINT NOT NULL,
  session_date DATE    NOT NULL,
  kind         ENUM('regular','special') NOT NULL,
  trainer_id   CHAR(9) NOT NULL,
  manager_id   CHAR(9) NOT NULL,       -- manager who made the latest assignment
  PRIMARY KEY (slot_id, session_date),
  UNIQUE KEY uq_session_kind (slot_id, session_date, kind),
  KEY ix_session_date (session_date),
  CONSTRAINT fk_session_slot    FOREIGN KEY (slot_id, kind) REFERENCES weekly_slots (slot_id, kind),
  CONSTRAINT fk_session_trainer FOREIGN KEY (trainer_id) REFERENCES trainers (id_number),
  CONSTRAINT fk_session_manager FOREIGN KEY (manager_id) REFERENCES managers (id_number)
);

CREATE TABLE regular_sessions (
  slot_id      TINYINT NOT NULL,
  session_date DATE    NOT NULL,
  kind         ENUM('regular','special') NOT NULL DEFAULT 'regular',
  PRIMARY KEY (slot_id, session_date),
  CONSTRAINT chk_regular_kind CHECK (kind = 'regular'),
  CONSTRAINT fk_regular_session FOREIGN KEY (slot_id, session_date, kind)
    REFERENCES training_sessions (slot_id, session_date, kind)
);

CREATE TABLE special_sessions (
  slot_id      TINYINT     NOT NULL,
  session_date DATE        NOT NULL,
  kind         ENUM('regular','special') NOT NULL DEFAULT 'special',
  type_name    VARCHAR(60) NOT NULL,
  PRIMARY KEY (slot_id, session_date),
  CONSTRAINT chk_special_kind CHECK (kind = 'special'),
  CONSTRAINT fk_special_session FOREIGN KEY (slot_id, session_date, kind)
    REFERENCES training_sessions (slot_id, session_date, kind),
  CONSTRAINT fk_special_type FOREIGN KEY (type_name) REFERENCES special_types (type_name)
);

-- ---------------- Registrations ----------------
CREATE TABLE registrations (
  registration_id INT          NOT NULL AUTO_INCREMENT,
  trainee_id      CHAR(9)      NOT NULL,
  slot_id         TINYINT      NOT NULL,
  session_date    DATE         NOT NULL,
  registered_at   DATETIME     NOT NULL,
  status          ENUM('active','cancelled') NOT NULL DEFAULT 'active',
  cancelled_at    DATETIME         NULL,
  amount_paid     DECIMAL(8,2) NOT NULL DEFAULT 0,
  PRIMARY KEY (registration_id),
  UNIQUE KEY uq_reg_once (trainee_id, slot_id, session_date),   -- no re-registration after cancel
  KEY ix_reg_session (slot_id, session_date),
  CONSTRAINT chk_reg_cancel CHECK (
       (status = 'active'    AND cancelled_at IS NULL)
    OR (status = 'cancelled' AND cancelled_at IS NOT NULL AND cancelled_at >= registered_at)),
  CONSTRAINT chk_reg_amount CHECK (amount_paid >= 0),
  CONSTRAINT fk_reg_trainee FOREIGN KEY (trainee_id) REFERENCES trainees (id_number),
  CONSTRAINT fk_reg_session FOREIGN KEY (slot_id, session_date)
    REFERENCES training_sessions (slot_id, session_date)
);
