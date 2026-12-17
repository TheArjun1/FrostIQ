"""Explainable statistical anomaly flags. These are NOT excursions."""
from statistics import mean, pstdev

WINDOW = 20
MIN_HISTORY = 8
Z_LIMIT = 4.0
MIN_STD_C = 0.15           # floor so tiny noise does not look extreme
SPIKE_C_PER_MIN = 6.0
SPIKE_MIN_STEP_C = 1.0
TREND_POINTS = 10
TREND_C_PER_MIN = 0.5
TREND_MIN_CHANGE_C = 0.4   # fitted change over the window, to ignore sensor noise
FLATLINE_POINTS = 12


def slope_per_min(points):
    """Least-squares slope of [(epoch_s, temp)] in degrees C per minute."""
    if len(points) < 2:
        return 0.0
    mx = mean(p[0] for p in points)
    my = mean(p[1] for p in points)
    denom = sum((p[0] - mx) ** 2 for p in points)
    if denom == 0:
        return 0.0
    return sum((p[0] - mx) * (p[1] - my) for p in points) / denom * 60


def analyse(history, measured, temp, max_c, min_c):
    """history: [(epoch_s, temp)] before this reading. Returns (flags, projection)."""
    flags = []
    if history:
        last_t, last_v = history[-1]
        dt = measured - last_t
        step = temp - last_v
        if dt > 0 and abs(step) >= SPIKE_MIN_STEP_C and abs(step) / dt * 60 >= SPIKE_C_PER_MIN:
            flags.append({"type": "sudden_change",
                          "detail": f"{step:+.2f} C in {dt:.0f} s"})
    if len(history) >= MIN_HISTORY:
        values = [v for _, v in history[-WINDOW:]]
        avg, std = mean(values), max(pstdev(values), MIN_STD_C)
        z = (temp - avg) / std
        if abs(z) >= Z_LIMIT:
            flags.append({"type": "statistical_outlier",
                          "detail": f"z={z:.1f} against rolling mean {avg:.2f} C"})
    series = (history + [(measured, temp)])[-TREND_POINTS:]
    projection = None
    if len(series) >= TREND_POINTS:
        rate = slope_per_min(series)
        change = abs(rate) * (series[-1][0] - series[0][0]) / 60
        if abs(rate) >= TREND_C_PER_MIN and change >= TREND_MIN_CHANGE_C:
            flags.append({"type": "warming_trend" if rate > 0 else "cooling_trend",
                          "detail": f"{rate:+.2f} C/min over last {len(series)} readings"})
            limit = max_c if rate > 0 else min_c
            remaining = (limit - temp) / rate
            if remaining > 0:
                projection = {"limit_c": limit, "minutes": round(remaining, 1),
                              "note": "Estimate: straight-line extrapolation, not a forecast"}
    recent = [v for _, v in history[-(FLATLINE_POINTS - 1):]] + [temp]
    if len(recent) >= FLATLINE_POINTS and len(set(recent)) == 1:
        flags.append({"type": "flatline",
                      "detail": f"{len(recent)} identical values; sensor may be stuck"})
    return flags, projection
