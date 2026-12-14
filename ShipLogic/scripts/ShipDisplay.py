import math
import threading
import time

from gpiozero import OutputDevice
from RPLCD.i2c import CharLCD

from ShipLogic import game, LANDING_SPEED


# Shift register pins, BCM numbering. PLACEHOLDERS: pick your own.
SHIFT_DATA_PIN = 17
SHIFT_CLOCK_PIN = 27
SHIFT_LATCH_PIN = 22

RIGHT_WALL_PIN = 16
LEFT_WALL_PIN = 12

LCD_I2C_ADDRESS = 0x3F  # check with: i2cdetect -y 1
LCD_COLUMNS = 16
LCD_ROWS = 2

LED_COUNT = 8
NEAR_TARGET_DISTANCE = 4.0   # metres: inside this, the lit LED slides toward the middle
ON_TARGET_DISTANCE = 1.0     # metres: inside this, both middle LEDs light up
REFRESH_INTERVAL = 0.1       # seconds between display updates

WARNING_CHARACTER = "\x00"   # custom character slot 0
WARNING_ICON = (             # triangle with a "!" in it
    0b00100,
    0b01010,
    0b01010,
    0b10101,
    0b10101,
    0b10001,
    0b10101,
    0b11111,
)

class LedStrip:
    def __init__(self, data_pin, clock_pin, latch_pin):
        self.data = OutputDevice(data_pin)
        self.clock = OutputDevice(clock_pin)
        self.latch = OutputDevice(latch_pin)
        self.total_bits = 8
        self._last_pattern = None
        self.show([])

    def show(self, lit_leds):
        pattern = 0
        for led in lit_leds:
            pattern |= 1 << led
        if pattern == self._last_pattern:
            return
        self._last_pattern = pattern

        self.latch.off()
        # The bit shifted out first travels to the far end of the chain, so go MSB first.
        for bit in range(self.total_bits - 1, -1, -1):
            if (pattern >> bit) & 1:
                self.data.on()
            else:
                self.data.off()
            self.clock.on()
            self.clock.off()
        self.latch.on()   # copy the shifted bits to the outputs


def target_leds(target_offset):
    last = LED_COUNT - 1
    if target_offset > NEAR_TARGET_DISTANCE:
        return [last]
    if target_offset < -NEAR_TARGET_DISTANCE:
        return [0]
    if abs(target_offset) <= ON_TARGET_DISTANCE:
        return [last // 2, last // 2 + 1]
    fraction = (target_offset + NEAR_TARGET_DISTANCE) / (2 * NEAR_TARGET_DISTANCE)
    inner_leds = LED_COUNT - 2
    return [1 + min(inner_leds - 1, int(fraction * inner_leds))]


# ---------- LCD text ----------
def pad(text):
    return text[:LCD_COLUMNS].ljust(LCD_COLUMNS)


def flight_lines(snapshot):
    speed = abs(snapshot["velocityX"]) + abs(snapshot["velocityY"])
    warning = WARNING_CHARACTER if speed >= LANDING_SPEED else " "

    zone = snapshot["operationalZone"]
    distance_to_right_wall = zone - snapshot["positionX"]
    distance_to_left_wall = zone + snapshot["positionX"]
    if distance_to_right_wall < distance_to_left_wall:
        wall_distance, wall_arrow = distance_to_right_wall, ">"
    else:
        wall_distance, wall_arrow = distance_to_left_wall, "<"
    wall_distance = max(0.0, wall_distance)

    # S = speed, A = altitude, W = nearest barrier (arrow shows which side), F = fuel
    line_one = f"S{speed:5.1f}{warning} A{snapshot['positionY']:5.1f}"
    line_two = f"W{wall_arrow}{wall_distance:5.1f} F{snapshot['fuel']:4.0f}"
    return pad(line_one), pad(line_two)


# ---------- Runner ----------
class ShipDisplay:
    def __init__(self):
        self.strip = LedStrip(SHIFT_DATA_PIN, SHIFT_CLOCK_PIN, SHIFT_LATCH_PIN)
        self.lcd = CharLCD("PCF8574", LCD_I2C_ADDRESS, cols=LCD_COLUMNS, rows=LCD_ROWS)
        self.lcd.create_char(0, WARNING_ICON)
        self.lcd.clear()
        self._shown_lines = [None] * LCD_ROWS
        self.right_wall_led = OutputDevice(RIGHT_WALL_PIN)
        self.left_wall_led = OutputDevice(LEFT_WALL_PIN)

    def _update_lcd(self, lines):
        for row, text in enumerate(lines):
            if text != self._shown_lines[row]:     # I2C is slow, only rewrite what changed
                self.lcd.cursor_pos = (row, 0)
                self.lcd.write_string(text)
                self._shown_lines[row] = text

    def _update_leds(self, snapshot):
        if snapshot["status"] in ("countdown", "flying"):
            self.strip.show(target_leds(snapshot["targetX"] - snapshot["positionX"]))
        else:
            self.strip.show([])

    def _update_wall_leds(self, snapshot):
        zone = snapshot["operationalZone"]
        distance_to_right_wall = zone - snapshot["positionX"]
        distance_to_left_wall = zone + snapshot["positionX"]
        if(distance_to_right_wall < 10):
            self.right_wall_led.off()
        else:
            self.right_wall_led.on()
        if(distance_to_left_wall < 10):
            self.right_wall_led.off()
        else:
            self.right_wall_led.on()

    def run(self):
        while True:
            try:
                snapshot = game.snapshot()
                self._update_lcd(flight_lines(snapshot))
                self._update_leds(snapshot)
            except Exception as error:     # a loose wire shouldn't kill the game
                print(f"Display error: {error}")
            time.sleep(REFRESH_INTERVAL)


def start_display():
    """Start the LCD + LED strip in a background thread. The game still runs without them."""
    try:
        display = ShipDisplay()
    except Exception as error:
        print(f"Hardware display not available: {error}")
        return None
    threading.Thread(target=display.run, daemon=True).start()
    return display