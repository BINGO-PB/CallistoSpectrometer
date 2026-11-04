#!/usr/bin/env python3
"""rescue/d25_functional_test.py

Teste funcional guiado do controlador da unidade de calibração: energiza um relé
por vez e espera o operador medir a tensão no pino correspondente do conector
D25, registrando o valor.

Requisitos de segurança: conector D25 DESCONECTADO da unidade, sem cargas nos
bornes dos relés. O script nunca deixa relé energizado ao sair.

Uso:
    python3 rescue/d25_functional_test.py --port /dev/ttyACM0

Copyright (c) 2026 BINGO Collaboration
Last modified: 2026-10-28
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

import serial

BAUD_RATE = 9600
SETTLE_S = 0.4

# (relés a ligar, pino do D25 a medir, o que se espera, descrição)
# "high" = ~+14,7 V; "low" = ~0 V; "float" = sem tensão definida
# A numeração do comando é a do firmware (r1 -> D2); o rótulo físico do módulo é
# registrado por observação, porque o LED do canal 1 não acende.
STEPS: list[tuple[tuple[int, ...], int, str, str]] = [
    *(
        (
            (relay,),
            relay - 4,
            "high",
            f"r{relay}=1 (D{relay + 1}): esperado +14,7 V no D25 pino {relay - 4}",
        )
        for relay in range(5, 13)
    ),
    ((1,), 12, "low", "r1=1 (D2): retorno (nó 22) no pino 12"),
    (
        (2,),
        14,
        "float",
        "r2=1 (D3): pino 14 deve ficar solto (intertravamento aberto)",
    ),
    ((3, 2), 14, "low", "r3=1 + r2=1 (D4 + D3): pino 14 recebe o retorno"),
]


def send(port: serial.Serial, command: str) -> str:
    """Envia um comando e devolve a resposta."""
    port.write((command + "\r").encode("ascii"))
    time.sleep(0.2)
    return port.read(160).decode("ascii", "replace").strip()


def classify(reading: float | None, expected: str) -> str:
    """Compara a leitura com o esperado: PASS, FAIL ou N/A quando não medido."""
    if reading is None:
        return "N/A"
    if expected == "high":
        return "PASS" if 13.0 <= reading <= 16.0 else "FAIL"
    if expected == "low":
        return "PASS" if abs(reading) <= 1.0 else "FAIL"
    return (
        "N/A (flutuante)" if abs(reading) > 1.0 else "ATENÇÃO: não deveria estar em 0 V"
    )


def parse_voltage(raw: str) -> float | None:
    """Interpreta a leitura do multímetro e devolve None quando não há valor.

    Aceita "14.7", "14,7", "14.7V", "+14,7 v" e ignora qualquer outro texto.
    """
    text = raw.replace(",", ".")
    numbers = re.findall(r"[-+]?\d+(?:\.\d+)?", text)
    return float(numbers[0]) if numbers else None


def parse_module_position(raw: str) -> tuple[int | None, int | None]:
    """Lê "módulo posição" de uma linha, tolerando separadores e texto extra."""
    numbers = [int(token) for token in re.findall(r"\d+", raw)]
    module = numbers[0] if len(numbers) >= 1 else None
    position = numbers[1] if len(numbers) >= 2 else None
    return module, position


def main() -> int:
    parser = argparse.ArgumentParser(description="Teste funcional guiado do D25")
    parser.add_argument("--port", required=True, help="porta serial, ex.: /dev/ttyACM0")
    parser.add_argument("--out", type=Path, default=Path("d25_functional_test.json"))
    parser.add_argument(
        "--led-map",
        action="store_true",
        help="mapeia r1..r12 -> módulo/posição do LED, sem medir tensão",
    )
    args = parser.parse_args()

    print("Conector D25 DESCONECTADO e sem cargas nos relés, certo? Ctrl+C aborta.\n")

    results: list[dict[str, object]] = []
    try:
        port = serial.Serial(args.port, BAUD_RATE, timeout=0.4, write_timeout=1.0)
    except serial.SerialException as exc:
        print(f"Não foi possível abrir {args.port}: {exc}")
        print("Verifique se outro programa usa a porta e se o cabo é de dados.")
        return 1

    try:
        time.sleep(1.5)
        port.reset_input_buffer()
        print("init:", send(port, "s"))

        steps = (
            [
                ((relay,), 0, "n/a", f"r{relay}=1 (D{relay + 2})")
                for relay in range(1, 13)
            ]
            if args.led_map
            else STEPS
        )

        for index, (relays, pin, expected, description) in enumerate(steps, start=1):
            total = len(steps)
            print(f"\n[{index}/{total}] {description}")
            for relay in relays:
                send(port, f"r{relay}=1")
            time.sleep(SETTLE_S)
            print(f"  relé(s) LIGADO(s): {', '.join(f'r{r}' for r in relays)}")
            if args.led_map:
                raw = ""
            else:
                raw = input(f"  tensão no D25 pino {pin} (V), ENTER para pular: ")
            led_raw = input(
                "  módulo e posição do LED (ex.: 2 1), ENTER se nenhum acendeu: "
            )
            module, position = parse_module_position(led_raw)
            for relay in relays:
                send(port, f"r{relay}=0")
            time.sleep(SETTLE_S)

            reading = parse_voltage(raw)

            results.append(
                {
                    "step": index,
                    "relays": list(relays),
                    "d25_pin": pin,
                    "expected": expected,
                    "reading_v": reading,
                    "led_module": module,
                    "led_position": position,
                    "led_raw": led_raw.strip() or None,
                    "verdict": classify(reading, expected),
                }
            )

    except (KeyboardInterrupt, EOFError):
        print("\nInterrompido pelo operador.")
    finally:
        try:
            print("estado final:", send(port, "s"))
        except serial.SerialException:
            print(
                "aviso: porta já não responde; confirme que os relés estão desligados"
            )
        port.close()

    print("\n| Passo | Relé(s) | D25 | Esperado | Medido | LED observado | Veredito |")
    print("|-------|---------|-----|----------|--------|---------------|----------|")
    for item in results:
        reading = item["reading_v"]
        shown = "—" if reading is None else f"{reading:.2f} V"
        relays = ", ".join(f"r{r}" for r in item["relays"])
        led = "—"
        if item["led_module"] is not None:
            led = f"mod{item['led_module']}-pos{item['led_position'] or '?'}"
        print(
            f"| {item['step']} | {relays} | {item['d25_pin']} | {item['expected']} | "
            f"{shown} | {led} | {item['verdict']} |"
        )

    args.out.write_text(
        json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"\nResultado gravado em {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
