#!/usr/bin/env python3
"""scripts/hw_campaign.py

Campanha de bancada (somente stdlib): N overviews no início, aquisição contínua
com o programa de frequências e N overviews no final.

A aquisição contínua usa por padrão o modo canônico do ``legacy/callisto.c``
(``GS/GA``, ``T/O/C``, ``FS``, ``L``, ``S1``, ``GE``; 10 bits em 4 hex, sem
``P2``). ``--mode p2`` mantém o caminho antigo de uma varredura por comando,
útil só para comparação.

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
    """Parser incremental do fluxo hex (mensagens + 2 ou 4 dígitos por amostra).

    ``hex_digits=2`` cobre o ``%4`` do overview (8 bits, ``2`` marca o bloco
    logo após uma mensagem); ``hex_digits=4`` cobre o ``S1+GE`` canônico
    (10 bits, convertidos para 8 como no ``hexdata()`` do ``callisto.c``, com
    ``2`` só como marcador fora dos dados).
    """

    def __init__(self, n_channels: int, *, hex_digits: int = 2) -> None:
        self.n_channels = n_channels
        self.hex_digits = hex_digits
        self.samples = bytearray()
        self.messages: list[str] = []
        self._nibbles: list[str] = []
        self._in_message = False
        self._after_message = False
        self._in_data = False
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
            if char == EEPROM_READY:
                continue

            if self.hex_digits == 4:
                # No fluxo canônico o '2' só é marcador fora dos dados.
                if not self._in_data and char == DATA_START:
                    self._in_data = True
                    continue
                if self._in_data and char == DATA_END:
                    self._in_data = False
                    self._nibbles.clear()
                    continue
            else:
                if self._after_message and char == DATA_START:
                    self._after_message = False
                    continue
                self._after_message = False
                if char == DATA_END:
                    self._nibbles.clear()
                    continue

            if char not in _HEX:
                continue
            self._in_data = True
            self._nibbles.append(char)
            if len(self._nibbles) < self.hex_digits:
                continue
            value = int("".join(self._nibbles), 16)
            self._nibbles.clear()
            if self.hex_digits == 4:
                # Mesmo filtro do hexdata()/runtime: marcador de fim e
                # palavras fora dos 10 bits são descartados.
                if value == 0x2323 or value & ~0x3FF:
                    continue
                value >>= 2
            self.samples.append(value & 0xFF)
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
    *,
    stream: bool = False,
) -> int:
    """Lê até *count* sweeps ou *seconds*; devolve quantos completou.

    ``stream=True`` corresponde ao fluxo contínuo canônico: não reenvia
    ``P2`` por varredura (o receptor emite sozinho).
    """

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
                if stream:
                    print("   ⚠️  sem dados por 10 s no fluxo contínuo")
                else:
                    print("   ⚠️  sem dados por 10 s; reenviando P2")
                    port.write("P2\r")
                last_data = time.monotonic()
            continue
        last_data = time.monotonic()
        for sweep in reader.feed(chunk):
            done += 1
            on_sweep(done, sweep)
            if not stream and (count is None or done < count):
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
        reader = SweepReader(n_channels, hex_digits=2)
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


def _legacy_program(
    n_channels: int, *, pixel_rate: int, agc: int, focus: int, clocksource: int
) -> list[str]:
    """Programa canônico do ``callisto.c`` (mesma ordem do runtime)."""

    base, prefix = (500000, "GA") if clocksource == 2 else (86400, "GS")
    counter = max(0, base // max(1, pixel_rate) - 1)
    return [
        f"{prefix}{counter}",
        f"T{clocksource}O{agc:03d}C1",
        f"FS{focus:02d}{max(0, focus - 1):02d}",
        f"L{n_channels}",
        "S1",
        "GE",
    ]


def _run_acquisition(
    port: SerialPort,
    f0: float,
    n_channels: int,
    delay: int,
    seconds: float,
    outdir: Path,
    agc: int = 0,
    focus: int = 0,
    *,
    mode: str = "legacy",
    pixel_rate: int = 0,
    clocksource: int = 1,
) -> dict:
    outdir.mkdir(parents=True, exist_ok=True)
    if mode == "legacy":
        pixel_rate = pixel_rate or n_channels * 2
        program = _legacy_program(
            n_channels,
            pixel_rate=pixel_rate,
            agc=agc,
            focus=focus,
            clocksource=clocksource,
        )
        hex_digits = 4
    else:
        program = ["T0", f"M{delay}", f"F0{f0:07.3f}", f"L{n_channels}", "%4"]
        if agc > 0:
            program.insert(0, f"O{agc}")
        if focus > 0:
            program.insert(0, f"fs{focus:02d}")
        hex_digits = 2
    if mode == "legacy":
        # Reset canônico (D0/GD/S0) antes de reprogramar o receptor.
        port.write("D0\rGD\rS0\r")
        time.sleep(1.0)
    else:
        port.query("S0\r", 0.8)
        port.query("D0\r", 0.4)
    _send_program(port, program)
    if mode != "legacy":
        port.write("P2\r")
        time.sleep(0.05)
        port.write("S1\r")
    mono_start = time.monotonic()
    wall_start = time.time()

    reader = SweepReader(n_channels, hex_digits=hex_digits)
    sweeps: list[bytes] = []
    timings: list[float] = []
    finished_us: list[int] = []

    def on_sweep(count: int, sweep: bytes) -> None:
        sweeps.append(sweep)
        now = time.monotonic()
        timings.append(now)
        finished_us.append(int((wall_start + (now - mono_start)) * 1_000_000))
        print(f"   ✔ aquisição sweep {count} {_stats(sweep)}")

    _read_until_sweeps(port, reader, None, seconds, on_sweep, stream=(mode == "legacy"))
    if mode == "legacy":
        port.write("GD\r")
        time.sleep(0.1)
    port.query("S0\r", 1.5)

    (outdir / "sweeps.bin").write_bytes(b"".join(sweeps))
    durations = [round(timings[i] - timings[i - 1], 3) for i in range(1, len(timings))]
    started_us = [int(wall_start * 1_000_000)] + finished_us[:-1]
    meta = {
        "mode": mode,
        "hex_digits": hex_digits,
        "pixel_rate": pixel_rate if mode == "legacy" else None,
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
    parser.add_argument(
        "--mode",
        choices=("legacy", "p2"),
        default="legacy",
        help="modo da aquisição contínua: legacy (S1+GE canônico, default) "
        "ou p2 (uma varredura por comando, só para comparação)",
    )
    parser.add_argument(
        "--pixel-rate",
        type=int,
        default=0,
        help="amostras/s do programa (GS/GA); 0 = n_channels * 2, ou seja, "
        "2 varreduras por segundo",
    )
    parser.add_argument(
        "--clocksource",
        type=int,
        choices=(1, 2),
        default=1,
        help="T1 (relógio interno, GS) ou T2 (externo, GA)",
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
        "mode": args.mode,
        "pixel_rate": args.pixel_rate,
        "clocksource": args.clocksource,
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
            mode=args.mode,
            pixel_rate=args.pixel_rate,
            clocksource=args.clocksource,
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
