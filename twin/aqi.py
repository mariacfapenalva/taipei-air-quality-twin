"""
Official Taiwan Air Quality Index (AQI), MOENV version in use since January 2025.
Source: https://airtw.moenv.gov.tw/CHT/Information/Standard/AirQualityIndicatorNew.aspx
"""
import math

# AQI levels: (highest AQI of the level, name)
LEVELS = [
    (50, "Good"),
    (100, "Moderate"),
    (150, "Unhealthy for Sensitive Groups"),
    (200, "Unhealthy"),
    (300, "Very Unhealthy"),
    (500, "Hazardous"),
]

# Breakpoint table: for each indicator, a list of (C_low, C_high, AQI_low, AQI_high)
BREAKPOINTS = {
    "pm25": [(0.0, 12.4, 0, 50), (12.5, 30.4, 51, 100), (30.5, 50.4, 101, 150),
             (50.5, 125.4, 151, 200), (125.5, 225.4, 201, 300), (225.5, 325.4, 301, 400),
             (325.5, 500.4, 401, 500)],
    "pm10": [(0, 30, 0, 50), (31, 75, 51, 100), (76, 190, 101, 150), (191, 354, 151, 200),
             (355, 424, 201, 300), (425, 504, 301, 400), (505, 604, 401, 500)],
    "o3_8h": [(0.000, 0.054, 0, 50), (0.055, 0.070, 51, 100), (0.071, 0.085, 101, 150),
              (0.086, 0.105, 151, 200), (0.106, 0.200, 201, 300)],          # ppm
    "o3_1h": [(0.101, 0.134, 101, 150), (0.135, 0.204, 151, 200), (0.205, 0.404, 201, 300),
              (0.405, 0.504, 301, 400), (0.505, 0.604, 401, 500)],          # ppm, only from AQI 101
    "co_8h": [(0.0, 4.4, 0, 50), (4.5, 9.4, 51, 100), (9.5, 12.4, 101, 150), (12.5, 15.4, 151, 200),
              (15.5, 30.4, 201, 300), (30.5, 40.4, 301, 400), (40.5, 50.4, 401, 500)],
    "no2": [(0, 21, 0, 50), (22, 100, 51, 100), (101, 360, 101, 150), (361, 649, 151, 200),
            (650, 1249, 201, 300), (1250, 1649, 301, 400), (1650, 2049, 401, 500)],
}

# Which pollutant each indicator belongs to (for the "main pollutant")
POLLUTANT = {"pm25": "PM2.5", "pm10": "PM10", "o3_8h": "O3", "o3_1h": "O3", "co_8h": "CO", "no2": "NO2"}


def round_half_up(x, decimals=0):
    f = 10 ** decimals
    return math.floor(x * f + 0.5) / f

"""Turn one concentration into its AQI sub-index with the breakpoint table."""
def sub_index(indicator, concentration):
    
    if concentration is None:
        return None
    for c_lo, c_hi, i_lo, i_hi in BREAKPOINTS[indicator]:
        if c_lo <= concentration <= c_hi:
            return int(round_half_up((i_hi - i_lo) / (c_hi - c_lo) * (concentration - c_lo) + i_lo))
    return None   # below the table (o3_1h under 0.101) or above it

"""Name of the AQI level, for example 'Moderate'."""
def level_of(aqi):
    
    if aqi is None:
        return None
    for top, name in LEVELS:
        if aqi <= top:
            return name
    return "Hazardous"


def _mean(values):
    valid = [v for v in values if v is not None]
    return sum(valid) / len(valid) if valid else None


def _count(values):
    return sum(v is not None for v in values)

 
""" Compute the real-time indicator concentrations from recent hourly values.

  history: dict sensor -> list of the last 12 hourly values (oldest first,
          newest last, None when a reading is missing).
          Sensors used: pm25, pm10, o3 (ppb), co (ppm), no2 (ppb).
  """
def indicators_from_history(history):
   
    ind = {}

    # PM2.5 and PM10: 0.5 x 12-hour average + 0.5 x 4-hour average
    # (at least 2 valid values in the last 4 hours and 6 in the last 12 hours)
    for s, decimals in [("pm25", 1), ("pm10", 0)]:
        last12 = history.get(s, [])[-12:]
        last4 = last12[-4:]
        if _count(last4) >= 2 and _count(last12) >= 6:
            ind[s] = round_half_up(0.5 * _mean(last12) + 0.5 * _mean(last4), decimals)

    # O3 and CO: 8-hour average (we require at least 6 valid values out of 8)
    last8 = history.get("o3", [])[-8:]
    if _count(last8) >= 6:
        ind["o3_8h"] = round_half_up(_mean(last8)) / 1000          # ppb -> ppm
    last8 = history.get("co", [])[-8:]
    if _count(last8) >= 6:
        ind["co_8h"] = round_half_up(_mean(last8), 1)

    # O3 1-hour and NO2: the latest hourly value
    o3_now = (history.get("o3") or [None])[-1]
    if o3_now is not None:
        ind["o3_1h"] = round_half_up(o3_now) / 1000                # ppb -> ppm
    no2_now = (history.get("no2") or [None])[-1]
    if no2_now is not None:
        ind["no2"] = round_half_up(no2_now)

    return ind

"""
    The AQI is the highest sub-index. The pollutant that gives it is the main pollutant.
    Returns (aqi, level, main_pollutant, sub_indices).
    """
def compute_aqi(indicators):
    
    subs = {k: sub_index(k, v) for k, v in indicators.items()}
    subs = {k: v for k, v in subs.items() if v is not None}
    if not subs:
        return None, None, None, {}
    best = max(subs, key=subs.get)
    aqi = subs[best]
    # MOENV only names a main pollutant when the AQI is above 50
    main = POLLUTANT[best] if aqi > 50 else None
    return aqi, level_of(aqi), main, subs