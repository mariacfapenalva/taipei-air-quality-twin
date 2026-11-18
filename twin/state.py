"""
The live state of the digital twin.

It combines the two parts of our representation model (Lecture 4):
- the knowledge graph (structure), from knowledge_graph.py
- the state-transition system (behaviour): the facts that are true now, changed
  by actions (reading, clockTick), and three finite state machines:
    * air quality level per station
    * episode per station (Normal / Episode)
    * status per sensor (OK / Silent)
"""
import math
from datetime import timedelta

from aqi import compute_aqi, indicators_from_history
from knowledge_graph import build_graph

HISTORY_HOURS = 30          # how many hours of history we keep per sensor (the forecast needs 25)
SILENT_AFTER_HOURS = 2      # a sensor is Silent after this many hours without a reading
EPISODE_HOURS = 3           # hours in a row needed to start or end an episode
EPISODE_AQI = 100           # an episode means AQI above this value (worse than Moderate)
CALM_WIND = 0.5             # m/s, below this the wind direction is not used
UPWIND_ANGLE = 45           # degrees, how well the wind must point from A to B


def bearing(lat1, lon1, lat2, lon2):
    """Compass direction (0 = north, 90 = east) from point 1 to point 2."""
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
        self.now = None            # the last complete hour the state describes
        self.current_hour = None   # the hour whose readings are arriving now
        self.history = {s: {} for s in self.sensors}   # sensor -> {hour: value}
        self.events = []           # everything that happened, newest last
        self.forecasts = {}        # (station, time) -> forecast PM2.5, from Step 4
        self.fidelity = {}         # how good the forecasts are, from Step 4 part 3

        # Initial values of the state (the "initial situation")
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

    # ------------------------------------------------------------------ helpers
    def station_of(self, sensor_id):
        return next(iter(self.graph.predecessors(sensor_id)))

    def sensor_kind(self, sensor_id):
        return sensor_id.split("_", 1)[1]      # "shilin_pm25" -> "pm25"

    def recent_values(self, sensor_id, hours):
        """The values of the last `hours` hours up to self.now (None if missing)."""
        h = self.history.get(sensor_id, {})
        return [h.get(self.now - timedelta(hours=i)) for i in range(hours - 1, -1, -1)]

    def add_event(self, kind, subject, details):
        event = {"time": self.now.isoformat(), "type": kind, "subject": subject, "details": details}
        self.events.append(event)
        return event

    # ------------------------------------------------------------------ actions
    def reading(self, sensor_id, value, timestamp):
        """Action reading(sensor, value, time): a new sensor reading arrives."""
        if sensor_id not in self.history:
            return []
        self.history[sensor_id][timestamp] = value
        node = self.graph.nodes[sensor_id]
        node.update(value=value, time=timestamp.isoformat())
        events = []
        # Sensor FSM: Silent -> OK when a reading arrives
        if node["status"] == "Silent":
            node["status"] = "OK"
            self.now = self.now or timestamp
            events.append(self.add_event("sensor_back", sensor_id, "sensor sends readings again"))
        return events

    def clock_tick(self, timestamp):
        """
        Action clockTick(time): a new hour starts. All readings of the previous
        hour have arrived, so we update the derived state for that hour.
        """
        events = []
        if self.current_hour is not None and timestamp > self.current_hour:
            self.now = self.current_hour
            events += self._update_sensor_status()
            events += self._update_stations()
            events += self._update_wind_relations()
            self._forget_old_history()
        self.current_hour = timestamp
        return events

    # ------------------------------------------------------------------ updates
    def _update_sensor_status(self):
        """Sensor FSM: OK -> Silent after SILENT_AFTER_HOURS without a reading."""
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

            # Air quality: official AQI from the last 12 hours
            history = {k: self.recent_values(sensor[k], 12)
                       for k in ["pm25", "pm10", "o3", "co", "no2"] if k in sensor}
            aqi, level, main, _ = compute_aqi(indicators_from_history(history))

            # Level FSM: an event every time the level changes
            if level is not None and node["level"] is not None and level != node["level"]:
                events.append(self.add_event("level_change", st, f"{node['level']} -> {level} (AQI {aqi})"))
            if aqi is not None:
                node.update(aqi=aqi, level=level, main_pollutant=main)

            # Episode FSM: Normal <-> Episode after EPISODE_HOURS hours in a row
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

            # Wind of this hour
            if "wind_speed" in sensor:
                node["wind_speed"] = self.history[sensor["wind_speed"]].get(self.now)
                node["wind_dir"] = self.history[sensor["wind_dir"]].get(self.now)
        return events

    def _wind_of(self, station):
        """Wind of a station. Datong has no wind sensor, so it uses its nearest neighbour."""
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
        """
        upwindOf(A, B) is true when the wind at A blows from A towards its neighbour B.
        The wind direction is where the wind comes FROM, so it blows towards wind_dir + 180.
        """
        events = []
        # Remove last hour's upwindOf facts (effects-), then add the new ones (effects+)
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

        # Early warning: a station gets an alert when a station upwind of it is above Moderate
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

    # ------------------------------------------------------------------ output
    def snapshot(self):
        """The current state as a plain dictionary (to publish as JSON)."""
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