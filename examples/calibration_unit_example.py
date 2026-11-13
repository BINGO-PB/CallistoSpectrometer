#!/usr/bin/env python3
"""examples/calibration_unit_example.py

Practical example of using the CalU controller to perform calibration.

This example shows how to:
1. Connect to the calibration unit via serial
2. Query hardware version
3. Perform manual calibration steps
4. Run a complete calibration sequence

Copyright BINGO Collaboration
Last modified: 2026-11-13
"""

import sys
import time
from pathlib import Path

# Add src to path for development
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from callisto.calibration_controller import (
    CalibrationController,
    CalibrationSequence,
)


class SimpleSerialPort:
    """Minimal serial port wrapper for examples."""
    
    def __init__(self, port: str, baudrate: int = 9600) -> None:
        self._port_name = port
        self._baudrate = baudrate
        self._port = None
    
    def open(self) -> bool:
        """Open the serial port."""
        try:
            import serial
            self._port = serial.Serial(
                port=self._port_name,
                baudrate=self._baudrate,
                timeout=0.1,
            )
            print(f"✓ Connected to {self._port_name}")
            return True
        except Exception as e:
            print(f"✗ Failed to open {self._port_name}: {e}", file=sys.stderr)
            return False
    
    def close(self) -> None:
        """Close the serial port."""
        if self._port:
            try:
                self._port.close()
                print("✓ Disconnected")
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
        if self._port and self._port.in_waiting:
            try:
                data = self._port.read(1)
                if data:
                    return chr(data[0])
            except Exception:
                pass
        return None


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


def example_basic_commands(controller: CalibrationController) -> None:
    """Example: Send basic commands."""
    print("\n=== Basic Commands ===\n")
    
    print("1. Query firmware version...")
    version = controller.get_version()
    if version:
        print(f"   Firmware: {version}")
    
    print("\n2. Switch to antenna...")
    if controller.select_antenna():
        print("   OK - Antenna selected")
    
    print("\n3. Enable noise source...")
    if controller.enable_noise_source():
        print("   OK - Noise source enabled")
        print(f"   Status: {controller.is_noise_enabled()}")
    
    print("\n4. Disable noise source...")
    if controller.disable_noise_source():
        print("   OK - Noise source disabled")
        print(f"   Status: {controller.is_noise_enabled()}")


def example_hot_load_calibration(controller: CalibrationController) -> None:
    """Example: Perform hot load calibration."""
    print("\n=== Hot Load Calibration ===\n")
    
    sequence = CalibrationSequence(controller, logger)
    
    print("Running calibration sequence...")
    print("This will:")
    print("  1. Select antenna (measure Tcold)")
    print("  2. Inject hot load (measure Thot)")
    print("  3. Return to antenna\n")
    
    if sequence.calibrate_with_hot_load(duration_sec=2.0):
        print("\n✓ Calibration complete!")
    else:
        print("\n✗ Calibration failed!")


def example_warm_load_calibration(controller: CalibrationController) -> None:
    """Example: Perform warm load calibration."""
    print("\n=== Warm Load Calibration ===\n")
    
    sequence = CalibrationSequence(controller, logger)
    
    print("Running warm load calibration sequence...")
    print("This will:")
    print("  1. Select antenna (measure Tcold)")
    print("  2. Inject warm load (measure Twarm)")
    print("  3. Return to antenna\n")
    
    if sequence.calibrate_with_warm_load(duration_sec=2.0):
        print("\n✓ Warm calibration complete!")
    else:
        print("\n✗ Warm calibration failed!")


def main() -> int:
    """Main example entry point."""
    if len(sys.argv) < 2:
        print("Usage: python calibration_unit_example.py <serial_port>")
        print("Example: python calibration_unit_example.py /dev/ttyUSB0")
        return 1
    
    port = sys.argv[1]
    baudrate = int(sys.argv[2]) if len(sys.argv) > 2 else 9600
    
    # Open serial connection
    serial_port = SimpleSerialPort(port, baudrate)
    if not serial_port.open():
        return 1
    
    try:
        # Create controller
        controller = CalibrationController(
            write_callback=serial_port.write,
            read_callback=serial_port.read_char,
            logger=logger,
        )
        
        # Run examples
        example_basic_commands(controller)
        time.sleep(1)
        
        example_hot_load_calibration(controller)
        time.sleep(1)
        
        example_warm_load_calibration(controller)
        
        print("\n✓ Examples completed!")
        return 0
    
    finally:
        serial_port.close()


if __name__ == "__main__":
    sys.exit(main())
