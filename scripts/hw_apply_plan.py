#!/usr/bin/env python3
"""scripts/hw_apply_plan.py

Executa um plano de gravação de frequências gerado por
``callisto-frequencies`` em um host sem as dependências do pacote.

O plano (JSON) é produzido no host de desenvolvimento::

    callisto-frequencies --config callisto.cfg --offline --lo 25.43 \
        --report /tmp/frq-plan.json

e copiado para a máquina de bancada, onde este script (apenas stdlib) abre a
porta, faz backup da EEPROM, grava os canais ``FE...`` e verifica amostras::

    python3 hw_apply_plan.py /dev/ttyUSB4 --plan /tmp/frq-plan.json \
        --backup /tmp/eeprom.json --write

Copyright BINGO Collaboration
Last modified: 2026-11-28
"""

from __future__ import annotations

import argparse
import json
import os
import re
import select
import sys
import termios
import time
import tty
from pathlib import Path

_EEPROM_RE = re.compile(r"EEPROM=(\d+),(\d+),(\d+),(\d+)")

_SPEEDS = {
    9600: termios.B9600,
    19200: termios.B19200,
    38400: termios.B38400,
    57600: termios.B57600,
    115200: termios.B115200,
}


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
        self.drain(0.3)

    def close(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None

    def drain(self, seconds: float) -> str:
        assert self._fd is not None
        end = time.time() + seconds
        chunks: list[str] = []
        while time.time() < end:
            readable, _, _ = select.select([self._fd], [], [], 0.15)
            if not readable:
                if chunks:
                    break
                continue
            try:
                data = os.read(self._fd, 4096)
            except BlockingIOError:
                continue
            if not data:
                break
            chunks.append(data.decode("ascii", "replace"))
        return "".join(chunks)

    def query(self, command: str, seconds: float = 1.5) -> str:
        assert self._fd is not None
        os.write(self._fd, command.encode("ascii"))
        return self.drain(seconds)


def read_channel(port: SerialPort, channel: int) -> dict[str, object] | None:
    text = port.query(f"FR{channel}\r", 1.5)
    match = _EEPROM_RE.search(text)
    if not match:
        return None
    db1, db2, cb, bb = (int(g) for g in match.groups())
    return {"channel": channel, "db1": db1, "db2": db2, "cb": cb, "bb": bb}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Executa um plano de FE na EEPROM")
    parser.add_argument("port", help="porta serial, ex. /dev/ttyUSB4")
    parser.add_argument(
        "--plan", required=True, help="JSON gerado por callisto-frequencies"
    )
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--backup", metavar="PATH", default=None)
    parser.add_argument("--write", action="store_true", help="grava de fato")
    parser.add_argument("--verify", type=int, default=5)
    parser.add_argument("--report", metavar="PATH", default=None)
    parser.add_argument(
        "--expect-firmware", default=None, help="aborta se a versão for diferente"
    )
    args = parser.parse_args(argv)

    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    channels = plan.get("channels") or []
    if not channels:
        print("❌ plano vazio", file=sys.stderr)
        return 1

    result: dict[str, object] = {
        "port": args.port,
        "plan": str(args.plan),
        "count": len(channels),
        "wrote": False,
    }

    port = SerialPort(args.port, args.baud)
    port.open()
    try:
        status = port.query("S0\r", 1.0)
        status += port.query("D1\r", 0.8)
        status += port.query("?\r", 2.5)
        version = None
        match = re.search(r"\$CRX:V(\d+\.\d+)", status)
        if match:
            version = f"V{match.group(1)}"
        print(f"firmware: {version or 'desconhecida'}")
        result["firmware"] = version
        if args.expect_firmware and version != args.expect_firmware:
            print(
                f"❌ firmware {version} != esperado {args.expect_firmware}",
                file=sys.stderr,
            )
            return 2

        if args.backup:
            entries = []
            for index, entry in enumerate(channels, start=1):
                info = read_channel(port, int(entry["channel"]))
                entries.append(info or {"channel": entry["channel"], "error": True})
                print(f"\r   backup {index}/{len(channels)}", end="", flush=True)
            print()
            Path(args.backup).write_text(
                json.dumps({"channels": entries}, indent=2) + "\n", encoding="utf-8"
            )
            ok = sum(1 for e in entries if "error" not in e)
            print(f"💾 backup salvo: {ok}/{len(channels)} canais")

        if not args.write:
            print("ℹ️  dry-run: nada gravado (use --write)")
            return 0

        failed: list[int] = []
        for index, entry in enumerate(channels, start=1):
            command = entry["command"] + "\r"
            response = port.query(command, 1.2)
            if "]" not in response:
                failed.append(int(entry["channel"]))
            print(
                f"\r   gravando {index}/{len(channels)}"
                f"{'' if not failed else f' (falhas: {len(failed)})'}",
                end="",
                flush=True,
            )
        print()
        result["wrote"] = True
        result["failed"] = failed

        checks = []
        if args.verify > 0:
            step = max(1, len(channels) // args.verify)
            for entry in channels[::step][: args.verify]:
                info = read_channel(port, int(entry["channel"]))
                expected = (
                    int(entry["db1"]),
                    int(entry["db2"]),
                    int(entry["cb"]),
                    int(entry["bb"]),
                )
                actual = None
                if info is not None:
                    actual = (info["db1"], info["db2"], info["cb"], info["bb"])
                checks.append(
                    {
                        "channel": entry["channel"],
                        "expected": expected,
                        "actual": actual,
                        "matches": actual == expected,
                    }
                )
                mark = "✅" if actual == expected else "❌"
                print(
                    f"   {mark} ch{entry['channel']}: esperado={expected} lido={actual}"
                )
        result["verify"] = checks

        port.query("D0\r", 0.3)
    finally:
        # Garante o modo debug desligado mesmo em dry-run/erro.
        try:
            port.query("D0\r", 0.3)
        except Exception:  # pragma: no cover - melhor esforço
            pass
        port.close()

    if args.report:
        Path(args.report).write_text(
            json.dumps(result, indent=2) + "\n", encoding="utf-8"
        )
        print(f"📝 relatório: {args.report}")

    ok = result.get("wrote") is True and not result.get("failed")
    ok = ok and all(check["matches"] for check in result.get("verify", []))
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
