from collections.abc import Callable
from threading import Event
from time import monotonic
from typing import TypeVar

Result = TypeVar("Result")


def until(
    read: Callable[[float], Result], finished: Callable[[Result], bool],
    timeout: float, interval: float, description: str,
) -> Result:
    # Монотонные часы защищают таймаут от изменения системного времени.
    deadline = monotonic() + timeout
    timer = Event()
    last = None
    while (remaining := deadline - monotonic()) > 0:
        # Передаём остаток времени операции чтения, чтобы ограничить её собственное ожидание.
        last = read(remaining)
        if monotonic() >= deadline:
            break
        if finished(last):
            return last
        # Между попытками ждём заданный интервал, но не дольше остатка времени.
        timer.wait(max(0, min(interval, deadline - monotonic())))
    # Последний ответ помогает понять, на каком состоянии остановился опрос.
    raise TimeoutError(f"{description}: {timeout:g}s elapsed, last result: {last!r}")
