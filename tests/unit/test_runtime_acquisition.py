"""tests/unit/test_runtime_acquisition.py

Testes do laço de aquisição: decodificação do formato ``%4`` (dois dígitos
hex por amostra), mensagens intercaladas e requisição da próxima varredura.

Copyright BINGO Collaboration
Last modified: 2026-11-27
"""

from __future__ import annotations

from pathlib import Path

from callisto.domain import Config
from callisto.runtime import _PythonDaemon


class _FakeSerial:
    """Feed de caracteres que encerra o laço quando a entrada acaba."""

    def __init__(self, chars: str, on_exhausted) -> None:  # noqa: ANN001
        self._chars = list(chars)
        self._idle = 0
        self._on_exhausted = on_exhausted
        self.written: list[str] = []

    def read_char(self, timeout: float = 0.5) -> str | None:  # noqa: ARG002
        if self._chars:
            return self._chars.pop(0)
        self._idle += 1
        if self._idle >= 2:
            self._on_exhausted()
        return None

    def write(self, payload: str) -> None:
        self.written.append(payload)


class _FakeWriter:
    """Captura os buffers que seriam gravados em disco."""

    def __init__(self) -> None:
        self.buffers: list[bytes] = []

    def write_data_buffer(self, buf_bytes: bytes, ts_us: int) -> None:  # noqa: ARG002
        self.buffers.append(buf_bytes)


def _make_daemon(tmp_path: Path, nchannels: int) -> _PythonDaemon:
    frq = tmp_path / "frq_test.cfg"
    lines = [f"[{i:04d}]={45.0 + i:08.3f},0" for i in range(1, nchannels + 1)]
    frq.write_text("\n".join(lines) + "\n", encoding="utf-8")
    cfg = Config(frqfile=frq.name, timerinterval=2)
    return _PythonDaemon(cfg, [], base_dir=str(tmp_path))


def test_stream_decodes_two_hex_digits_per_sample(tmp_path: Path) -> None:
    daemon = _make_daemon(tmp_path, nchannels=3)
    writer = _FakeWriter()
    daemon._writer = writer

    stream = "$CRX:Started\r" "2" "414243" "444546"
    serial_fake = _FakeSerial(stream, daemon._acq_stop.set)
    daemon._serial = serial_fake
    daemon._state = 3  # RUNNING

    daemon._acquisition_loop()

    assert writer.buffers == [b"\x41\x42\x43", b"\x44\x45\x46"]
    # one sweep request per completed buffer
    assert serial_fake.written == ["P2\r", "P2\r"]


def test_interleaved_message_does_not_corrupt_samples(tmp_path: Path) -> None:
    daemon = _make_daemon(tmp_path, nchannels=2)
    writer = _FakeWriter()
    daemon._writer = writer

    stream = "$CRX:Started\r2" "0A0B" "$CRX:V1.8 / 2012-04-02\r" "0C0D"
    daemon._serial = _FakeSerial(stream, daemon._acq_stop.set)
    daemon._state = 3

    daemon._acquisition_loop()

    assert writer.buffers == [b"\x0a\x0b", b"\x0c\x0d"]


def test_partial_sweep_is_flushed_on_data_end(tmp_path: Path) -> None:
    daemon = _make_daemon(tmp_path, nchannels=4)
    writer = _FakeWriter()
    daemon._writer = writer

    stream = "$CRX:Started\r2" "0102" "&"
    serial_fake = _FakeSerial(stream, daemon._acq_stop.set)
    daemon._serial = serial_fake
    daemon._state = 3

    daemon._acquisition_loop()

    assert writer.buffers == [b"\x01\x02"]
    # partial flushes do not request a new sweep
    assert serial_fake.written == []
