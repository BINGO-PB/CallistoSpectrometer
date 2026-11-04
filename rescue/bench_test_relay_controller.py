#!/usr/bin/env python3
"""rescue/bench_test_relay_controller.py

Ensaio de bancada do controlador da unidade de calibração (CuC). Verifica o
protocolo do MOS-ctrl.pyw (9600 8N1, comandos rN=0/1 terminados em CR) no
firmware gravado em firmware/controller_relay.

Por padrão só executa comandos não energizantes; acionar relés exige --energize.
Nunca usar com cargas reais conectadas (Peltier, fonte de ruído, CALLISTO, LNA).

Copyright (c) 2026 BINGO Collaboration
Last modified: 2026-10-27
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import serial

BAUD_RATE = 9600
TIMEOUT_S = 0.5
SETTLE_S = 0.3

# (comando, trecho esperado na resposta, energiza relés)
BASE_CASES: list[tuple[str, str, bool]] = [
    ("", "OK init", False),
    ("v", "CuC relay controller", False),
    ("h", "r1..r12", False),
    ("x", "ERR", False),
    ("r13=1", "ERR", False),
    ("r1=2", "ERR", False),
    ("s", "OK all off", False),
]

# canais do firmware, um comando de liga e um de desliga por relé
RELAY_COUNT = 12
TEST_CASES: list[tuple[str, str, bool]] = BASE_CASES + [
    (f"r{relay}={level}", f"OK r{relay}={level}", True)
    for relay in range(1, RELAY_COUNT + 1)
    for level in (1, 0)
]


def _read_response(port: serial.Serial, timeout_s: float) -> str:
    """Lê até a linha de resposta terminar em CRLF ou o tempo esgotar."""
    deadline = time.monotonic() + timeout_s
    data = bytearray()
    while time.monotonic() < deadline:
        chunk = port.read(port.in_waiting or 1)
        if chunk:
            data.extend(chunk)
            if data.endswith(b"\r\n"):
                break
    return data.decode("ascii", "replace")


def run_case(port: serial.Serial, command: str, expected: str) -> tuple[bool, str]:
    """Envia um comando e compara a resposta com o trecho esperado."""
    port.reset_input_buffer()
    port.write(command.encode("ascii") + b"\r")
    time.sleep(SETTLE_S)
    response = _read_response(port, TIMEOUT_S).strip()
    return expected in response, response


def main() -> int:
    parser = argparse.ArgumentParser(description="Ensaio de bancada do controlador CuC")
    parser.add_argument("--port", required=True, help="porta serial, ex.: /dev/ttyACM0")
    parser.add_argument("--energize", action="store_true", help="permite acionar relés")
    parser.add_argument(
        "--json", type=Path, default=None, help="grava o resultado em JSON"
    )
    args = parser.parse_args()

    results: list[dict[str, object]] = []
    failures = 0

    with serial.Serial(
        args.port, BAUD_RATE, timeout=TIMEOUT_S, write_timeout=TIMEOUT_S
    ) as port:
        time.sleep(1.5)  # reset por DTR + boot
        port.reset_input_buffer()

        for command, expected, energizing in TEST_CASES:
            if energizing and not args.energize:
                results.append({"command": command, "result": "SKIP", "response": ""})
                continue

            ok, response = run_case(port, command, expected)
            if not ok:
                failures += 1
            results.append(
                {
                    "command": command,
                    "expected": expected,
                    "response": response,
                    "result": "PASS" if ok else "FAIL",
                }
            )
            print(f"{'PASS' if ok else 'FAIL'}  {command!r:10} -> {response!r}")

        if args.energize:
            port.write(b"\r")  # estado seguro ao final
            time.sleep(SETTLE_S)

    skipped = sum(1 for item in results if item["result"] == "SKIP")
    print(
        f"\n{len(results) - skipped - failures} passaram, {failures} falharam, {skipped} ignorados"
    )
    if failures:
        print(
            "ATENÇÃO: firmware não respondeu como esperado — não seguir para o Gate 5."
        )

    if args.json is not None:
        payload = {"port": args.port, "energize": args.energize, "results": results}
        args.json.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
