import asyncio
import os
import sys

from aioesphomeapi import APIClient

# Host and API key come from the command line or environment variables,
# never hard-coded (so this file is safe to publish):
#   python esp_subscribe.py <HOST> <API_KEY>
#   ESPHOME_HOST=... ESPHOME_KEY=... python esp_subscribe.py
HOST = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("ESPHOME_HOST")
KEY = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("ESPHOME_KEY")
PORT = 6053

if not HOST or not KEY:
    print("usage: esp_subscribe.py <HOST> <API_KEY>", file=sys.stderr)
    sys.exit(2)


def log(msg):
    print(msg, flush=True)


async def main():
    client = APIClient(HOST, PORT, noise_psk=KEY)
    await client.connect(login=True)
    info = await client.device_info()
    log(f"CONNECTED name={getattr(info, 'name', '?')}")

    def on_state(state):
        log(f"STATE {state.key} = {state.state}")

    client.subscribe_states(on_state)
    for _ in range(12):  # 12 x 10s = 120s
        await asyncio.sleep(10)
    await client.disconnect()
    log("DONE")


if __name__ == "__main__":
    asyncio.run(main())