"""rescue/diagnose_readonly.py

Inventário e diagnóstico somente leitura das portas seriais do Callisto e do
controlador da unidade de calibração. Coleta fatos de ambiente, USB e TTY e
grava um relatório padronizado (Markdown + JSON) em ``rescue/evidence/<data>/``.

Por padrão o script NÃO abre nenhuma porta serial. A captura passiva de banner é
opcional (``--passive-read``) e, por acionar DTR/RTS, pode resetar a placa; por
isso nunca é o comportamento padrão.

Uso:
    python3 rescue/diagnose_readonly.py
    python3 rescue/diagnose_readonly.py --passive-read /dev/serial/by-id/<id> --baud 9600

Copyright BINGO Collaboration
Last modified: 2026-10-09
"""

from __future__ import annotations

import argparse
import datetime
import getpass
import grp
import json
import os
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any

TIMEOUT_S: int = 10

# VID usados apenas como pista para o operador, nunca como prova de identidade.
VENDOR_HINTS: dict[str, str] = {
    "2341": "Arduino",
    "2a03": "Arduino (org)",
    "1a86": "QinHeng CH340/CH341 (USB-serial)",
    "0403": "FTDI (USB-serial)",
    "10c4": "Silicon Labs CP210x (USB-serial)",
    "067b": "Prolific PL2303 (USB-serial)",
    "16c0": "Van Ooijen/Teensy (AVR CDC)",
    "03eb": "Atmel",
    "0483": "STMicroelectronics",
}


# ---------------------------------------------------------------------------
# Helpers de baixo nível
# ---------------------------------------------------------------------------
def _run(cmd: list[str]) -> dict[str, Any]:
    """Executa um comando sem shell e devolve código de saída e texto combinado."""

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            check=False,
        )
    except FileNotFoundError:
        return {"cmd": cmd, "rc": 127, "out": f"[não encontrado: {cmd[0]}]"}
    except subprocess.TimeoutExpired:
        return {"cmd": cmd, "rc": 124, "out": f"[timeout após {TIMEOUT_S}s]"}

    out = (proc.stdout or "") + (proc.stderr or "")
    return {"cmd": cmd, "rc": proc.returncode, "out": out.strip()}


def _read_text(path: Path) -> str:
    """Lê um arquivo de texto tolerando ausência ou permissão negada."""

    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError as exc:
        return f"[ilegível: {exc}]"


def _group_names(ids: list[int]) -> list[str]:
    """Traduz GIDs para nomes de grupo, ignorando os desconhecidos."""

    names: list[str] = []
    for gid in ids:
        try:
            names.append(grp.getgrgid(gid).gr_name)
        except KeyError:
            names.append(str(gid))
    return sorted(names)


def _udev_props(device: Path) -> dict[str, str]:
    """Extrai propriedades relevantes do udev para um dispositivo."""

    res = _run(["udevadm", "info", "-q", "property", "-n", str(device)])
    props: dict[str, str] = {}
    if res["rc"] != 0:
        return props
    wanted = {
        "ID_VENDOR_ID",
        "ID_MODEL_ID",
        "ID_MODEL",
        "ID_VENDOR",
        "ID_SERIAL",
        "ID_SERIAL_SHORT",
        "ID_PATH",
        "DEVPATH",
        "ID_USB_DRIVER",
        "ID_MM_CANDIDATE",
    }
    for line in res["out"].splitlines():
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        if key in wanted:
            props[key] = value
    return props


# ---------------------------------------------------------------------------
# Coleta
# ---------------------------------------------------------------------------
def collect_environment() -> dict[str, Any]:
    """Reúne dados de ambiente, usuário e permissões."""

    os_release: dict[str, str] = {}
    raw = _read_text(Path("/etc/os-release"))
    for line in raw.splitlines():
        if "=" in line:
            key, _, value = line.partition("=")
            os_release[key] = value.strip().strip('"')

    ids = os.getgroups()
    return {
        "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(
            timespec="seconds"
        ),
        "hostname": platform.node(),
        "kernel": platform.release(),
        "architecture": platform.machine(),
        "distro": os_release.get("PRETTY_NAME", "desconhecida"),
        "distro_id": os_release.get("ID", ""),
        "user": getpass.getuser(),
        "uid": os.getuid(),
        "groups": _group_names(ids),
        "python": sys.version.split()[0],
    }


def _device_paths(patterns: tuple[str, ...]) -> list[str]:
    """Lista dispositivos que casam com os padrões, sem abrir nenhum deles."""

    found: set[str] = set()
    for pattern in patterns:
        for path in Path("/").glob(pattern.lstrip("/")):
            found.add(str(path))
    return sorted(found)


def collect_ttys() -> dict[str, Any]:
    """Enumera portas seriais, separando USB-serial de UARTs legadas.

    Adaptadores USB (``ttyUSB*``/``ttyACM*``) recebem identidade completa.
    UARTs on-board/legadas (``ttyS*``) são listadas apenas como contagem, pois
    costumam existir sem nada conectado e poluiriam a tabela.
    """

    usb_paths = _device_paths(("/dev/ttyUSB*", "/dev/ttyACM*"))
    legacy_paths = _device_paths(("/dev/ttyS*",))

    devices: list[dict[str, Any]] = []
    for dev in usb_paths:
        path = Path(dev)
        props = _udev_props(path)
        vid = props.get("ID_VENDOR_ID", "")
        hint = VENDOR_HINTS.get(vid, "")
        entry: dict[str, Any] = {
            "device": dev,
            "kind": "usb-serial",
            "vendor_id": vid,
            "model_id": props.get("ID_MODEL_ID", ""),
            "model": props.get("ID_MODEL", ""),
            "serial": props.get("ID_SERIAL_SHORT", ""),
            "usb_driver": props.get("ID_USB_DRIVER", ""),
            "id_path": props.get("ID_PATH", ""),
            "vendor_hint": hint,
            "by_id": [],
            "by_path": [],
        }
        devices.append(entry)

    def _link_map(directory: str) -> dict[str, list[str]]:
        mapping: dict[str, list[str]] = {}
        base = Path(directory)
        if not base.is_dir():
            return mapping
        for link in sorted(base.iterdir()):
            try:
                target = str(link.resolve())
            except OSError:
                continue
            mapping.setdefault(target, []).append(str(link))
        return mapping

    by_id = _link_map("/dev/serial/by-id")
    by_path = _link_map("/dev/serial/by-path")
    for entry in devices:
        real = entry["device"]
        entry["by_id"] = by_id.get(real, [])
        entry["by_path"] = by_path.get(real, [])

    return {
        "usb_serial": devices,
        "legacy_uart": legacy_paths,
        "count_usb": len(devices),
        "count_legacy": len(legacy_paths),
        "by_id_dir": sorted(str(p) for p in Path("/dev/serial/by-id").glob("*"))
        if Path("/dev/serial/by-id").is_dir()
        else [],
        "by_path_dir": sorted(str(p) for p in Path("/dev/serial/by-path").glob("*"))
        if Path("/dev/serial/by-path").is_dir()
        else [],
    }


def collect_usb() -> dict[str, Any]:
    """Coleta a árvore USB visível (lsusb), se disponível."""

    return _run(["lsusb"])


def collect_kernel_log() -> dict[str, Any]:
    """Tenta ler o log do kernel, primeiro via journalctl e depois via dmesg."""

    journal = _run(["journalctl", "-k", "-b", "-n", "200", "--no-pager"])
    if journal["rc"] == 0 and journal["out"]:
        return {"source": "journalctl", "out": journal["out"]}
    dmesg = _run(["dmesg"])
    if dmesg["rc"] == 0 and dmesg["out"]:
        return {"source": "dmesg", "out": dmesg["out"][-8000:]}
    return {
        "source": "indisponível",
        "out": "Sem acesso ao log do kernel (verifique permissões/journald).",
    }


def collect_service() -> dict[str, Any]:
    """Verifica o estado do daemon Callisto (usuário e sistema) sem alterá-lo."""

    result: dict[str, Any] = {}
    for scope, cmd in (
        ("user", ["systemctl", "--user", "is-active", "callisto"]),
        ("system", ["systemctl", "is-active", "callisto"]),
        ("process", ["pgrep", "-a", "-f", "callisto"]),
    ):
        result[scope] = _run(cmd)
    return result


def collect_tools() -> dict[str, Any]:
    """Registra versões das ferramentas relevantes."""

    tools = {
        "avrdude": ["avrdude", "-v"],
        "arduino-cli": ["arduino-cli", "version"],
        "python3": ["python3", "--version"],
        "lsusb": ["lsusb", "--version"],
        "udevadm": ["udevadm", "--version"],
    }
    out: dict[str, Any] = {}
    for name, cmd in tools.items():
        res = _run(cmd)
        first = res["out"].splitlines()[0] if res["out"] else ""
        out[name] = {"rc": res["rc"], "line": first}
    return out


def passive_read(port: str, baud: int, seconds: float) -> dict[str, Any]:
    """Captura um banner da porta sem enviar nada (opcional, pode resetar a placa)."""

    note = (
        "Abrir a porta pode acionar DTR/RTS e resetar a placa; "
        "nenhum comando foi enviado."
    )
    try:
        import serial  # type: ignore
    except ImportError:
        return {
            "port": port,
            "baud": baud,
            "seconds": seconds,
            "note": note,
            "error": "pyserial não instalado (pip install pyserial)",
            "data": "",
        }

    try:
        with serial.Serial(
            port,
            baudrate=baud,
            timeout=0.2,
            dsrdtr=False,
            rtscts=False,
        ) as ser:
            ser.dtr = False
            ser.rts = False
            import time

            deadline = time.time() + max(0.5, float(seconds))
            chunks: list[bytes] = []
            while time.time() < deadline:
                chunk = ser.read(256)
                if chunk:
                    chunks.append(chunk)
    except Exception as exc:  # pragma: no cover - depende do hardware
        return {
            "port": port,
            "baud": baud,
            "seconds": seconds,
            "note": note,
            "error": str(exc),
            "data": "",
        }

    data = b"".join(chunks)
    return {
        "port": port,
        "baud": baud,
        "seconds": seconds,
        "note": note,
        "error": "",
        "data": data.decode("ascii", errors="replace"),
    }


# ---------------------------------------------------------------------------
# Renderização
# ---------------------------------------------------------------------------
def render_markdown(report: dict[str, Any]) -> str:
    """Monta o relatório legível a partir do dicionário coletado."""

    env = report["environment"]
    ttys = report["ttys"]
    lines: list[str] = []
    add = lines.append

    add("# Relatório de diagnóstico (somente leitura)")
    add("")
    add(f"Gerado em: {env['timestamp_utc']}")
    add("")
    add("## Ambiente")
    add("")
    add(
        f"- Host: `{env['hostname']}`  Kernel: `{env['kernel']}`  Arch: `{env['architecture']}`"
    )
    add(f"- Distribuição: `{env['distro']}`")
    add(f"- Usuário: `{env['user']}` (uid {env['uid']})  Python: {env['python']}")
    add(f"- Grupos: {', '.join(env['groups'])}")
    add("")

    add("## Dispositivos seriais (USB)")
    add("")
    add(f"Adaptadores USB-serial encontrados: **{ttys['count_usb']}**")
    add("")
    if ttys["count_usb"] == 0:
        add("> Nenhum adaptador USB-serial encontrado. Verifique conexão física,")
        add("> alimentação e cabos antes de concluir.")
        add("")
    else:
        add("| Dispositivo | VID:PID | Pista | Serial | Caminho físico |")
        add("|-------------|---------|-------|--------|----------------|")
        for dev in ttys["usb_serial"]:
            vid_pid = (
                f"{dev['vendor_id']}:{dev['model_id']}" if dev["vendor_id"] else "—"
            )
            add(
                f"| `{dev['device']}` | `{vid_pid}` | {dev['vendor_hint'] or '—'} "
                f"| `{dev['serial'] or '—'}` | `{dev['id_path'] or '—'}` |"
            )
        add("")
        add("### Nomes persistentes (não fixar /dev/ttyUSB0)")
        add("")
        for dev in ttys["usb_serial"]:
            add(f"- `{dev['device']}`")
            add(f"  - by-id: {', '.join(f'`{p}`' for p in dev['by_id']) or '—'}")
            add(f"  - by-path: {', '.join(f'`{p}`' for p in dev['by_path']) or '—'}")
        add("")

    add(
        f"UARTs on-board/legadas (`/dev/ttyS*`): {ttys['count_legacy']} "
        "(geralmente não conectadas; listadas apenas como contagem)."
    )
    add("")

    add("## Estado do serviço Callisto")
    add("")
    svc = report["service"]
    add(f"- systemd --user is-active: `{svc['user']['out'] or 'n/a'}`")
    add(f"- systemd (sistema) is-active: `{svc['system']['out'] or 'n/a'}`")
    add(f"- processo: `{svc['process']['out'] or 'não encontrado'}`")
    add("")
    add("> Antes de abrir qualquer porta, pare o daemon de forma controlada.")
    add("")

    add("## Ferramentas")
    add("")
    add("| Ferramenta | Versão detectada |")
    add("|------------|------------------|")
    for name, info in report["tools"].items():
        shown = info["line"] if info["line"] else f"(rc={info['rc']})"
        add(f"| {name} | {shown} |")
    add("")

    if "passive_read" in report:
        add("## Sondagem passiva")
        add("")
        pr = report["passive_read"]
        add(f"- Porta: `{pr['port']}`  Baud: {pr['baud']}  Duração: {pr['seconds']}s")
        add(f"- Nota: {pr['note']}")
        if pr["error"]:
            add(f"- Erro: {pr['error']}")
        add("")
        add("```text")
        add(pr["data"] or "(nenhum dado recebido)")
        add("```")
        add("")

    add("## Conclusão do operador")
    add("")
    add("Preencher em `templates/diagnostic_report.md` e anexar este arquivo.")
    add("")
    add("> Lembrete: identidade de dispositivo e MCU se provam com evidência, não")
    add("> com nome de arquivo ou de caminho `/dev`.")
    add("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Entrada
# ---------------------------------------------------------------------------
def _default_output_dir() -> Path:
    """Diretório de evidência padrão, com carimbo de tempo UTC."""

    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return Path(__file__).resolve().parent / "evidence" / stamp


def main(argv: list[str] | None = None) -> int:
    """Ponto de entrada do diagnóstico somente leitura."""

    parser = argparse.ArgumentParser(
        description="Diagnóstico somente leitura de portas seriais (não grava nada)."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Diretório de evidência (padrão: rescue/evidence/<UTC>).",
    )
    parser.add_argument(
        "--passive-read",
        metavar="PORTA",
        default=None,
        help="Captura passiva de banner (opcional; pode resetar a placa).",
    )
    parser.add_argument(
        "--baud", type=int, default=9600, help="Baud da captura passiva."
    )
    parser.add_argument(
        "--read-seconds", type=float, default=3.0, help="Duração da captura passiva."
    )
    parser.add_argument(
        "--skip-kernel-log", action="store_true", help="Não ler o log do kernel."
    )
    args = parser.parse_args(argv)

    out_dir = args.output_dir or _default_output_dir()
    raw_dir = out_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    report: dict[str, Any] = {
        "environment": collect_environment(),
        "ttys": collect_ttys(),
        "usb": collect_usb(),
        "service": collect_service(),
        "tools": collect_tools(),
    }
    if not args.skip_kernel_log:
        report["kernel_log"] = collect_kernel_log()
    if args.passive_read:
        report["passive_read"] = passive_read(
            args.passive_read, args.baud, args.read_seconds
        )

    # Saída bruta para auditoria.
    (raw_dir / "lsusb.txt").write_text(report["usb"]["out"], encoding="utf-8")
    for section in ("kernel_log", "passive_read"):
        if section in report:
            text = report[section].get("out") or report[section].get("data", "")
            (raw_dir / f"{section}.txt").write_text(text, encoding="utf-8")

    (out_dir / "report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (out_dir / "report.md").write_text(render_markdown(report), encoding="utf-8")

    print(f"Relatório gravado em: {out_dir}")
    print(f"  - {out_dir / 'report.md'}")
    print(f"  - {out_dir / 'report.json'}")
    print(f"  - {raw_dir}/")
    count_usb = report["ttys"]["count_usb"]
    if count_usb != 2:
        print(
            f"\nATENÇÃO: esperado ~2 adaptadores USB-serial, encontrado(s) {count_usb}. "
            "Confirme conexões antes de concluir."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
