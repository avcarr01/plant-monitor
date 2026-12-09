
"""Run one process: one sensor/control worker and a Flask web interface."""

import argparse
import hmac
import json
import math
import os
import signal
import threading
import time
from collections import deque
from dataclasses import asdict
from pathlib import Path

from flask import Flask, jsonify, render_template, request, Response
from hardware import PiHardware, SimulatedHardware

BASE = Path(__file__).resolve().parent

DEFAULT = dict(
    temp_min=18.0,
    temp_max=28.0,
    moisture_min=35.0,
    moisture_max=65.0,
    source='web',
    auto=False
)


def validate_settings(data):
    if not isinstance(data, dict) or set(data) != set(DEFAULT):
        raise ValueError('All six settings are required')

    for name, lo, hi in [
        ('temp_min', -20, 80),
        ('temp_max', -20, 80),
        ('moisture_min', 0, 100),
        ('moisture_max', 0, 100)
    ]:
        x = data[name]

        if type(x) not in (int, float) or not math.isfinite(x) or not lo <= x <= hi:
            raise ValueError(f'{name} must be between {lo} and {hi}')

    if data['temp_min'] >= data['temp_max'] or data['moisture_min'] >= data['moisture_max']:
        raise ValueError('Minimum must be smaller than maximum')

    if data['source'] not in ('web', 'local') or type(data['auto']) is not bool:
        raise ValueError('Invalid range source or automatic watering setting')

    return dict(data)


def status(x, lo, hi):
    return 'Low' if x < lo else 'High' if x > hi else 'In range'


class Monitor:

    def __init__(self, hardware, config, simulated):
        self.hw = hardware
        self.cfg = config
        self.simulated = simulated

        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.settings = DEFAULT.copy()

        self.pump_allowed = simulated or (
            config['calibrated'] and config['allow_pump']
        )

        self.state = dict(
            reading=None,
            effective=None,
            error='Waiting for first sample',
            display_error=None,
            pump_on=False,
            moisture_status='Unknown',
            temp_status='Unknown',
            watering_status='Off',
            updated_at=None
        )

        self.pulses = deque()
        self.next_pulse = 0
        self.watering = False

        self.worker = threading.Thread(
            target=self.run,
            daemon=True
        )

    def update(self, data):
        new = validate_settings(data)

        if new['auto'] and not self.pump_allowed:
            raise ValueError(
                'Pump locked out until hardware is calibrated and enabled'
            )

        with self.lock:
            self.settings = new

    def snapshot(self):
        with self.lock:
            return dict(
                self.state,
                settings=self.settings.copy(),
                simulated=self.simulated,
                pump_allowed=self.pump_allowed
            )

    def sample(self):
        r = self.hw.read()

        if not all(
            math.isfinite(v)
            for v in (
                r.temp_c,
                r.moisture,
                r.pot_min,
                r.pot_max
            )
        ):
            raise ValueError('Invalid measurement')

        with self.lock:
            s = self.settings.copy()

        # Use physical potentiometers in local mode.
        if s['source'] == 'local':
            s['moisture_min'] = r.pot_min
            s['moisture_max'] = r.pot_max

        valid = s['moisture_min'] < s['moisture_max']

        now = time.monotonic()

        # Remove pulses older than one hour.
        while self.pulses and now - self.pulses[0] >= 3600:
            self.pulses.popleft()

        # Hysteresis: begin watering below the minimum
        # and continue in small pulses toward the maximum.
        if not s['auto'] or not valid or not self.pump_allowed:
            self.watering = False

        elif r.moisture < s['moisture_min']:
            self.watering = True

        elif r.moisture >= s['moisture_max']:
            self.watering = False

        # Update state using actual sensor readings.
        with self.lock:
            self.state.update(
                reading=asdict(r),
                effective=s,
                error=None,
                updated_at=time.time(),

                moisture_status=status(
                    r.moisture,
                    s['moisture_min'],
                    s['moisture_max']
                ) if valid else 'Invalid range',

                temp_status=status(
                    r.temp_c,
                    s['temp_min'],
                    s['temp_max']
                ),

                watering_status=(
                    'Invalid local range' if not valid else
                    'Off' if not s['auto'] else
                    'Hourly limit'
                    if len(self.pulses) >= self.cfg['max_pulses_per_hour'] else
                    'Soaking'
                    if self.watering and now < self.next_pulse else
                    'Ready' if self.watering else
                    'Idle'
                )
            )

        if (
            self.watering
            and now >= self.next_pulse
            and len(self.pulses) < self.cfg['max_pulses_per_hour']
            and not self.stop.is_set()
        ):
            self.pulse(s)

    def pulse(self, sampled_settings):
        with self.lock:

            if (
                self.settings['auto'] is False
                or self.settings['source'] != sampled_settings['source']
            ):
                return

            if any(
                self.settings[k] != sampled_settings[k]
                for k in ('moisture_min', 'moisture_max')
                if sampled_settings['source'] == 'web'
            ):
                return

            self.pulses.append(time.monotonic())

            self.hw.pump(True)

            self.state.update(
                pump_on=True,
                watering_status='Watering'
            )

        try:
            end = time.monotonic() + self.cfg['pulse_seconds']

            while (
                time.monotonic() < end
                and not self.stop.wait(
                    min(0.05, max(0, end - time.monotonic()))
                )
            ):
                with self.lock:
                    if (
                        not self.settings['auto']
                        or self.settings['source'] != sampled_settings['source']
                    ):
                        break

        finally:
            self.hw.pump(False)

            with self.lock:
                self.state.update(
                    pump_on=False,
                    watering_status='Soaking'
                )

            self.next_pulse = (
                time.monotonic() + self.cfg['soak_seconds']
            )

    def show(self):
        try:
            self.hw.display(self.snapshot())

            with self.lock:
                self.state['display_error'] = None

        except Exception as exc:
            with self.lock:
                self.state['display_error'] = str(exc)

    def run(self):
        try:
            while not self.stop.is_set():

                try:
                    self.sample()

                except Exception as exc:
                    self.hw.pump(False)
                    self.watering = False

                    with self.lock:
                        self.state.update(
                            error=str(exc),
                            pump_on=False,
                            watering_status='Sensor fault',
                            moisture_status='Unknown',
                            temp_status='Unknown'
                        )

                self.show()

                self.stop.wait(self.cfg['sample_seconds'])

        finally:
            self.hw.close()


def create_app(monitor, password):

    if not password:
        raise ValueError(
            'Set PLANT_PASSWORD before starting the server'
        )

    app = Flask(__name__)
    app.config['MAX_CONTENT_LENGTH'] = 4096

    @app.before_request
    def authenticate():
        auth = request.authorization

        if (
            not auth
            or auth.type != 'basic'
            or auth.username != 'plant'
            or not hmac.compare_digest(
                (auth.password or '').encode(),
                password.encode()
            )
        ):
            return Response(
                'Authentication required',
                401,
                {'WWW-Authenticate': 'Basic realm="Plant monitor"'}
            )

        if (
            request.method == 'POST'
            and request.headers.get('X-Plant-Request') != '1'
        ):
            return jsonify(error='Missing request header'), 403

    @app.after_request
    def no_cache(response):
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'

        return response

    @app.get('/')
    def index():
        return render_template('index.html')

    @app.get('/api/status')
    def get_status():
        return jsonify(monitor.snapshot())

    @app.post('/api/settings')
    def set_settings():
        try:
            monitor.update(request.get_json(silent=True))

        except ValueError as exc:
            return jsonify(error=str(exc)), 400

        return jsonify(monitor.snapshot())

    return app


def main():
    p = argparse.ArgumentParser()

    p.add_argument(
        '--hardware',
        action='store_true',
        help='Use physical Raspberry Pi hardware'
    )

    p.add_argument(
        '--config',
        type=Path,
        default=BASE / 'config.example.json'
    )

    args = p.parse_args()

    password = os.getenv('PLANT_PASSWORD')

    if not password:
        p.error('Set PLANT_PASSWORD to a strong password')

    cfg = json.loads(args.config.read_text())

    if (
        not 0 < cfg['pulse_seconds'] <= 2
        or cfg['soak_seconds'] < 30
        or not 1 <= cfg['max_pulses_per_hour'] <= 10
        or not 0.2 <= cfg['sample_seconds'] <= 10
    ):
        p.error('Unsafe timing configuration')

    if (
        args.hardware
        and args.config.resolve()
        == (BASE / 'config.example.json').resolve()
    ):
        p.error(
            'Copy config.example.json and verify your actual wiring first'
        )

    hardware = (
        PiHardware(cfg)
        if args.hardware
        else SimulatedHardware()
    )

    monitor = Monitor(
        hardware,
        cfg,
        not args.hardware
    )

    app = create_app(monitor, password)

    def shutdown(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, shutdown)

    monitor.worker.start()

    try:
        from waitress import serve

        serve(
            app,
            host='127.0.0.1',
            port=5000,
            threads=4
        )

    finally:
        monitor.stop.set()
        monitor.worker.join()


if __name__ == '__main__':
    main()
