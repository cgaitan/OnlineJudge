"""
First failed test case of an ACM submission (task 0011). The student sees the same columns
as the OI table: case number, verdict, time, memory. Never the case content, the judge's
output or the input file name (buying a hint is the only way to see a case, see points/).

Rules:
- practice (no activity): always shown;
- activity: shown when the activity has ``show_failed_case``; kinds with
  ``hides_failed_case_until_end`` (exams) show it only after the activity ends, so an
  unfinished exam never shows its cases;
- OI problems keep their full table (the view does not call this).
"""
from contest.kinds import get_kind
from utils.constants import ContestStatus

SAFE_CASE_KEYS = ("test_case", "result", "cpu_time", "real_time", "memory", "signal")


def failed_case_visible(submission):
    contest = submission.contest if submission.contest_id is not None else None
    if contest is None:
        return True
    if not contest.show_failed_case:
        return False
    if get_kind(contest.kind).hides_failed_case_until_end and contest.status != ContestStatus.CONTEST_ENDED:
        return False
    return True


def first_failed_case(submission):
    """The first case that did not pass, reduced to ``SAFE_CASE_KEYS``, or None."""
    info = submission.info or {}
    cases = info.get("data") or []
    failed = [case for case in cases if case.get("result") != 0]
    if not failed:
        return None
    first = min(failed, key=lambda case: int(case.get("test_case", 0) or 0))
    return {key: first[key] for key in SAFE_CASE_KEYS if key in first}


def failed_case_info(submission):
    """``{"data": [case]}`` in the shape of the OI table, or None when nothing may be shown."""
    if not failed_case_visible(submission):
        return None
    case = first_failed_case(submission)
    return {"data": [case]} if case else None
