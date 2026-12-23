import json
import math
import random
import re
import threading
import time

import serial
from serial.tools import list_ports

import analysis
import config
import database

json_fields = {
    "solarV": "voltage", "state": "state", "tempC": "temperature", "humPct": "humidity", "altM": "altitude",
    "minV": "min_v", "maxV": "max_v", "avgV": "avg_v", "rippleV": "ripple", "vTrend": "v_trend",
    "nomPct": "nom_pct", "sunMin": "sun_min", "tLossPct": "thermal_loss", "pressHpa": "pressure",
    "dewPtC": "dew_point", "heatIdxC": "heat_index", "absHum": "abs_humidity", "vpdKpa": "vpd",
    "airDens": "air_density",
}

# arduino prints nan or inf when the bme280 is missing, json can't read those
bad_number = re.compile(r"(?<=[:,\[])\s*-?(?:nan|inf|ovf)\b", re.IGNORECASE)

retry_seconds = 5
status_alerts = {"check": ("warning", "Voltage below expected"), "low": ("danger", "Voltage far below expected")}


def parse_line(line):
    if not line.startswith("{"):
        return None
    try:
        data = json.loads(bad_number.sub("null", line))
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None

    merged = {}
    for group in ("important", "additional"):
        if isinstance(data.get(group), dict):
            merged.update(data[group])

    reading = {}
    for key, name in json_fields.items():
        value = merged.get(key)
        if name == "state":
            reading[name] = value if isinstance(value, str) else None
        elif isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            reading[name] = float(value)
        else:
            reading[name] = None
    return reading if reading["voltage"] is not None else None


def find_port():
    if config.serial_port:
        return config.serial_port
    hints = ("usbserial", "usbmodem", "wchusbserial", "ttyusb", "ttyacm", "arduino", "ch340", "ftdi", "usb serial", "usb-serial")
    for port in list_ports.comports():
        text = f"{port.device} {port.description} {port.manufacturer}".lower()
        if any(hint in text for hint in hints):
            return port.device
    return None


class FakeArduino:
    port = "simulator"

    def __init__(self):
        self.json_mode = False
        self.running = True
        self.queue = [b"Ready | [r] Run | [s] Stop | [c] Clear | [j] JSON\r\n"]
        self.next_time = time.time() + 2
        self.started = time.time()
        self.volts = []

    def write(self, data):
        for char in data.decode().lower():
            if char == "r":
                self.running = True
            elif char == "s":
                self.running = False
            elif char == "j":
                self.json_mode = not self.json_mode
                self.queue.append(b">> JSON ON\r\n" if self.json_mode else b">> JSON OFF\r\n")

    def readline(self):
        if self.queue:
            return self.queue.pop(0)
        if not self.running or time.time() < self.next_time:
            time.sleep(0.5)
            return b""
        self.next_time = time.time() + 2
        if not self.json_mode:
            self.queue.append(b"  Solar Voltage   : 5.20 V\r\n")
            return b"========================================\r\n"

        minutes = (time.time() - self.started) / 60
        sun = 0.85 + 0.1 * math.sin(minutes / 3) + random.uniform(-0.03, 0.03)
        if int(minutes) % 10 == 7:
            sun *= 0.3
        volts = 4.2 + 1.3 * sun + random.uniform(-0.02, 0.02)
        trend = (volts - self.volts[-1]) * 30 if self.volts else 0.0
        self.volts.append(volts)
        temp = 24 + 6 * sun + random.uniform(-0.2, 0.2)
        hum = 39 + random.uniform(-1, 1)
        press = 947.8 + random.uniform(-0.2, 0.2)
        line = {
            "important": {
                "solarV": volts, "state": "Partial Sun / Charging" if volts >= 4 else "Low Light / Shade",
                "tempC": temp, "humPct": hum, "altM": 44330 * (1 - (press / 1013.25) ** 0.1903),
            },
            "additional": {
                "minV": min(self.volts), "maxV": max(self.volts), "avgV": sum(self.volts) / len(self.volts),
                "rippleV": random.uniform(0.01, 0.03), "vTrend": trend, "nomPct": volts / 18 * 100,
                "sunMin": sum(v >= 5 for v in self.volts) / 30, "tLossPct": max(temp - 25, 0) * 0.4,
                "pressHpa": press, "pTrend": 0.0, "dewPtC": temp - (100 - hum) / 5, "heatIdxC": temp,
                "absHum": 7.7, "vpdKpa": 1.65, "airDens": 1.113,
            },
        }
        return (json.dumps(line) + "\r\n").encode()

    def close(self):
        pass


class Reader(threading.Thread):
    def __init__(self, simulate=False):
        super().__init__(daemon=True)
        self.simulate = simulate
        self.connection = None
        self.connected = False
        self.port = None
        self.connected_at = 0.0
        self.last_reading = 0.0
        self.last_line = 0.0
        self.sent = {}
        self.flags = set()
        self.last_status = None
        self.next_check = 0.0

    def connect(self):
        if self.simulate:
            self.connection, self.port = FakeArduino(), FakeArduino.port
        else:
            self.port = find_port()
            if not self.port:
                return False
            try:
                self.connection = serial.Serial(self.port, config.baud_rate, timeout=1)
            except (serial.SerialException, OSError) as error:
                print(f"could not open {self.port}: {error}")
                return False
            # opening the port restarts the nano
            time.sleep(2.5)
            self.connection.reset_input_buffer()
        self.connected = True
        self.connected_at = self.last_line = time.time()
        self.last_reading = 0.0
        self.sent.clear()
        self.flags.clear()
        self.send("r")
        database.add_alert("info", f"Arduino connected on {self.port}")
        return True

    def disconnect(self, reason):
        try:
            self.connection.close()
        except Exception:
            pass
        if self.connected:
            self.connected = False
            database.add_alert("danger", f"Arduino disconnected: {reason}")

    def send(self, command):
        try:
            self.connection.write(command.encode())
            self.sent[command] = time.time()
        except (serial.SerialException, OSError) as error:
            self.disconnect(f"write failed ({error})")

    def wake_sketch(self, line, now):
        # j turns json on and off, so only send it while text keeps coming and no json has
        if line:
            self.last_line = now
            if line.startswith((">>", "Ready")):
                print("arduino:", line)
            if now - self.last_reading > retry_seconds and now - self.sent.get("j", 0) > retry_seconds:
                self.send("j")
        elif now - self.last_line > retry_seconds and now - self.sent.get("r", 0) > retry_seconds:
            self.send("r")

    def run(self):
        while True:
            if not self.connected and not self.connect():
                if "waiting" not in self.flags:
                    print("waiting for the arduino, plug it in and close the serial monitor")
                    self.flags.add("waiting")
                time.sleep(2)
                continue
            try:
                line = self.connection.readline().decode("utf-8", errors="ignore").strip()
            except (serial.SerialException, OSError) as error:
                self.disconnect(f"usb connection lost ({error})")
                continue

            now = time.time()
            reading = parse_line(line)
            if reading is None:
                self.wake_sketch(line, now)
                silent = now - max(self.last_reading, self.connected_at) > 15
                self.alert_once("silent", silent, "warning", "No readings from the Arduino", "Readings resumed")
                continue

            self.last_reading = self.last_line = now
            database.insert_reading(now, reading)
            self.check_alerts(now, reading)

    def alert_once(self, flag, active, level, message, cleared=None):
        if active and flag not in self.flags:
            self.flags.add(flag)
            database.add_alert(level, message)
        elif not active and flag in self.flags:
            self.flags.discard(flag)
            if cleared:
                database.add_alert("normal", cleared)

    def check_alerts(self, now, reading):
        temperature = reading["temperature"]
        self.alert_once("silent", False, "warning", "", "Readings resumed")
        self.alert_once("bme", temperature is None, "warning", "BME280 not responding", "BME280 is back")
        hot = temperature is not None and temperature >= config.temperature_threshold
        self.alert_once("hot", hot, "warning", "Temperature above the limit", "Temperature back to normal")

        if now < self.next_check:
            return
        self.next_check = now + 30
        status = analysis.analyse(database.readings_between(now - 60, now), True)["status"]
        if status in status_alerts and status != self.last_status:
            database.add_alert(*status_alerts[status])
        elif status == "ok" and self.last_status in status_alerts:
            database.add_alert("normal", "Voltage back to normal")
        self.last_status = status
