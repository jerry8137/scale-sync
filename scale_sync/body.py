"""Estimate body fat from weight and impedance.

The formula matches the widely used reverse-engineered Mi Body Composition
calculation. It is a fitness estimate, not a medical measurement, and it will
not match the Xiaomi app digit for digit.
"""

from __future__ import annotations


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def estimate_body_fat(
    *,
    weight_kg: float,
    height_cm: float,
    age: int,
    sex: str,
    impedance_ohm: float,
) -> float | None:
    if sex not in {"male", "female"}:
        return None
    if not (10 <= weight_kg <= 200 and 90 <= height_cm <= 220 and 5 <= age <= 99):
        return None
    if not (100 <= impedance_ohm <= 3000):
        return None

    lbm = (height_cm * 9.058 / 100.0) * (height_cm / 100.0)
    lbm += weight_kg * 0.32 + 12.226
    lbm -= impedance_ohm * 0.0068
    lbm -= age * 0.0542

    if sex == "female":
        adjust = 9.25 if age <= 49 else 7.25
    else:
        adjust = 0.8

    coefficient = 1.0
    if sex == "male" and weight_kg < 61:
        coefficient = 0.98
    elif sex == "female" and weight_kg > 60:
        coefficient = 0.96 * (1.03 if height_cm > 160 else 1.0)
    elif sex == "female" and weight_kg < 50:
        coefficient = 1.02 * (1.03 if height_cm > 160 else 1.0)

    fat = (1.0 - (((lbm - adjust) * coefficient) / weight_kg)) * 100.0
    if fat > 63:
        fat = 75.0
    return round(_clamp(fat, 5.0, 75.0), 1)
