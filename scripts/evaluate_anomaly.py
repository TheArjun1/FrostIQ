"""Measure the statistical anomaly flags on labelled SYNTHETIC scenarios."""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from frostiq import anomaly, simulator  # noqa: E402

SCENARIOS = ["normal", "spike", "short_excursion", "sustained", "gradual_warming"]
SEEDS, STEPS, INTERVAL = range(1000, 1050), 120, 2.0  # not the tuning seeds


def evaluate(scenarios=SCENARIOS):
    tp = fp = fn = tn = 0
    for scenario in scenarios:
        for seed in SEEDS:
            rng, history = random.Random(seed), []
            for index in range(STEPS):
                temp, send, label = simulator.step(scenario, index, rng, INTERVAL)
                if not send or temp is None:
                    continue
                t = index * INTERVAL
                flagged = bool(anomaly.analyse(history, t, temp, 8.0, 2.0)[0])
                history = (history + [(t, temp)])[-anomaly.WINDOW:]
                positive = label == "anomaly"
                tp += flagged and positive
                fp += flagged and not positive
                fn += (not flagged) and positive
                tn += (not flagged) and not positive
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": round(precision, 3),
            "recall": round(recall, 3), "f1": round(f1, 3),
            "false_positive_rate": round(fp / (fp + tn), 4) if fp + tn else 0.0}


if __name__ == "__main__":
    print("Dataset: synthetic, seeds 1000-1049 (thresholds were tuned on seeds 100-149), 120 readings per run, 2 s interval")
    for name in SCENARIOS:
        print(f"{name:18s}", evaluate([name]))
    print(f"{'ALL':18s}", evaluate())
