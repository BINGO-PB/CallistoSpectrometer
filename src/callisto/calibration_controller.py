"""callisto/calibration_controller.py

Compatibility facade for the calibration controller module.

The actual implementation lives in ``callisto.application.calibration_controller``.
This module re-exports the public API to maintain consistent import patterns.

Copyright BINGO Collaboration
Last modified: 2026-11-13
"""

from __future__ import annotations

from .application.calibration_controller import (
    CalibrationCommand,
    CalibrationController,
    CalibrationSequence,
)

__all__ = [
    "CalibrationCommand",
    "CalibrationController",
    "CalibrationSequence",
]
