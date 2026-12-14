import asyncio
import struct

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError

DEVICE_NAME = "Ship Remote"
BUTTON_UUID = "563a715c-d3c5-4817-9e6d-ee6aec89e223"
ANGLE_UUID = "6f2b8c1e-3a47-4d9b-b5a1-0c8e7d4f2a91"

# callback lorsque l'etat du bouton change.
def on_button_change(characteristic, data):
	# NB : J'envoie un message de 4 byte avec mon ESP (int), mais BLE est
	# small endian donc le toggle on/off se trouve dans le premier octet recu.
    btn = "ON" if data[0] == 1 else "OFF"
    print(f"Bouton : {btn}")

def on_angle_change(characteristic, data):
    (roll,) = struct.unpack("<f", data)   # one little-endian 32-bit float
    print(f"Roll: {roll:.1f}°")

# Bleak utilise des appels asynchrone. La chaine d'appel doit donc
# etre async.
async def main():
    print(f"Scanning for {DEVICE_NAME}...")

    device = await BleakScanner.find_device_by_filter(
        lambda device, advertisement: (advertisement.local_name == DEVICE_NAME),
        timeout=7.0,
    )

    if device is None:
        print("Device not found. Check that the ESP32 is advertising.")
        return

    print(f"Found {device.name} [{device.address}]")

    async with BleakClient(device) as client:
        print(f"Connected to {device.address}")

        await client.start_notify(BUTTON_UUID, on_button_change)

        await client.start_notify(ANGLE_UUID, on_angle_change)

        print("Listening for button changes. Press Ctrl+C to exit.")

        while True:
            await asyncio.sleep(1)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, EOFError):
        print("\nExiting.")
    except (BleakError, OSError, asyncio.TimeoutError) as error:
        print(f"Bluetooth error: {error}")