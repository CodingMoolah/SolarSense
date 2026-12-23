# SolarSense

Solar panel monitor: Arduino Nano with a BME280 and a voltage sensor, a Python backend and a web dashboard.

```
backend/    Flask server, Arduino reader, SQLite database, diagnosis, tests
frontend/   dashboard page, styles, script (includes the cleaning advisor) and the Inter font
```

## Setup

```sh
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Run

Upload the team's sketch, plug in the Arduino and close the Serial Monitor. Then, from `backend/`:

```sh
python app.py                                # finds the Arduino by itself
python app.py --port /dev/cu.usbserial-1410  # or give the port
python app.py --simulate                     # no hardware
```

Open http://127.0.0.1:5050

The server sends `r` and `j` to the sketch so it runs in JSON mode. Rated voltage and alert limits are in `backend/config.py`.

## Files

- `backend/app.py` web server and API
- `backend/serial_reader.py` reads the Arduino, saves readings, raises alerts
- `backend/database.py` SQLite storage
- `backend/analysis.py` diagnosis
- `backend/config.py` settings
- `backend/tests/` run with `python -m unittest discover tests`
- `frontend/index.html`, `frontend/static/` dashboard
- `frontend/static/fonts/` Inter font, SIL Open Font License (see `OFL.txt`)
