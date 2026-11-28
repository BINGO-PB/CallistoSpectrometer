"""callisto/infrastructure/sync_serial.py

Blocking serial transport for the calibration unit (CalU) D25 interface.

Wraps pyserial with the two behaviours that every CalU tool needs and that
plain ``serial.Serial`` does not provide:

1. the boot delay required after the port is opened -- opening a USB CDC or
   an ATmega16U2 bridge toggles DTR and resets the controller board, so a
   command sent immediately after ``open()`` disappears in the bootloader;
2. a character/line read API that never blocks forever and that keeps a
   transcript suitable for field evidence.

The CtrlRelais_V1 sketch runs at 9600 8N1, no handshake.

Copyright BINGO Collaboration
Last modified: 2026-11-13
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from typing import Any


class SerialPortError(RuntimeError):
    """Raised when a serial port cannot be opened or is not usable."""


class SyncSerialTransport:
    """Blocking, single-threaded serial transport.

    Parameters
    ----------
    port : str
        Device path. Prefer the persistent ``/dev/serial/by-id/...`` path so
        that the tty number may change without breaking the tooling.
    baudrate : int
        Line speed. ``CtrlRelais_V1.ino`` uses 9600.
    settle : float
        Seconds to wait after opening the port before the link is considered
        ready (board reset by DTR). Data received in this window is discarded.
    timeout : float
        Default per-read timeout, in seconds.
    opener : Callable[[], Any] | None
        Optional factory returning an already open pyserial-like object. Used
        by the tests to inject a fake port.
    """

    def __init__(
        self,
        port: str,
        baudrate: int = 9600,
        settle: float = 2.0,
        timeout: float = 0.2,
        opener: Callable[[], Any] | None = None,
    ) -> None:
        self._port_name = port
        self._baudrate = baudrate
        self._settle = settle
        self._timeout = timeout
        self._opener = opener
        self._port: Any = None
        self.transcript: list[dict[str, str]] = []

    # -- lifecycle ---------------------------------------------------------

    def open(self) -> None:
        """Open the port, wait for the board to boot and drain the banner.

        Raises
        ------
        SerialPortError
            If pyserial is missing or the device cannot be opened.
        """
        if self._port is not None:
            return
        try:
            self._port = self._opener() if self._opener else self._build_port()
        except SerialPortError:
            raise
        except Exception as exc:  # pragma: no cover - depends on hardware
            raise SerialPortError(f"falha ao abrir {self._port_name}: {exc}") from exc
        if self._settle > 0:
            time.sleep(self._settle)
        self.drain()

    def _build_port(self) -> Any:
        """Create the pyserial object, preferring an exclusive lock."""
        try:
            import serial  # noqa: WPS433 - import tardio evita custo no import do pacote
        except ImportError as exc:  # pragma: no cover - ambiente sem pyserial
            raise SerialPortError(
                "pyserial nao instalado (pip install pyserial)"
            ) from exc

        kwargs: dict[str, Any] = {
            "port": self._port_name,
            "baudrate": self._baudrate,
            "timeout": self._timeout,
            "write_timeout": 1.0,
        }
        try:
            return serial.Serial(exclusive=True, **kwargs)
        except (TypeError, ValueError):
            # ``exclusive`` nao existe em plataformas/versoes antigas.
            return serial.Serial(**kwargs)

    def close(self) -> None:
        """Close the port; safe to call more than once."""
        if self._port is None:
            return
        try:
            self._port.close()
        except Exception:  # pragma: no cover - defensivo
            pass
        finally:
            self._port = None

    def __enter__(self) -> SyncSerialTransport:
        self.open()
        return self

    def __exit__(self, *_exc_info: object) -> None:
        self.close()

    # -- input/output ------------------------------------------------------

    def write(self, data: str) -> None:
        """Write ``data`` as ASCII; newline convention is left to the caller."""
        if self._port is None:
            raise SerialPortError("porta serial nao esta aberta")
        payload = data.encode("ascii", errors="ignore")
        self._record("tx", data)
        self._port.write(payload)

    def send_line(self, command: str) -> None:
        """Write ``command`` terminated with ``\\n``.

        The firmware treats ``\\n`` and ``\\r`` as end of command, so a single
        ``\\n`` is enough and it is not doubled if the caller already added one.
        """
        text = command if command.endswith(("\n", "\r")) else command + "\n"
        self.write(text)

    def read_char(self, timeout: float | None = None) -> str | None:
        """Read one character, or ``None`` when the timeout elapses."""
        if self._port is None:
            raise SerialPortError("porta serial nao esta aberta")
        self._port.timeout = self._timeout if timeout is None else timeout
        raw = self._port.read(1)
        if not raw:
            return None
        char = raw.decode("ascii", "replace")
        self._record("rx", char)
        return char

    def read_line(self, timeout: float | None = None) -> str | None:
        """Read up to ``\\n``; ``None`` when nothing arrived before the timeout."""
        chars: list[str] = []
        while True:
            char = self.read_char(timeout)
            if char is None:
                break
            if char == "\n":
                break
            if char != "\r":
                chars.append(char)
        return "".join(chars) if chars else None

    def read_available(self, timeout: float = 0.3, limit: int = 4096) -> str:
        """Read everything that arrives until the line goes idle.

        Used for multi-line answers (``-h``) where the number of lines is not
        known in advance and the firmware sends no terminator of its own.
        """
        chars: list[str] = []
        while len(chars) < limit:
            char = self.read_char(timeout)
            if char is None:
                break
            chars.append(char)
        return "".join(chars)

    def drain(self) -> str:
        """Discard and return whatever is pending in the input buffer."""
        pending = ""
        try:
            waiting = int(getattr(self._port, "in_waiting", 0) or 0)
        except Exception:  # pragma: no cover - defensivo
            waiting = 0
        if waiting:
            data = self._port.read(waiting)
            pending = data.decode("ascii", "replace")
            self._record("rx", pending)
        return pending

    # -- evidence ----------------------------------------------------------

    def _record(self, direction: str, text: str) -> None:
        """Append to the transcript, coalescing consecutive reads."""
        if not text:
            return
        if self.transcript and self.transcript[-1]["dir"] == direction:
            self.transcript[-1]["data"] += text
            return
        self.transcript.append({"dir": direction, "data": text})

    def transcript_text(self) -> str:
        """Render the transcript as a plain text log, one entry per line."""
        lines: list[str] = []
        for entry in self.transcript:
            text = entry["data"].replace("\r\n", "\n").replace("\r", "\n")
            for piece in text.split("\n"):
                if piece:
                    marker = ">>>" if entry["dir"] == "tx" else "<<<"
                    lines.append(f"{marker} {piece}")
        return "\n".join(lines)


def list_serial_ports(include_all: bool = False) -> list[dict[str, str]]:
    """List serial ports with their persistent ``/dev/serial/by-id`` name.

    Parameters
    ----------
    include_all : bool
        When False (default) the legacy motherboard UARTs (``ttyS*``, no by-id
        link) are filtered out, which is what one wants when hunting for a USB
        controller board.

    Returns
    -------
    list[dict[str, str]]
        One entry per port with the keys ``device``, ``by_id``,
        ``description`` and ``hwid``. ``by_id`` is empty when the platform
        does not provide a stable name.
    """
    try:
        from serial.tools import list_ports as _list_ports
    except ImportError:  # pragma: no cover - ambiente sem pyserial
        return []

    by_id = _by_id_map()
    ports: list[dict[str, str]] = []
    for info in sorted(_list_ports.comports(), key=lambda item: item.device):
        entry = {
            "device": str(info.device),
            "by_id": by_id.get(os.path.realpath(info.device), ""),
            "description": str(info.description or ""),
            "hwid": str(info.hwid or ""),
        }
        if not include_all and not entry["by_id"] and entry["hwid"] in ("n/a", ""):
            continue
        ports.append(entry)
    return ports


def _by_id_map() -> dict[str, str]:
    """Map real device paths to their ``/dev/serial/by-id`` symlink."""
    mapping: dict[str, str] = {}
    base = "/dev/serial/by-id"
    try:
        names = os.listdir(base)
    except OSError:
        return mapping
    for name in names:
        path = os.path.join(base, name)
        try:
            mapping[os.path.realpath(path)] = path
        except OSError:  # pragma: no cover - link quebrado
            continue
    return mapping


__all__ = ["SerialPortError", "SyncSerialTransport", "list_serial_ports"]
