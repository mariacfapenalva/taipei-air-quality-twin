import numpy as np
import pandas as pd

STATIONS = ["shilin", "zhongshan", "wanhua", "guting", "songshan", "datong", "yangming"]
HORIZON = 3
LAGS = [0, 1, 2, 3, 6, 12, 24]
WIND_FROM = {"datong": "zhongshan"}


def make_features(wide):
    city_pm25 = wide[[f"{s}_pm25" for s in STATIONS]].mean(axis=1)
    tables = []
    for i, s in enumerate(STATIONS):
        f = pd.DataFrame(index=wide.index)
        pm25 = wide[f"{s}_pm25"]

        for lag in LAGS:
            f[f"pm25_lag{lag}"] = pm25.shift(lag)
        f["pm25_mean4"] = pm25.rolling(4, min_periods=2).mean()
        f["pm25_mean12"] = pm25.rolling(12, min_periods=6).mean()

        for p in ["pm10", "no2", "co", "o3"]:
            f[p] = wide[f"{s}_{p}"]

        w = WIND_FROM.get(s, s)
        speed = wide[f"{w}_wind_speed"]
        direction = np.radians(wide[f"{w}_wind_dir"])
        f["wind_speed"] = speed
        f["wind_u"] = speed * np.sin(direction)
        f["wind_v"] = speed * np.cos(direction)

        f["city_pm25"] = city_pm25
        f["city_pm25_change3"] = city_pm25 - city_pm25.shift(3)
        f["yangming_pm25"] = wide["yangming_pm25"]

        f["hour"] = wide.index.hour
        f["weekday"] = wide.index.dayofweek

        f["station"] = i
        f["station_name"] = s
        f["target"] = pm25.shift(-HORIZON)
        tables.append(f)
    return pd.concat(tables)


FEATURES = [f"pm25_lag{lag}" for lag in LAGS] + [
    "pm25_mean4", "pm25_mean12", "pm10", "no2", "co", "o3",
    "wind_speed", "wind_u", "wind_v", "city_pm25", "city_pm25_change3", "yangming_pm25",
    "hour", "weekday", "station",
]


def wide_table(readings):
    wide = readings.pivot_table(index="timestamp", columns="sensor_id", values="value")
    all_hours = pd.date_range(wide.index.min(), wide.index.max(), freq="h")
    return wide.reindex(all_hours)
