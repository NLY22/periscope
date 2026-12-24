"""The source report line must account for every source it counts.

A real `--speed fast` run printed

    来源：109 个纳入计划，11 个返回资料，33 个未赶上预算

which leaves 65 sources unnamed. A reader cannot tell whether those were broken,
empty, or fine — the three figures describe 44 of the 109. Every status is now
printed, so the numbers add up and a failure is distinguishable from an empty
result.
"""

from __future__ import annotations

import re

from periscope.topics.render import render


def _report(key: str, status: str, rows: int = 0, attempted: bool = True) -> dict:
    return {"key": key, "status": status, "rows": rows,
            "attempted": attempted, "elapsed": 0.0, "error": ""}


def _source_line(text: str) -> str:
    return next(line for line in text.splitlines() if line.strip().startswith("来源："))


def test_the_four_buckets_add_up_to_the_plan_size() -> None:
    """The whole point: 109 in, and 109 accounted for."""
    info = {
        "elapsed": 1.0,
        "breakdown": "",
        "source_reports": [
            *[_report(f"ok{i}", "ok", rows=2) for i in range(11)],
            *[_report(f"empty{i}", "empty") for i in range(60)],
            *[_report(f"bad{i}", "failed") for i in range(5)],
            *[_report(f"slow{i}", "over_budget", attempted=False) for i in range(33)],
        ],
    }
    line = _source_line(render("t", [], info))

    numbers = [int(n) for n in re.findall(r"(\d+) 个", line)]
    assert numbers[0] == 109, line
    # plan size == returned + empty + failed/timeout + over budget
    assert sum(numbers[1:]) == numbers[0], (
        f"the buckets do not add up to the plan size: {line}"
    )
    assert numbers[1:] == [11, 60, 5, 33], line


def test_a_failed_source_is_named_not_just_counted() -> None:
    """Naming it is what turns "something broke" into a lead to act on."""
    info = {
        "elapsed": 1.0,
        "breakdown": "",
        "source_reports": [
            _report("openalex", "failed"),
            _report("crossref_works", "timeout"),
            _report("good", "ok", rows=1),
        ],
    }
    text = render("t", [], info)
    assert "openalex" in text and "crossref_works" in text, text
    assert "good" not in text.split("失败/超时的源：")[1]


def test_skipped_sources_stay_out_of_the_budget_arithmetic() -> None:
    """`skipped` means "not applicable here", not "we tried and lost"."""
    info = {
        "elapsed": 1.0,
        "breakdown": "",
        "source_reports": [
            _report("ok1", "ok", rows=1),
            _report("nope", "skipped", attempted=False),
        ],
    }
    line = _source_line(render("t", [], info))
    assert line.strip().startswith("来源：1 个纳入计划"), line


def test_the_old_three_number_line_cannot_come_back() -> None:
    """A regression guard on the exact wording that hid 65 sources."""
    info = {"elapsed": 1.0, "breakdown": "", "source_reports": [_report("a", "ok", rows=1)]}
    line = _source_line(render("t", [], info))
    assert "结果为空" in line and "失败/超时" in line, (
        "the line collapsed back to three figures, which cannot be reconciled:\n" + line
    )
