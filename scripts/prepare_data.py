import glob
import pandas as pd
import os

files = sorted(glob.glob("data/raw/Air quality monitoring hourly values*.csv"))
print("Files found:", len(files))


frames = []
for f in files:
    month = pd.read_csv(f, dtype=str, encoding="utf-8-sig")
    frames.append(month)

df = pd.concat(frames, ignore_index=True)


print("Rows in all files:", len(df))
print("Columns:", list(df.columns))
print(df.head())


TAIPEI_STATIONS = ["11", "12", "13", "14", "15", "16", "64"]

VARIABLES = ["PM2.5", "PM10", "O3", "NO2", "CO", "WIND_SPEED", "WIND_DIREC"]


HOUR_COLUMNS = [f"monitorvalue{h:02d}" for h in range(24)]


df = df[df["siteid"].isin(TAIPEI_STATIONS)]
print("Rows after keeping Taipei stations:", len(df))


df = df[df["itemengname"].isin(VARIABLES)]
print("Rows after keeping our variables:", len(df))


df["monitordate"] = df["monitordate"].str.strip()   # removes the extra space after each date
before = len(df)
df = df.drop_duplicates(subset=["siteid", "itemengname", "monitordate"] + HOUR_COLUMNS)
print("Duplicates removed:", before - len(df))
print("Rows left:", len(df))


print(df.groupby(["siteid", "itemengname"]).size().unstack(fill_value=0))





long = df.melt(
    id_vars=["siteid", "itemengname", "itemunit", "monitordate"],  
    value_vars=HOUR_COLUMNS,                                         
    var_name="hour",                                                 
    value_name="value",                                              
)
print("Rows after melting:", len(long))


long["hour"] = long["hour"].str[-2:].astype(int)


long["timestamp"] = pd.to_datetime(long["monitordate"]) + pd.to_timedelta(long["hour"], unit="h")


long = long.sort_values(["timestamp", "siteid", "itemengname"])

print(long[["timestamp", "siteid", "itemengname", "itemunit", "value"]].head(8))



long["value"] = pd.to_numeric(long["value"], errors="coerce")
invalid = long["value"].isna().sum()
long = long.dropna(subset=["value"])
print("Invalid or empty readings removed:", invalid)
print("Valid readings left:", len(long))

long["timestamp"] = long["timestamp"].dt.tz_localize("Asia/Taipei")

STATION_NAMES = {
    "11": "Shilin", "12": "Zhongshan", "13": "Wanhua", "14": "Guting",
    "15": "Songshan", "16": "Datong", "64": "Yangming",
}
SENSOR_NAMES = {
    "PM2.5": "pm25", "PM10": "pm10", "O3": "o3", "NO2": "no2", "CO": "co",
    "WIND_SPEED": "wind_speed", "WIND_DIREC": "wind_dir",
}

long["station_id"] = long["siteid"].astype(int)
long["station"] = long["siteid"].map(STATION_NAMES)
long["sensor"] = long["itemengname"].map(SENSOR_NAMES)
long["sensor_id"] = long["station"].str.lower() + "_" + long["sensor"]
long = long.rename(columns={"itemunit": "unit"})

clean = long[["timestamp", "station_id", "station", "sensor_id", "sensor", "unit", "value"]]

print("Number of sensors:", clean["sensor_id"].nunique())
print(clean.head(8))

import os

os.makedirs("data/processed", exist_ok=True)

clean.to_csv("data/processed/readings_2025.csv.gz", index=False)
print("Saved data/processed/readings_2025.csv.gz")

STATION_TYPES = {
    "11": "general", "12": "general", "13": "general", "14": "general",
    "15": "general", "16": "traffic", "64": "national_park",
}
snapshot = pd.read_csv("data/raw/aqx_p_432_stations_snapshot.csv", dtype={"siteid": str})
stations = snapshot[snapshot["siteid"].isin(TAIPEI_STATIONS)].copy()
stations["station_id"] = stations["siteid"].astype(int)
stations["station"] = stations["siteid"].map(STATION_NAMES)
stations["name_zh"] = stations["sitename"]
stations["type"] = stations["siteid"].map(STATION_TYPES)
stations = stations[["station_id", "station", "name_zh", "type", "latitude", "longitude"]]
stations = stations.sort_values("station_id")
stations.to_csv("data/processed/stations.csv", index=False)
print("Saved data/processed/stations.csv")
print(stations)

sensors = (clean.groupby(["sensor_id", "station_id", "station", "sensor", "unit"])
                .size()
                .reset_index(name="n_readings"))
sensors.to_csv("data/processed/sensors.csv", index=False)
print("Saved data/processed/sensors.csv with", len(sensors), "sensors")