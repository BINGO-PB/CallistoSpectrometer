"""callisto/application/calibration_controller.py

High-level calibration unit (CalU) controller for the D25 serial interface.

This module implements the control protocol for the calibration unit
connected via D25 serial cable, using the CtrlRelais_V1.ino firmware.
Supports antenna selection, calibration injection, noise source control,
and thermal load switching.

The calibration unit commands are:
- ant: Switch to antenna input
- cal: Inject calibration signal
- hot: Inject hot load (Texcess)
- warm: Inject warm load (Texcess-6dB)
- ns-on: Enable noise source
- ns-off: Disable noise source
- -v: Get firmware version
- -h: Get help text

Copyright BINGO Collaboration
Last modified: 2026-11-13
"""

from __future__ import annotations

import asyncio
from enum import Enum
from typing import Callable, Optional


class CalibrationCommand(Enum):
    """Calibration unit commands."""
    
    ANTENNA = "ant"
    CALIBRATION = "cal"
    HOT_LOAD = "hot"
    WARM_LOAD = "warm"
    NOISE_ON = "ns-on"
    NOISE_OFF = "ns-off"
    VERSION = "-v"
    HELP = "-h"


class CalibrationController:
    """Control a calibration unit via D25 serial interface.
    
    This class manages communication with the Arduino Micro running
    CtrlRelais_V1.ino firmware, which controls RF switches and thermal
    loads for calibration of radio astronomy receivers.
    
    Parameters
    ----------
    write_callback : Callable[[str], None]
        Function to write data to the serial port. Typically the
        AsyncSerialBackend.write method.
    read_callback : Callable[[float], str | None]
        Function to read data from the serial port. Typically the
        AsyncSerialBackend.read_char method.
    logger : Callable[[int, str, object | None], None]
        Logging callback with signature (level, msg, extra).
    """
    
    def __init__(
        self,
        write_callback: Callable[[str], None],
        read_callback: Callable[[float], str | None],
        logger: Callable[[int, str, object | None], None],
    ) -> None:
        self._write = write_callback
        self._read = read_callback
        self._logger = logger
        self._active_source: CalibrationCommand | None = None
        self._noise_enabled = False
    
    def select_antenna(self) -> bool:
        """Switch calibration unit to antenna input.
        
        Returns
        -------
        bool
            True if command was sent successfully.
        """
        return self._send_command(CalibrationCommand.ANTENNA)
    
    def inject_calibration(self) -> bool:
        """Inject calibration signal (noise source at reference level).
        
        Returns
        -------
        bool
            True if command was sent successfully.
        """
        return self._send_command(CalibrationCommand.CALIBRATION)
    
    def inject_hot_load(self) -> bool:
        """Inject hot load (Texcess, full temperature excess).
        
        Returns
        -------
        bool
            True if command was sent successfully.
        """
        return self._send_command(CalibrationCommand.HOT_LOAD)
    
    def inject_warm_load(self) -> bool:
        """Inject warm load (Texcess-6dB, reduced temperature excess).
        
        Returns
        -------
        bool
            True if command was sent successfully.
        """
        return self._send_command(CalibrationCommand.WARM_LOAD)
    
    def enable_noise_source(self) -> bool:
        """Enable internal noise source (keep relay closed).
        
        Returns
        -------
        bool
            True if command was sent successfully.
        """
        success = self._send_command(CalibrationCommand.NOISE_ON)
        if success:
            self._noise_enabled = True
        return success
    
    def disable_noise_source(self) -> bool:
        """Disable internal noise source (open relay).
        
        Returns
        -------
        bool
            True if command was sent successfully.
        """
        success = self._send_command(CalibrationCommand.NOISE_OFF)
        if success:
            self._noise_enabled = False
        return success
    
    def get_version(self) -> str | None:
        """Query firmware version from the calibration controller.
        
        Returns
        -------
        str | None
            Firmware version string, or None if unable to query.
        """
        self._send_command(CalibrationCommand.VERSION)
        return self._read_response(timeout=0.5)
    
    def get_help(self) -> str | None:
        """Query available commands from the calibration controller.
        
        Returns
        -------
        str | None
            Help text with available commands, or None if unable to query.
        """
        self._send_command(CalibrationCommand.HELP)
        response_lines: list[str] = []
        while True:
            line = self._read_response(timeout=0.2)
            if line is None:
                break
            response_lines.append(line)
        return "\n".join(response_lines) if response_lines else None
    
    def is_noise_enabled(self) -> bool:
        """Query current noise source state.
        
        Returns
        -------
        bool
            True if noise source is currently enabled.
        """
        return self._noise_enabled
    
    def _send_command(self, command: CalibrationCommand) -> bool:
        """Send a command to the calibration unit.
        
        Parameters
        ----------
        command : CalibrationCommand
            The command to send.
        
        Returns
        -------
        bool
            True if command was sent successfully.
        """
        try:
            self._write(command.value + "\n")
            self._logger(2, "Sent calibration command: %s", command.value)
            self._active_source = command
            return True
        except Exception as e:
            self._logger(0, "Failed to send calibration command %s: %s",
                         command.value, e)
            return False
    
    def _read_response(self, timeout: float = 1.0) -> str | None:
        """Read a line of response from the calibration unit.
        
        Parameters
        ----------
        timeout : float
            Timeout in seconds for reading each character.
        
        Returns
        -------
        str | None
            A complete line (without trailing newline), or None on timeout.
        """
        line = []
        try:
            while True:
                ch = self._read(timeout)
                if ch is None:
                    if line:
                        return "".join(line).rstrip("\r\n")
                    return None
                if ch in ("\n", "\r"):
                    if line:
                        return "".join(line).rstrip("\r")
                    continue
                line.append(ch)
        except Exception as e:
            self._logger(0, "Error reading calibration response: %s", e)
            return None


class CalibrationSequence:
    """Orchestrate a complete calibration sequence.
    
    A calibration sequence typically involves:
    1. Select antenna to get cold reference (Tcold)
    2. Select hot load or warm load to get hot reference (Thot)
    3. Return to antenna
    4. Optionally enable/disable noise source
    
    Parameters
    ----------
    controller : CalibrationController
        The calibration unit controller.
    logger : Callable[[int, str, object | None], None]
        Logging callback.
    """
    
    def __init__(
        self,
        controller: CalibrationController,
        logger: Callable[[int, str, object | None], None],
    ) -> None:
        self._controller = controller
        self._logger = logger
    
    def calibrate_with_hot_load(self, duration_sec: float = 10.0) -> bool:
        """Execute a calibration sequence with hot load (Texcess).
        
        Parameters
        ----------
        duration_sec : float
            Duration to hold each load, in seconds.
        
        Returns
        -------
        bool
            True if sequence completed successfully.
        """
        self._logger(1, "Starting calibration sequence with hot load", None)
        
        # Get cold reference (antenna)
        if not self._controller.select_antenna():
            self._logger(0, "Failed to select antenna for Tcold", None)
            return False
        self._logger(1, "Acquiring Tcold from antenna", None)
        self._sleep(duration_sec)
        
        # Get hot reference (hot load)
        if not self._controller.inject_hot_load():
            self._logger(0, "Failed to inject hot load", None)
            return False
        self._logger(1, "Acquiring Thot from hot load", None)
        self._sleep(duration_sec)
        
        # Return to antenna
        if not self._controller.select_antenna():
            self._logger(0, "Failed to return to antenna", None)
            return False
        self._logger(1, "Calibration sequence complete", None)
        return True
    
    def calibrate_with_warm_load(self, duration_sec: float = 10.0) -> bool:
        """Execute a calibration sequence with warm load (Texcess-6dB).
        
        Parameters
        ----------
        duration_sec : float
            Duration to hold each load, in seconds.
        
        Returns
        -------
        bool
            True if sequence completed successfully.
        """
        self._logger(1, "Starting calibration sequence with warm load", None)
        
        # Get cold reference (antenna)
        if not self._controller.select_antenna():
            self._logger(0, "Failed to select antenna for Tcold", None)
            return False
        self._logger(1, "Acquiring Tcold from antenna", None)
        self._sleep(duration_sec)
        
        # Get warm reference (warm load)
        if not self._controller.inject_warm_load():
            self._logger(0, "Failed to inject warm load", None)
            return False
        self._logger(1, "Acquiring Twarm from warm load", None)
        self._sleep(duration_sec)
        
        # Return to antenna
        if not self._controller.select_antenna():
            self._logger(0, "Failed to return to antenna", None)
            return False
        self._logger(1, "Calibration sequence complete", None)
        return True
    
    @staticmethod
    def _sleep(duration_sec: float) -> None:
        """Sleep for the specified duration in seconds."""
        asyncio.run(asyncio.sleep(duration_sec))


__all__ = [
    "CalibrationCommand",
    "CalibrationController",
    "CalibrationSequence",
]
