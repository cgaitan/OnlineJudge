"""
Board freeze (task 0011, roadmap "board freeze"). ``Contest.freeze_minutes`` before the end the
scoreboard stops showing what happens: students and other non-admins see the ranking as it
was at ``freeze_at``. Admins (creator, super admin, professors of the groups) always see the
live ranking, and everybody sees the final one after the end.

The frozen ranking is rebuilt from the submissions made before ``freeze_at`` with the same
rules as the judge's live update (judge/dispatcher.py), in time order. The rows are not
saved: nothing in the database changes, and the ranking cache is not used while frozen.
"""
from django.utils.timezone import now

from account.models import AdminType, User
from submission.models import JudgeStatus
from utils.constants import ContestRuleType
from .models import ACMContestRank, OIContestRank


def is_frozen(contest, at=None):
    freeze_at = contest.freeze_at
    if freeze_at is None:
        return False
    at = at or now()
    return freeze_at <= at < contest.end_time


class RankList(list):
    """A list the pagination helper can count like a queryset (utils/api paginate_data calls .count())."""

    def count(self, *args):
        return len(self)


def frozen_rank_rows(contest):
    """Unsaved rank rows as they stood at ``contest.freeze_at``, best first."""
    from submission.models import Submission

    cut = contest.freeze_at
    subs = Submission.objects.filter(contest=contest, create_time__lt=cut) \
        .exclude(result__in=(JudgeStatus.PENDING, JudgeStatus.JUDGING)) \
        .order_by("create_time", "id")
    if contest.team_mode:
        subs = subs.filter(team__isnull=False)
    else:
        students = User.objects.filter(admin_type=AdminType.REGULAR_USER, is_disabled=False).values("id")
        subs = subs.filter(team__isnull=True, user_id__in=students)

    acm = contest.rule_type == ContestRuleType.ACM
    rows = {}
    first_ac_seen = set()
    for sub in subs:
        key = sub.team_id if contest.team_mode else sub.user_id
        if key not in rows:
            rows[key] = _new_row(contest, acm, key)
        row = rows[key]
        pid = str(sub.problem_id)
        if acm:
            _apply_acm(contest, row, sub, pid, first_ac_seen)
        else:
            row.submission_info[pid] = sub.statistic_info.get("score", 0)

    if not acm:
        for row in rows.values():
            row.total_score = sum(row.submission_info.values())
        ordered = sorted(rows.values(), key=lambda r: -r.total_score)
    else:
        ordered = sorted(rows.values(), key=lambda r: (-r.accepted_number, r.total_time))
    return RankList(ordered)


def _new_row(contest, acm, key):
    owner = {"team_id": key} if contest.team_mode else {"user_id": key}
    if acm:
        return ACMContestRank(contest=contest, submission_info={}, submission_number=0,
                              accepted_number=0, total_time=0, **owner)
    return OIContestRank(contest=contest, submission_info={}, total_score=0, **owner)


def _apply_acm(contest, row, sub, pid, first_ac_seen):
    """Same steps as JudgeDispatcher._update_acm_contest_rank, replayed."""
    info = row.submission_info.get(pid)
    if info is None:
        info = {"is_ac": False, "ac_time": 0, "error_number": 0, "is_first_ac": False}
        row.submission_info[pid] = info
    elif info["is_ac"]:
        return
    row.submission_number += 1
    if sub.result == JudgeStatus.ACCEPTED:
        row.accepted_number += 1
        info["is_ac"] = True
        info["ac_time"] = (sub.create_time - contest.start_time).total_seconds()
        row.total_time += info["ac_time"] + info["error_number"] * 20 * 60
        if pid not in first_ac_seen:
            first_ac_seen.add(pid)
            info["is_first_ac"] = True
    elif sub.result != JudgeStatus.COMPILE_ERROR:
        info["error_number"] += 1
