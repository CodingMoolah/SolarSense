import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime

fields = [
    "voltage", "state", "temperature", "humidity", "altitude",
    "min_v", "max_v", "avg_v", "ripple", "v_trend", "nom_pct", "sun_min", "thermal_loss",
    "pressure", "dew_point", "heat_index", "abs_humidity", "vpd", "air_density",
]
chart_fields = ["voltage", "temperature", "humidity", "pressure"]

db_path = None


def to_iso(ts):
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


@contextmanager
def connect():
    db = sqlite3.connect(db_path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("pragma journal_mode=wal")
    try:
        with db:
            yield db
    finally:
        db.close()


def init(path):
    global db_path
    db_path = path
    columns = ", ".join(f"{name} {'text' if name == 'state' else 'real'}" for name in fields)
    with connect() as db:
        db.executescript(f"""
            create table if not exists readings (id integer primary key, ts real not null, {columns});
            create index if not exists readings_ts on readings (ts);
            create table if not exists alerts (
                id integer primary key, ts real not null, level text not null, message text not null);
            create table if not exists experiments (
                id integer primary key, name text not null, condition text not null, notes text not null,
                started_at real not null, finished_at real, samples integer,
                avg_voltage real, avg_temperature real);
        """)


def insert_reading(ts, reading):
    with connect() as db:
        db.execute(
            f"insert into readings (ts, {', '.join(fields)}) values (?{', ?' * len(fields)})",
            [ts, *(reading.get(name) for name in fields)],
        )


def latest_reading():
    with connect() as db:
        row = db.execute("select * from readings order by ts desc limit 1").fetchone()
    return dict(row) if row else None


def readings_between(start, end):
    with connect() as db:
        return [dict(row) for row in db.execute(
            "select * from readings where ts between ? and ? order by ts", (start, end))]


def history(start, end, bucket):
    averages = ", ".join(f"round(avg({name}), 3) as {name}" for name in chart_fields)
    with connect() as db:
        return [dict(row) for row in db.execute(
            f"select avg(ts) as ts, {averages} from readings where ts between ? and ? "
            "group by cast((ts - ?) / ? as integer) order by ts",
            (start, end, start, bucket),
        )]


def pressure_trend():
    # the sketch works this out over 2 seconds which is mostly noise, an hour is steadier
    with connect() as db:
        rows = db.execute(
            "select ts, pressure from readings where ts > ? and pressure is not null order by ts",
            (time.time() - 3600,),
        ).fetchall()
    if len(rows) < 2 or rows[-1]["ts"] - rows[0]["ts"] < 600:
        return None
    first, last = rows[0], rows[-1]
    return round((last["pressure"] - first["pressure"]) / (last["ts"] - first["ts"]) * 3600, 2)


def add_alert(level, message):
    with connect() as db:
        db.execute("insert into alerts (ts, level, message) values (?, ?, ?)", (time.time(), level, message))
    print(f"[{level}] {message}")


def recent_alerts():
    with connect() as db:
        return [dict(row) for row in db.execute("select * from alerts order by id desc limit 30")]


def experiments():
    with connect() as db:
        return [dict(row) for row in db.execute("select * from experiments order by started_at desc")]


def active_experiment():
    with connect() as db:
        row = db.execute("select * from experiments where finished_at is null").fetchone()
    return dict(row) if row else None


def start_experiment(name, condition, notes):
    with connect() as db:
        db.execute(
            "insert into experiments (name, condition, notes, started_at) values (?, ?, ?, ?)",
            (name, condition, notes, time.time()),
        )


def finish_experiment(run):
    now = time.time()
    with connect() as db:
        samples, avg_voltage, avg_temperature = db.execute(
            "select count(*), avg(voltage), avg(temperature) from readings where ts between ? and ?",
            (run["started_at"], now),
        ).fetchone()
        if samples:
            db.execute(
                "update experiments set finished_at = ?, samples = ?, avg_voltage = ?, avg_temperature = ? "
                "where id = ?",
                (now, samples, avg_voltage, avg_temperature, run["id"]),
            )
        else:
            db.execute("delete from experiments where id = ?", (run["id"],))
    return samples
