"""Transparent additive operational risk score. Not a damage probability."""
from . import engine

LIMITATIONS = ("Rule-based operational indicator with hand-chosen weights. It is not a "
               "probability of product damage and does not assess product quality.")


def score(state, cfg, now):
    factors = []

    def add(points, reason):
        factors.append({"points": points, "reason": reason})

    if state["last_received"] is None:
        return {"score": None, "category": "no_data", "factors": [],
                "calculated_at": now, "limitations": LIMITATIONS}
    excursion = state["excursion"]
    if excursion:
        add(45, "Temperature excursion is active")
        if excursion["severity"] == "critical":
            add(25, "Excursion severity is critical")
    elif state["pending"]:
        add(20, "Reading outside limits, persistence window not yet met")
    if state["exposure_s"] > 0:
        points = min(20, round(20 * state["exposure_s"] / cfg["critical_duration_s"]))
        add(max(points, 1), f"{state['exposure_s']:.0f} s cumulative time outside limits")
    if state["excursion_count"] > 1:
        add(min(10, 5 * (state["excursion_count"] - 1)),
            f"{state['excursion_count']} excursions on this shipment")
    if state.get("hum_active"):
        add(15, "Humidity excursion is active")
    if state["offline_incident"] is not None:
        add(30, "Device is offline; current conditions are unknown")
    elif now - state["last_received"] > cfg["max_gap_s"]:
        add(10, "Latest data is stale")
    if state["fault_incident"] is not None:
        add(30, "Sensor is returning unusable readings")
    elif state["counts"]["sensor_fault"]:
        add(5, "Sensor faults seen earlier")
    if state["unknown_gap_s"] > 0:
        add(5, f"{state['unknown_gap_s']:.0f} s of monitoring gaps")
    if state["anomalies"]:
        add(5, "Statistical anomaly on the latest reading")
    battery = state["battery_percent"]
    if battery is not None and battery < engine.BATTERY_LOW_PERCENT:
        add(5, f"Battery low ({battery:.0f}%)")
    total = min(100, sum(f["points"] for f in factors))
    category = ("critical" if total >= 70 else "high" if total >= 45
                else "moderate" if total >= 20 else "low")
    return {"score": total, "category": category, "factors": factors,
            "calculated_at": now, "limitations": LIMITATIONS}
