"""For the notes this package takes while the app is running: one that fails is left out, and the app goes on."""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import Any


def quiet(note: Callable[..., None]) -> Callable[..., None]:
    @functools.wraps(note)
    def safe(*args: Any) -> None:
        try:
            note(*args)
        except Exception:
            pass

    return safe
