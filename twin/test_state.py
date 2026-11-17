"""
Test the twin state without MQTT: feed it the February to April 2025 data
hour by hour, exactly as the replay would, and count what happens.
"""
import collections

import pandas as pd

from state import TwinState

START = pd.Timestamp("2025-02-01 00:00", tz="Asia/Taipei")
END = pd.Timestamp("2025-04-30 23:00", tz="Asia/Taipei")

data = pd.read_csv("data/processed/readings.csv.gz", parse_dates=["timestamp"])
data = data[(data["timestamp"] >= START) & (data["timestamp"] <= END)]
readings_per_hour = {T: group for T, group in data.groupby("timestamp")}

twin = TwinState()
counts = collections.Counter()
all_events = []

# One extra hour at the end, so the last hour is also processed
for T in pd.date_range(START, END + pd.Timedelta(hours=1), freq="h"):
    events = twin.clock_tick(T.to_pydatetime())
    group = readings_per_hour.get(T)
    if group is not None:
        for r in group.itertuples():
            events += twin.reading(r.sensor_id, r.value, r.timestamp.to_pydatetime())
    for e in events:
        counts[e["type"]] += 1
        all_events.append(e)

print("Events in February to April 2025:")
for kind, n in counts.most_common():
    print(f"  {kind:15s} {n}")

print("\nFirst pollution episodes:")
for e in [e for e in all_events if e["type"] == "episode_start"][:3]:
    print(" ", e["time"], e["subject"], "-", e["details"])

print("\nFirst upwind alerts:")
for e in [e for e in all_events if e["type"] == "upwind_alert"][:3]:
    print(" ", e["time"], e["subject"], "-", e["details"])

print("\nState at the end:", twin.snapshot()["time"])
for station, s in twin.snapshot()["stations"].items():
    print(f"  {station:10s} AQI {s['aqi']}  {s['level']}  ({s['episode']})")