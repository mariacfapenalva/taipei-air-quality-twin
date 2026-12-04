# Taipei Air Quality Digital Twin (Group 22)

A digital twin of air quality in Taipei City, built on hourly data from the 7 MOENV monitoring stations. Strictly speaking it is a *digital shadow*, because data only flows from the real stations to the twin and the twin never controls anything in the real world.

## Status

| Step | What | Status |
|---|---|---|
| 1 | Dataset and data preparation | Done |
| 2 | Historical replay over MQTT | Done |
| 3 | Representation model (knowledge graph and state machines) | Done |
| 4 | Machine learning (PM2.5 forecast, fidelity and drift) | Done |
| 5 | Dashboard | Done |
| 6 | Docker packaging | Done (four containers, one command) |

## How it fits together

```
MOENV CSV files  →  prepare_data.py  →  readings.csv.gz
                                              │
                                              ▼
                                    replay (Docker container)
                                              │  publishes readings over MQTT
                                              ▼
                                   Mosquitto broker (Docker)
                                              │
                                              ▼
                                     twin (Docker container)
             knowledge graph + state machines + ML forecast + drift check
                                              │  publishes state, events and RDF
                                              ▼
                              dashboard (Docker container, nginx)
                                              │  MQTT over WebSockets
                                              ▼
                                           browser
```

## How to run

Install Git and Docker Desktop, open Docker Desktop, then run

```
git clone https://github.com/mariacfapenalva/taipei-air-quality-twin.git
cd taipei-air-quality-twin
docker compose up --build
```

This starts four containers. The broker, the replay (1 February to 30 April 2025, one hour of data per second), the twin and the dashboard.

**Open the dashboard at <http://localhost:8080>.** It updates once per twin hour (once per second at the default speed). The replay starts about 10 seconds after the containers, so the page shows "Waiting..." for a moment.

To watch what the twin publishes, open a second terminal in the same folder and run

```
docker compose exec mosquitto mosquitto_sub -t "taipei/twin/events" -v
```

Use `taipei/#` instead to see every message, including the raw readings.

To change the replay period or speed, set these before `docker compose up` (PowerShell example)

```
$env:REPLAY_START="2025-02-10 00:00"
$env:REPLAY_END="2025-02-20 23:00"
$env:REPLAY_SPEED="7200"
```

`REPLAY_SPEED=3600` means one hour of data per second, `7200` means two.

**Common problems on Windows.** If `docker` is "not recognized", add `C:\Program Files\Docker\Docker\resources\bin` to PATH. If it says the Docker daemon is not running, open Docker Desktop first. Always run commands from the project folder, not from a subfolder.

---

## Step 1. Dataset and data preparation

**What we did.** We downloaded the MOENV dataset *Air quality monitoring hourly values* (AQX_P_15) for every month of 2024 and 2025 (`data/raw/`, with MD5 checksums in `hash.txt`). The script `scripts/prepare_data.py` cleans it.

1. It keeps only the 7 Taipei City stations (Shilin, Zhongshan, Wanhua, Guting, Songshan, Datong and Yangming).
2. It keeps 7 variables, namely PM2.5, PM10, O₃, NO₂, CO, wind speed and wind direction.
3. It removes duplicate rows and invalid values (MOENV marks invalid readings with symbols such as `#` or `x`).
4. The raw files have one row per day with 24 hour columns. The script turns this into one row per reading (timestamp, station, sensor, value) and sets the time zone to Asia/Taipei.
5. It also writes `stations.csv` (coordinates and station type, from a MOENV station snapshot) and `sensors.csv` (one row per sensor).

**Why.** The 7 stations give a small spatial network with three types of station (general, traffic at Datong, and a clean background station at Yangming in the national park). That makes relations between stations meaningful. One row per reading is the format the replay needs.

**Result.** 47 sensors, all periodic (one reading per hour). Datong has no wind sensors, so it has 5 instead of 7.

To run it again (only needed if the raw data changes), run from the project folder

```
python scripts/prepare_data.py
```

## Step 2. Historical replay

**What we did.** `replay/replay.py` reads the clean data and publishes every reading to its own MQTT topic, for example `taipei/shilin/pm25`. Each message is JSON with the sensor, the value, the unit and the timestamp.

**How it works.** A reading with timestamp T is sent at real time t₀ + (T − T₀) / speed, where T₀ is the start of the replay and t₀ is the moment the replay starts. At the start of every data hour, the replay also publishes a clock message on `taipei/replay/clock`. This tells the twin that the previous hour is complete. The replay waits 10 seconds before it starts, so the twin has time to connect.

**Why this period.** The replay covers **1 February to 30 April 2025**. We first planned October to December 2025, but that period had almost no pollution, so there was little for the twin to detect. February to April has several pollution episodes. All the months before the replay (January 2024 to January 2025) are used to train the model in Step 4, so the model never sees the data it is tested on.

## Step 3. Representation model

The twin's model follows Lecture 4. It has two parts, a structure (a knowledge graph) and a behaviour (a state-transition system).

**Knowledge graph** (`twin/knowledge_graph.py`). A graph built with `networkx`, made of triples (subject, relation, object).

- Classes, for example `TrafficStation subClassOf Station`.
- Each station `hasSensor` its sensors, and each sensor `observes` a property such as PM2.5.
- `neighbourOf` links stations that are at most 7 km apart (every station is also linked to its nearest station). This relation never changes.
- `upwindOf` links station A to neighbour B when the wind at A blows towards B (within 45°, and only if the wind is faster than 0.5 m/s). This relation is recomputed every hour.

**State and actions** (`twin/state.py`). The twin changes only through two actions.

- `reading(sensor, value, time)` when a new reading arrives.
- `clockTick(time)` when a new hour starts. Then the twin updates everything for the hour that just ended.

**Air Quality Index** (`twin/aqi.py`). Every hour the twin computes the official Taiwanese AQI for each station, using the MOENV rules in force since January 2025 (moving averages of 4, 8 and 12 hours and the official breakpoint table). We checked the breakpoint table against MOENV. Given the moving averages that MOENV published for 84 stations in Taiwan (one snapshot, 16 November 2026 at 22:00), it gives the same AQI at all 84 (`twin/test_aqi.py`). The snapshot only contains Good and Moderate stations (highest AQI 71), and it does not test our own moving averages.

**State machines**

The twin has five state machines. The three below are part of the representation model, and two more (model drift and station anomaly) are described in Step 4.

| Machine | States | Rule |
|---|---|---|
| Air quality level, per station | Good, Moderate, Unhealthy for Sensitive Groups, … | Follows the AQI. An event is raised every time the level changes. |
| Episode, per station | Normal ↔ Episode | Episode after 3 hours in a row with AQI above 100. Back to Normal after 3 hours in a row at or below 100. |
| Sensor status, per sensor | OK ↔ Silent | Silent after 2 hours without a reading. OK again when a reading arrives. |

**Upwind alert.** A station that is still clean gets an alert when a station upwind of it is polluted (AQI above 100), because the polluted air may be on its way.

**Why this design.** The knowledge graph makes the relations between stations explicit, so the twin can reason about them (for example, which station is downwind of an episode). The state machines turn noisy hourly numbers into a few clear states and events, which is what a user of the dashboard needs. The 3-hour rule avoids switching back and forth on a single bad hour.

**RDF export** (`twin/rdf_export.py`). Every hour the state is also exported as a standard RDF graph, using the W3C SOSA ontology for stations, sensors and observations. This makes the model readable by other tools and lets us ask it questions in SPARQL. An example export is in `data/twin_state_example.ttl`.

**Warm-up.** When the twin starts, it first reads the 30 hours before the replay. Otherwise the moving averages and the AQI would be empty during the first hours.

## Step 4. Machine learning

### Forecast of PM2.5 three hours ahead

**What we did.** `twin/train_model.py` trains a model that predicts PM2.5 at each station 3 hours ahead. The inputs (`twin/features.py`) are PM2.5 now and in the past hours, its 4 and 12-hour averages, the other pollutants, the wind, the city average, the clean Yangming station, the hour of the day and the day of the week. The same feature function is used in training and inside the live twin, so the model always sees the same kind of input.

**How we chose the model.** We trained on January to November 2024 and compared four options on December 2024 to January 2025.

| Model | Average error (µg/m³) | Error on polluted hours | Polluted hours warned | F1 |
|---|---|---|---|---|
| Persistence ("same as now") | 3.93 | 9.66 | 52% | 0.52 |
| Linear regression | 3.54 | 10.73 | 39% | 0.48 |
| Gradient boosting | 3.51 | 10.73 | 43% | 0.51 |
| **Gradient boosting, polluted hours weighted ×4** | 3.56 | **9.26** | **54%** | **0.54** |

"Polluted" means PM2.5 above 30.4 µg/m³ (worse than Moderate). Polluted hours are rare, so a normal model learns to ignore them. Giving them four times more weight makes the model a little worse on clean hours but much better at the hours that matter for warnings. That is why we chose the weighted model. It was then trained again on all data up to January 2025 and saved in `twin/model/`.

**In the twin** (`twin/forecaster.py`). Every hour the twin makes a forecast for every station and stores it in the knowledge graph. If the forecast is above 30.4 µg/m³ while the station's AQI is still 100 or lower (Good or Moderate), it raises a `forecast_warning` event.

**Result on the replay** (`python twin/test_forecast.py`, February to April 2025, never seen in training).

| | Average error | Error on polluted hours | Polluted hours warned | Warnings correct |
|---|---|---|---|---|
| Persistence | 4.49 | 8.55 | 52% | 51% |
| Our model | 4.03 | 7.94 | 51% | 56% |

The model has a lower error, and its warnings are more often right, but it does not warn more polluted hours than persistence.

### Fidelity and drift

**What we did.** `twin/fidelity.py` checks every hour how good the forecasts made 3 hours earlier were, compared with the real value and with persistence. It keeps a 3-day average error per station and runs two more state machines, so the twin has five in total.

- **Model drift (OK ↔ Drift).** If the error is more than 1.5 times the error of the check period at 5 or more of the 7 stations, the whole city behaves differently from the training data, and the twin advises retraining.
- **Station anomaly (OK ↔ Anomaly).** If only one station has an error more than twice the check error and more than twice the error of the other stations, the problem is probably that station's sensor, not the model. Such a station is left out of the drift decision.

**Why.** A twin must know when it no longer matches reality. Separating a city-wide change (drift) from one broken sensor (anomaly) tells the user what to do, retrain the model or check the sensor. You can test this by running `python twin/test_fidelity.py broken`, which adds 25 µg/m³ to Shilin's PM2.5 from 1 March. The twin flags Shilin as an anomaly on 2 March at 10:00 (about 1.5 days later) and keeps it flagged until the end. Shilin is left out of the drift decision, but its wrong values still enter the city-average feature, so the run shows two extra drift periods (4 to 5 March and 20 to 22 April).

## Step 5. Dashboard

**What we did.** `dashboard/` is a single web page (`index.html`, `app.js`, `style.css`), served by nginx on port 8080. It subscribes to `taipei/twin/state` over MQTT on WebSockets (port 9001), so it needs no backend of its own, and redraws every part each time the twin publishes.

| Part | User and question |
|---|---|
| Summary numbers | Official, how is the city doing now? Data scientist, can we trust the forecast? |
| Map of Taipei | Official, where is the air bad, and where is it moving (upwind arrows, episode rings)? |
| Station table, worst first | Official, which stations need attention? Technician, is a sensor silent? |
| Health advice | Sensitive groups, is it safe to go outside? |
| Forecast chart | Data scientist, how good was the forecast made 3 hours earlier? Click a station to change it. |
| Event list | All users, what happened, and when? |

The station colours are the official MOENV AQI colours, and every alert also has a word, so no meaning rests on colour alone. The forecast chart only shows the hours received since the page was opened.

## Step 6. Docker

`docker-compose.yml` runs four containers around one Mosquitto broker.

| Container | What it does | Ports |
|---|---|---|
| `mosquitto` | MQTT broker | 1883 (MQTT), 9001 (WebSockets) |
| `replay` | Publishes the readings, one topic per sensor, and the hourly clock | |
| `twin` | Knowledge graph, state machines, forecast, fidelity. Publishes state, events and RDF | |
| `dashboard` | nginx serving the dashboard page | 8080 |

The period and speed are set with `REPLAY_START`, `REPLAY_END` and `REPLAY_SPEED` (see How to run).

## What the twin publishes

| Topic | Content |
|---|---|
| `taipei/twin/state` | The full state as JSON once per hour (AQI, level, episode, wind, forecast, errors, sensor status, upwind links and the last 20 events). Retained, so a new client gets it at once. |
| `taipei/twin/events` | One message per event (`level_change`, `episode_start`, `episode_end`, `upwind_alert`, `sensor_silent`, `sensor_back`, `forecast_warning`, `station_anomaly`, `model_drift`, …). |
| `taipei/twin/rdf` | The state as an RDF graph in Turtle. Retained. |

## Tests

Run from the project folder with Python 3.12 and the packages in `twin/requirements.txt`.

```
python twin/test_aqi.py        # our AQI against MOENV's published AQI
python twin/test_state.py      # the state machines over the whole replay, without MQTT
python twin/test_rdf.py        # RDF export and two SPARQL questions
python twin/test_forecast.py   # the forecast on the replay period, which the model never saw
python twin/test_fidelity.py   # fidelity and drift over the whole replay
```

To train the model again, run `python twin/train_model.py`. After changing anything in `twin/` or `replay/`, start Docker with `docker compose up --build` so the containers are rebuilt.

## Project files

```
scripts/prepare_data.py     Step 1, raw MOENV files to clean data
replay/replay.py            Step 2, publishes the readings over MQTT
twin/knowledge_graph.py     Step 3, the knowledge graph (structure)
twin/state.py               Step 3, the state, actions and state machines (behaviour)
twin/aqi.py                 Step 3, official Taiwanese AQI
twin/rdf_export.py          Step 3, export to RDF (SOSA)
twin/features.py            Step 4, model inputs
twin/train_model.py         Step 4, trains and compares the models
twin/forecaster.py          Step 4, forecast inside the twin
twin/fidelity.py            Step 4, fidelity, drift and anomalies
twin/service.py             Runs the twin, connects it to MQTT
dashboard/                  Step 5, the dashboard (index.html, app.js, style.css)
docker-compose.yml          Step 6, runs the broker, the replay, the twin and the dashboard
```
