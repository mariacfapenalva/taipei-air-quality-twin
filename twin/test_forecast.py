"""
The real test of Step 4: run the twin with the forecaster over the whole replay
period (February to April 2025), which the model has never seen, and compare
every forecast with the PM2.5 value that really arrived 3 hours later.
"""
import collections

import numpy as np
import pandas as pd

from forecaster import POLLUTED, Forecaster
from state import TwinState

START = pd.Timestamp("2025-02-01 00:00", tz="Asia/Taipei")
END = pd.Timestamp("2025-04-30 23:00", tz="Asia/Taipei")
WARMUP = pd.Timedelta(hours=30)

data = pd.read_csv("data/processed/readings.csv.gz", parse_dates=["timestamp"])
data = data[(data["timestamp"] >= START - WARMUP) & (data["timestamp"] <= END)]
readings_per_hour = {T: g for T, g in data.groupby("timestamp")}

twin = TwinState()
forecaster = Forecaster()
counts = collections.Counter()

for T in pd.date_range(START - WARMUP, END + pd.Timedelta(hours=1), freq="h"):
    events = twin.clock_tick(T.to_pydatetime())
    if twin.now is not None and twin.now >= START:
        events += forecaster.update(twin)
    group = readings_per_hour.get(T)
    if group is not None:
        for r in group.itertuples():
            twin.reading(r.sensor_id, r.value, r.timestamp.to_pydatetime())
    for e in events:
        counts[e["type"]] += 1

# Compare each forecast with what really happened, and with persistence ("same as now")
pm25 = data[data["sensor"] == "pm25"].set_index(["station", "timestamp"])["value"]
rows = []
for (station, target_time), forecast in twin.forecasts.items():
    made_at = target_time - pd.Timedelta(hours=3)
    if (station, target_time) in pm25.index and (station, made_at) in pm25.index:
        rows.append((forecast, pm25[(station, made_at)], pm25[(station, target_time)]))
f, now, truth = map(np.array, zip(*rows))
polluted = truth > POLLUTED

print(f"Forecasts made: {len(twin.forecasts)}, compared with reality: {len(rows)}")
print("\nReal test on the replay period (Feb-Apr 2025), PM2.5 in 3 hours:")
for name, p in [("persistence (same as now)", now), ("our model", f)]:
    warned = p > POLLUTED
    caught = (warned & polluted).sum() / polluted.sum()
    correct = (warned & polluted).sum() / warned.sum()
    print(f"  {name:26s} MAE {np.mean(np.abs(p - truth)):.2f}   MAE polluted {np.mean(np.abs(p[polluted] - truth[polluted])):5.2f}"
          f"   caught {caught:.0%}   correct {correct:.0%}")
print(f"\nForecast warnings raised: {counts['forecast_warning']}")