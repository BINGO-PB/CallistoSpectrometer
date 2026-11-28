"""tests/unit/infrastructure/test_sync_serial.py

Unit tests for the synchronous serial transport used by the CalU tools.

The transport is exercised through an injected fake pyserial object, so the
tests cover the behaviours that break on real hardware (boot drain, newline
convention, bounded reads) without touching a port.

Copyright BINGO Collaboration
Last modified: 2026-11-13
"""

from __future__ import annotations

import pytest

from callisto.infrastructure.sync_serial import (
    SerialPortError,
    SyncSerialTransport,
    list_serial_ports,
)


class FakePort:
    """Minimal pyserial stand-in backed by a character buffer."""

    def __init__(self, incoming: str = "") -> None:
        self.buffer = list(incoming)
        self.written: list[bytes] = []
        self.timeout = 0.0
        self.closed = False

    @property
    def in_waiting(self) -> int:
        return len(self.buffer)

    def read(self, count: int) -> bytes:
        chunk = "".join(self.buffer[:count])
        self.buffer = self.buffer[count:]
        return chunk.encode("ascii")

    def write(self, data: bytes) -> int:
        self.written.append(data)
        return len(data)

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def fake_port():
    """A fake port pre-loaded with a boot banner and one answer line."""
    return FakePort("lixo-de-boot\r\nCtrlRelais_V1.ino, 2022-09-09/cm\r\n")


def _transport(fake_port, settle: float = 0.0) -> SyncSerialTransport:
    """Transport bound to the fake port, with the boot wait disabled."""
    return SyncSerialTransport("/dev/fake", settle=settle, opener=lambda: fake_port)


class TestOpen:
    """Test opening and draining."""

    def test_open_discards_boot_banner(self, fake_port):
        transport = _transport(fake_port)
        transport.open()

        assert fake_port.buffer == []
        assert "lixo-de-boot" in transport.transcript_text()

    def test_open_is_idempotent(self, fake_port):
        transport = _transport(fake_port)
        transport.open()
        transport.open()

        assert transport.transcript_text().count("lixo-de-boot") == 1

    def test_write_without_open_raises(self):
        transport = SyncSerialTransport("/dev/fake")

        with pytest.raises(SerialPortError):
            transport.write("ant\n")

    def test_open_failure_is_wrapped(self):
        def broken_opener():
            raise OSError("device busy")

        transport = SyncSerialTransport("/dev/fake", settle=0.0, opener=broken_opener)

        with pytest.raises(SerialPortError) as excinfo:
            transport.open()
        assert "device busy" in str(excinfo.value)


class TestWrite:
    """Test the write helpers and newline convention."""

    def test_write_records_transcript(self, fake_port):
        transport = _transport(fake_port)
        transport.open()

        transport.write("ant\n")

        assert fake_port.written == [b"ant\n"]
        assert ">>> ant" in transport.transcript_text()

    def test_send_line_adds_single_newline(self, fake_port):
        transport = _transport(fake_port)
        transport.open()

        transport.send_line("ant")
        transport.send_line("cal\n")

        assert fake_port.written == [b"ant\n", b"cal\n"]


class TestRead:
    """Test the bounded read helpers."""

    def test_read_line_strips_terminator(self, fake_port):
        transport = _transport(fake_port)
        transport.open()
        fake_port.buffer = list("CtrlRelais_V1.ino, 2022-09-09/cm\r\n")

        assert transport.read_line(timeout=0.0) == "CtrlRelais_V1.ino, 2022-09-09/cm"
        assert transport.read_line(timeout=0.0) is None

    def test_read_available_collects_everything(self, fake_port):
        transport = _transport(fake_port)
        transport.open()
        fake_port.buffer = list("linha1\nlinha2\n")

        assert transport.read_available(timeout=0.0) == "linha1\nlinha2\n"

    def test_read_char_returns_none_on_empty_buffer(self, fake_port):
        transport = _transport(fake_port)
        transport.open()

        assert transport.read_char(timeout=0.0) is None

    def test_consecutive_reads_are_coalesced(self, fake_port):
        transport = _transport(fake_port)
        transport.open()
        fake_port.buffer = list("abc")

        transport.read_available(timeout=0.0)

        reads = [entry for entry in transport.transcript if entry["dir"] == "rx"]
        assert len(reads) == 1


class TestClose:
    """Test the lifecycle guard."""

    def test_close_closes_the_port(self, fake_port):
        transport = _transport(fake_port)
        transport.open()
        transport.close()

        assert fake_port.closed is True
        assert transport._port is None

    def test_context_manager(self, fake_port):
        with _transport(fake_port) as transport:
            transport.send_line("ant")

        assert fake_port.closed is True


def test_list_serial_ports_returns_dicts():
    """The inventory helper must never raise, even with no hardware."""
    ports = list_serial_ports()

    assert isinstance(ports, list)
    for port in ports:
        assert set(port) == {"device", "by_id", "description", "hwid"}
