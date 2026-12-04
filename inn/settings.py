import math
import os


def seconds(name: str, default: float) -> float:
    value = float(os.getenv(name, str(default)))
    # Отсекаем значения, при которых ожидание было бы мгновенным или бесконечным.
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a positive finite duration")
    return value


def required(name: str) -> str:
    value = os.getenv(name)
    # Проверяем обязательный параметр в момент запуска сценария, которому он нужен.
    if not value:
        raise ValueError(f"Set {name} to run integration tests")
    return value
