"""tests/hardware/test_hw_receiver.py

Rotina de bancada do receptor: handshake, status, single sweep e aquisição
contínua com parada controlada.

Rode com::

    CALLISTO_HW_PORT=/dev/serial/by-id/usb-... pytest -m hardware -v
"""

from __future__ import annotations

import time

import pytest

pytestmark = pytest.mark.hardware


def _read_for(backend, seconds: float) -> str:
    """Acumula o que chegar da serial durante *seconds*."""

    chunks: list[str] = []
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        char = backend.read_char(timeout=0.2)
        if char:
            chunks.append(char)
    return "".join(chunks)


def test_serial_handshake(hw_daemon) -> None:
    """Abrir a porta e obter a resposta de identificação do receptor."""

    assert hw_daemon._open_serial(), "não foi possível abrir a porta serial"
    try:
        assert hw_daemon._serial_handshake(timeout=5.0), (
            "receptor não respondeu ao handshake"
        )
    finally:
        hw_daemon._close_serial()


def test_status_with_debug(hw_daemon) -> None:
    """``D1`` + ``?`` devem devolver um dump de status não vazio."""

    assert hw_daemon._open_serial()
    try:
        hw_daemon._serial.write("D1\r?\r")
        text = _read_for(hw_daemon._serial, 4.0)
        assert text.strip(), "sem resposta ao dump de status"
    finally:
        hw_daemon._close_serial()


def test_acquisition_program_and_single_sweep(hw_daemon) -> None:
    """Programa o receptor e solicita uma varredura única (``P2``)."""

    assert hw_daemon._open_serial()
    try:
        assert hw_daemon._serial_handshake()
        program = hw_daemon._build_acquisition_program()
        assert "%4" in program, "o programa deve selecionar o formato %4"
        for command in program:
            hw_daemon._serial.write(command + "\r")
        hw_daemon._request_sweep()
        text = _read_for(hw_daemon._serial, 10.0)
        assert text, "nenhum dado recebido após P2"
    finally:
        hw_daemon._close_serial()


def test_continuous_acquisition_and_stop(hw_daemon, hw_duration) -> None:
    """Aquisição contínua por alguns segundos e parada com ``S0``."""

    duration = min(15, max(5, hw_duration // 10))
    hw_daemon.start_recording()
    assert hw_daemon._state == 3, f"estado inesperado: {hw_daemon._state}"
    time.sleep(duration)
    hw_daemon.stop_recording()
    assert hw_daemon._state == 0, "o daemon não voltou ao estado STOPPED"
