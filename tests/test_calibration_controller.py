"""tests/test_calibration_controller.py

Unit tests for the calibration controller module.

Tests the CalibrationController and CalibrationSequence classes,
verifying command serialization, state tracking, and error handling.

Copyright BINGO Collaboration
Last modified: 2026-11-13
"""

from __future__ import annotations

from unittest.mock import Mock

import pytest

from callisto.application.calibration_controller import (
    CalibrationCommand,
    CalibrationController,
    CalibrationSequence,
)


@pytest.fixture
def mock_callbacks():
    """Provide mock write/read callbacks."""
    return {
        "write": Mock(),
        "read": Mock(return_value=None),
        "logger": Mock(),
    }


@pytest.fixture
def controller(mock_callbacks):
    """Create a CalibrationController with mock callbacks."""
    return CalibrationController(
        write_callback=mock_callbacks["write"],
        read_callback=mock_callbacks["read"],
        logger=mock_callbacks["logger"],
    )


class TestCalibrationCommand:
    """Test CalibrationCommand enum."""

    def test_antenna_command_value(self):
        assert CalibrationCommand.ANTENNA.value == "ant"

    def test_calibration_command_value(self):
        assert CalibrationCommand.CALIBRATION.value == "cal"

    def test_hot_load_command_value(self):
        assert CalibrationCommand.HOT_LOAD.value == "hot"

    def test_warm_load_command_value(self):
        assert CalibrationCommand.WARM_LOAD.value == "warm"

    def test_noise_on_command_value(self):
        assert CalibrationCommand.NOISE_ON.value == "ns-on"

    def test_noise_off_command_value(self):
        assert CalibrationCommand.NOISE_OFF.value == "ns-off"


class TestCalibrationController:
    """Test CalibrationController functionality."""

    def test_select_antenna_sends_command(self, controller, mock_callbacks):
        """Test that select_antenna sends the correct command."""
        result = controller.select_antenna()

        assert result is True
        mock_callbacks["write"].assert_called_once_with("ant\n")

    def test_inject_calibration_sends_command(self, controller, mock_callbacks):
        """Test that inject_calibration sends the correct command."""
        result = controller.inject_calibration()

        assert result is True
        mock_callbacks["write"].assert_called_once_with("cal\n")

    def test_inject_hot_load_sends_command(self, controller, mock_callbacks):
        """Test that inject_hot_load sends the correct command."""
        result = controller.inject_hot_load()

        assert result is True
        mock_callbacks["write"].assert_called_once_with("hot\n")

    def test_inject_warm_load_sends_command(self, controller, mock_callbacks):
        """Test that inject_warm_load sends the correct command."""
        result = controller.inject_warm_load()

        assert result is True
        mock_callbacks["write"].assert_called_once_with("warm\n")

    def test_enable_noise_source_sends_command(self, controller, mock_callbacks):
        """Test that enable_noise_source sends the correct command."""
        result = controller.enable_noise_source()

        assert result is True
        assert controller.is_noise_enabled() is True
        mock_callbacks["write"].assert_called_once_with("ns-on\n")

    def test_disable_noise_source_sends_command(self, controller, mock_callbacks):
        """Test that disable_noise_source sends the correct command."""
        controller.enable_noise_source()
        mock_callbacks["write"].reset_mock()

        result = controller.disable_noise_source()

        assert result is True
        assert controller.is_noise_enabled() is False
        mock_callbacks["write"].assert_called_once_with("ns-off\n")

    def test_get_version_queries_firmware(self, controller, mock_callbacks):
        """Test that get_version queries the firmware version."""
        mock_callbacks["read"].side_effect = [
            "C",
            "t",
            "r",
            "l",
            "R",
            "e",
            "l",
            "a",
            "i",
            "s",
            "_",
            "V",
            "1",
            ".",
        ]

        result = controller.get_version()

        # Should have sent version command
        mock_callbacks["write"].assert_called_once_with("-v\n")

    def test_noise_source_initial_state(self, controller):
        """Test that noise source is initially disabled."""
        assert controller.is_noise_enabled() is False

    def test_write_callback_exception_handling(self, controller, mock_callbacks):
        """Test that write exceptions are caught and logged."""
        mock_callbacks["write"].side_effect = RuntimeError("Port closed")

        result = controller.select_antenna()

        assert result is False
        mock_callbacks["logger"].assert_called()

    def test_logger_receives_command_info(self, controller, mock_callbacks):
        """Test that logger receives information about sent commands."""
        controller.select_antenna()

        # Should have logged the command send
        calls = mock_callbacks["logger"].call_args_list
        assert any("ant" in str(c) for c in calls)


class TestCalibrationSequence:
    """Test CalibrationSequence orchestration."""

    def test_hot_load_sequence_calls_correct_commands(self, mock_callbacks):
        """Test that hot load calibration calls antenna->hot->antenna."""
        controller = CalibrationController(
            write_callback=mock_callbacks["write"],
            read_callback=mock_callbacks["read"],
            logger=mock_callbacks["logger"],
        )
        sequence = CalibrationSequence(controller, mock_callbacks["logger"])

        # Note: We mock sleep to avoid actual delays
        import callisto.application.calibration_controller as cc_module

        original_sleep = cc_module.CalibrationSequence._sleep
        cc_module.CalibrationSequence._sleep = staticmethod(lambda _: None)

        try:
            result = sequence.calibrate_with_hot_load(duration_sec=1.0)

            assert result is True

            # Check that commands were sent in order
            calls = [c[0][0] for c in mock_callbacks["write"].call_args_list]
            assert calls[0] == "ant\n"  # Select antenna (Tcold)
            assert calls[1] == "hot\n"  # Hot load (Thot)
            assert calls[2] == "ant\n"  # Back to antenna
        finally:
            cc_module.CalibrationSequence._sleep = original_sleep

    def test_warm_load_sequence_calls_correct_commands(self, mock_callbacks):
        """Test that warm load calibration calls antenna->warm->antenna."""
        controller = CalibrationController(
            write_callback=mock_callbacks["write"],
            read_callback=mock_callbacks["read"],
            logger=mock_callbacks["logger"],
        )
        sequence = CalibrationSequence(controller, mock_callbacks["logger"])

        # Mock sleep
        import callisto.application.calibration_controller as cc_module

        original_sleep = cc_module.CalibrationSequence._sleep
        cc_module.CalibrationSequence._sleep = staticmethod(lambda _: None)

        try:
            result = sequence.calibrate_with_warm_load(duration_sec=1.0)

            assert result is True

            # Check that commands were sent in order
            calls = [c[0][0] for c in mock_callbacks["write"].call_args_list]
            assert calls[0] == "ant\n"  # Select antenna (Tcold)
            assert calls[1] == "warm\n"  # Warm load (Twarm)
            assert calls[2] == "ant\n"  # Back to antenna
        finally:
            cc_module.CalibrationSequence._sleep = original_sleep

    def test_sequence_handles_antenna_selection_failure(self, mock_callbacks):
        """Test that sequence fails gracefully if antenna selection fails."""
        # Make select_antenna fail on first call
        write_call_count = [0]

        def failing_write(cmd: str) -> None:
            write_call_count[0] += 1
            if write_call_count[0] == 1:
                raise RuntimeError("Port error")

        controller = CalibrationController(
            write_callback=failing_write,
            read_callback=mock_callbacks["read"],
            logger=mock_callbacks["logger"],
        )
        sequence = CalibrationSequence(controller, mock_callbacks["logger"])

        result = sequence.calibrate_with_hot_load(duration_sec=1.0)

        assert result is False


class TestCalibrationControllerIntegration:
    """Integration tests with simulated serial port responses."""

    def test_read_response_with_newline(self, controller, mock_callbacks):
        """Test reading a response terminated by newline."""
        mock_callbacks["read"].side_effect = ["V", "1", ".", "0", "\n", None]

        response = controller._read_response(timeout=0.1)

        assert response == "V1.0"

    def test_read_response_with_carriage_return(self, controller, mock_callbacks):
        """Test reading a response terminated by carriage return."""
        mock_callbacks["read"].side_effect = ["t", "e", "s", "t", "\r", None]

        response = controller._read_response(timeout=0.1)

        assert response == "test"

    def test_read_response_timeout(self, controller, mock_callbacks):
        """Test read timeout returns None."""
        mock_callbacks["read"].return_value = None

        response = controller._read_response(timeout=0.1)

        assert response is None

    def test_read_response_is_bounded(self, controller, mock_callbacks):
        """A link that never stops talking must not loop forever."""
        mock_callbacks["read"].return_value = "x"

        response = controller._read_response(timeout=0.0, max_chars=8)

        assert response == "x" * 8
        assert mock_callbacks["read"].call_count == 8


class TestCalibrationControllerState:
    """Test the state that must be tracked in software."""

    def test_active_source_starts_unknown(self, controller):
        assert controller.active_source is None
        assert controller.active_source_name == "unknown"

    def test_active_source_follows_last_command(self, controller):
        controller.inject_calibration()

        assert controller.active_source is CalibrationCommand.CALIBRATION
        assert controller.active_source_name == "cal"

        controller.select_antenna()

        assert controller.active_source_name == "ant"

    def test_send_raw_appends_newline(self, controller, mock_callbacks):
        assert controller.send_raw("hot") is True

        mock_callbacks["write"].assert_called_once_with("hot\n")

    def test_send_raw_keeps_existing_terminator(self, controller, mock_callbacks):
        controller.send_raw("hot\r")

        mock_callbacks["write"].assert_called_once_with("hot\r")

    def test_get_help_respects_max_lines(self, controller, mock_callbacks):
        mock_callbacks["read"].side_effect = ["a", "\n"] * 100

        text = controller.get_help(max_lines=3)

        assert text == "a\na\na"


class TestStandardCycle:
    """Test the Tcold/Thot cycle defined for the CalU."""

    @staticmethod
    def _no_sleep(monkeypatch):
        """Replace the sequence sleep so the tests run instantly."""
        import callisto.application.calibration_controller as cc_module

        monkeypatch.setattr(
            cc_module.CalibrationSequence, "_sleep", staticmethod(lambda _s: None)
        )

    def test_cycle_uses_noise_source(self, mock_callbacks, monkeypatch):
        self._no_sleep(monkeypatch)
        controller = CalibrationController(
            write_callback=mock_callbacks["write"],
            read_callback=mock_callbacks["read"],
            logger=mock_callbacks["logger"],
        )
        sequence = CalibrationSequence(controller, mock_callbacks["logger"])

        assert sequence.run_standard_cycle(cold_sec=0.0, hot_sec=0.0) is True

        calls = [c[0][0] for c in mock_callbacks["write"].call_args_list]
        assert calls == ["ant\n", "ns-on\n", "ns-off\n", "ant\n"]
        assert controller.is_noise_enabled() is False

    def test_cycle_returns_to_observation_when_noise_fails(
        self, mock_callbacks, monkeypatch
    ):
        self._no_sleep(monkeypatch)
        calls: list[str] = []

        def write(cmd: str) -> None:
            calls.append(cmd)
            if cmd == "ns-on\n":
                raise RuntimeError("porta fechou")

        controller = CalibrationController(
            write_callback=write,
            read_callback=mock_callbacks["read"],
            logger=mock_callbacks["logger"],
        )
        sequence = CalibrationSequence(controller, mock_callbacks["logger"])

        assert sequence.run_standard_cycle(cold_sec=0.0, hot_sec=0.0) is False
        assert calls == ["ant\n", "ns-on\n", "ant\n"]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
