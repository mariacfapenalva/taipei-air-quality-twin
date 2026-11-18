"""
Fidelity and drift (Step 4, part 3).

Every hour the twin compares the forecast it made 3 hours ago with the PM2.5 value
that has just arrived, and with persistence ("same as now"). From these errors it
keeps a 3-day (72-hour) average per station, and runs one more state machine:

    model state:   OK  <->  Drift
      Drift  = the error is more than 1.5x the error of the check period
               at 5 or more of the 7 stations (a city-wide change)
      OK     = again at 2 or fewer stations
    station anomaly (per station):  OK  <->  Anomaly
      one station's error is more than 2x the check error AND more than 2x the
      typical (median) error of the other stations -> probably a sensor problem,
      not drift, because the other stations do not show it
"""
import json
from collections import deque
from datetime import timedelta

from features import HORIZON

INFO_FILE = "twin/model/model_info.json"
WINDOW = 72              # hours in the moving average of the error (3 days)
MIN_HOURS = 24           # we need at least one day of errors before judging
DRIFT_FACTOR = 1.5       # error this many times the check error counts as "too high"
DRIFT_STATIONS = 5       # drift when this many stations are too high at the same time
DRIFT_END_STATIONS = 2   # drift ends when this many or fewer are too high
ANOMALY_FACTOR = 2.0     # anomaly: this many times the check error AND the other stations' error


def median(values):
    values = sorted(values)
    n = len(values)
    return None if n == 0 else (values[n // 2] if n % 2 else (values[n // 2 - 1] + values[n // 2]) / 2)


def mean(values):
    return sum(values) / len(values) if values else None


class FidelityMonitor:
    def __init__(self, info_file=INFO_FILE):
        with open(info_file) as f:
            info = json.load(f)
        self.reference = info["check_results"]["gradient boosting, weighted"]["mae"]
        self.errors = {}          # station -> last 72 (model error, persistence error)
        self.total = {"model": 0.0, "persistence": 0.0, "n": 0}
        self.state = "OK"

    def update(self, twin):
        """Compare the forecasts made 3 hours ago with the values that just arrived."""
        if twin.now is None:
            return []
        events = []
        too_high = []

        for st in twin.stations:
            node = twin.graph.nodes[st]
            sensor = f"{st.lower()}_pm25"
            forecast = twin.forecasts.pop((st, twin.now), None)
            actual = twin.history[sensor].get(twin.now)
            earlier = twin.history[sensor].get(twin.now - timedelta(hours=HORIZON))
            window = self.errors.setdefault(st, deque(maxlen=WINDOW))

            if forecast is not None and actual is not None and earlier is not None:
                e_model, e_persistence = abs(forecast - actual), abs(earlier - actual)
                window.append((e_model, e_persistence))
                self.total["model"] += e_model
                self.total["persistence"] += e_persistence
                self.total["n"] += 1

            if len(window) >= MIN_HOURS:
                node["mae_model_72h"] = round(mean([m for m, _ in window]), 2)
                node["mae_persistence_72h"] = round(mean([p for _, p in window]), 2)
                if node["mae_model_72h"] > DRIFT_FACTOR * self.reference:
                    too_high.append(st)

        # Station anomaly: one station much worse than the check error AND than the other stations
        maes = {st: twin.graph.nodes[st].get("mae_model_72h") for st in twin.stations}
        for st in twin.stations:
            node = twin.graph.nodes[st]
            mae = maes[st]
            others = median([m for s, m in maes.items() if s != st and m is not None])
            anomaly = (mae is not None and others is not None
                       and mae > ANOMALY_FACTOR * self.reference and mae > ANOMALY_FACTOR * others)
            if anomaly and not node.get("anomaly"):
                events.append(twin.add_event(
                    "station_anomaly", st,
                    f"forecast error {mae} is {mae / others:.1f}x that of the other stations, check the sensors"))
            elif node.get("anomaly") and not anomaly:
                events.append(twin.add_event("anomaly_end", st, "forecast error back in line with the other stations"))
            node["anomaly"] = anomaly

        # Model state machine: OK <-> Drift (a city-wide rise of the error).
        # Stations with an anomaly are left out: a broken sensor is not drift.
        too_high = [st for st in too_high if not twin.graph.nodes[st]["anomaly"]]
        if self.state == "OK" and len(too_high) >= DRIFT_STATIONS:
            self.state = "Drift"
            events.append(twin.add_event(
                "model_drift", "model",
                f"3-day error above {DRIFT_FACTOR}x the check error at {len(too_high)} stations, retraining advised"))
        elif self.state == "Drift" and len(too_high) <= DRIFT_END_STATIONS:
            self.state = "OK"
            events.append(twin.add_event("drift_end", "model", "the forecast error is back to normal"))

        twin.fidelity = self.summary()
        return events

    def summary(self):
        n = self.total["n"]
        return {
            "model_state": self.state,
            "reference_mae": self.reference,
            "compared_forecasts": n,
            "mae_model": round(self.total["model"] / n, 2) if n else None,
            "mae_persistence": round(self.total["persistence"] / n, 2) if n else None,
        }