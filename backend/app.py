import argparse
import csv
import io
import os
import time

from flask import Flask, Response, abort, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

import analysis
import config
import database
from serial_reader import Reader

app = Flask(__name__, template_folder=config.frontend_dir, static_folder=os.path.join(config.frontend_dir, "static"))
reader = None

ranges = {"day": 86400, "week": 604800, "month": 2592000}
buckets = {"day": 60, "week": 900, "month": 3600}
conditions = {"Clean", "Dusty", "Cleaned", "Shaded", "Other"}


def with_times(row, *keys):
    for key in keys:
        if row[key] is not None:
            row[key] = database.to_iso(row[key])
    return row


def get_window():
    name = request.args.get("range", "day")
    if name not in ranges:
        abort(400, "Range must be day, week or month.")
    now = time.time()
    return name, now - ranges[name], now


@app.errorhandler(HTTPException)
def http_error(error):
    return jsonify(error=error.description), error.code


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/latest")
def latest():
    row = database.latest_reading()
    if not reader.connected or row is None:
        return jsonify(connected=False)
    row["p_trend"] = database.pressure_trend()
    return jsonify(connected=True, port=reader.port, **with_times(row, "ts"))


@app.get("/api/history")
def history():
    name, start, end = get_window()
    return jsonify([with_times(row, "ts") for row in database.history(start, end, buckets[name])])


@app.get("/api/analysis")
def diagnosis():
    now = time.time()
    return jsonify(analysis.analyse(database.readings_between(now - 60, now), reader.connected))


@app.get("/api/alerts")
def alerts():
    return jsonify([with_times(row, "ts") for row in database.recent_alerts()])


@app.get("/api/experiments")
def experiments():
    return jsonify([with_times(row, "started_at", "finished_at") for row in database.experiments()])


@app.post("/api/experiments/start")
def start_experiment():
    body = request.get_json(silent=True) or {}
    name = str(body.get("name", "")).strip()
    if not 0 < len(name) <= 70:
        abort(400, "Give the run a name.")
    if body.get("condition") not in conditions:
        abort(400, "Pick a condition.")
    if database.active_experiment():
        abort(409, "A run is already recording.")
    database.start_experiment(name, body["condition"], str(body.get("notes", ""))[:600])
    return experiments()


@app.post("/api/experiments/finish")
def finish_experiment():
    run = database.active_experiment()
    if run is None:
        abort(409, "No run is recording.")
    if not database.finish_experiment(run):
        abort(409, "No readings arrived during the run, so it was discarded.")
    return experiments()


@app.get("/api/export")
def export():
    name, start, end = get_window()
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["time", *database.fields])
    for row in database.readings_between(start, end):
        writer.writerow([database.to_iso(row["ts"]), *(row[field] for field in database.fields)])
    return Response(
        out.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=solarsense-{name}.csv"},
    )


def main():
    global reader
    parser = argparse.ArgumentParser()
    parser.add_argument("--simulate", action="store_true", help="fake arduino, no hardware needed")
    parser.add_argument("--port", help="serial port, for example /dev/cu.usbserial-1410 or COM3")
    args = parser.parse_args()
    if args.port:
        config.serial_port = args.port

    database.init(config.simulated_database_file if args.simulate else config.database_file)
    reader = Reader(simulate=args.simulate)
    reader.start()
    print(f"open http://{config.host}:{config.port}")
    # the reloader would open the serial port twice
    app.run(host=config.host, port=config.port, use_reloader=False, threaded=True)


if __name__ == "__main__":
    main()
