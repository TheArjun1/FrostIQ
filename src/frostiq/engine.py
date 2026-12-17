"""Deterministic excursion detection. Pure state machine, no I/O."""
from . import anomaly

DEFAULT_CONFIGS = {
    # Short windows so a live demonstration finishes in about a minute.
    "demo-2-8": {"name": "Demo refrigerated (short windows)", "min_c": 2.0, "max_c": 8.0,
                 "persist_s": 10, "recover_s": 10, "hysteresis_c": 0.5, "max_gap_s": 15,
                 "offline_after_s": 20, "critical_delta_c": 5.0, "critical_duration_s": 60,
                 "fault_count": 3, "escalate_after_s": 60,
                 "min_humidity": 20.0, "max_humidity": 80.0},
    "pharma-2-8": {"name": "Refrigerated 2-8 C (example, confirm with QA)", "min_c": 2.0,
                   "max_c": 8.0, "persist_s": 300, "recover_s": 300, "hysteresis_c": 0.5,
                   "max_gap_s": 180, "offline_after_s": 600, "critical_delta_c": 5.0,
                   "critical_duration_s": 1800, "fault_count": 3, "escalate_after_s": 900,
                   "min_humidity": 20.0, "max_humidity": 80.0},
}

BATTERY_LOW_PERCENT = 20


def new_state():
    return {"last_measured": None, "last_received": None, "temperature_c": None,
            "humidity_percent": None, "battery_percent": None, "source_type": None,
            "history": [], "pending": None, "excursion": None, "recovery_since": None,
            "exposure_s": 0.0, "unknown_gap_s": 0.0, "excursion_count": 0,
            "fault_streak": 0, "fault_incident": None, "hum_pending": None, "hum_active": None,
            "hum_recovery": None, "hum_last": None, "offline_incident": None,
            "anomalies": [], "projection": None,
            "counts": {"accepted": 0, "sensor_fault": 0, "late": 0, "duplicate": 0,
                       "gaps": 0}}


def _outside(temp, cfg):
    if temp > cfg["max_c"]:
        return temp - cfg["max_c"]
    if temp < cfg["min_c"]:
        return cfg["min_c"] - temp
    return 0.0


def _recovered(temp, cfg):
    return cfg["min_c"] + cfg["hysteresis_c"] <= temp <= cfg["max_c"] - cfg["hysteresis_c"]


def severity_for(delta, duration, cfg):
    if delta >= cfg["critical_delta_c"] or duration >= cfg["critical_duration_s"]:
        return "critical"
    return "warning"


def apply(state, reading, cfg, received):
    """Run temperature and humidity detection for one reading; return incident events."""
    events = _apply_temperature(state, reading, cfg, received)
    if state["last_measured"] == reading["measured"]:  # skip late/out-of-order readings
        events += _humidity(state, reading, cfg)
    return events


def _humidity(state, reading, cfg):
    """Humidity range rule with a persistence window. Disabled when limits are null."""
    low, high = cfg.get("min_humidity"), cfg.get("max_humidity")
    humidity, now = reading["humidity_percent"], reading["measured"]
    if low is None or high is None or humidity is None:
        return []
    last = state.get("hum_last")
    state["hum_last"] = now
    if last is not None and now - last > cfg["max_gap_s"]:
        state["hum_pending"] = state["hum_recovery"] = None  # unknown during gap: restart
    distance = max(low - humidity, humidity - high, 0.0)
    active = state.get("hum_active")
    if active is None:
        if distance <= 0:
            state["hum_pending"] = None
            return []
        pending = state.get("hum_pending") or {"since": now, "peak": humidity, "distance": 0.0}
        if distance >= pending["distance"]:
            pending["peak"], pending["distance"] = humidity, distance
        state["hum_pending"] = pending
        duration = now - pending["since"]
        if duration < cfg["persist_s"]:
            return []
        state["hum_active"] = {"started": pending["since"]}
        state["hum_pending"] = None
        return [{"kind": "open", "type": "humidity_excursion", "started": pending["since"],
                 "severity": "warning", "exposure_s": duration, "peak_humidity": pending["peak"],
                 "rule": (f"Humidity outside {low} to {high} % for at least "
                          f"{cfg['persist_s']} s")}]
    if distance > 0:
        state["hum_recovery"] = None
        return []
    if state.get("hum_recovery") is None:
        state["hum_recovery"] = now
    if now - state["hum_recovery"] < cfg["recover_s"]:
        return []
    state["hum_active"] = state["hum_recovery"] = None
    return [{"kind": "clear", "type": "humidity_excursion", "started": active["started"],
             "at": now, "note": "Humidity back inside the configured range"}]


def _apply_temperature(state, reading, cfg, received):
    """Mutate state with one reading; return a list of incident events.

    Event: {"kind": open|update|clear, "type", "started", ...}
    """
    events = []
    measured, temp = reading["measured"], reading["temperature_c"]
    state["last_received"] = received

    if state["offline_incident"] is not None:
        events.append({"kind": "clear", "type": "device_offline",
                       "started": state["offline_incident"], "at": received,
                       "note": "Device is reporting again"})
        state["offline_incident"] = None

    # Late or out-of-order readings are kept as evidence but never drive state.
    if state["last_measured"] is not None and measured <= state["last_measured"]:
        state["counts"]["late"] += 1
        return events

    previous_t, previous_temp = state["last_measured"], state["temperature_c"]
    gap = None if previous_t is None else measured - previous_t
    gap_too_long = gap is not None and gap > cfg["max_gap_s"]
    if gap_too_long:
        state["counts"]["gaps"] += 1
        state["unknown_gap_s"] += gap
        # We do not know what happened during the gap, so timers restart.
        state["pending"] = None
        state["recovery_since"] = None
    elif gap is not None and previous_temp is not None and _outside(previous_temp, cfg) > 0:
        state["exposure_s"] += gap
        if state["excursion"]:
            state["excursion"]["exposure_s"] += gap

    state["last_measured"] = measured
    for key in ("battery_percent", "humidity_percent", "source_type"):
        state[key] = reading[key]
    state["temperature_c"] = temp

    if temp is None:
        state["counts"]["sensor_fault"] += 1
        state["fault_streak"] += 1
        state["pending"] = None
        state["recovery_since"] = None
        state["anomalies"], state["projection"] = [], None
        if state["fault_streak"] >= cfg["fault_count"] and state["fault_incident"] is None:
            state["fault_incident"] = measured
            events.append({"kind": "open", "type": "sensor_fault", "started": measured,
                           "severity": "warning",
                           "rule": f"{cfg['fault_count']} consecutive unusable readings"})
        return events

    state["counts"]["accepted"] += 1
    state["fault_streak"] = 0
    if state["fault_incident"] is not None:
        events.append({"kind": "clear", "type": "sensor_fault",
                       "started": state["fault_incident"], "at": measured,
                       "note": "Sensor returned a usable reading"})
        state["fault_incident"] = None

    flags, projection = anomaly.analyse(
        [tuple(p) for p in state["history"]], measured, temp, cfg["max_c"], cfg["min_c"])
    state["anomalies"], state["projection"] = flags, projection
    state["history"] = (state["history"] + [[measured, temp]])[-anomaly.WINDOW:]

    delta = _outside(temp, cfg)
    active = state["excursion"]
    if active is None:
        if delta > 0:
            pending = state["pending"] or {"since": measured, "peak_delta": 0.0, "peak_c": temp}
            if delta >= pending["peak_delta"]:
                pending["peak_delta"], pending["peak_c"] = delta, temp
            state["pending"] = pending
            duration = measured - pending["since"]
            if duration >= cfg["persist_s"]:
                severity = severity_for(pending["peak_delta"], duration, cfg)
                state["excursion"] = {"started": pending["since"], "exposure_s": duration,
                                      "peak_delta": pending["peak_delta"],
                                      "peak_c": pending["peak_c"], "severity": severity}
                state["excursion_count"] += 1
                state["pending"] = None
                events.append({
                    "kind": "open", "type": "temperature_excursion",
                    "started": pending["since"], "severity": severity,
                    "peak_c": pending["peak_c"], "exposure_s": duration,
                    "rule": (f"Temperature outside {cfg['min_c']} to {cfg['max_c']} C for at "
                             f"least {cfg['persist_s']} s")})
        else:
            state["pending"] = None
        return events

    if delta > active["peak_delta"]:
        active["peak_delta"], active["peak_c"] = delta, temp
    severity = severity_for(active["peak_delta"], active["exposure_s"], cfg)
    if severity == "critical":
        active["severity"] = "critical"
    update = {"kind": "update", "type": "temperature_excursion", "started": active["started"],
              "severity": active["severity"], "peak_c": active["peak_c"],
              "exposure_s": active["exposure_s"]}
    if _recovered(temp, cfg):
        if state["recovery_since"] is None:
            state["recovery_since"] = measured
        if measured - state["recovery_since"] >= cfg["recover_s"]:
            events.append(update)
            events.append({"kind": "clear", "type": "temperature_excursion",
                           "started": active["started"], "at": measured,
                           "note": "Temperature back inside limits (with hysteresis)"})
            state["excursion"] = None
            state["recovery_since"] = None
            return events
    else:
        state["recovery_since"] = None
    events.append(update)
    return events


def mark_offline(state, cfg, now):
    """Return an offline event if the device has been silent too long."""
    last = state["last_received"]
    if last is None or state["offline_incident"] is not None:
        return None
    if now - last < cfg["offline_after_s"]:
        return None
    state["offline_incident"] = last
    return {"kind": "open", "type": "device_offline", "started": last, "severity": "warning",
            "rule": f"No message received for {cfg['offline_after_s']} s"}
