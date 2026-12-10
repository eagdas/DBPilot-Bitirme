from math import exp, isfinite, log
from random import Random
from statistics import mean, median, quantiles, stdev


def effects(pairs, *, seed, direction="higher", bound_pct=5, min_blocks=8, draws=10000):
    """Bir gözlem eşleştirilmiş bloktur. Pozitif etki ilk kola göre iyileşmedir."""
    values = []
    for a, b in pairs:
        if not all(isfinite(item) and item > 0 for item in (a, b)):
            raise ValueError("Oran hesabı için iki pozitif sonlu gözlem gerekir.")
        values.append(log(b / a) if direction == "higher" else log(a / b))
    if not values:
        return {"blocks": 0, "decision": "belirsiz", "ci95_pct": None}
    change = [(exp(value) - 1) * 100 for value in values]
    quartiles = quantiles(change, n=4, method="inclusive") if len(values) > 1 else None
    spread = stdev(values) if len(values) > 1 else None
    result = {"blocks": len(values), "paired_change_pct": change, "median_pct": median(change),
              "geometric_mean_pct": (exp(mean(values)) - 1) * 100, "sd_pct": stdev(change) if quartiles else None,
              "iqr_pct": quartiles[2] - quartiles[0] if quartiles else None,
              "paired_dz_log_ratio": mean(values) / spread if spread else None,
              "ci95_pct": None, "decision": "belirsiz"}
    if len(values) < min_blocks:
        return result
    generator = Random(seed)
    sampled = sorted(mean(generator.choices(values, k=len(values))) for _ in range(draws))
    low, high = ((exp(sampled[round(p * (draws - 1))]) - 1) * 100 for p in (0.025, 0.975))
    result["ci95_pct"] = [low, high]
    # Tamamen sabit ölçüm, bootstrap'ta yapay kesinlik gösterir.
    if spread:
        if low > bound_pct:
            result["decision"] = "kazanım"
        elif high < -bound_pct:
            result["decision"] = "kayıp"
        elif low > -bound_pct and high < bound_pct:
            result["decision"] = "eşdeğer"
    return result
