"""Command-line interface for the Callisto daemon.

This thin wrapper is responsible for parsing CLI options (such as the
``--config`` path) and then delegating to :mod:`callisto.runtime`.

Configuration files are expected to follow the format documented in
``docs/configurations.md``. By default, ``callisto`` will look for a
``callisto.cfg`` file in the current working directory, but a different
file can be selected via ``--config``.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from .application.config_loader import load_config, load_schedule_file
from .application.verify import verify_hardware
from .infrastructure import resources
from .runtime import main as _main


def _test_config(config_path: str, schedule_path: str | None) -> int:
    """Validate configuration and diagnose issues.

    Returns 0 on success, non-zero on validation errors.
    """
    import socket
    from pathlib import Path

    from .application.frequencies import load_frequencies

    errors = []
    warnings = []

    print("🔍 Validating Callisto configuration...")
    print(f"   Config file: {config_path}")

    # 1. Check config file exists and is readable
    config_path_obj = Path(config_path).resolve()
    if not config_path_obj.exists():
        errors.append(f"❌ Configuration file not found: {config_path}")
        return 1

    if not config_path_obj.is_file():
        errors.append(f"❌ Configuration path is not a file: {config_path}")
        return 1

    try:
        config_path_obj.open("r").close()
    except PermissionError:
        errors.append(f"❌ Configuration file not readable: {config_path}")
        return 1

    # 2. Load and validate config
    try:
        cfg = load_config(str(config_path_obj))
        print("✅ Configuration file loaded successfully")
    except Exception as e:
        errors.append(f"❌ Failed to parse configuration: {e}")
        return 1

    # 3. Check serial port
    serial_port = cfg.rxcomport or cfg.serialport
    if not serial_port:
        errors.append("❌ No serial port configured (rxcomport or serialport)")
    else:
        # ``rxcomport`` is usually already an absolute path (/dev/...). Only
        # prefix /dev/ for bare device names such as ``ttyUSB0``.
        port_path = Path(serial_port)
        if not port_path.is_absolute():
            port_path = Path("/dev") / serial_port
        if not port_path.exists():
            warnings.append(f"⚠️  Serial port {port_path} not found (may be USB)")
        else:
            print(f"✅ Serial port configured: {port_path}")

    # 4. Check directories
    config_dir = config_path_obj.parent

    # Data directory
    data_dir = cfg.datadir or str(config_dir)
    data_path = Path(data_dir)
    if not data_path.exists():
        try:
            data_path.mkdir(parents=True, exist_ok=True)
            print(f"✅ Data directory created: {data_dir}")
        except Exception as e:
            errors.append(f"❌ Cannot create data directory {data_dir}: {e}")
    elif not data_path.is_dir():
        errors.append(f"❌ Data path is not a directory: {data_dir}")
    else:
        # Check writability
        test_file = data_path / ".callisto_test"
        try:
            test_file.write_text("test")
            test_file.unlink()
            print(f"✅ Data directory writable: {data_dir}")
        except Exception as e:
            errors.append(f"❌ Data directory not writable: {data_dir} ({e})")

    # Overview directory
    ovs_dir = cfg.ovsdir or cfg.datadir or str(config_dir)
    ovs_path = Path(ovs_dir)
    if not ovs_path.exists():
        try:
            ovs_path.mkdir(parents=True, exist_ok=True)
            print(f"✅ Overview directory created: {ovs_dir}")
        except Exception as e:
            errors.append(f"❌ Cannot create overview directory {ovs_dir}: {e}")
    elif not ovs_path.is_dir():
        errors.append(f"❌ Overview path is not a directory: {ovs_dir}")
    else:
        # Check writability
        test_file = ovs_path / ".callisto_test"
        try:
            test_file.write_text("test")
            test_file.unlink()
            print(f"✅ Overview directory writable: {ovs_dir}")
        except Exception as e:
            errors.append(f"❌ Overview directory not writable: {ovs_dir} ({e})")

    # Log directory
    log_dir = cfg.logdir or str(config_dir)
    log_path = Path(log_dir)
    if not log_path.exists():
        try:
            log_path.mkdir(parents=True, exist_ok=True)
            print(f"✅ Log directory created: {log_dir}")
        except Exception as e:
            errors.append(f"❌ Cannot create log directory {log_dir}: {e}")
    elif not log_path.is_dir():
        errors.append(f"❌ Log path is not a directory: {log_dir}")
    else:
        # Check writability
        test_file = log_path / ".callisto_test"
        try:
            test_file.write_text("test")
            test_file.unlink()
            print(f"✅ Log directory writable: {log_dir}")
        except Exception as e:
            errors.append(f"❌ Log directory not writable: {log_dir} ({e})")

    # 5. Check frequency file
    frq_file = cfg.frqfile
    if frq_file:
        frq_path = (
            config_dir / frq_file
            if not Path(frq_file).is_absolute()
            else Path(frq_file)
        )
        if not frq_path.exists():
            warnings.append(f"⚠️  Frequency file not found: {frq_path}")
        else:
            try:
                freqs = load_frequencies(str(frq_path))
                if freqs:
                    print(
                        f"✅ Frequency file loaded: {len(freqs)} channels from {frq_path}"
                    )
                else:
                    warnings.append(
                        f"⚠️  Frequency file exists but no frequencies loaded: {frq_path}"
                    )
            except Exception as e:
                errors.append(f"❌ Failed to load frequency file {frq_path}: {e}")
    else:
        warnings.append("⚠️  No frequency file configured (frqfile)")

    # 6. Check schedule file
    if schedule_path is None:
        schedule_path = str(config_dir / "scheduler.cfg")

    schedule_path_obj = Path(schedule_path)
    if schedule_path_obj.exists():
        try:
            schedule = load_schedule_file(schedule_path)
            print(
                f"✅ Schedule file loaded: {len(schedule)} entries from {schedule_path}"
            )
        except Exception as e:
            errors.append(f"❌ Failed to parse schedule file {schedule_path}: {e}")
    else:
        print(f"ℹ️  Schedule file not found: {schedule_path} (optional)")

    # 7. Check TCP port
    net_port = cfg.net_port
    if net_port > 0:
        try:
            # Try to bind to check if port is available
            test_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            test_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            test_socket.bind(("127.0.0.1", net_port))
            test_socket.close()
            print(f"✅ TCP control port available: {net_port}")
        except OSError as e:
            warnings.append(f"⚠️  TCP control port {net_port} may not be available: {e}")
    else:
        print("ℹ️  TCP control server disabled (net_port <= 0)")

    # 8. Check ZMQ port (if configured)
    zmq_port = getattr(cfg, "zmqport", None)
    if zmq_port:
        try:
            # Try to bind to check if port is available
            import zmq

            context = zmq.Context()
            sock = context.socket(zmq.PUB)
            sock.bind(f"tcp://127.0.0.1:{zmq_port}")
            sock.close()
            context.term()
            print(f"✅ ZMQ port available: {zmq_port}")
        except Exception as e:
            warnings.append(f"⚠️  ZMQ port {zmq_port} may not be available: {e}")
    else:
        print("ℹ️  ZMQ streaming disabled (zmqport not configured)")

    # 6. Validate protocol codes (measurement mode and FPU focus code)
    if not resources.is_valid_measurement_mode(int(cfg.mmode)):
        errors.append(f"❌ Unknown measurement mode (mmode={cfg.mmode})")
    else:
        print(f"✅ Measurement mode {cfg.mmode} recognised")

    if not resources.is_valid_focus_code(int(cfg.focuscode)):
        warnings.append(
            f"⚠️  Focus code {cfg.focuscode} outside the documented table"
        )
    else:
        print(f"✅ Focus code {cfg.focuscode} recognised")

    # Summary
    print("\n📊 Validation Summary:")
    if errors:
        for error in errors:
            print(error)
        print(f"\n❌ Found {len(errors)} error(s) - configuration needs fixing")
        return 1
    else:
        print("✅ No errors found")
        if warnings:
            print(f"⚠️  {len(warnings)} warning(s):")
            for warning in warnings:
                print(f"   {warning}")
        else:
            print("🎉 Configuration is ready to run!")
        return 0


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="callisto", description="Callisto spectrometer daemon"
    )
    parser.add_argument(
        "-c",
        "--config",
        metavar="PATH",
        default="callisto.cfg",
        help="Path to callisto.cfg configuration file (default: ./callisto.cfg)",
    )
    parser.add_argument(
        "--verify-config",
        action="store_true",
        help="Validate configuration files and paths, then exit",
    )
    parser.add_argument(
        "--verify-hw",
        action="store_true",
        help="Open the serial port, handshake with the receiver and exit",
    )

    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # Default daemon command (no subcommand)
    daemon_parser = subparsers.add_parser(
        "daemon", help="Start the Callisto daemon (default)"
    )
    daemon_parser.add_argument(
        "-s",
        "--schedule",
        metavar="PATH",
        default=None,
        help="Optional path to scheduler.cfg file (default: next to config)",
    )

    # test-config command
    test_parser = subparsers.add_parser(
        "test-config", help="Validate configuration and diagnose issues"
    )
    test_parser.add_argument(
        "-s",
        "--schedule",
        metavar="PATH",
        default=None,
        help="Optional path to scheduler.cfg file (default: next to config)",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point used by the ``callisto`` and ``ecallisto`` scripts."""

    parser = _build_arg_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    config_path = Path(args.config).resolve()

    # Standalone diagnostics (``callisto --verify-config`` / ``--verify-hw``).
    if args.verify_config:
        schedule_path = getattr(args, "schedule", None) or str(
            config_path.parent / "scheduler.cfg"
        )
        return _test_config(str(config_path), schedule_path)

    if args.verify_hw:
        try:
            cfg = load_config(str(config_path))
        except Exception as exc:
            print(f"❌ Failed to parse configuration: {exc}")
            return 1
        return verify_hardware(cfg)

    # Handle subcommands
    if args.command == "test-config":
        schedule_path = args.schedule
        if schedule_path is None:
            schedule_path = str(config_path.parent / "scheduler.cfg")
        return _test_config(str(config_path), schedule_path)

    # Default daemon command
    if args.command is None or args.command == "daemon":
        # Parse configuration and schedule mainly for validation and future
        # hexagonal runtime wiring. For now, the legacy daemon still owns the
        # main loop, which reads its own config files from the CWD.
        _cfg = load_config(str(config_path))

        sched_path: str | None = getattr(args, "schedule", None)
        if sched_path is None:
            sched_path = str(config_path.parent / "scheduler.cfg")
        _schedule_entries = load_schedule_file(sched_path)

        # Ensure the legacy runtime sees the chosen config directory as CWD,
        # preserving behaviour of the original e-Callisto daemon.
        cfg_dir = config_path.parent or Path.cwd()
        old_cwd = Path.cwd()
        try:
            import os

            # The pure-Python daemon reads ``callisto.cfg`` from the CWD by
            # default; export the resolved path so that a custom name passed
            # with ``--config`` (e.g. ``callisto.local.cfg``) is honoured.
            old_cfg_env = os.environ.get("CALLISTO_CONFIG")
            os.environ["CALLISTO_CONFIG"] = str(config_path)
            os.chdir(cfg_dir)
            try:
                result = _main()
            finally:
                if old_cfg_env is None:
                    os.environ.pop("CALLISTO_CONFIG", None)
                else:
                    os.environ["CALLISTO_CONFIG"] = old_cfg_env
        finally:
            os.chdir(old_cwd)

        return int(result) if result is not None else 0

    return 0
