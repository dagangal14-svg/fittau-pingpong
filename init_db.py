"""Creates the tables, triggers and demo data.

    python init_db.py           first time
    python init_db.py --reset   delete everything and load again
"""
import sys
from pathlib import Path

import config
import db

FOLDER = Path(__file__).resolve().parent / "database"


def statements(path):
    """Split a .sql file into statements, honouring DELIMITER like the mysql client."""
    delimiter, buffer = ";", []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not buffer and (not stripped or stripped.startswith("--")):
            continue
        if stripped.upper().startswith("DELIMITER "):
            delimiter = stripped.split()[1]
            continue
        buffer.append(line)
        if stripped.endswith(delimiter):
            yield "\n".join(buffer).rstrip()[: -len(delimiter)]
            buffer = []


def main():
    try:
        server = db.connect(database=False)
        with server.cursor() as cur:
            cur.execute(f"CREATE DATABASE IF NOT EXISTS `{config.DB_NAME}` CHARACTER SET utf8mb4")
        server.close()
    except db.pymysql.MySQLError as error:
        print("Could not create the database, trying to use an existing one:", error)

    conn = db.connect()
    with conn.cursor() as cur:
        cur.execute("SHOW TABLES LIKE 'users'")
        if cur.fetchone() and "--reset" not in sys.argv:
            sys.exit("The tables already exist. Run 'python init_db.py --reset' to delete and reload them.")
        for name in ("01_schema.sql", "02_triggers.sql", "03_seed.sql"):
            print("Running", name)
            for sql in statements(FOLDER / name):
                cur.execute(sql)
    conn.close()
    print("Done. Demo logins are written at the top of database/03_seed.sql")


if __name__ == "__main__":
    main()
