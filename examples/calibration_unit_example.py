#!/usr/bin/env python3
"""examples/calibration_unit_example.py

Practical example of driving the CalU (calibration unit) from Python.

The example reuses ``callisto.infrastructure.sync_serial`` on purpose: the boot
delay after opening the port and the bounded reads are exactly the details that
make a hand-written pyserial snippet fail on this hardware.

Usage:
    python examples/calibration_unit_example.py /dev/serial/by-id/usb-...-if00
    python examples/calibration_unit_example.py COM3 9600

Copyright BINGO Collaboration
Last modified: 2026-11-13
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from callisto.calibration_controller import (
    CalibrationController,
    CalibrationSequence,
)
from callisto.infrastructure.sync_serial import SyncSerialTransport


def logger(level: int, msg: str, extra: object | None) -> None:
    """Simple logging function."""
    prefixes = {0: "✗", 1: "ℹ", 2: "→"}
    prefix = prefixes.get(level, "?")
    if extra is None:
        print(f"{prefix} {msg}")
    else:
        try:
            print(f"{prefix} {msg % extra}")
        except (TypeError, ValueError):
            print(f"{prefix} {msg} {extra}")


def example_identification(controller: CalibrationController) -> None:
    """Example: identify the firmware before touching any relay."""
    print("\n=== Identificacao ===\n")

    version = controller.get_version()
    if version is None:
        print("   ✗ sem resposta: porta, baud ou firmware errado")
        return
    print(f"   firmware: {version}")

    help_text = controller.get_help()
    if help_text:
        first_line = help_text.splitlines()[0]
        print(f"   ajuda   : {first_line}")


def example_basic_commands(controller: CalibrationController) -> None:
    """Example: send the source selection and noise source commands."""
    print("\n=== Comandos basicos ===\n")

    print("1. Selecionando antena...")
    if controller.select_antenna():
        print(f"   OK - fonte ativa: {controller.active_source_name}")

    print("\n2. Ligando a fonte de ruido...")
    if controller.enable_noise_source():
        print(f"   OK - ruido: {'ON' if controller.is_noise_enabled() else 'OFF'}")

    print("\n3. Desligando a fonte de ruido...")
    if controller.disable_noise_source():
        print(f"   OK - ruido: {'ON' if controller.is_noise_enabled() else 'OFF'}")


def example_standard_cycle(controller: CalibrationController) -> None:
    """Example: run the Tcold/Thot cycle defined in the specification."""
    print("\n=== Ciclo Tcold/Thot ===\n")
    print("  1. Antena por 3 s (Tcold)")
    print("  2. Fonte de ruido por 3 s (Thot)")
    print("  3. Retorno a antena\n")

    sequence = CalibrationSequence(controller, logger)
    if sequence.run_standard_cycle(cold_sec=3.0, hot_sec=3.0):
        print("\n✓ Ciclo concluido, unidade em observacao")
    else:
        print("\n✗ Ciclo falhou, verifique a unidade")


def main() -> int:
    """Main example entry point."""
    if len(sys.argv) < 2:
        print("Uso: python calibration_unit_example.py <porta_serial> [baudrate]")
        print("Ex.: python calibration_unit_example.py /dev/serial/by-id/usb-...-if00")
        return 1

    port = sys.argv[1]
    baudrate = int(sys.argv[2]) if len(sys.argv) > 2 else 9600

    try:
        transport = SyncSerialTransport(port, baudrate=baudrate, settle=2.0)
        transport.open()
    except Exception as exc:
        print(f"✗ Falha ao abrir {port}: {exc}", file=sys.stderr)
        return 1

    print(f"✓ Conectado a {port} ({baudrate} baud)")

    controller = CalibrationController(
        write_callback=transport.write,
        read_callback=transport.read_char,
        logger=logger,
    )

    try:
        example_identification(controller)
        time.sleep(1)
        example_basic_commands(controller)
        time.sleep(1)
        example_standard_cycle(controller)
        print("\n✓ Exemplos concluidos")
        return 0
    finally:
        # Nunca deixar a fonte de ruido ligada ao encerrar.
        controller.disable_noise_source()
        controller.select_antenna()
        transport.close()
        print("✓ Desconectado")


if __name__ == "__main__":
    sys.exit(main())
