from datetime import timedelta

import joblib
import pandas as pd

from features import FEATURES, HORIZON, make_features

MODEL_FILE = "twin/model/pm25_model.joblib"
POLLUTED = 30.4


class Forecaster:
    def __init__(self, model_file=MODEL_FILE):
        self.model = joblib.load(model_file)

    def update(self, twin):
        if twin.now is None:
            return []

        hours = [twin.now - timedelta(hours=h) for h in range(29, -1, -1)]
        wide = pd.DataFrame(
            {s: [twin.history[s].get(t) for t in hours] for s in twin.sensors},
            index=pd.DatetimeIndex(hours),
        ).astype(float)

        features = make_features(wide)
        now_rows = features[features.index == wide.index[-1]]
        now_rows = now_rows[now_rows["pm25_lag0"].notna()]
        if now_rows.empty:
            return []
        predictions = self.model.predict(now_rows[FEATURES])

        events = []
        target_time = twin.now + timedelta(hours=HORIZON)
        for name, value in zip(now_rows["station_name"], predictions):
            station = name.capitalize()
            node = twin.graph.nodes[station]
            value = round(float(value), 1)
            warning = value > POLLUTED
            if warning and not node.get("forecast_warning") and (node["aqi"] or 0) <= 100:
                events.append(twin.add_event(
                    "forecast_warning", station,
                    f"PM2.5 expected to reach {value} ug/m3 at {target_time:%H:%M}"))
            node.update(forecast_pm25=value, forecast_for=target_time.isoformat(), forecast_warning=warning)
            twin.forecasts[(station, target_time)] = value
        return events
