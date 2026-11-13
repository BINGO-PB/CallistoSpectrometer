"""callisto/calibration_cli.py

Command-line interface for testing and controlling the calibration unit.

This tool allows manual testing of the calibration unit connected via D25
serial interface, without requiring the full daemon infrastructure. It is
useful for hardware debugging and functional verification.

Usage:
    python -m callisto.calibration_cli /dev/ttyUSB0
    python -m callisto.calibration_cli COM3 --baudrate 9600

Copyright BINGO Collaboration
Last modified: 2026-11-13
"""

from __future__ import annotations

import argparse
import queue
import sys
import threading
import time
from pathlib import Path
from typing import Callable


def _import_external_module(module_name: str):
    """Import external module while avoiding collision with local ``serial.py``."""
    
    script_dir = str(Path(__file__).resolve().parent)
    cwd = str(Path.cwd())
    removed: list[str] = []

    for p in list(sys.path):
        if p in ("", script_dir, cwd):
            removed.append(p)
            sys.path.remove(p)

    try:
        import importlib
        return importlib.import_module(module_name)
    finally:
        for p in reversed(removed):
            if p not in sys.path:
                sys.path.insert(0, p)


class SimpleSerialPort:
    """Minimal serial port wrapper for CLI testing."""
    
    def __init__(self, port: str, baudrate: int = 9600) -> None:
        self._port_name = port
        self._baudrate = baudrate
        self._port = None
        self._read_thread: threading.Thread | None = None
        self._read_queue: queue.Queue[str] = queue.Queue(maxsize=65536)
        self._stop_event = threading.Event()
    
    def open(self) -> bool:
        """Open the serial port."""
        try:
            serial = _import_external_module("serial")
            self._port = serial.Serial(
                port=self._port_name,
                baudrate=self._baudrate,
                timeout=0.1,
            )
            self._stop_event.clear()
            self._read_thread = threading.Thread(target=self._read_loop, daemon=True)
            self._read_thread.start()
            print(f"✓ Connected to {self._port_name} at {self._baudrate} baud")
            return True
        except Exception as e:
            print(f"✗ Failed to open {self._port_name}: {e}", file=sys.stderr)
            return False
    
    def close(self) -> None:
        """Close the serial port."""
        self._stop_event.set()
        if self._read_thread:
            self._read_thread.join(timeout=1.0)
        if self._port:
            try:
                self._port.close()
            except Exception:
                pass
    
    def write(self, data: str) -> None:
        """Write data to the serial port."""
        if self._port:
            try:
                self._port.write(data.encode("ascii", errors="ignore"))
            except Exception as e:
                print(f"✗ Write error: {e}", file=sys.stderr)
    
    def read_char(self, timeout: float = 1.0) -> str | None:
        """Read a single character from the serial port."""
        try:
            return self._read_queue.get(timeout=timeout)
        except queue.Empty:
            return None
    
    def _read_loop(self) -> None:
        """Background thread that reads from serial port."""
        while not self._stop_event.is_set():
            try:
                if self._port and self._port.in_waiting:
                    data = self._port.read(self._port.in_waiting)
                    for b in data:
                        try:
                            self._read_queue.put_nowait(chr(b))
                        except queue.Full:
                            break
                else:
                    time.sleep(0.01)
            except Exception:
                time.sleep(0.01)


def _logger(level: int, msg: str, extra: object | None) -> None:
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


def main() -> int:
    """Main CLI entry point."""
    from .calibration_controller import CalibrationController
    
    parser = argparse.ArgumentParser(
        description="Calibration Unit (CalU) CLI for D25 serial interface"
    )
    parser.add_argument(
        "port",
        help="Serial port (e.g., /dev/ttyUSB0 or COM3)"
    )
    parser.add_argument(
        "--baudrate",
        type=int,
        default=9600,
        help="Serial baudrate (default: 9600)"
    )
    
    args = parser.parse_args()
    
    # Open serial connection
    serial_port = SimpleSerialPort(args.port, args.baudrate)
    if not serial_port.open():
        return 1
    
    # Create controller
    controller = CalibrationController(
        write_callback=serial_port.write,
        read_callback=serial_port.read_char,
        logger=_logger,
    )
    
    # Print welcome message
    print("\nCalibration Unit CLI - Type 'help' for commands, 'quit' to exit\n")
    
    try:
        # Query version and help
        print("Querying firmware version...")
        version = controller.get_version()
        if version:
            print(f"  {version}\n")
        
        # Interactive command loop
        while True:
            try:
                cmd = input("> ").strip().lower()
            except EOFError:
                break
            except KeyboardInterrupt:
                print()
                break
            
            if not cmd:
                continue
            
            if cmd == "quit":
                break
            
            if cmd == "help":
                print("\nAvailable commands:")
                print("  ant           - Switch to antenna (cold reference)")
                print("  cal           - Inject calibration signal")
                print("  hot           - Inject hot load (Texcess)")
                print("  warm          - Inject warm load (Texcess-6dB)")
                print("  ns-on         - Enable noise source")
                print("  ns-off        - Disable noise source")
                print("  status        - Show current status")
                print("  version       - Query firmware version")
                print("  calibrate-hot - Run full hot-load calibration")
                print("  quit          - Exit this program\n")
                continue
            
            if cmd == "ant":
                controller.select_antenna()
                continue
            
            if cmd == "cal":
                controller.inject_calibration()
                continue
            
            if cmd == "hot":
                controller.inject_hot_load()
                continue
            
            if cmd == "warm":
                controller.inject_warm_load()
                continue
            
            if cmd == "ns-on":
                controller.enable_noise_source()
                continue
            
            if cmd == "ns-off":
                controller.disable_noise_source()
                continue
            
            if cmd == "status":
                noise_state = "ON" if controller.is_noise_enabled() else "OFF"
                print(f"Noise source: {noise_state}")
                continue
            
            if cmd == "version":
                version = controller.get_version()
                if version:
                    print(f"  {version}")
                continue
            
            if cmd == "calibrate-hot":
                print("Running calibration sequence (10s per phase)...")
                from .calibration_controller import CalibrationSequence
                seq = CalibrationSequence(controller, _logger)
                if seq.calibrate_with_hot_load(duration_sec=1.0):
                    print("✓ Calibration complete")
                else:
                    print("✗ Calibration failed")
                continue
            
            print(f"? Unknown command: {cmd}")
    
    finally:
        serial_port.close()
        print("\n✓ Disconnected")
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
