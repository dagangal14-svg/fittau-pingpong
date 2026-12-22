"""Small helper layer over PyMySQL: one connection per request."""
from contextlib import contextmanager
from datetime import datetime
from zoneinfo import ZoneInfo

import pymysql
from flask import g

import config


def now():
    """Current time in Israel (naive), also on servers that run in UTC."""
    return datetime.now(ZoneInfo(config.TIMEZONE)).replace(tzinfo=None, microsecond=0)


def connect(database=True):
    offset = datetime.now(ZoneInfo(config.TIMEZONE)).strftime("%z")   # e.g. +0200
    conn = pymysql.connect(
        host=config.DB_HOST, port=config.DB_PORT, user=config.DB_USER,
        password=config.DB_PASSWORD, database=config.DB_NAME if database else None,
        charset="utf8mb4", autocommit=True, cursorclass=pymysql.cursors.DictCursor,
        ssl_ca=config.DB_SSL_CA,
    )
    with conn.cursor() as cur:
        # makes NOW() inside queries and triggers return Israel time
        cur.execute("SET time_zone = %s", (offset[:3] + ":" + offset[3:],))
        cur.execute("SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
    return conn


def get_db():
    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(_error=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def query(sql, params=None):
    """Run a SELECT and return a list of dictionaries."""
    with get_db().cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def one(sql, params=None):
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql, params=None):
    with get_db().cursor() as cur:
        return cur.execute(sql, params)


@contextmanager
def transaction():
    """Commit if the block succeeds, roll back on any error."""
    conn = get_db()
    conn.begin()
    try:
        with conn.cursor() as cur:
            yield cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise
