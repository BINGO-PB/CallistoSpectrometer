#!/usr/bin/env python3
"""rescue/noise_diode_test.py

Teste funcional da fonte de ruído da unidade de calibração guiado por
analisador de espectro, com o D25 ligado à CalU e sem fonte externa.

O script percorre os 12 canais do firmware v1.3 (r1..r12 -> D3..D14), liga um
relé por vez, espera a leitura do marcador do analisador, desliga e registra
tudo em JSON + Markdown. Depois abre um console para explorar combinações
(intertravamento + roteamento) sem perder o registro.

Uso:
    python3 rescue/noise_diode_test.py --freq 400
    python3 rescue/noise_diode_test.py --freq 400 --console
    python3 rescue/noise_diode_test.py --plan
    python3 rescue/noise_diode_test.py --dry-run --yes --out /tmp/ensaio.json

Copyright (c) 2026 BINGO Collaboration
Last modified: 2026-11-04
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import serial

BAUD_RATE = 9600
RELAY_COUNT = 12
READ_TIMEOUT_S = 0.5
DEFAULT_SETTLE_S = 2.0

DEFAULT_PORT = "/dev/serial/by-id/usb-Arduino_Srl_Arduino_Uno_55338343539351E0F110-if00"

# Posição física de cada canal, confirmada em 2026-10-28 (pin_mapping_confirmed.md).
RELAY_LABELS = [
    f"mod{(relay - 1) // 4 + 1}-pos{(relay - 1) % 4 + 1}"
    for relay in range(1, RELAY_COUNT + 1)
]

SAFETY_CHECKLIST = """
Antes de continuar, confirme:
  [ ] D25 ligado entre o controlador e a CalU; cargas originais; nada solto.
  [ ] CalU alimentada pela fonte própria, com limite de corrente.
  [ ] Saída de RF da CalU medida em DC (use DC block se houver tensão).
  [ ] Analisador protegido (atenuação/DC block) e na mesma terra da CalU.
  [ ] Frequência do marcador escolhida e span/RBW já configurados.
"""

EXPECTED_DELTAS = (
    "Interpretação esperada:\n"
    "  Δ ≈ +6,2 dB  -> diodo warm (ENR 5 dB)\n"
    "  Δ ≈ +15,2 dB -> diodo hot (ENR 15 dB)\n"
    "  Δ ≈ 0 dB     -> canal não alimenta ou não roteia a fonte de ruído\n"
    "  A fonte só aparece com o par de intertravamento E o relé de roteamento fechados."
)


class DryRunPort:
    """Porta serial falsa para ensaiar o roteiro sem hardware."""

    in_waiting = 0

    def write(self, data: bytes) -> int:
        """Aceita qualquer comando sem transmitir."""
        return len(data)

    def read(self, size: int = 1) -> bytes:
        """Responde como o firmware, para exercitar o parser."""
        return b"OK dry-run\r\n"

    def reset_input_buffer(self) -> None:
        """Não há buffer real para limpar."""

    def close(self) -> None:
        """Não há porta real para fechar."""


def utc_timestamp() -> str:
    """Devolve o instante atual em UTC no formato AAAAMMDDTHHMMSSZ."""
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def format_freq(freq_mhz: float) -> str:
    """Formata a frequência sem zeros à direita (400.0 -> "400")."""
    return f"{freq_mhz:g}"


def parse_readings(raw: str, default_mhz: float) -> dict[str, float]:
    """Interpreta as leituras do marcador digitadas pelo operador.

    Aceita um número simples (usa a frequência padrão) ou pares ``freq=dBm``
    separados por ponto e vírgula ou espaço, com vírgula decimal.
    Exemplos: ``"-95,2"`` e ``"200=-98,1; 400=-95,2"``.
    """
    readings: dict[str, float] = {}
    for token in re.split(r"[;\s]+", raw.strip()):
        if not token:
            continue
        if "=" in token:
            freq_text, value_text = token.split("=", 1)
            freq = float(freq_text.replace(",", "."))
            value = float(value_text.replace(",", "."))
        else:
            freq = default_mhz
            value = float(token.replace(",", "."))
        readings[format_freq(freq)] = value
    return readings


def ask_measurement(default_mhz: float) -> tuple[dict[str, float], str]:
    """Coleta as leituras do marcador e uma observação; ENTER pula o passo."""
    while True:
        raw = input(
            f"  dBm @ {default_mhz:g} MHz (ex.: -95,2 ou 200=-98,1; ENTER pula): "
        )
        try:
            readings = parse_readings(raw, default_mhz)
            break
        except ValueError:
            print("  não entendi; use número ou freq=dBm separados por ';'.")
    note = ""
    if readings:
        note = input("  observação (ENTER para nada): ").strip()
    return readings, note


def ask_yes_no(prompt: str) -> bool:
    """Lê uma confirmação sim/não, com 'não' como padrão."""
    return input(prompt).strip().lower() in {"s", "sim", "y", "yes"}


def send_command(port: serial.Serial, command: str, transcript: list[str]) -> str:
    """Envia um comando terminado em CR e devolve a primeira linha de resposta."""
    port.reset_input_buffer()
    port.write(command.encode("ascii") + b"\r")
    time.sleep(0.2)
    deadline = time.monotonic() + READ_TIMEOUT_S
    data = bytearray()
    while time.monotonic() < deadline:
        chunk = port.read(port.in_waiting or 1)
        if chunk:
            data.extend(chunk)
            if data.endswith(b"\r\n"):
                break
    response = data.decode("ascii", "replace").strip()
    transcript.append(f"> {command!r} -> {response!r}")
    return response


def current_state_text(state: set[int]) -> str:
    """Resume os canais ligados no momento, para o prompt do console."""
    return ", ".join(f"r{relay}" for relay in sorted(state)) or "todos off"


def run_console(
    port: serial.Serial,
    default_mhz: float,
    settle_s: float,
    transcript: list[str],
    record: Callable[[str, list[int], dict[str, float], str], None],
) -> None:
    """Console mínimo: liga/desliga relés e registra leituras sob demanda."""
    state: set[int] = set()
    print(
        "\nConsole de combinações — comandos:\n"
        "  rN=1 / rN=0   liga/desliga o canal N (1..12)\n"
        "  s             desliga todos\n"
        "  m             registra uma leitura do analisador\n"
        "  q             encerra (todos desligam ao sair)\n"
    )
    while True:
        try:
            command = input(f"relé [{current_state_text(state)}]> ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            break
        if command in {"q", "quit", "sair"}:
            break
        if command in {"m", "medir"}:
            readings, note = ask_measurement(default_mhz)
            record("console", sorted(state), readings, note)
            continue
        if command == "s":
            send_command(port, "s", transcript)
            state.clear()
            continue
        match = re.fullmatch(r"r(1[0-2]|[1-9])=(0|1)", command)
        if not match:
            print("  comando não reconhecido; use rN=0, rN=1, s, m ou q.")
            continue
        relay = int(match.group(1))
        on = match.group(2) == "1"
        send_command(port, f"r{relay}={'1' if on else '0'}", transcript)
        if on:
            state.add(relay)
        else:
            state.discard(relay)
        time.sleep(settle_s)


def default_output_path(dry_run: bool) -> Path:
    """Escolhe onde gravar o resultado; ensaio seco não vai para evidence/."""
    if dry_run:
        return Path("noise_diode_test_dry_run.json")
    return Path("rescue/evidence") / utc_timestamp() / "noise_diode_test.json"


def build_markdown(
    entries: list[dict[str, object]],
    frequency_mhz: float,
    port_name: str,
    serial_log_name: str,
) -> str:
    """Monta o relatório Markdown com a tabela de leituras e os deltas."""
    baseline: dict[str, float] = {}
    if entries and entries[0]["label"] == "baseline":
        baseline = entries[0]["readings_dbm"]  # type: ignore[assignment]

    lines = [
        "# Teste da fonte de ruído com analisador de espectro",
        "",
        f"- Data (UTC): {utc_timestamp()}",
        f"- Porta: `{port_name}`",
        f"- Frequência padrão: {frequency_mhz:g} MHz",
        "- Firmware: v1.3 (12 canais, D3..D14, ativo em alto)",
        "",
        "| # | Rótulo | Relés ligados | Freq (MHz) | Leitura (dBm) | "
        "Δ vs baseline (dB) | Observação |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for index, entry in enumerate(entries, start=1):
        readings: dict[str, float] = entry["readings_dbm"]  # type: ignore[assignment]
        relays = ", ".join(f"r{relay}" for relay in entry["relays_on"]) or "—"
        if not readings:
            lines.append(
                f"| {index} | {entry['label']} | {relays} | — | — | — | "
                f"{entry['note'] or '—'} |"
            )
            continue
        for freq in sorted(readings, key=float):
            value = readings[freq]
            delta = "—"
            if freq in baseline:
                delta = f"{value - baseline[freq]:+.1f}"
            lines.append(
                f"| {index} | {entry['label']} | {relays} | {freq} | "
                f"{value:.1f} | {delta} | {entry['note'] or '—'} |"
            )

    lines += [
        "",
        "## Interpretação esperada",
        "",
        "- Δ ≈ +6,2 dB → diodo warm (ENR 5 dB) visto na saída.",
        "- Δ ≈ +15,2 dB → diodo hot (ENR 15 dB).",
        "- Δ ≈ 0 dB → o canal não alimenta nem roteia a fonte de ruído.",
        "- A fonte só aparece com o par de intertravamento **e** o relé de "
        "roteamento fechados ao mesmo tempo.",
        "",
        f"- Transcrito serial: `{serial_log_name}`",
    ]
    return "\n".join(lines) + "\n"


def write_outputs(
    json_path: Path,
    entries: list[dict[str, object]],
    frequency_mhz: float,
    port_name: str,
    transcript: list[str],
) -> None:
    """Grava JSON, Markdown e transcrito serial ao lado do caminho informado."""
    json_path.parent.mkdir(parents=True, exist_ok=True)
    log_path = json_path.with_name(f"{json_path.stem}_serial.log")
    json_path.write_text(
        json.dumps(
            {
                "port": port_name,
                "frequency_mhz": frequency_mhz,
                "generated_utc": utc_timestamp(),
                "entries": entries,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    markdown = build_markdown(entries, frequency_mhz, port_name, log_path.name)
    json_path.with_suffix(".md").write_text(markdown, encoding="utf-8")
    log_path.write_text("\n".join(transcript) + "\n", encoding="utf-8")


def print_summary(entries: list[dict[str, object]]) -> None:
    """Imprime a tabela de leituras no terminal, com os deltas."""
    baseline: dict[str, float] = {}
    if entries and entries[0]["label"] == "baseline":
        baseline = entries[0]["readings_dbm"]  # type: ignore[assignment]

    print("\n| # | Rótulo | Relés | Freq | dBm | Δ baseline | Observação |")
    print("|---|--------|-------|------|-----|------------|------------|")
    for index, entry in enumerate(entries, start=1):
        readings: dict[str, float] = entry["readings_dbm"]  # type: ignore[assignment]
        relays = ", ".join(f"r{relay}" for relay in entry["relays_on"]) or "—"
        if not readings:
            print(
                f"| {index} | {entry['label']} | {relays} | — | — | — | "
                f"{entry['note'] or '—'} |"
            )
            continue
        for freq in sorted(readings, key=float):
            value = readings[freq]
            delta = "—" if freq not in baseline else f"{value - baseline[freq]:+.1f}"
            print(
                f"| {index} | {entry['label']} | {relays} | {freq} MHz | "
                f"{value:.1f} | {delta} | {entry['note'] or '—'} |"
            )


def print_plan() -> None:
    """Descreve o roteiro sem abrir a porta serial."""
    print("Roteiro do teste da fonte de ruído")
    print("1. Baseline: todos os relés desligados; anotar o marcador do SA.")
    print("2. Para r1..r12: ligar, esperar, anotar, desligar.")
    print("3. Console: testar combinações (intertravamento + roteamento).")
    print("\nCanais (firmware v1.3):")
    for relay in range(1, RELAY_COUNT + 1):
        print(f"  r{relay:<2} -> {RELAY_LABELS[relay - 1]}")
    print("\nExploração sugerida no console:")
    print("  - testar pares candidatos a intertravamento (r1+r2, r3+r4, r5+r6, ...)")
    print("  - com o par fechado, percorrer os demais canais um a um")
    print("  - procurar degrau de ~+6 dB (warm) ou ~+15 dB (hot)")
    print("\n" + EXPECTED_DELTAS)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Teste da fonte de ruído da CalU com analisador de espectro"
    )
    parser.add_argument("--port", default=DEFAULT_PORT, help="porta serial do CuC")
    parser.add_argument(
        "--freq", type=float, default=400.0, help="frequência do marcador em MHz"
    )
    parser.add_argument(
        "--settle",
        type=float,
        default=DEFAULT_SETTLE_S,
        help="espera após acionar o relé, em segundos",
    )
    parser.add_argument(
        "--console",
        action="store_true",
        help="pula a varredura e vai direto ao console de combinações",
    )
    parser.add_argument("--out", type=Path, default=None, help="caminho do JSON")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="ensaia o roteiro sem hardware (porta falsa)",
    )
    parser.add_argument(
        "--yes", action="store_true", help="pula a confirmação do checklist"
    )
    parser.add_argument(
        "--plan", action="store_true", help="mostra o roteiro e encerra"
    )
    args = parser.parse_args()

    if args.plan:
        print_plan()
        return 0

    if not args.yes:
        print(SAFETY_CHECKLIST)
        answer = input("Digite ok para começar: ").strip().lower()
        if answer not in {"ok", "sim", "s", "y", "yes"}:
            print("Abortado sem acionar relés.")
            return 2

    dry_run = args.dry_run
    port_name = "dry-run" if dry_run else args.port
    out_path = args.out or default_output_path(dry_run)
    entries: list[dict[str, object]] = []
    transcript: list[str] = []

    def record(
        label: str,
        relays_on: list[int],
        readings: dict[str, float],
        note: str,
    ) -> None:
        """Guarda uma medição com o estado de relés correspondente."""
        entries.append(
            {
                "timestamp_utc": utc_timestamp(),
                "label": label,
                "relays_on": relays_on,
                "readings_dbm": readings,
                "note": note or None,
            }
        )

    if dry_run:
        port: serial.Serial = DryRunPort()  # type: ignore[assignment]
    else:
        try:
            port = serial.Serial(args.port, BAUD_RATE, timeout=0.3, write_timeout=1.0)
        except serial.SerialException as exc:
            print(f"Não foi possível abrir {args.port}: {exc}")
            print("Verifique o cabo, a porta e se outro programa a usa.")
            return 1

    try:
        if not dry_run:
            time.sleep(1.5)  # reset por DTR + boot do optiboot
        port.reset_input_buffer()
        version = send_command(port, "v", transcript)
        print(f"firmware: {version}")
        if not dry_run and "CuC relay controller" not in version:
            print("Firmware inesperado; nenhum relé será acionado.")
            return 1
        print("init:", send_command(port, "s", transcript))

        if not args.console:
            print("\n[baseline] todos os relés desligados")
            readings, note = ask_measurement(args.freq)
            record("baseline", [], readings, note)

            for relay in range(1, RELAY_COUNT + 1):
                print(f"\n[{relay}/{RELAY_COUNT}] r{relay} = {RELAY_LABELS[relay - 1]}")
                send_command(port, f"r{relay}=1", transcript)
                time.sleep(args.settle)
                readings, note = ask_measurement(args.freq)
                record(f"single r{relay}", [relay], readings, note)
                send_command(port, f"r{relay}=0", transcript)
                time.sleep(args.settle)

            print("\nVarredura concluída.")
            if not ask_yes_no("Entrar no console para testar combinações? [s/N]: "):
                return 0

        run_console(port, args.freq, args.settle, transcript, record)
        return 0

    except (KeyboardInterrupt, EOFError):
        print("\nInterrompido pelo operador.")
        return 130

    finally:
        try:
            send_command(port, "s", transcript)
            print("estado final: todos os relés desligados")
        except Exception:
            print("aviso: não foi possível desligar os relés; corte a alimentação.")
        port.close()
        if entries:
            write_outputs(out_path, entries, args.freq, port_name, transcript)
            print_summary(entries)
            print(f"\nresultado: {out_path}")
            print(f"relatório: {out_path.with_suffix('.md')}")


if __name__ == "__main__":
    sys.exit(main())
