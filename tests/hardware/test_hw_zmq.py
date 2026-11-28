"""tests/hardware/test_hw_zmq.py

Publicação ZeroMQ durante uma aquisição real.

Rode com::

    CALLISTO_HW_PORT=/dev/serial/by-id/usb-... pytest -m hardware -v
"""

from __future__ import annotations

from pathlib import Path

import pytest

from callisto.runtime import _PythonDaemon
from tests.hardware._bench import REPO_ROOT, make_config

pytestmark = pytest.mark.hardware

zmq = pytest.importorskip("zmq")


def test_zmq_publishes_frames(
    tmp_path: Path,
    hw_port: str,
    hw_baudrate: int,
    hw_frqfile: Path,
) -> None:
    """Assina o endpoint configurado e recebe ao menos um frame multipart."""

    endpoint = "tcp://127.0.0.1:55999"
    config = make_config(tmp_path, hw_port, hw_baudrate, hw_frqfile).model_copy(
        update={"zmq_pub_endpoint": endpoint}
    )

    context = zmq.Context()
    subscriber = context.socket(zmq.SUB)
    subscriber.setsockopt_string(zmq.SUBSCRIBE, "")
    subscriber.connect(endpoint)

    daemon = _PythonDaemon(config, schedule=[], base_dir=str(REPO_ROOT))
    daemon.start_recording()
    assert daemon._state == 3
    try:
        assert subscriber.poll(30_000), "nenhum frame ZeroMQ em 30 s"
        parts = subscriber.recv_multipart()
        assert len(parts) >= 2, f"frame inesperado: {len(parts)} partes"
        assert parts[1], "metadados JSON vazios no frame"
    finally:
        daemon.stop_recording()
        subscriber.close(linger=0)
        context.term()
