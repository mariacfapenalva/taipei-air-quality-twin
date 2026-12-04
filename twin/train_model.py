import json
import os

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import make_column_transformer
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from features import FEATURES, make_features, wide_table

DATA_FILE = "data/processed/readings.csv.gz"
MODEL_DIR = "twin/model"
REPLAY_START = "2025-02-01"
CHECK_START = "2024-12-01"
POLLUTED = 30.4
POLLUTED_WEIGHT = 4


def boosting():
    return HistGradientBoostingRegressor(
        max_iter=300, learning_rate=0.05, random_state=0,
        categorical_features=[FEATURES.index("station")],
    )


def linear():
    numbers = [f for f in FEATURES if f != "station"]
    prepare = make_column_transformer(
        (make_pipeline(SimpleImputer(strategy="median"), StandardScaler()), numbers),
        (OneHotEncoder(handle_unknown="ignore"), ["station"]),
    )
    return make_pipeline(prepare, LinearRegression())


def weights(target):
    return np.where(target > POLLUTED, POLLUTED_WEIGHT, 1.0)


def scores(prediction, truth):
    prediction, truth = np.asarray(prediction), np.asarray(truth)
    polluted = truth > POLLUTED
    warned = prediction > POLLUTED
    caught = (polluted & warned).sum() / polluted.sum()
    correct = (polluted & warned).sum() / max(warned.sum(), 1)
    return {
        "mae": float(np.mean(np.abs(prediction - truth))),
        "mae_polluted": float(np.mean(np.abs(prediction[polluted] - truth[polluted]))),
        "warnings_caught": float(caught),
        "warnings_correct": float(correct),
        "f1": float(2 * caught * correct / (caught + correct)),
    }


readings = pd.read_csv(DATA_FILE, parse_dates=["timestamp"])
table = make_features(wide_table(readings))
table = table.dropna(subset=["target", "pm25_lag0"])
table = table[table.index + pd.Timedelta(hours=3) < pd.Timestamp(REPLAY_START, tz="Asia/Taipei")]

train = table[table.index < pd.Timestamp(CHECK_START, tz="Asia/Taipei")]
check = table[table.index >= pd.Timestamp(CHECK_START, tz="Asia/Taipei")]
print(f"Training rows: {len(train)} (Jan-Nov 2024)   Check rows: {len(check)} (Dec 2024-Jan 2025)")

X, y = train[FEATURES], train["target"]
predictions = {
    "persistence (same as now)": check["pm25_lag0"],
    "linear regression": linear().fit(X, y).predict(check[FEATURES]),
    "gradient boosting": boosting().fit(X, y).predict(check[FEATURES]),
    "gradient boosting, weighted": boosting().fit(X, y, sample_weight=weights(y)).predict(check[FEATURES]),
}
results = {name: scores(p, check["target"]) for name, p in predictions.items()}

print("\nPM2.5 in 3 hours, check period Dec 2024 - Jan 2025")
print(f"{'model':30s} {'MAE':>6s} {'MAE polluted':>13s} {'caught':>7s} {'correct':>8s} {'F1':>5s}")
for name, r in results.items():
    print(f"{name:30s} {r['mae']:6.2f} {r['mae_polluted']:13.2f} "
          f"{r['warnings_caught']:7.0%} {r['warnings_correct']:8.0%} {r['f1']:5.2f}")

final = boosting().fit(table[FEATURES], table["target"], sample_weight=weights(table["target"]))
os.makedirs(MODEL_DIR, exist_ok=True)
joblib.dump(final, f"{MODEL_DIR}/pm25_model.joblib")
with open(f"{MODEL_DIR}/model_info.json", "w") as f:
    json.dump({
        "model": "gradient boosting, polluted hours weighted x4",
        "target": "PM2.5 in 3 hours (ug/m3)",
        "trained_on": f"{table.index.min()} to {table.index.max()}",
        "check_period": "2024-12-01 to 2025-01-31",
        "check_results": {k: {m: round(v, 3) for m, v in r.items()} for k, r in results.items()},
    }, f, indent=2)
print(f"\nChosen model: gradient boosting, weighted. Trained on {len(table)} rows and saved in {MODEL_DIR}/")
