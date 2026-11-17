# Taipei Air Quality Digital Twin (Group 22)

A digital twin of air quality in Taipei City, using hourly data from the 7 MOENV monitoring stations in 2025.

## Status

- **Step 1, data preparation.** Done
- **Step 2, historical replay.** Done
- **Step 3, representation model.** Next

## How to run

Install Git and Docker Desktop, then

```
git clone https://github.com/mariacfapenalva/taipei-air-quality-twin.git
cd taipei-air-quality-twin
docker compose up --build
```

This starts the MQTT broker and replays October to December 2025 at one hour of data per second.

To watch the messages, open a second terminal and run

```
docker compose exec mosquitto mosquitto_sub -t "taipei/#" -v
```

## What is in the project

- `scripts/prepare_data.py` turns the raw MOENV files (`data/raw/`) into clean data (`data/processed/`). It keeps the 7 Taipei stations and 7 variables, removes duplicates and invalid values, and creates one row per reading.
- `replay/replay.py` publishes each reading to its own MQTT topic, such as `taipei/shilin/pm25`, at the time given by t₀ + (T − T₀) / speed.
- `docker-compose.yml` runs the Mosquitto broker and the replay.

## Sensors

47 sensors, all periodic (one reading per hour). Each station measures PM2.5, PM10, O₃, NO₂, CO, wind speed and wind direction, except Datong, which has no wind sensors.

Stations are Shilin, Zhongshan, Wanhua, Guting, Songshan, Datong (traffic) and Yangming (national park).

## Settings

Change the replay period and speed before running, for example in PowerShell

```
$env:REPLAY_START="2025-11-01 00:00"
$env:REPLAY_END="2025-11-07 23:00"
$env:REPLAY_SPEED="7200"
docker compose up --build
```
