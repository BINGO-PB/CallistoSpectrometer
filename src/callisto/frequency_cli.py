"""callisto/frequency_cli.py

CLI para carregar a tabela de frequências na EEPROM do receptor e-Callisto.

Uso típico (dry-run — não grava nada)::

    callisto-frequencies --config ~/callisto-run/callisto.cfg

Gravação efetiva (com backup do conteúdo atual)::

    callisto-frequencies --config ~/callisto-run/callisto.cfg \
        --backup /tmp/eeprom_backup.json --write

O comando envia ``FEx,db1,db2,cb,bb`` para cada canal. A porta é aberta com o
backend serial assíncrono do próprio pacote e a aquisição é parada (``S0``)
antes da primeira escrita.

Copyright BINGO Collaboration
Last modified: 2026-11-28
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .application.config_loader import load_config
from .application.frequencies import load_frequency_program
from .application.frequency_uploader import (
    DEFAULT_BAND_BYTES,
    backup_channels,
    build_plan,
    discover_band_bytes,
    identify,
    local_oscillator_mhz,
    parse_band_bytes,
    parse_firmware_version,
    verify_channels,
    write_plan,
)
from .application.verify import SerialBackend


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="callisto-frequencies",
        description="Grava a tabela de frequências na EEPROM do receptor e-Callisto",
    )
    parser.add_argument(
        "-c", "--config", default="callisto.cfg", help="arquivo callisto.cfg"
    )
    parser.add_argument(
        "--frqfile", default=None, help="tabela frq*.cfg (padrão: a do config)"
    )
    parser.add_argument("--port", default=None, help="sobrescreve rxcomport")
    parser.add_argument("--baud", type=int, default=None, help="sobrescreve baudrate")
    parser.add_argument(
        "--lo",
        type=float,
        default=None,
        help="LO interno em MHz (padrão: detectado pela versão do firmware)",
    )
    parser.add_argument(
        "--band-bytes",
        action="append",
        default=[],
        metavar="BANDA=CB,BB",
        help="cb/bb por banda, ex. high=198,4 (repetível)",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="não abre a porta; exige --lo (e usa --band-bytes/defaults)",
    )
    parser.add_argument(
        "--backup", metavar="PATH", default=None, help="salva a EEPROM atual em JSON"
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="grava a tabela (sem esta flag, apenas mostra o plano)",
    )
    parser.add_argument(
        "--verify",
        type=int,
        default=5,
        metavar="N",
        help="relê N canais após gravar (padrão: 5; 0 desativa)",
    )
    parser.add_argument(
        "--report", metavar="PATH", default=None, help="salva o relatório em JSON"
    )
    return parser.parse_args(argv)


def _open_backend() -> SerialBackend:
    from .infrastructure.serial_backend import AsyncSerialBackend
    from .logging_utils import logprintf

    return AsyncSerialBackend(logprintf)


def _print_summary(plans, frq_path: Path, external_lo: float, lo_mhz: float) -> None:
    by_band: dict[str, int] = {}
    for plan in plans:
        by_band[plan.band] = by_band.get(plan.band, 0) + 1
    print(f"\n📄 Tabela : {frq_path}")
    print(f"   canais : {len(plans)} (1..{len(plans)})")
    if external_lo > 0:
        print(f"   LO ext.: {external_lo:.3f} MHz (tuner = |LO - céu|)")
    print(f"   LO int.: {lo_mhz:.2f} MHz")
    print(f"   bandas : {by_band}")
    preview = plans[:3] + plans[-3:] if len(plans) > 6 else plans
    print("\n   amostra:")
    for plan in preview:
        print(
            f"     ch{plan.channel:03d} céu={plan.sky_mhz:9.3f} "
            f"tuner={plan.tuner_mhz:8.3f} [{plan.band}] → {plan.command()}"
        )


def _error(message: str) -> int:
    print(f"❌ {message}", file=sys.stderr)
    return 1


def _save_report(report: dict[str, object], path: str) -> None:
    """Grava o relatório/plano em JSON."""

    report_path = Path(path)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"📝 Relatório salvo em {report_path}")


def main(argv: list[str] | None = None) -> int:
    """Entry point de ``callisto-frequencies``."""

    args = _parse_args(argv)
    config_path = Path(args.config).resolve()
    if not config_path.is_file():
        return _error(f"configuração não encontrada: {config_path}")

    try:
        config = load_config(str(config_path))
    except Exception as exc:
        return _error(f"falha ao ler a configuração: {exc}")

    frq_path = (
        Path(args.frqfile)
        if args.frqfile
        else config_path.parent / (config.frqfile or "frq00005.cfg")
    )
    program = load_frequency_program(str(frq_path))
    if not program.channels:
        return _error(f"tabela de frequências vazia ou ausente: {frq_path}")

    port = args.port or config.rxcomport or config.serialport
    baudrate = int(args.baud or getattr(config, "rxbaudrate", 115200) or 115200)

    band_bytes = dict(DEFAULT_BAND_BYTES)
    try:
        band_bytes.update(parse_band_bytes(args.band_bytes))
    except ValueError as exc:
        return _error(str(exc))

    if args.offline and args.lo is None:
        return _error("--offline exige --lo")

    backend: SerialBackend | None = None
    transcript = ""
    version = None
    if not args.offline:
        if not port:
            return _error("nenhuma porta serial configurada")
        print(f"🔌 Abrindo {port} @ {baudrate} baud ...")
        backend = _open_backend()
        if not backend.start(port, baudrate=baudrate):
            return _error(f"não foi possível abrir {port}")
        try:
            transcript = identify(backend)
            version = parse_firmware_version(transcript)
            firmware = (
                "desconhecida" if version is None else f"V{version[0]}.{version[1]}"
            )
            print(f"   firmware: {firmware}")
            if version is None:
                print(
                    "   ⚠️  versão não detectada; usando LO de firmware <= 1.7",
                    file=sys.stderr,
                )
            if args.lo is None and not args.band_bytes:
                discovered = discover_band_bytes(backend)
                for band, values in discovered.items():
                    band_bytes[band] = values
                print(f"   cb/bb por banda (lido da EEPROM): {band_bytes}")
        except Exception:
            backend.stop()
            raise

    lo_mhz = float(args.lo) if args.lo is not None else local_oscillator_mhz(version)

    try:
        plans = build_plan(
            program.channels,
            program.external_lo_mhz,
            lo_mhz,
            band_bytes,
            low_max=float(config.low_band),
            mid_max=float(config.mid_band),
        )
    except ValueError as exc:
        if backend is not None:
            backend.stop()
        return _error(str(exc))

    _print_summary(plans, frq_path, program.external_lo_mhz, lo_mhz)

    report: dict[str, object] = {
        "config": str(config_path),
        "frqfile": str(frq_path),
        "port": port,
        "baudrate": baudrate,
        "firmware": None if version is None else f"V{version[0]}.{version[1]}",
        "lo_mhz": lo_mhz,
        "external_lo_mhz": program.external_lo_mhz,
        "low_band_max_mhz": float(config.low_band),
        "mid_band_max_mhz": float(config.mid_band),
        "count": len(plans),
        "band_bytes": {k: list(v) for k, v in band_bytes.items()},
        "channels": [plan.as_dict() for plan in plans],
    }

    if not args.write and not args.backup:
        print("\nℹ️  Dry-run: nada foi gravado. Use --write para gravar.")
        if args.report:
            _save_report(report, args.report)
        if backend is not None:
            backend.stop()
        return 0

    exit_code = 0
    try:
        assert backend is not None

        if args.backup:
            backup_path = Path(args.backup)
            print(f"\n💾 Lendo EEPROM atual para backup em {backup_path} ...")
            payload = backup_channels(
                backend,
                range(1, len(plans) + 1),
                backup_path,
                metadata={"port": port, "firmware": report["firmware"]},
                progress=lambda i, total, _info: print(
                    f"\r   {i}/{total} canais lidos", end="", flush=True
                ),
            )
            print()
            ok = sum(1 for e in payload["channels"] if "error" not in e)
            print(f"✅ Backup salvo: {ok}/{len(plans)} canais")

        if args.write:
            print("\n⬆️  Gravando tabela na EEPROM ...")
            results = write_plan(
                backend,
                plans,
                progress=lambda i, total, result: print(
                    f"\r   {i}/{total} canais gravados"
                    f"{'' if result['acknowledged'] else ' (sem ] de ack)'}",
                    end="",
                    flush=True,
                ),
            )
            print()
            failed = [r for r in results if not r["acknowledged"]]
            report["write"] = {
                "total": len(results),
                "failed": [r["channel"] for r in failed],
            }
            if failed:
                print(f"⚠️  {len(failed)} canal(is) sem confirmação do firmware")
                exit_code = 2
            else:
                print(f"✅ {len(results)} canais gravados com confirmação")

            if args.verify > 0:
                print(f"\n🔎 Relendo {args.verify} canais ...")
                checks = verify_channels(backend, plans, sample=args.verify)
                report["verify"] = checks
                for check in checks:
                    status = "✅" if check["matches"] else "❌"
                    print(
                        f"   {status} ch{check['channel']:03d} "
                        f"esperado={check['expected']} lido={check['read']}"
                    )
                if not all(check["matches"] for check in checks):
                    exit_code = 2

            from .application.frequency_uploader import query

            query(backend, "D0\r", 0.4)
    finally:
        if backend is not None:
            backend.stop()

    if args.report:
        _save_report(report, args.report)

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
