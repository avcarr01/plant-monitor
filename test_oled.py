import time
from PIL import Image
from luma.core.interface.serial import bitbang
from luma.oled.device import sh1106
from luma.core.render import canvas

serial = bitbang(
    SCLK=11,
    SDA=10,
    CE=22,
    DC=24,
    RST=25,
    reset_hold_time=0.1,
    reset_release_time=0.1
)

oled = sh1106(serial, width=128, height=64)

print("OLED initialized", flush=True)

oled.display(Image.new("1", (128, 64), 1))

time.sleep(5)

with canvas(oled) as draw:
    draw.text((10, 10), "Plant Monitor", fill="white")
    draw.text((10, 30), "OLED Working!", fill="white")

time.sleep(60)
