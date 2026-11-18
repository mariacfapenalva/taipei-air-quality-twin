"""
Run the twin up to 12 February 2025 at 13:00 (in the middle of the first pollution
episode), export its state as RDF, save it, and ask it two questions in SPARQL.
"""
import pandas as pd

from rdf_export import QUERY_DOWNWIND, QUERY_EPISODES, to_rdf
from state import TwinState

START = pd.Timestamp("2025-02-11 13:00", tz="Asia/Taipei")
END = pd.Timestamp("2025-02-12 13:00", tz="Asia/Taipei")

data = pd.read_csv("data/processed/readings.csv.gz", parse_dates=["timestamp"])
data = data[(data["timestamp"] >= START) & (data["timestamp"] <= END)]
readings_per_hour = {T: g for T, g in data.groupby("timestamp")}

twin = TwinState()
for T in pd.date_range(START, END + pd.Timedelta(hours=1), freq="h"):
    twin.clock_tick(T.to_pydatetime())
    group = readings_per_hour.get(T)
    if group is not None:
        for r in group.itertuples():
            twin.reading(r.sensor_id, r.value, r.timestamp.to_pydatetime())

rdf = to_rdf(twin)
rdf.serialize("data/twin_state_example.ttl", format="turtle")
print(f"State at {twin.now}: {len(rdf)} triples, saved in data/twin_state_example.ttl")

print("\nWhich stations are in a pollution episode?")
for row in rdf.query(QUERY_EPISODES):
    print(f"  {row.station.split('#')[1]:10s} AQI {row.aqi}  ({row.pollutant.split('#')[1]})")

print("\nWhich stations get polluted air from upwind?")
for row in rdf.query(QUERY_DOWNWIND):
    print(f"  {row.polluted.split('#')[1]:10s} -> {row.downwind.split('#')[1]}")