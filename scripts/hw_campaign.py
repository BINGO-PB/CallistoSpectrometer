#!/usr/bin/env python3
"""scripts/hw_campaign.py

Campanha de bancada (somente stdlib): N overviews no início, aquisição contínua
com o programa de frequências e N overviews no final.

Grava, em ``--output``::

    ovs_start/ovs_001.bin ...   (um sweep de overview por arquivo)
    acquire/sweeps.bin          (uint8, n_channels por sweep)
    ovs_end/ovs_001.bin ...
    campaign.json               (tempos, contagens e parâmetros)

Depois os produtos FITS/HDF5 podem ser gerados com ``hw_make_products.py``.

Exemplo (30 min: 20 + 4 min + 20)::

    python3 hw_campaign.py /dev/ttyUSB4 --output /tmp/campaign \
        --ovs-count 20 --acquire-seconds 240

Copyright BINGO Collaboration
Last modified: 2026-11-28
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hw_acquire import (  # noqa: E402
    DATA_END,
    DATA_START,
    EEPROM_READY,
    MESSAGE_END,
    MESSAGE_START,
    SerialPort,
    _stats,
)

_HEX = set("0123456789abcdefABCDEF")


class SweepReader:
    """Parser incremental do fluxo ``%4`` (mensagens + pares hex)."""

    def __init__(self, n_channels: int) -> None:
        self.n_channels = n_channels
        self.samples = bytearray()
        self.messages: list[str] = []
        self._nibbles: list[str] = []
        self._in_message = False
        self._after_message = False
        self._message: list[str] = []

    def feed(self, text: str) -> list[bytes]:
        """Consome *text* e devolve os sweeps completos produzidos."""

        completed: list[bytes] = []
        for char in text:
            if self._in_message:
                if char == MESSAGE_END:
                    msg = "".join(self._message)
                    self._in_message = False
                    self._after_message = True
                    self._message.clear()
                    if msg:
                        self.messages.append(msg)
                elif len(self._message) < 128:
                    self._message.append(char)
                continue
            if char == MESSAGE_START:
                self._in_message = True
                self._message.clear()
                continue
            if self._after_message and char == DATA_START:
                self._after_message = False
                continue
            self._after_message = False
            if char == EEPROM_READY:
                continue
            if char == DATA_END:
                self._nibbles.clear()
                continue
            if char not in _HEX:
                continue
            self._nibbles.append(char)
            if len(self._nibbles) < 2:
                continue
            self.samples.append(int("".join(self._nibbles), 16) & 0xFF)
            self._nibbles.clear()
            if len(self.samples) >= self.n_channels:
                completed.append(bytes(self.samples))
                self.samples.clear()
        return completed


def _send_program(port: SerialPort, program: list[str]) -> None:
    for command in program:
        port.write(command + "\r")
        time.sleep(0.05)


def _read_until_sweeps(
    port: SerialPort,
    reader: SweepReader,
    count: int | None,
    seconds: float | None,
    on_sweep,
) -> int:
    """Lê até *count* sweeps ou *seconds*; devolve quantos completou."""

    done = 0
    deadline = time.monotonic() + seconds if seconds else None
    last_data = time.monotonic()
    while True:
        if count is not None and done >= count:
            break
        if deadline is not None and time.monotonic() > deadline:
            break
        chunk = port.read(0.2)
        if chunk is None:
            if time.monotonic() - last_data > 10.0:
                print("   ⚠️  sem dados por 10 s; reenviando P2")
                port.write("P2\r")
                last_data = time.monotonic()
            continue
        last_data = time.monotonic()
        for sweep in reader.feed(chunk):
            done += 1
            on_sweep(done, sweep)
            if count is None or done < count:
                port.write("P2\r")
    return done


def _run_overviews(
    port: SerialPort,
    f0: float,
    n_channels: int,
    delay: int,
    count: int,
    outdir: Path,
    label: str,
    agc: int = 0,
    focus: int = 0,
) -> list[dict]:
    outdir.mkdir(parents=True, exist_ok=True)
    program = ["T0", f"M{delay}", f"F0{f0:07.3f}", f"L{n_channels}", "%4"]
    if agc > 0:
        program.insert(0, f"O{agc}")
    if focus > 0:
        program.insert(0, f"fs{focus:02d}")
    records: list[dict] = []
    for index in range(1, count + 1):
        started = time.monotonic()
        started_utc = datetime.now(timezone.utc)
        port.query("S0\r", 0.8)
        port.query("D0\r", 0.4)
        _send_program(port, program)
        port.write("P2\r")
        time.sleep(0.05)
        port.write("S1\r")
        reader = SweepReader(n_channels)
        holder: list[bytes] = []
        _read_until_sweeps(
            port, reader, 1, 300.0, lambda _n, sweep, out=holder: out.append(sweep)
        )
        if not holder:
            print(f"   ✗ {label} {index}/{count}: sem sweep")
            continue
        path = outdir / f"{label}_{index:03d}.bin"
        path.write_bytes(holder[0])
        elapsed = round(time.monotonic() - started, 1)
        records.append(
            {
                "file": path.name,
                "started_utc": started_utc.isoformat(timespec="seconds"),
                "finished_utc": datetime.now(timezone.utc).isoformat(
                    timespec="seconds"
                ),
                "elapsed_s": elapsed,
                "stats": _stats(holder[0]),
            }
        )
        print(f"   ✔ {label} {index}/{count} em {elapsed:.1f}s {_stats(holder[0])}")
    port.query("S0\r", 1.0)
    return records


def _run_acquisition(
    port: SerialPort,
    f0: float,
    n_channels: int,
    delay: int,
    seconds: float,
    outdir: Path,
    agc: int = 0,
    focus: int = 0,
) -> dict:
    outdir.mkdir(parents=True, exist_ok=True)
    program = ["T0", f"M{delay}", f"F0{f0:07.3f}", f"L{n_channels}", "%4"]
    if agc > 0:
        program.insert(0, f"O{agc}")
    if focus > 0:
        program.insert(0, f"fs{focus:02d}")
    port.query("S0\r", 0.8)
    port.query("D0\r", 0.4)
    _send_program(port, program)
    port.write("P2\r")
    time.sleep(0.05)
    port.write("S1\r")
    mono_start = time.monotonic()
    wall_start = time.time()

    reader = SweepReader(n_channels)
    sweeps: list[bytes] = []
    timings: list[float] = []
    finished_us: list[int] = []

    def on_sweep(count: int, sweep: bytes) -> None:
        sweeps.append(sweep)
        now = time.monotonic()
        timings.append(now)
        finished_us.append(int((wall_start + (now - mono_start)) * 1_000_000))
        print(f"   ✔ aquisição sweep {count} {_stats(sweep)}")

    _read_until_sweeps(port, reader, None, seconds, on_sweep)
    port.query("S0\r", 1.5)

    (outdir / "sweeps.bin").write_bytes(b"".join(sweeps))
    durations = [round(timings[i] - timings[i - 1], 3) for i in range(1, len(timings))]
    # O primeiro sweep começa junto com o ``S1``; os seguintes, quando o
    # anterior termina (o ``P2`` seguinte é imediato).
    started_us = [int(wall_start * 1_000_000)] + finished_us[:-1]
    meta = {
        "program": program,
        "n_channels": n_channels,
        "sweeps": len(sweeps),
        "duration_s": round(seconds, 1),
        "mean_sweep_s": round(sum(durations) / len(durations), 3)
        if durations
        else None,
        "sweep_durations_s": durations,
        "sweep_started_us": started_us,
        "sweep_finished_us": finished_us,
        "messages": reader.messages,
        "stats": [_stats(s) for s in sweeps],
    }
    (outdir / "meta.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return meta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Campanha de bancada (stdlib)")
    parser.add_argument("port", help="porta serial, ex. /dev/ttyUSB4")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--output", required=True)
    parser.add_argument("--ovs-count", type=int, default=20)
    parser.add_argument("--ovs-f0", type=float, default=45.0)
    parser.add_argument("--ovs-channels", type=int, default=13120)
    parser.add_argument("--data-f0", type=float, default=860.0)
    parser.add_argument("--data-channels", type=int, default=400)
    parser.add_argument("--delay", type=int, default=2)
    parser.add_argument(
        "--agc",
        type=int,
        default=100,
        help="comando O (ganho do tuner) enviado antes de cada programa; "
        "0 desativa (default 100, igual ao [agclevel] do callisto.cfg)",
    )
    parser.add_argument(
        "--focus",
        type=int,
        default=0,
        help="focuscode (fsxy) enviado antes de cada programa; 0 nao envia",
    )
    parser.add_argument("--acquire-seconds", type=float, default=240.0)
    args = parser.parse_args(argv)

    out = Path(args.output).resolve()
    out.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc)
    t0 = time.monotonic()

    print(
        f"campanha em {args.port}: {args.ovs_count} OVS + "
        f"{args.acquire_seconds:.0f}s + {args.ovs_count} OVS"
    )
    port = SerialPort(args.port, args.baud)
    port.open()
    summary: dict = {
        "started_utc": started.isoformat(timespec="seconds"),
        "port": args.port,
        "agc": args.agc,
        "focus": args.focus,
    }
    try:
        print(f"\n[1/3] {args.ovs_count} overviews iniciais")
        summary["ovs_start"] = _run_overviews(
            port,
            args.ovs_f0,
            args.ovs_channels,
            args.delay,
            args.ovs_count,
            out / "ovs_start",
            "ovs",
            args.agc,
            args.focus,
        )

        print(f"\n[2/3] aquisição contínua por {args.acquire_seconds:.0f}s")
        summary["acquisition"] = _run_acquisition(
            port,
            args.data_f0,
            args.data_channels,
            args.delay,
            args.acquire_seconds,
            out / "acquire",
            args.agc,
            args.focus,
        )

        print(f"\n[3/3] {args.ovs_count} overviews finais")
        summary["ovs_end"] = _run_overviews(
            port,
            args.ovs_f0,
            args.ovs_channels,
            args.delay,
            args.ovs_count,
            out / "ovs_end",
            "ovs",
            args.agc,
            args.focus,
        )
    finally:
        port.close()
        summary["elapsed_s"] = round(time.monotonic() - t0, 1)
        summary["finished_utc"] = datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        )
        (out / "campaign.json").write_text(
            json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print(f"\n__DONE__ elapsed={summary['elapsed_s']}s -> {out}/campaign.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
