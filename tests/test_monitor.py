import base64
import json
import unittest
from pathlib import Path
from app import Monitor, DEFAULT, create_app, validate_settings
from hardware import SimulatedHardware, temperature_c, percent

CFG = json.loads((Path(__file__).resolve().parents[1] / 'config.example.json').read_text())
CFG['pulse_seconds'] = 0.01
AUTH = {'Authorization': 'Basic ' + base64.b64encode(b'plant:test').decode(), 'X-Plant-Request': '1'}

class TestMonitor(unittest.TestCase):
    def setUp(self):
        self.hw = SimulatedHardware()
        self.m = Monitor(self.hw, CFG, True)
        self.client = create_app(self.m, 'test').test_client()

    def test_conversion(self):
        self.assertAlmostEqual(temperature_c(1.65, 3.3, 10000, 3950, True), 25)
        self.assertAlmostEqual(percent(1.5, 2.5, .5), 50)

    def test_defaults_and_pump(self):
        self.m.sample()
        self.assertEqual(len(self.m.pulses), 0)
        self.m.update(dict(DEFAULT, auto=True))
        self.m.sample()
        self.assertEqual(len(self.m.pulses), 1)
        self.assertFalse(self.hw.pump_on)
        self.assertGreater(self.hw.moisture, 30)
        self.m.sample()
        self.assertEqual(len(self.m.pulses), 1)

    def test_local_invalid(self):
        self.hw.read = lambda: __import__('hardware').Reading(22, 10, 80, 20)
        self.m.update(dict(DEFAULT, auto=True, source='local'))
        self.m.sample()
        self.assertEqual(self.m.snapshot()['moisture_status'], 'Invalid range')
        self.assertEqual(len(self.m.pulses), 0)

    def test_api(self):
        self.assertEqual(self.client.get('/').status_code, 401)
        self.assertEqual(self.client.get('/', headers=AUTH).status_code, 200)
        self.assertEqual(self.client.get('/api/status', headers=AUTH).status_code, 200)
        self.assertEqual(self.client.post('/api/settings', json=DEFAULT, headers=AUTH).status_code, 200)
        self.assertEqual(self.client.post('/api/settings', json=dict(DEFAULT, moisture_min=90), headers=AUTH).status_code, 400)
        self.assertEqual(self.client.post('/api/settings', json=DEFAULT, headers={'Authorization': AUTH['Authorization']}).status_code, 403)

    def test_lockout(self):
        m = Monitor(self.hw, CFG, False)
        with self.assertRaises(ValueError):
            m.update(dict(DEFAULT, auto=True))

    def test_validation(self):
        with self.assertRaises(ValueError):
            validate_settings(dict(DEFAULT, temp_min=float('nan')))

if __name__ == '__main__':
    unittest.main()
