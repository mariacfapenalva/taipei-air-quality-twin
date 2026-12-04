import math
from datetime import timedelta

from aqi import compute_aqi, indicators_from_history
from knowledge_graph import build_graph

HISTORY_HOURS = 30
SILENT_AFTER_HOURS = 2
EPISODE_HOURS = 3
EPISODE_AQI = 100
CALM_WIND = 0.5
UPWIND_ANGLE = 45


def bearing(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(math.radians, [lat1, lon1, lat2, lon2])
    x = math.sin(lon2 - lon1) * math.cos(lat2)
    y = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(lon2 - lon1)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def angle_difference(a, b):
    return abs((a - b + 180) % 360 - 180)


class TwinState:
    def __init__(self):
        self.graph = build_graph()
        self.stations = [n for n, d in self.graph.nodes(data=True) if d.get("kind") == "station"]
        self.sensors = [n for n, d in self.graph.nodes(data=True) if d.get("kind") == "sensor"]
        self.now = None
        self.current_hour = None
        self.history = {s: {} for s in self.sensors}
        self.events = []
        self.forecasts = {}
        self.fidelity = {}

        for s in self.sensors:
            self.graph.nodes[s].update(value=None, time=None, status="OK")
        for st in self.stations:
            self.graph.nodes[st].update(
                aqi=None, level=None, main_pollutant=None,
                episode="Normal", hours_above=0, hours_below=0,
                wind_speed=None, wind_dir=None, upwind_alert=False,
                forecast_pm25=None, forecast_for=None, forecast_warning=False,
                mae_model_72h=None, mae_persistence_72h=None, anomaly=False,
            )

    def station_of(self, sensor_id):
        return next(iter(self.graph.predecessors(sensor_id)))

    def sensor_kind(self, sensor_id):
        return sensor_id.split("_", 1)[1]

    def recent_values(self, sensor_id, hours):
        h = self.history.get(sensor_id, {})
        return [h.get(self.now - timedelta(hours=i)) for i in range(hours - 1, -1, -1)]

    def add_event(self, kind, subject, details):
        event = {"time": self.now.isoformat(), "type": kind, "subject": subject, "details": details}
        self.events.append(event)
        return event

    def reading(self, sensor_id, value, timestamp):
        if sensor_id not in self.history:
            return []
        self.history[sensor_id][timestamp] = value
        node = self.graph.nodes[sensor_id]
        node.update(value=value, time=timestamp.isoformat())
        events = []
        if node["status"] == "Silent":
            node["status"] = "OK"
            self.now = self.now or timestamp
            events.append(self.add_event("sensor_back", sensor_id, "sensor sends readings again"))
        return events

    def clock_tick(self, timestamp):
        events = []
        if self.current_hour is not None and timestamp > self.current_hour:
            self.now = self.current_hour
            events += self._update_sensor_status()
            events += self._update_stations()
            events += self._update_wind_relations()
            self._forget_old_history()
        self.current_hour = timestamp
        return events

    def _update_sensor_status(self):
        events = []
        for s in self.sensors:
            node = self.graph.nodes[s]
            hours = self.history[s]
            last = max(hours) if hours else None
            silent_for = None if last is None else (self.now - last) / timedelta(hours=1)
            if node["status"] == "OK" and (last is None or silent_for >= SILENT_AFTER_HOURS):
                node["status"] = "Silent"
                events.append(self.add_event("sensor_silent", s, f"no reading for {SILENT_AFTER_HOURS} hours"))
        return events

    def _update_stations(self):
        events = []
        for st in self.stations:
            node = self.graph.nodes[st]
            sensor = {self.sensor_kind(s): s for s in self.graph.successors(st)
                      if self.graph.nodes[s].get("kind") == "sensor"}

            history = {k: self.recent_values(sensor[k], 12)
                       for k in ["pm25", "pm10", "o3", "co", "no2"] if k in sensor}
            aqi, level, main, _ = compute_aqi(indicators_from_history(history))

            if level is not None and node["level"] is not None and level != node["level"]:
                events.append(self.add_event("level_change", st, f"{node['level']} -> {level} (AQI {aqi})"))
            if aqi is not None:
                node.update(aqi=aqi, level=level, main_pollutant=main)

            if aqi is not None:
                if aqi > EPISODE_AQI:
                    node["hours_above"] += 1
                    node["hours_below"] = 0
                else:
                    node["hours_below"] += 1
                    node["hours_above"] = 0
                if node["episode"] == "Normal" and node["hours_above"] >= EPISODE_HOURS:
                    node["episode"] = "Episode"
                    events.append(self.add_event("episode_start", st, f"AQI above {EPISODE_AQI} for {EPISODE_HOURS} hours, main pollutant {main}"))
                elif node["episode"] == "Episode" and node["hours_below"] >= EPISODE_HOURS:
                    node["episode"] = "Normal"
                    events.append(self.add_event("episode_end", st, f"AQI at or below {EPISODE_AQI} for {EPISODE_HOURS} hours"))

            if "wind_speed" in sensor:
                node["wind_speed"] = self.history[sensor["wind_speed"]].get(self.now)
                node["wind_dir"] = self.history[sensor["wind_dir"]].get(self.now)
        return events

    def _wind_of(self, station):
        node = self.graph.nodes[station]
        if node["wind_dir"] is not None:
            return node["wind_speed"], node["wind_dir"]
        neighbours = [(d["distance_km"], b) for _, b, rel, d in self.graph.out_edges(station, keys=True, data=True)
                      if rel == "neighbourOf"]
        for _, b in sorted(neighbours):
            nb = self.graph.nodes[b]
            if nb["wind_dir"] is not None:
                return nb["wind_speed"], nb["wind_dir"]
        return None, None

    def _update_wind_relations(self):
        events = []
        old = [(a, b) for a, b, rel in self.graph.edges(keys=True) if rel == "upwindOf"]
        for a, b in old:
            self.graph.remove_edge(a, b, key="upwindOf")
        for a, b, rel in list(self.graph.edges(keys=True)):
            if rel != "neighbourOf":
                continue
            speed, direction = self._wind_of(a)
            if speed is None or direction is None or speed < CALM_WIND:
                continue
            na, nb = self.graph.nodes[a], self.graph.nodes[b]
            blows_towards = (direction + 180) % 360
            if angle_difference(blows_towards, bearing(na["latitude"], na["longitude"],
                                                       nb["latitude"], nb["longitude"])) <= UPWIND_ANGLE:
                self.graph.add_edge(a, b, key="upwindOf", relation="upwindOf")

        for st in self.stations:
            node = self.graph.nodes[st]
            sources = [a for a, _, rel in self.graph.in_edges(st, keys=True)
                       if rel == "upwindOf" and (self.graph.nodes[a]["aqi"] or 0) > EPISODE_AQI]
            alert = bool(sources) and (node["aqi"] or 0) <= EPISODE_AQI
            if alert and not node["upwind_alert"]:
                events.append(self.add_event("upwind_alert", st, f"polluted air upwind at {', '.join(sources)}"))
            node["upwind_alert"] = alert
        return events

    def _forget_old_history(self):
        limit = self.now - timedelta(hours=HISTORY_HOURS)
        for s in self.sensors:
            for t in [t for t in self.history[s] if t <= limit]:
                del self.history[s][t]

    def snapshot(self):
        g = self.graph
        return {
            "time": self.now.isoformat() if self.now else None,
            "stations": {
                st: {k: g.nodes[st][k] for k in
                     ["aqi", "level", "main_pollutant", "episode", "wind_speed", "wind_dir",
                      "upwind_alert", "forecast_pm25", "forecast_for", "forecast_warning",
                      "mae_model_72h", "mae_persistence_72h", "anomaly",
                      "latitude", "longitude"]}
                for st in self.stations
            },
            "sensors": {s: {k: g.nodes[s][k] for k in ["value", "time", "status"]} for s in self.sensors},
            "upwind": [[a, b] for a, b, rel in g.edges(keys=True) if rel == "upwindOf"],
            "fidelity": self.fidelity,
            "events": self.events[-20:],
        }
