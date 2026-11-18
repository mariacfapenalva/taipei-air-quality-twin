"""
Test the fidelity and drift monitor over the whole replay (February to April 2025).

Run normally:            python twin/test_fidelity.py
Run with a broken sensor: python twin/test_fidelity.py broken
  (from 1 March, Shilin's PM2.5 sensor reports 25 ug/m3 too much, to check that
   the twin finds a single faulty sensor and does not mistake it for drift)
"""
import sys

import pandas as pd

from fidelity import FidelityMonitor
from forecaster import Forecaster
from state import TwinState

START = pd.Timestamp("2025-02-01 00:00", tz="Asia/Taipei")
END = pd.Timestamp("2025-04-30 23:00", tz="Asia/Taipei")
WARMUP = pd.Timedelta(hours=30)
BROKEN = len(sys.argv) > 1 and sys.argv[1] == "broken"

data = pd.read_csv("data/processed/readings.csv.gz", parse_dates=["timestamp"])
data = data[(data["timestamp"] >= START - WARMUP) & (data["timestamp"] <= END)]
if BROKEN:
    fault = (data["sensor_id"] == "shilin_pm25") & (data["timestamp"] >= pd.Timestamp("2025-03-01", tz="Asia/Taipei"))
    data.loc[fault, "value"] += 25
    print("Simulating a broken sensor: shilin_pm25 reports +25 ug/m3 from 1 March\n")
readings_per_hour = {T: g for T, g in data.groupby("timestamp")}

twin = TwinState()
forecaster = Forecaster()
fidelity = FidelityMonitor()

for T in pd.date_range(START - WARMUP, END + pd.Timedelta(hours=1), freq="h"):
    events = twin.clock_tick(T.to_pydatetime())
    if twin.now is not None and twin.now >= START:
        events += fidelity.update(twin)
        events += forecaster.update(twin)
    group = readings_per_hour.get(T)
    if group is not None:
        for r in group.itertuples():
            twin.reading(r.sensor_id, r.value, r.timestamp.to_pydatetime())
    for e in events:
        if e["type"] in ("model_drift", "drift_end", "station_anomaly", "anomaly_end"):
            print(f"  {e['time'][:16]}  {e['type']:15s} {e['subject']:8s} {e['details']}")

s = twin.fidelity
print(f"\nCompared {s['compared_forecasts']} forecasts with reality")
print(f"  average error of the model:       {s['mae_model']} ug/m3")
print(f"  average error of persistence:     {s['mae_persistence']} ug/m3")
print(f"  error in the check period (2024): {s['reference_mae']} ug/m3")