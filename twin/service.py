"""
The twin service: listens to the replay on MQTT, keeps the twin state up to date,
and publishes the state and the events.

Subscribes to   taipei/replay/clock          (clockTick action)
                taipei/<station>/<sensor>    (reading action)
Publishes       taipei/twin/state            the full state, once per hour (retained)
                taipei/twin/events           one message per event
                taipei/twin/rdf              the state as an RDF knowledge graph (Turtle, retained)
"""
import json
import os
import time
from datetime import datetime, timedelta

import pandas as pd
import paho.mqtt.client as mqtt

from fidelity import FidelityMonitor
from forecaster import Forecaster
from rdf_export import to_rdf
from state import TwinState

# ---------------- Settings ----------------
DATA_FILE = os.getenv("DATA_FILE", "data/processed/readings.csv.gz")
REPLAY_START = os.getenv("REPLAY_START", "2025-02-01 00:00")   # Taipei time
WARMUP_HOURS = int(os.getenv("WARMUP_HOURS", "30"))
MODEL_FILE = os.getenv("MODEL_FILE", "twin/model/pm25_model.joblib")
INFO_FILE = os.getenv("INFO_FILE", "twin/model/model_info.json")
MQTT_HOST = os.getenv("MQTT_HOST", "localhost")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))

twin = TwinState()
forecaster = Forecaster(MODEL_FILE)
fidelity = FidelityMonitor(INFO_FILE)


# ---------------- 1. Initial situation: warm up with the hours before the replay ----------------
def warm_up():
    """
    Feed the twin the WARMUP_HOURS hours before the replay starts, so the moving
    averages, AQI levels and episode states are already correct at the start.
    """
    start = pd.Timestamp(REPLAY_START, tz="Asia/Taipei")
    first = start - pd.Timedelta(hours=WARMUP_HOURS)
    data = pd.read_csv(DATA_FILE, parse_dates=["timestamp"])
    data = data[(data["timestamp"] >= first) & (data["timestamp"] < start)]
    readings_per_hour = {T: g for T, g in data.groupby("timestamp")}

    for T in pd.date_range(first, start - pd.Timedelta(hours=1), freq="h"):
        twin.clock_tick(T.to_pydatetime())
        group = readings_per_hour.get(T)
        if group is not None:
            for r in group.itertuples():
                twin.reading(r.sensor_id, r.value, r.timestamp.to_pydatetime())
    twin.events.clear()   # events of the warm-up are not real-time events
    print(f"Warm-up done with {len(data)} readings from {first} to {start - pd.Timedelta(hours=1)}")


# ---------------- 2. React to MQTT messages ----------------
def publish_events(client, events):
    for e in events:
        client.publish("taipei/twin/events", json.dumps(e), qos=1)
        print(f"  EVENT {e['type']:14s} {e['subject']:18s} {e['details']}")


def on_connect(client, userdata, flags, reason_code, properties):
    client.subscribe("taipei/#", qos=1)
    print("Connected and subscribed to taipei/#")


def on_message(client, userdata, msg):
    if msg.topic.startswith("taipei/twin/") or msg.topic == "taipei/replay/status":
        return   # our own output, ignore
    data = json.loads(msg.payload)
    timestamp = datetime.fromisoformat(data["timestamp"])

    if msg.topic == "taipei/replay/clock":
        # Action clockTick: the previous hour is complete, update and publish the state
        events = twin.clock_tick(timestamp)
        if twin.now is not None:
            events += fidelity.update(twin)       # Step 4: compare old forecasts with reality
            events += forecaster.update(twin)     # Step 4: ML forecast, added to the graph
            client.publish("taipei/twin/state", json.dumps(twin.snapshot()), qos=1, retain=True)
            client.publish("taipei/twin/rdf", to_rdf(twin).serialize(format="turtle"), qos=1, retain=True)
            in_episode = [st for st in twin.stations if twin.graph.nodes[st]["episode"] == "Episode"]
            print(f"{twin.now:%Y-%m-%d %H:%M}  episodes: {', '.join(in_episode) or '-'}   model: {fidelity.state}")
        publish_events(client, events)
    else:
        # Action reading
        events = twin.reading(data["sensor_id"], data["value"], timestamp)
        publish_events(client, events)


# ---------------- 3. Start ----------------
warm_up()

client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
client.on_connect = on_connect
client.on_message = on_message
for attempt in range(30):
    try:
        client.connect(MQTT_HOST, MQTT_PORT)
        break
    except OSError:
        print("Broker not ready yet, trying again in 2 seconds")
        time.sleep(2)
else:
    raise SystemExit("Could not connect to the broker")

client.loop_forever()