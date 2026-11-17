import json
import os
import time

import pandas as pd
import paho.mqtt.client as mqtt

# ---------------- Settings ----------------
# Each setting is read from an environment variable. If it is not set,
# the default value after the comma is used.
DATA_FILE = os.getenv("DATA_FILE", "data/processed/readings_2025.csv.gz")
REPLAY_START = os.getenv("REPLAY_START", "2025-10-01 00:00")   # Taipei time
REPLAY_END = os.getenv("REPLAY_END", "2025-12-31 23:00")       # Taipei time
REPLAY_SPEED = float(os.getenv("REPLAY_SPEED", "3600"))        # 3600 = one data hour per second
MQTT_HOST = os.getenv("MQTT_HOST", "localhost")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))

# ---------------- 1. Load the readings for the chosen period ----------------
readings = pd.read_csv(DATA_FILE)
readings["timestamp"] = pd.to_datetime(readings["timestamp"])

start = pd.Timestamp(REPLAY_START, tz="Asia/Taipei")
end = pd.Timestamp(REPLAY_END, tz="Asia/Taipei")

period = readings[(readings["timestamp"] >= start) & (readings["timestamp"] <= end)]
period = period.sort_values(["timestamp", "sensor_id"])
print("Readings to replay:", len(period))
print("This will take about", (end - start).total_seconds() / REPLAY_SPEED, "seconds")

# ---------------- 2. Connect to the broker ----------------
client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
for attempt in range(30):
    try:
        client.connect(MQTT_HOST, MQTT_PORT)
        break
    except OSError:
        print("Broker not ready yet, trying again in 2 seconds")
        time.sleep(2)
else:
    raise SystemExit("Could not connect to the broker")
client.loop_start()
print("Connected to the broker")

# ---------------- 3. Publish every reading at the right moment ----------------
T0 = start               # dataset time where the replay starts
t0 = time.monotonic()    # real (wall-clock) time when the replay starts
current_hour = None

for _, r in period.iterrows():
    # When should this reading be sent?  t0 + (T - T0) / speed
    T = r["timestamp"]
    send_at = t0 + (T - T0).total_seconds() / REPLAY_SPEED

    # Wait until that moment
    wait = send_at - time.monotonic()
    if wait > 0:
        time.sleep(wait)

    topic = f"taipei/{r['station'].lower()}/{r['sensor']}"
    message = {
        "sensor_id": r["sensor_id"],
        "station": r["station"],
        "sensor": r["sensor"],
        "value": r["value"],
        "unit": r["unit"],
        "timestamp": T.isoformat(),
    }
    client.publish(topic, json.dumps(message), qos=1)

    # Print one line per data hour, so we can follow the replay
    if T != current_hour:
        current_hour = T
        print(f"{time.monotonic() - t0:6.2f} s   replaying {T}")

# ---------------- 4. Disconnect ----------------
time.sleep(1)          # give the last messages time to leave
client.loop_stop()
client.disconnect()
print("Done")