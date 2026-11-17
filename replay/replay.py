import json
import os
import time

import pandas as pd
import paho.mqtt.client as mqtt

DATA_FILE = os.getenv("DATA_FILE", "data/processed/readings.csv.gz")
REPLAY_START = os.getenv("REPLAY_START", "2025-02-01 00:00")   # Taipei time
REPLAY_END = os.getenv("REPLAY_END", "2025-04-30 23:00")       # Taipei time
REPLAY_SPEED = float(os.getenv("REPLAY_SPEED", "3600"))        # 3600 = one data hour per second
MQTT_HOST = os.getenv("MQTT_HOST", "localhost")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))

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

readings_per_hour = {T: group for T, group in period.groupby("timestamp")}
all_hours = pd.date_range(start, end, freq="h")

T0 = start               
t0 = time.monotonic()    

START_DELAY = float(os.getenv("START_DELAY", "10"))
print(f"Waiting {START_DELAY} seconds so the twin can get ready")
time.sleep(START_DELAY)

for T in all_hours:
    send_at = t0 + (T - T0).total_seconds() / REPLAY_SPEED
    wait = send_at - time.monotonic()
    if wait > 0:
        time.sleep(wait)

    client.publish("taipei/replay/clock", json.dumps({"timestamp": T.isoformat()}), qos=1)

    group = readings_per_hour.get(T)
    if group is not None:
        for _, r in group.iterrows():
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

    n = 0 if group is None else len(group)
    print(f"{time.monotonic() - t0:6.2f} s   replaying {T}   ({n} readings)")

time.sleep(1)          
client.loop_stop()
client.disconnect()
print("Done")
