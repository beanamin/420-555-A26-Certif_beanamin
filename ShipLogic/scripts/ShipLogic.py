import asyncio
import math
import random
import struct
import threading
import time

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError

DEVICE_NAME = "Ship Remote"
BUTTON_UUID = "563a715c-d3c5-4817-9e6d-ee6aec89e223"
ANGLE_UUID = "6f2b8c1e-3a47-4d9b-b5a1-0c8e7d4f2a91"

# ---------- Game constants ----------
MIN_GRAVITY = 1.0         
MAX_GRAVITY = 11.0        # keep max below THRUST_ACCELERATION so the ship can still climb
MIN_FUEL = 20.0
MAX_FUEL = 300.0
GRAVITY = 9.8             # m/s^2
THRUST_ACCELERATION = 12.0  # thrust acceleration (must be > GRAVITY to climb)
MAX_ACCELERATION = 18.0   # cap on thrust
MAX_SPEED = 20.0          # cap on speed per axis
DRAG_SPEED = 2.0          # horizontal drag
FUEL_BURN_RATE = 5.0      # fuel units per second of thrust
START_FUEL = 100.0
START_HEIGHT = 10.0
LANDING_SPEED = 5.0       # total speed must be below this to land safely
MAX_TILT = 90.0           # degrees
OPERATIONAL_ZONE = 50.0   # play area is from -OPERATIONAL_ZONE to +OPERATIONAL_ZONE (metres)
TARGET_MARGIN = 0.8       # target is placed within this fraction of the zone

TICK = 0.02               # physics step, 50 Hz


def clamp(value, low, high):
    return max(low, min(high, value))

def to_number(value, default):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


# ---------- Shared state ----------
class Controls:
    """Written by the BLE callbacks, read by the game loop."""
    thrust = False
    tilt = 0.0            # degrees, 0 = straight up


class Ship:
    def __init__(self, gravity=GRAVITY, fuel=START_FUEL):
        self.gravity = gravity
        self.start_fuel = fuel
        self.velocity_x = 0.0
        self.velocity_y = 0.0
        self.position_x = 0.0
        self.position_y = START_HEIGHT        # height above the ground
        self.fuel = fuel
        self.state = "flying"                 # "flying", "landed", "crashed", "out_of_bounds"
        self.impact_speed = None              # total speed at touchdown
        # where the ship should land; the score is how close you get (smaller is better)
        self.target_x = random.uniform(-OPERATIONAL_ZONE * TARGET_MARGIN,
                                       OPERATIONAL_ZONE * TARGET_MARGIN)
        self.landing_distance = None          # distance from the target at touchdown

    def update(self, delta_time, thrusting, tilt_degrees):
        tilt_radians = math.radians(clamp(tilt_degrees, -MAX_TILT, MAX_TILT))

        thrust_force = 0.0
        if thrusting and self.fuel > 0:
            thrust_force = min(THRUST_ACCELERATION, MAX_ACCELERATION)
            self.fuel = max(0.0, self.fuel - FUEL_BURN_RATE * delta_time)
        if(self.velocity_x != 0):
          moveDirection = self.velocity_x / abs(self.velocity_x)
        else:
            moveDirection = 0
        acceleration_x = thrust_force * math.sin(tilt_radians) - (DRAG_SPEED * moveDirection)
        acceleration_y = thrust_force * math.cos(tilt_radians) - self.gravity

        self.velocity_x = clamp(self.velocity_x + acceleration_x * delta_time, -MAX_SPEED, MAX_SPEED)
        self.velocity_y = clamp(self.velocity_y + acceleration_y * delta_time, -MAX_SPEED, MAX_SPEED)

        self.position_x += self.velocity_x * delta_time
        self.position_y += self.velocity_y * delta_time

        if self.position_y <= 0:
            self.position_y = 0
            self.impact_speed = abs(self.velocity_y) + abs(self.velocity_x)
            self.landing_distance = abs(self.position_x - self.target_x)
            self.state = "landed" if self.impact_speed < LANDING_SPEED else "crashed"
            self.velocity_x = 0.0
            self.velocity_y = 0.0
        elif abs(self.position_x) > OPERATIONAL_ZONE:
            # flew out of the play area
            self.state = "out_of_bounds"
            self.velocity_x = 0.0
            self.velocity_y = 0.0


controls = Controls()


# ---------- BLE callbacks ----------
def on_button_change(characteristic, data):
    controls.thrust = data[0] == 1


def on_angle_change(characteristic, data):
    (roll,) = struct.unpack("<f", data)
    controls.tilt = roll


# ---------- Game runner (used by Flask) ----------
class Game:
    """Runs one round in a background thread; the web page reads snapshot()."""

    def __init__(self):
        self.ship = Ship()
        self.status = "idle"
        self.message = ""
        self.countdown = 0
        self._thread = None
        self._lock = threading.Lock()
        self._loop = None
        self._task = None
        self._quit_requested = False

    def start(self, gravity=None, fuel=None):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return False
            gravity = clamp(to_number(gravity, GRAVITY), MIN_GRAVITY, MAX_GRAVITY)
            fuel = clamp(to_number(fuel, START_FUEL), MIN_FUEL, MAX_FUEL)
            self.ship = Ship(gravity, fuel)
            controls.thrust = False
            controls.tilt = 0.0
            self.countdown = 0
            self.message = ""
            self._quit_requested = False
            self.status = "scanning"
            self._thread = threading.Thread(target=self._run_thread, daemon=True)
            self._thread.start()
            return True

    def quit(self):
        with self._lock:
            if not (self._thread and self._thread.is_alive()):
                return False
            self._quit_requested = True
            if self._loop and self._task:
                self._loop.call_soon_threadsafe(self._task.cancel)
            return True

    def snapshot(self):
        ship = self.ship
        return {
            "status": self.status,
            "message": self.message,
            "countdown": self.countdown,
            "positionX": ship.position_x,
            "positionY": ship.position_y,
            "velocityX": ship.velocity_x,
            "velocityY": ship.velocity_y,
            "fuel": ship.fuel,
            "tilt": clamp(controls.tilt, -MAX_TILT, MAX_TILT),
            "thrust": bool(controls.thrust and ship.fuel > 0 and ship.state == "flying"),
            "impactSpeed": ship.impact_speed,
            "targetX": ship.target_x,
            "landingDistance": ship.landing_distance,
            "operationalZone": OPERATIONAL_ZONE,
            "gravity": ship.gravity,
            "startFuel": ship.start_fuel,
        }

    def _fail(self, message):
        self.message = message
        self.status = "error"

    def _run_thread(self):
        try:
            asyncio.run(self._main())
        except asyncio.CancelledError:
            controls.thrust = False
            self.status = "quit"
        except (BleakError, OSError, asyncio.TimeoutError) as error:
            self._fail(f"Bluetooth error: {error}")
        except Exception as error:
            self._fail(f"Unexpected error: {error}")

    async def _main(self):
        self._loop = asyncio.get_running_loop()
        self._task = asyncio.current_task()
        if self._quit_requested:      # quit pressed before the task existed
            self._task.cancel()
        await self._run()

    async def _run(self):
        device = await BleakScanner.find_device_by_filter(
            lambda device, advertisement: advertisement.local_name == DEVICE_NAME,
            timeout=7.0,
        )
        if device is None:
            self._fail("Remote not found. Check that the ESP32 is on and advertising.")
            return

        disconnected = asyncio.Event()

        def on_disconnect(client):
            controls.thrust = False   # don't keep a stale "ON" if the remote drops
            disconnected.set()

        self.status = "connecting"
        async with BleakClient(device, disconnected_callback=on_disconnect) as client:
            await client.start_notify(BUTTON_UUID, on_button_change)
            await client.start_notify(ANGLE_UUID, on_angle_change)

            self.status = "countdown"
            for seconds_left in (3, 2, 1):
                self.countdown = seconds_left
                await asyncio.sleep(1)
            self.countdown = 0

            await self._game_loop(disconnected)

    async def _game_loop(self, disconnected):
        ship = self.ship
        self.status = "flying"
        last_time = time.monotonic()

        while ship.state == "flying" and not disconnected.is_set():
            await asyncio.sleep(TICK)
            now = time.monotonic()
            ship.update(now - last_time, controls.thrust, controls.tilt)
            last_time = now

        if ship.state in ("landed", "crashed", "out_of_bounds"):
            self.status = ship.state
        else:
            self._fail("The remote disconnected during the flight.")


game = Game()