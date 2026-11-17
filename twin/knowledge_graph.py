import math

import networkx as nx
import pandas as pd

STATIONS_FILE = "data/processed/stations.csv"
SENSORS_FILE = "data/processed/sensors.csv"
NEIGHBOUR_DISTANCE_KM = 7

STATION_CLASS = {
    "general": "GeneralStation",
    "traffic": "TrafficStation",
    "national_park": "BackgroundStation",
}

PROPERTY = {
    "pm25": "PM2.5", "pm10": "PM10", "o3": "O3", "no2": "NO2", "co": "CO",
    "wind_speed": "WindSpeed", "wind_dir": "WindDirection",
}


def distance_km(lat1, lon1, lat2, lon2):
    """Distance between two points on Earth (haversine formula)."""
    lat1, lon1, lat2, lon2 = map(math.radians, [lat1, lon1, lat2, lon2])
    a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def add_triple(g, subject, relation, obj):
    """Add one triple (subject, relation, object) to the graph."""
    g.add_edge(subject, obj, key=relation, relation=relation)


def build_graph():
    g = nx.MultiDiGraph()

    # ---------- 1. Classes (the ontology / schema) ----------
    for c in ["Station", "Sensor", "ObservableProperty"]:
        g.add_node(c, kind="class")
    for c in STATION_CLASS.values():
        g.add_node(c, kind="class")
        add_triple(g, c, "subClassOf", "Station")
    for p in PROPERTY.values():
        g.add_node(p, kind="property")
        add_triple(g, p, "type", "ObservableProperty")

    # ---------- 2. Stations (instances) ----------
    stations = pd.read_csv(STATIONS_FILE)
    for _, s in stations.iterrows():
        g.add_node(s["station"], kind="station", station_id=int(s["station_id"]),
                   name_zh=s["name_zh"], latitude=s["latitude"], longitude=s["longitude"])
        add_triple(g, s["station"], "type", STATION_CLASS[s["type"]])

    # ---------- 3. Sensors (instances) ----------
    sensors = pd.read_csv(SENSORS_FILE)
    for _, s in sensors.iterrows():
        g.add_node(s["sensor_id"], kind="sensor", unit=s["unit"])
        add_triple(g, s["sensor_id"], "type", "Sensor")
        add_triple(g, s["sensor_id"], "observes", PROPERTY[s["sensor"]])
        add_triple(g, s["station"], "hasSensor", s["sensor_id"])

    # ---------- 4. Neighbours (fixed relation between stations) ----------
    rows = list(stations.itertuples())
    for a in rows:
        dists = {b.station: distance_km(a.latitude, a.longitude, b.latitude, b.longitude)
                 for b in rows if b.station != a.station}
        nearest = min(dists, key=dists.get)
        for b, d in dists.items():
            if d <= NEIGHBOUR_DISTANCE_KM or b == nearest:
                # neighbourOf goes both ways
                add_triple(g, a.station, "neighbourOf", b)
                add_triple(g, b, "neighbourOf", a.station)
                g[a.station][b]["neighbourOf"]["distance_km"] = round(d, 1)
                g[b][a.station]["neighbourOf"]["distance_km"] = round(d, 1)
    return g


if __name__ == "__main__":
    g = build_graph()
    print("Nodes:", g.number_of_nodes(), " Triples:", g.number_of_edges())

    print("\nSome triples about Shilin:")
    for s, o, rel in g.out_edges("Shilin", keys=True):
        print(f"  {s:12s} {rel:12s} {o}")

    print("\nNeighbour links:")
    seen = set()
    for a, b, rel, data in g.edges(keys=True, data=True):
        if rel == "neighbourOf" and (b, a) not in seen:
            seen.add((a, b))
            print(f"  {a:10s} - {b:10s} {data['distance_km']} km")