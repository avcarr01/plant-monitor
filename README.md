# CSE 525 Plant Monitor

The plant monitor runs on a Raspberry Pi 3 Model B+ and measures temperature and relative soil moisture. It displays readings on a 128 × 64 SH1106 OLED and in a browser dashboard. A DC pump can water the plant automatically using moisture limits set by the physical potentiometers or the dashboard. One Python process runs the sensor and pump control loop in a background thread and serves the Flask dashboard through Waitress.

## Wiring

GPIO numbers in the code are **BCM**. Physical pin numbers refer to the Pi’s 40-pin header. Power down before changing wiring.

| Device | Signal | BCM GPIO | Physical pin |
| --- | --- | ---: | ---: |
| ADS1115 (hardware I²C, bus 1) | SDA | 2 | 3 |
| ADS1115 (hardware I²C, bus 1) | SCL | 3 | 5 |
| SH1106 (software SPI) | SCLK | 11 | 23 |
| SH1106 (software SPI) | SDA / MOSI | 10 | 19 |
| SH1106 (software SPI) | CE / CS | 22 | 15 |
| SH1106 (software SPI) | DC | 24 | 18 |
| SH1106 (software SPI) | RST | 25 | 22 |
| Pump relay | Control input, active high | 17 | 11 |

Power the ADS1115 from 3.3 V and connect its ground to Pi ground. Use 3.3 V logic for the OLED and connect its ground to Pi ground. `hardware.py` uses `board.I2C()` for the ADC and Luma’s `bitbang()` for the OLED. The OLED’s SDA label means SPI data in this wiring. Keep hardware SPI disabled for this setup and remove any old software I²C overlay that uses BCM22 so the OLED can use it for chip select.

| ADS1115 input | Analog signal |
| --- | --- |
| A0 | Midpoint of the 3.3 V divider formed by the 10 kΩ thermistor (at 25 °C) and the fixed 10 kΩ resistor |
| A1 | Output of the resistive soil probe’s voltage divider |
| A2 | Minimum moisture potentiometer wiper |
| A3 | Maximum moisture potentiometer wiper |

Wire each 10 kΩ potentiometer across 3.3 V and ground. The Pi controls the relay input. Power the pump from its separate DC supply through the relay’s normally open contacts so the pump is off when the relay is de-energized. Verify the relay input works with 3.3 V logic before connecting the pump supply.

## Install and run on Raspberry Pi OS

From a terminal, run `sudo raspi-config` and enable **Interface Options → I2C**. Reboot if prompted. See the [Raspberry Pi configuration guide](https://www.raspberrypi.com/documentation/computers/configuration.html#enable-or-disable-i2c).

From the `plant-monitor` directory, set up the Python environment and check the ADC address.

```bash
sudo apt update
sudo apt install python3-venv python3-rpi.gpio i2c-tools
sudo i2cdetect -y 1

python3 -m venv --system-site-packages .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 -m pip install -r requirements-pi.txt
python3 -m pip install adafruit-blinka adafruit-circuitpython-ads1x15 gpiozero luma.oled Pillow
```

Use Python 3.10 or newer. The base dependencies are Flask and Waitress. The last command ensures the final hardware libraries are present if the Pi requirements file predates the display change. `luma.oled` brings in `luma.core` for software SPI. The SH1106 setup uses neither an OLED I²C address nor a software I²C bus.

Copy `config.example.json` to `config.json`. Edit the copy and keep its timing keys. The app rejects the example file when started with `--hardware`. Use the following values if the ADC scan reports `48` (`0x48`, decimal `72`). Update the address entries if your scan reports a different address.

```json
{
  "relay_bcm": 17,
  "relay_active_high": true,
  "supply_v": 3.3,
  "adc_inputs": {
    "thermistor": [72, 0],
    "moisture": [72, 1],
    "pot_min": [72, 2],
    "pot_max": [72, 3]
  },
  "calibrated": false,
  "allow_pump": false
}
```

Merge these entries into the copied file. Set `dry_v` and `wet_v` to the measured voltages at the dry and wet endpoints. The earlier values of 2.7 V dry and 0.4 V wet were provisional. The app logs averaged ADC voltages, accepts either direction of voltage change between distinct endpoints, and clamps the calculated moisture to 0–100%. The thermistor conversion is `T (°C) = -105.64 × (V / 3.3) + 78.943`.

With the pump supply disconnected for initial checks, start the app from the activated environment.

```bash
read -rsp 'Plant monitor password: ' PLANT_PASSWORD
echo
export PLANT_PASSWORD
python3 app.py --hardware --config config.json
```

Choose a strong password and sign in as `plant` at [http://127.0.0.1:5000](http://127.0.0.1:5000) on the machine running the app. Waitress listens on loopback. Use the `app.py` entry point to start both the control worker and the web server. Press Ctrl+C to stop the app.

For dashboard development without a Pi, install only `requirements.txt`, set `PLANT_PASSWORD`, and run `python app.py`. Without `--hardware`, the app uses simulated sensors and a simulated pump.

## Local and web controls

| Setting or reading | Local mode | Web mode |
| --- | --- | --- |
| Measured soil moisture and temperature in hardware mode | Live sensor readings on the OLED and dashboard | Live sensor readings on the OLED and dashboard |
| Minimum and maximum moisture limits | Physical potentiometers | Dashboard |
| Temperature limits and automatic watering enable | Dashboard | Dashboard |

Selecting a source changes the moisture limits used for comparison and watering. Both modes use the calibrated moisture reading from A1 for display and pump decisions. On each app start the dashboard settings reset to web mode, 35–65% moisture, 18–28 °C, and automatic watering off. Temperature limits are used for status display.

Flask serves the dashboard at `/` and live JSON at `GET /api/status`. Settings are submitted to `POST /api/settings` with the `X-Plant-Request: 1` header. The app requires HTTP Basic authentication for all routes. Web settings require ordered temperature limits within −20 to 80 °C and ordered moisture limits within 0–100%.

## Remote access with Cloudflare Tunnel

Install `cloudflared` for the Pi’s OS architecture. With the app running, start a Quick Tunnel from a second terminal on the same machine. See [Cloudflare’s installation downloads](https://developers.cloudflare.com/tunnel/downloads/).

```bash
cloudflared tunnel --url http://127.0.0.1:5000
```

Open the temporary HTTPS URL printed by `cloudflared` and sign in with the same `plant` credentials. The connector makes an outbound connection, so router port forwarding is unnecessary. Keep both processes running for remote access. Stop `cloudflared` to close the temporary URL. See [Cloudflare Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/).

## Pump safety and calibration

- Keep `calibrated` and `allow_pump` false during setup. Verify the moisture endpoints, potentiometer direction, and relay operation with the pump supply disconnected. Set both flags to `true` in `config.json` and restart only after those checks. Then enable automatic watering in the dashboard when ready to test the pump.
- Watering starts when moisture falls below the effective minimum. It proceeds in short pulses with soak time between them, and stops when moisture reaches the effective maximum. Disabling automatic watering, an invalid local range (minimum ≥ maximum), or a sensor fault inhibits watering. The relay initializes off and is turned off during normal shutdown.
- The app validates the timing settings at startup. Set `pulse_seconds` above 0 and at most 2, `soak_seconds` to at least 30, `max_pulses_per_hour` from 1 to 10, and `sample_seconds` from 0.2 to 10. The hourly pulse limit tracks a rolling hour in memory and resets when the process restarts.
