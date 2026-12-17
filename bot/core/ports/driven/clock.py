"""Port for the current time, so tests can control it.

Unlike the other ports, it is not async: reading the clock does no I/O.
"""

from abc import ABC, abstractmethod
from datetime import datetime


class Clock(ABC):
    @abstractmethod
    def now(self) -> datetime:
        """Return the current time, timezone-aware."""
