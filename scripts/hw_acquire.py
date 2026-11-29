#!/usr/bin/env python3
"""scripts/hw_acquire.py

Aquisição de bancada do receptor e-Callisto usando apenas a biblioteca padrão.

Reproduz a sequência do daemon (``T0``/``M``/``F0``/``L``/``%4``, depois ``P2``
e ``S1``) e o parser do fluxo ``%4`` (pares hex, ``$CRX:`` como mensagens e
``2`` como marcador de início de bloco). Os dados são gravados como bytes
uint8 (uma varredura por linha de ``n_channels``) e um ``meta.json``.

Exemplo (plano gerado por ``callisto-frequencies --report``)::

    python3 hw_acquire.py /dev/ttyUSB4 --plan plan.json \
        --sweeps 5 --output /tmp/callisto-hw/run1

Copyright BINGO Collaboration
Last modified: 2026-11-28
"""

from __future__ import annotations

import argparse
import json
import os
import select
import sys
import termios
import time
import tty
from datetime import datetime, timezone
from pathlib import Path

_SPEEDS = {
    9600: termios.B9600,
    19200: termios.B19200,
    38400: termios.B38400,
    57600: termios.B57600,
    115200: termios.B115200,
}

_HEX = set("0123456789abcdefABCDEF")
MESSAGE_START = "$"
MESSAGE_END = "\r"
DATA_START = "2"
DATA_END = "&"
EEPROM_READY = "]"


class SerialPort:
    """Porta serial mínima sobre ``termios`` (sem dependências externas)."""

    def __init__(self, port: str, baudrate: int = 115200) -> None:
        self._port = port
        self._baudrate = baudrate
        self._fd: int | None = None

    def open(self) -> None:
        fd = os.open(self._port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        tty.setraw(fd)
        attrs = termios.tcgetattr(fd)
        speed = _SPEEDS.get(self._baudrate, termios.B115200)
        attrs[4] = speed
        attrs[5] = speed
        attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        attrs[0] = attrs[1] = attrs[3] = 0
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
        self._fd = fd
        time.sleep(0.3)

    def close(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None

    def write(self, payload: str) -> None:
        assert self._fd is not None
        os.write(self._fd, payload.encode("ascii"))

    def read(self, timeout: float) -> str | None:
        """Aguarda até *timeout* por um caractere."""

        assert self._fd is not None
        readable, _, _ = select.select([self._fd], [], [], timeout)
        if not readable:
            return None
        try:
            data = os.read(self._fd, 4096)
        except BlockingIOError:
            return None
        return data.decode("ascii", "replace") if data else None

    def query(self, command: str, seconds: float = 1.5) -> str:
        self.write(command)
        end = time.time() + seconds
        chunks: list[str] = []
        while time.time() < end:
            chunk = self.read(0.15)
            if chunk is None:
                if chunks:
                    break
                continue
            chunks.append(chunk)
        return "".join(chunks)


def _stats(samples: bytes) -> dict[str, float]:
    if not samples:
        return {"min": 0, "max": 0, "mean": 0.0}
    return {
        "min": min(samples),
        "max": max(samples),
        "mean": round(sum(samples) / len(samples), 3),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Aquisição de bancada (stdlib)")
    parser.add_argument("port", help="porta serial, ex. /dev/ttyUSB4")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--plan", default=None, help="plano JSON com F0/L")
    parser.add_argument(
        "--channels", type=int, default=None, help="L (nº de canais) sem plano"
    )
    parser.add_argument("--sweeps", type=int, default=5)
    parser.add_argument(
        "--duration", type=float, default=0.0, help="limite em segundos"
    )
    parser.add_argument("--delay", type=int, default=30, help="comando M (ms)")
    parser.add_argument(
        "--gain",
        type=int,
        default=100,
        help="comando O (ganho do tuner); 0 desativa (default 100)",
    )
    parser.add_argument("--f0", type=float, default=None, help="sobrescreve F0")
    parser.add_argument("--output", required=True, help="diretório de saída")
    args = parser.parse_args(argv)

    if args.plan:
        plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
        channels = plan.get("channels") or []
        if not channels:
            print("❌ plano vazio", file=sys.stderr)
            return 1
        n_channels = int(args.channels or len(channels))
        f0 = float(args.f0) if args.f0 is not None else float(channels[0]["tuner_mhz"])
    else:
        if args.f0 is None or args.channels is None:
            print("❌ use --plan ou (--f0 e --channels)", file=sys.stderr)
            return 1
        n_channels = int(args.channels)
        f0 = float(args.f0)

    program = []
    if args.gain > 0:
        program.append(f"O{args.gain}")
    program += ["T0", f"M{args.delay}", f"F0{f0:07.3f}", f"L{n_channels}", "%4"]

    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)

    port = SerialPort(args.port, args.baud)
    port.open()
    sweeps: list[bytes] = []
    completions: list[float] = []
    messages: list[str] = []
    started = datetime.now(timezone.utc)

    in_message = False
    after_message = False
    message: list[str] = []
    nibbles: list[str] = []
    samples = bytearray()
    deadline = time.time() + args.duration if args.duration > 0 else None

    try:
        port.query("S0\r", 0.8)
        port.query("D0\r", 0.4)
        print(f"programa: {' '.join(program)}")
        for command in program:
            port.write(command + "\r")
            time.sleep(0.05)
        port.write("P2\r")
        time.sleep(0.05)
        port.write("S1\r")

        stream_start = time.monotonic()
        last_progress = time.time()
        while len(sweeps) < args.sweeps:
            if deadline is not None and time.time() > deadline:
                break
            chunk = port.read(0.2)
            if chunk is None:
                if time.time() - last_progress > 10.0:
                    print("   ⚠️  sem dados por 10 s; pedindo outra varredura (P2)")
                    port.write("P2\r")
                    last_progress = time.time()
                continue
            last_progress = time.time()

            for char in chunk:
                if in_message:
                    if char == MESSAGE_END:
                        text = "".join(message)
                        in_message = False
                        after_message = True
                        message.clear()
                        if text:
                            messages.append(text)
                            print(f"   ← ${text}")
                    elif len(message) < 128:
                        message.append(char)
                    continue

                if char == MESSAGE_START:
                    in_message = True
                    message.clear()
                    continue

                if after_message and char == DATA_START:
                    after_message = False
                    continue
                after_message = False

                if char == EEPROM_READY:
                    continue

                if char == DATA_END:
                    samples.clear()
                    nibbles.clear()
                    continue

                if char not in _HEX:
                    continue

                nibbles.append(char)
                if len(nibbles) < 2:
                    continue
                samples.append(int("".join(nibbles), 16) & 0xFF)
                nibbles.clear()
                if len(samples) >= n_channels:
                    sweeps.append(bytes(samples))
                    completions.append(time.monotonic())
                    samples.clear()
                    print(
                        f"   ✔ varredura {len(sweeps)}/{args.sweeps} "
                        f"{_stats(sweeps[-1])}"
                    )
                    if len(sweeps) < args.sweeps:
                        port.write("P2\r")
                    else:
                        break

        stop = port.query("S0\r", 1.5)
        if "$CRX:Stopped" in stop:
            print("   ← $CRX:Stopped")
    finally:
        port.close()

    (output / "sweeps.bin").write_bytes(b"".join(sweeps))
    durations = [
        round(completions[i] - completions[i - 1], 3)
        for i in range(1, len(completions))
    ]
    first_sweep_s = round(completions[0] - stream_start, 3) if completions else None
    mean_sweep_s = round(sum(durations) / len(durations), 3) if durations else None
    meta = {
        "created_utc": started.isoformat(timespec="seconds"),
        "port": args.port,
        "baud": args.baud,
        "program": program,
        "f0_mhz": round(f0, 3),
        "n_channels": n_channels,
        "sweeps_requested": args.sweeps,
        "sweeps_received": len(sweeps),
        "first_sweep_s": first_sweep_s,
        "sweep_durations_s": durations,
        "mean_sweep_s": mean_sweep_s,
        "sweep_rate_hz": round(1.0 / mean_sweep_s, 4) if mean_sweep_s else None,
        "messages": messages,
        "stats": [_stats(sweep) for sweep in sweeps],
    }
    (output / "meta.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    print(f"\nsaída: {output}/sweeps.bin ({len(sweeps) * n_channels} bytes)")
    print(f"       {output}/meta.json")
    return 0 if len(sweeps) == args.sweeps else 2


if __name__ == "__main__":
    sys.exit(main())
