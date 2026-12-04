import pandas as pd

from aqi import compute_aqi


def number(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


snapshot = pd.read_csv("data/raw/aqx_p_432_stations_snapshot.csv")
matches = 0

for _, r in snapshot.iterrows():
    indicators = {
        "pm25": number(r["pm2.5_avg"]),
        "pm10": number(r["pm10_avg"]),
        "co_8h": number(r["co_8hr"]),
        "no2": number(r["no2"]),
    }
    if number(r["o3_8hr"]) is not None:
        indicators["o3_8h"] = number(r["o3_8hr"]) / 1000
    if number(r["o3"]) is not None:
        indicators["o3_1h"] = number(r["o3"]) / 1000
    indicators = {k: v for k, v in indicators.items() if v is not None}

    our_aqi, level, main, _ = compute_aqi(indicators)
    if our_aqi == r["aqi"]:
        matches += 1
    else:
        print("Different:", r["sitename"], "MOENV", r["aqi"], "ours", our_aqi)

print(f"Our AQI matches MOENV at {matches} of {len(snapshot)} stations")
