import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import analysis
import app as server
import database
from serial_reader import parse_line

sketch_line = (
    '{"important":{"solarV":5.32,"state":"Partial Sun / Charging","tempC":22.3,"humPct":38.9,"altM":560.0},'
    '"additional":{"minV":0.27,"maxV":5.43,"avgV":2.13,"rippleV":0.024,"vTrend":-36.00,"nomPct":30,'
    '"sunMin":0.1,"tLossPct":0.0,"pressHpa":947.8,"pTrend":-64.82,"dewPtC":7.7,"heatIdxC":22.3,'
    '"absHum":7.7,"vpdKpa":1.65,"airDens":1.113}}'
)


class FakeReader:
    connected = True
    port = "test"


def rows(voltage, temperature=25.0):
    return [{"voltage": voltage, "temperature": temperature, "dew_point": 5.0, "thermal_loss": 0.0}] * 3


class ParseTests(unittest.TestCase):
    def test_sketch_line(self):
        reading = parse_line(sketch_line)
        self.assertEqual(reading["voltage"], 5.32)
        self.assertEqual(reading["state"], "Partial Sun / Charging")
        self.assertEqual(reading["pressure"], 947.8)
        self.assertEqual(reading["air_density"], 1.113)
        self.assertEqual(len(reading), len(database.fields))

    def test_junk_is_ignored(self):
        for line in ["", "  Solar Voltage   : 5.32 V", ">> JSON ON", "Ready | [r] Run", '{"important":{"sol', "{}"]:
            self.assertIsNone(parse_line(line), line)

    def test_nan_without_bme280(self):
        reading = parse_line('{"important":{"solarV":4.1,"tempC":nan,"humPct":nan},"additional":{"pressHpa":nan}}')
        self.assertEqual(reading["voltage"], 4.1)
        self.assertIsNone(reading["temperature"])
        self.assertIsNone(reading["pressure"])


class AnalysisTests(unittest.TestCase):
    def test_statuses(self):
        self.assertEqual(analysis.analyse(rows(5.5), True)["status"], "ok")
        self.assertEqual(analysis.analyse(rows(4.5), True)["status"], "check")
        self.assertEqual(analysis.analyse(rows(3.0), True)["status"], "low")
        self.assertEqual(analysis.analyse(rows(0.2), True)["status"], "dark")
        self.assertEqual(analysis.analyse([], True)["status"], "offline")
        self.assertEqual(analysis.analyse(rows(5.5), False)["status"], "offline")

    def test_condensation_note(self):
        result = analysis.analyse([{"voltage": 5.5, "temperature": 10.0, "dew_point": 9.0, "thermal_loss": 0.0}], True)
        self.assertTrue(any("moisture" in note for note in result["notes"]))


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        database.init(os.path.join(self.folder.name, "test.db"))
        server.reader = FakeReader()
        self.client = server.app.test_client()
        now = time.time()
        for i in range(30):
            database.insert_reading(now - 60 + i * 2, parse_line(sketch_line))

    def tearDown(self):
        self.folder.cleanup()

    def test_latest(self):
        data = self.client.get("/api/latest").get_json()
        self.assertTrue(data["connected"])
        self.assertEqual(data["voltage"], 5.32)
        self.assertEqual(data["state"], "Partial Sun / Charging")

    def test_latest_disconnected(self):
        server.reader.connected = False
        try:
            self.assertFalse(self.client.get("/api/latest").get_json()["connected"])
        finally:
            server.reader.connected = True

    def test_history(self):
        self.assertTrue(self.client.get("/api/history?range=day").get_json())
        self.assertEqual(self.client.get("/api/history?range=year").status_code, 400)

    def test_experiment(self):
        start = self.client.post("/api/experiments/start", json={"name": "Clean", "condition": "Clean"})
        self.assertEqual(start.status_code, 200)
        self.assertEqual(self.client.post("/api/experiments/start", json={"name": "B", "condition": "Clean"}).status_code, 409)
        database.insert_reading(time.time(), {"voltage": 5.0, "temperature": 30.0})
        runs = self.client.post("/api/experiments/finish").get_json()
        self.assertEqual(runs[0]["samples"], 1)
        self.assertEqual(runs[0]["avg_voltage"], 5.0)
        self.assertEqual(self.client.post("/api/experiments/finish").status_code, 409)

    def test_export(self):
        response = self.client.get("/api/export?range=day")
        self.assertIn("text/csv", response.content_type)
        self.assertEqual(len(response.get_data(as_text=True).strip().splitlines()), 31)


if __name__ == "__main__":
    unittest.main()
