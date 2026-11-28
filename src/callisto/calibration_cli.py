"""callisto/calibration_cli.py

Interactive command line for the calibration unit (CalU) D25 interface.

This tool talks directly to the controller board running ``CtrlRelais_V1.ino``
(9600 8N1, commands ``ant``/``cal``/``hot``/``warm``/``ns-on``/``ns-off``)
without the daemon, so it is the first thing to run when the hardware has to be
verified on the bench.

Differences from a plain pyserial shell:

- the port is opened with the boot delay required by the USB reset, otherwise
  the first command is swallowed by the bootloader;
- on exit the unit is returned to observation (noise source off, antenna
  selected) unless ``--no-safe-state`` is given;
- ``--list`` shows the persistent ``/dev/serial/by-id`` names, which is the
  only path that survives a replug.

Usage:
    python -m callisto.calibration_cli --list
    python -m callisto.calibration_cli /dev/serial/by-id/usb-...-if00
    python -m callisto.calibration_cli COM3 --baudrate 9600

Copyright BINGO Collaboration
Last modified: 2026-11-13
"""

from __future__ import annotations

import argparse
import sys

from .calibration_controller import CalibrationController, CalibrationSequence
from .infrastructure.sync_serial import (
    SerialPortError,
    SyncSerialTransport,
    list_serial_ports,
)

HELP_TEXT = """Comandos locais:
  ant           seleciona antena (referencia fria)
  cal           injeta sinal de calibracao
  hot           carga quente (Texcess)
  warm          carga morna (Texcess-6dB)
  ns-on         liga a fonte de ruido
  ns-off        desliga a fonte de ruido
  status        mostra o estado rastreado pelo software
  version       consulta a versao do firmware (-v)
  firmware-help lista os comandos conhecidos pelo firmware (-h)
  cycle         executa o ciclo Tcold/Thot padrao
  raw <texto>   envia o texto cru para a placa
  help          esta ajuda
  quit          sai (devolve a unidade ao modo observacao)"""


def _logger(level: int, msg: str, extra: object | None) -> None:
    """Print a log line the same way the rest of the CalU tooling does."""
    prefix = {0: "✗", 1: "ℹ", 2: "→"}.get(level, "?")
    if extra is None:
        print(f"{prefix} {msg}")
        return
    try:
        print(f"{prefix} {msg % extra}")
    except (TypeError, ValueError):
        print(f"{prefix} {msg} {extra}")


def _print_ports(ports: list[dict[str, str]]) -> None:
    """Render the port inventory, preferring the stable by-id path."""
    if not ports:
        print("Nenhuma porta serial encontrada.")
        print("Verifique o cabo USB e o driver (dialout/udev).")
        return
    print("Portas seriais:")
    for port in ports:
        stable = port["by_id"] or "(sem by-id)"
        print(f"  {port['device']:<20} {stable}")
        print(f"      {port['description']}  [{port['hwid']}]")


def _safe_state(controller: CalibrationController) -> None:
    """Leave the unit in observation: noise source off and antenna selected."""
    controller.disable_noise_source()
    controller.select_antenna()
    _logger(1, "Unidade devolvida ao modo observacao", None)


def _print_status(controller: CalibrationController) -> None:
    """Print the state tracked in software (the firmware reports none)."""
    print(f"  fonte ativa : {controller.active_source_name}")
    print(f"  fonte ruido : {'ON' if controller.is_noise_enabled() else 'OFF'}")
    print("  (estado rastreado no host; o firmware nao responde a comandos de rele)")


def _run_cycle(
    controller: CalibrationController, cold_sec: float, hot_sec: float
) -> None:
    """Execute the standard Tcold/Thot cycle and report the outcome."""
    _logger(
        1,
        f"Ciclo: {cold_sec:.1f} s de antena (Tcold) e {hot_sec:.1f} s de ruido (Thot)",
        None,
    )
    sequence = CalibrationSequence(controller, _logger)
    if sequence.run_standard_cycle(cold_sec=cold_sec, hot_sec=hot_sec):
        print("✓ Ciclo concluido")
    else:
        print("✗ Ciclo interrompido; verifique a unidade")


def _dispatch(
    linear: str,
    controller: CalibrationController,
    cold_sec: float,
    hot_sec: float,
) -> bool:
    """Run one interactive command; return False when the loop must stop."""
    if linear in ("quit", "exit", "q"):
        return False
    if linear == "help":
        print("\n" + HELP_TEXT + "\n")
        return True
    if linear == "status":
        _print_status(controller)
        return True
    if linear == "version":
        version = controller.get_version()
        print(f"  {version}" if version else "✗ sem resposta a -v")
        return True
    if linear == "firmware-help":
        text = controller.get_help()
        print(text if text else "✗ sem resposta a -h")
        return True
    if linear == "cycle":
        _run_cycle(controller, cold_sec, hot_sec)
        return True
    if linear.startswith("raw "):
        controller.send_raw(linear[4:].strip())
        return True

    actions = {
        "ant": controller.select_antenna,
        "cal": controller.inject_calibration,
        "hot": controller.inject_hot_load,
        "warm": controller.inject_warm_load,
        "ns-on": controller.enable_noise_source,
        "ns-off": controller.disable_noise_source,
    }
    action = actions.get(linear)
    if action is None:
        print(f"? comando desconhecido: {linear}")
        return True
    if not action():
        print("✗ falha ao enviar o comando")
    return True


def _interactive(
    controller: CalibrationController,
    cold_sec: float,
    hot_sec: float,
) -> None:
    """Read commands from the terminal until EOF, quit or Ctrl+C."""
    while True:
        try:
            entry = input("> ").strip()
        except EOFError:
            break
        except KeyboardInterrupt:
            print()
            break
        if not entry:
            continue
        if not _dispatch(entry.lower(), controller, cold_sec, hot_sec):
            break


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse the command line arguments."""
    parser = argparse.ArgumentParser(
        description="CLI da unidade de calibracao (CalU) via cabo D25",
    )
    parser.add_argument(
        "port",
        nargs="?",
        help="porta serial (prefira /dev/serial/by-id/...); omitida lista as portas",
    )
    parser.add_argument(
        "--baudrate", type=int, default=9600, help="baudrate (padrao: 9600)"
    )
    parser.add_argument(
        "--settle",
        type=float,
        default=2.0,
        help="espera apos abrir a porta, em segundos (reset por DTR; padrao: 2.0)",
    )
    parser.add_argument(
        "--list", action="store_true", help="apenas listar as portas e sair"
    )
    parser.add_argument(
        "--all-ports",
        action="store_true",
        help="incluir UARTs da placa-mae na listagem",
    )
    parser.add_argument(
        "--no-safe-state",
        action="store_true",
        help="nao devolver a unidade ao modo observacao ao sair",
    )
    parser.add_argument(
        "--cold-second", type=float, default=10.0, help="duracao de Tcold no ciclo"
    )
    parser.add_argument(
        "--hot-second", type=float, default=10.0, help="duracao de Thot no ciclo"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Entry point for ``python -m callisto.calibration_cli``."""
    args = _parse_args(argv)

    if args.list or not args.port:
        _print_ports(list_serial_ports(include_all=args.all_ports))
        return 0 if args.list else 2

    transport = SyncSerialTransport(
        args.port, baudrate=args.baudrate, settle=args.settle
    )
    try:
        transport.open()
    except SerialPortError as exc:
        print(f"✗ {exc}", file=sys.stderr)
        print(
            "  Se a porta estiver em uso, pare o daemon antes de abrir.",
            file=sys.stderr,
        )
        return 1

    controller = CalibrationController(
        write_callback=transport.write,
        read_callback=transport.read_char,
        logger=_logger,
    )
    print(f"✓ {args.port} aberto em {args.baudrate} baud")
    print("  Digite 'help' para a lista de comandos, 'quit' para sair.\n")

    try:
        version = controller.get_version()
        if version:
            print(f"  firmware: {version}\n")
        else:
            print("  ✗ sem resposta a -v: porta, baud ou firmware errado.")
            print("    Rode 'rescue/calu_restore.py identify' para diagnosticar.\n")
        _interactive(controller, args.cold_second, args.hot_second)
    finally:
        if not args.no_safe_state:
            _safe_state(controller)
        transport.close()
        print("✓ porta fechada")
    return 0


if __name__ == "__main__":
    sys.exit(main())
