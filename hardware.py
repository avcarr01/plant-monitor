
"""Sensor conversion and hardware adapters for the CSE 525 plant monitor."""

import math
from dataclasses import dataclass


SUPPLY_VOLTAGE = 3.3
TEMP_SLOPE = -105.64
TEMP_INTERCEPT = 78.943


def temperature_c(voltage):
    if not math.isfinite(voltage):
        raise ValueError("Invalid thermistor voltage")

    if voltage < -0.05 or voltage > SUPPLY_VOLTAGE + 0.05:
        raise ValueError("Thermistor voltage outside usable range")

    x = voltage / SUPPLY_VOLTAGE

    return TEMP_SLOPE * x + TEMP_INTERCEPT


def percent(voltage, low, high):
    if low == high or not math.isfinite(voltage):
        raise ValueError("Invalid analog input or calibration")

    return max(
        0.0,
        min(100.0, 100 * (voltage - low) / (high - low))
    )


@dataclass
class Reading:
    temp_c: float
    moisture: float
    pot_min: float
    pot_max: float
    moisture_voltage: float | None = None


class SimulatedHardware:

    def __init__(self):
        self.moisture = 25.0
        self.pump_on = False

    def read(self):
        self.moisture = max(0, self.moisture - 0.03)

        return Reading(
            22.5,
            self.moisture,
            35.0,
            65.0
        )

    def pump(self, on):
        if on and not self.pump_on:
            self.moisture = min(100, self.moisture + 8)

        self.pump_on = on

    def display(self, data):
        pass

    def close(self):
        self.pump(False)


class PiHardware:

    def __init__(self, cfg):
        import board

        from adafruit_ads1x15.ads1115 import ADS1115
        from adafruit_ads1x15.analog_in import AnalogIn
        from gpiozero import OutputDevice

        self.cfg = cfg
        self.oled = None
        self.serial = None

        # Initialize active-high pump relay.

        self.relay = OutputDevice(
            cfg["relay_bcm"],
            active_high=cfg["relay_active_high"],
            initial_value=False
        )

        # Initialize ADS1115 using hardware I2C.

        try:
            self.i2c = board.I2C()

            devices = {}
            self.inputs = {}

            for name, (address, channel) in cfg["adc_inputs"].items():

                if address not in devices:
                    devices[address] = ADS1115(
                        self.i2c,
                        address=address,
                        gain=1
                    )

                self.inputs[name] = AnalogIn(
                    devices[address],
                    channel
                )

            print(
                "ADS1115 initialized successfully.",
                flush=True
            )

        except Exception:
            self.relay.off()
            self.relay.close()
            raise

        # Initialize SH1106 OLED using software SPI.

        try:
            from luma.core.interface.serial import bitbang
            from luma.oled.device import sh1106
            from PIL import Image, ImageDraw

            self.Image = Image
            self.ImageDraw = ImageDraw

            self.serial = bitbang(
                SCLK=11,
                SDA=10,
                CE=22,
                DC=24,
                RST=25,
                reset_hold_time=0.1,
                reset_release_time=0.1
            )

            self.oled = sh1106(
                self.serial,
                width=128,
                height=64
            )

            im = self.Image.new("1", (128, 64))
            draw = self.ImageDraw.Draw(im)

            draw.text((0, 0), "Plant Monitor", fill=255)
            draw.text((0, 16), "Initializing...", fill=255)

            self.oled.display(im)

            print(
                "SH1106 OLED initialized successfully.",
                flush=True
            )

        except Exception as e:
            print(f"OLED initialization failed: {e}", flush=True)
            self.oled = None

    def read(self):
        c = self.cfg

        # Average four samples from each ADC channel.

        v = {
            name: sum(ch.voltage for _ in range(4)) / 4
            for name, ch in self.inputs.items()
        }

        # Print raw sensor voltages.

        print(
            f"Thermistor: {v['thermistor']:.3f} V | "
            f"Moisture: {v['moisture']:.3f} V | "
            f"Min: {v['pot_min']:.3f} V | "
            f"Max: {v['pot_max']:.3f} V",
            flush=True
        )

        if any(
            not math.isfinite(x)
            or x < -0.05
            or x > c["supply_v"] + 0.05
            for x in v.values()
        ):
            raise ValueError(
                "ADC reading outside expected supply range"
            )

        # Convert thermistor voltage to temperature.

        temp = temperature_c(v["thermistor"])

        # Convert actual soil moisture voltage to percentage.

        moisture = percent(
            v["moisture"],
            c["dry_v"],
            c["wet_v"]
        )

        # Convert potentiometer voltages to percentages.

        pot_min = percent(
            v["pot_min"],
            0,
            c["supply_v"]
        )

        pot_max = percent(
            v["pot_max"],
            0,
            c["supply_v"]
        )

        return Reading(
            temp,
            moisture,
            pot_min,
            pot_max,
            v["moisture"]
        )

    def pump(self, on):
        if on:
            self.relay.on()
        else:
            self.relay.off()

    def display(self, d):

        if self.oled is None:
            return

        im = self.Image.new("1", (128, 64))
        draw = self.ImageDraw.Draw(im)

        if d["error"]:
            lines = [
                "SENSOR ERROR",
                "Pump disabled"
            ]

        else:
            r = d["reading"]
            s = d["effective"]

            source = (
                "WEB" if s["source"] == "web" else "LOCAL"
            )

            auto = "AUTO" if s["auto"] else "OFF"

            lines = [
                f"Temp: {r['temp_c']:.1f} C",
                f"Soil: {r['moisture']:.1f}%",
                f"Target: {s['moisture_min']:.0f}-{s['moisture_max']:.0f}%",
                f"{source} | {auto}",
                "PUMP ON" if d["pump_on"] else d["moisture_status"]
            ]

        for i, line in enumerate(lines):
            draw.text(
                (0, i * 12),
                line,
                fill=255
            )

        self.oled.display(im)

    def close(self):

        self.relay.off()
        self.relay.close()

        try:
            if self.oled is not None:
                self.oled.cleanup()

            elif self.serial is not None:
                self.serial.cleanup()

        except Exception as e:
            print(f"OLED cleanup error: {e}", flush=True)

        try:
            self.i2c.deinit()

        except Exception:
            pass
