"""Transport interface: the only thing a driver has to provide is bytes."""

from __future__ import annotations

import abc


class Transport(abc.ABC):
    """A bidirectional byte stream to a machine."""

    name = "transport"

    @abc.abstractmethod
    def write(self, data: bytes) -> None:
        ...

    @abc.abstractmethod
    def read_reply(self, max_ms: int = 1000) -> bytes:
        """Read until a gap between bytes or the deadline."""

    def drain(self) -> None:
        """Discard buffered input (optional)."""

    @abc.abstractmethod
    def close(self) -> None:
        ...

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __repr__(self):
        return "<%s %s>" % (type(self).__name__, self.name)
