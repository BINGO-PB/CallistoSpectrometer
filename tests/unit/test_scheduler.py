"""tests/unit/test_scheduler.py

Testes da seleção de entradas do agendador (sem esperar pelo relógio).

Copyright BINGO Collaboration
Last modified: 2026-11-28
"""

from __future__ import annotations

from callisto.domain import ScheduleEntry
from callisto.runtime import _PythonDaemon

H = 3600


def _daily_schedule() -> list[ScheduleEntry]:
    entries = [ScheduleEntry(t=3 * H, action=3, focuscode=59)]  # start (UTC)
    entries += [
        ScheduleEntry(t=4 * H, action=8, focuscode=59) for _ in range(5)
    ]  # 5 overviews na hora seguinte
    return entries


def test_first_pass_skips_backlog_and_applies_latest_group() -> None:
    schedule = _daily_schedule()

    due, skipped = _PythonDaemon._select_due_entries(
        schedule, t_sec=5 * H, applied=set(), first_pass=True
    )

    assert skipped == {0}
    assert due == [1, 2, 3, 4, 5]


def test_first_pass_without_backlog_applies_due_group() -> None:
    schedule = _daily_schedule()

    due, skipped = _PythonDaemon._select_due_entries(
        schedule, t_sec=4 * H + 1, applied=set(), first_pass=True
    )

    assert skipped == {0}
    assert due == [1, 2, 3, 4, 5]


def test_subsequent_pass_does_not_repeat() -> None:
    schedule = _daily_schedule()
    applied = set(range(len(schedule)))

    due, skipped = _PythonDaemon._select_due_entries(
        schedule, t_sec=5 * H, applied=applied, first_pass=False
    )

    assert due == []
    assert skipped == set()


def test_new_group_is_applied_when_time_advances() -> None:
    schedule = _daily_schedule()
    schedule.append(ScheduleEntry(t=5 * H, action=8, focuscode=59))
    applied = set(range(6))

    due, skipped = _PythonDaemon._select_due_entries(
        schedule, t_sec=5 * H, applied=applied, first_pass=False
    )

    assert due == [6]
    assert skipped == set()


def test_nothing_due_before_first_entry() -> None:
    schedule = _daily_schedule()

    due, skipped = _PythonDaemon._select_due_entries(
        schedule, t_sec=2 * H, applied=set(), first_pass=True
    )

    assert due == []
    assert skipped == set()
