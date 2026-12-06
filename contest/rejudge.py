"""
Recalculates an activity after one of its submissions is judged again (an admin fixed a
problem and rejudged). The live judge (judge/dispatcher.py) adds each submission to the
ranks and to the problem statistics once, when it is judged; judging it again would count
it twice. So after a rejudge the whole activity is replayed from its submissions.

The replay applies the same rules as the live judge, in submission order, and only to what
the live judge counts: submissions inside the activity's window and not sent by its admins.
Team mode: the rank row is the team's, a submission outside a team counts for nobody.
"""
from django.db import transaction

from account.models import User, UserProfile
from contest.models import ACMContestRank, OIContestRank
from problem.models import Problem
from submission.models import JudgeStatus, Submission
from utils.constants import ContestRuleType

PENDING_RESULTS = [JudgeStatus.PENDING, JudgeStatus.JUDGING]


def rebuild_contest_results(contest):
    with transaction.atomic():
        _rebuild(contest)


def _new_rank(is_acm):
    if is_acm:
        return {"submission_number": 0, "accepted_number": 0, "total_time": 0, "submission_info": {}}
    return {"total_score": 0, "submission_info": {}}


def _acm_rank_step(rank, pid, result, ac_time, problem_accepted):
    """The same steps as JudgeDispatcher._update_acm_contest_rank."""
    info = rank["submission_info"].get(pid)
    if info:
        if info["is_ac"]:
            return
        rank["submission_number"] += 1
        if result == JudgeStatus.ACCEPTED:
            rank["accepted_number"] += 1
            info["is_ac"] = True
            info["ac_time"] = ac_time
            rank["total_time"] += ac_time + info["error_number"] * 20 * 60
            if problem_accepted == 1:
                info["is_first_ac"] = True
        elif result != JudgeStatus.COMPILE_ERROR:
            info["error_number"] += 1
    else:
        rank["submission_number"] += 1
        info = {"is_ac": False, "ac_time": 0, "error_number": 0, "is_first_ac": False}
        if result == JudgeStatus.ACCEPTED:
            rank["accepted_number"] += 1
            info["is_ac"] = True
            info["ac_time"] = ac_time
            rank["total_time"] += ac_time
            if problem_accepted == 1:
                info["is_first_ac"] = True
        elif result != JudgeStatus.COMPILE_ERROR:
            info["error_number"] = 1
    rank["submission_info"][pid] = info


def _rebuild(contest):
    is_acm = contest.rule_type == ContestRuleType.ACM
    problems = {p.id: p for p in Problem.objects.filter(contest=contest)}
    subs = (Submission.objects.filter(contest=contest)
            .exclude(result__in=PENDING_RESULTS)
            .order_by("create_time", "id"))

    admin_cache = {}

    def is_admin(user_id):
        if user_id not in admin_cache:
            admin_cache[user_id] = User.objects.get(id=user_id).is_contest_admin(contest)
        return admin_cache[user_id]

    ranks = {}
    stats = {pid: {"submission_number": 0, "accepted_number": 0, "statistic_info": {}} for pid in problems}
    # user id -> {problem id (str): entry of the user's problem status}
    entries_by_user = {}
    users_with_submissions = set()

    for sub in subs:
        users_with_submissions.add(sub.user_id)
        if not (contest.start_time <= sub.create_time <= contest.end_time):
            continue
        if is_admin(sub.user_id) or sub.problem_id not in problems:
            continue
        if contest.team_mode:
            if sub.team_id is None:
                continue
            owner = ("team", sub.team_id)
        else:
            owner = ("user", sub.user_id)

        problem = problems[sub.problem_id]
        pid = str(sub.problem_id)
        result = sub.result
        entries = entries_by_user.setdefault(sub.user_id, {})
        counted = True

        # The user's problem status (update_contest_problem_status in the live judge)
        if is_acm:
            entry = entries.get(pid)
            if entry is None:
                entries[pid] = {"status": result, "_id": problem._id}
            elif entry["status"] != JudgeStatus.ACCEPTED:
                entry["status"] = result
            else:
                counted = False  # already accepted: the live judge counts nothing more
        else:
            score = (sub.statistic_info or {}).get("score", 0)
            entries[pid] = {"status": result, "_id": problem._id, "score": score}

        # Problem statistics
        if counted:
            ps = stats[sub.problem_id]
            ps["statistic_info"][str(result)] = ps["statistic_info"].get(str(result), 0) + 1
            ps["submission_number"] += 1
            if result == JudgeStatus.ACCEPTED:
                ps["accepted_number"] += 1

        # The rank row (update_contest_rank in the live judge)
        rank = ranks.setdefault(owner, _new_rank(is_acm))
        if is_acm:
            ac_time = (sub.create_time - contest.start_time).total_seconds()
            _acm_rank_step(rank, pid, result, ac_time, stats[sub.problem_id]["accepted_number"])
        else:
            current = entries[pid]["score"]
            last = rank["submission_info"].get(pid)
            if last:
                rank["total_score"] -= last
            rank["total_score"] += current
            rank["submission_info"][pid] = current

    # Rank rows
    model = ACMContestRank if is_acm else OIContestRank
    model.objects.filter(contest=contest).delete()
    for owner, rank in ranks.items():
        owner_kwargs = {"team_id": owner[1]} if owner[0] == "team" else {"user_id": owner[1]}
        model.objects.create(contest=contest, **owner_kwargs, **rank)

    # Problem statistics: problems nobody counted go back to zero
    for pid, ps in stats.items():
        Problem.objects.filter(id=pid).update(submission_number=ps["submission_number"],
                                              accepted_number=ps["accepted_number"],
                                              statistic_info=ps["statistic_info"])

    # Each user's status of this activity's problems (profile), replaced by the replay
    key = "acm_problems_status" if is_acm else "oi_problems_status"
    problem_keys = {str(pid) for pid in problems}
    for user_id in users_with_submissions:
        profile = UserProfile.objects.select_for_update().get(user_id=user_id)
        status = getattr(profile, key)
        cps = status.get("contest_problems", {})
        for pid in list(cps):
            if pid in problem_keys:
                del cps[pid]
        cps.update(entries_by_user.get(user_id, {}))
        status["contest_problems"] = cps
        profile.save(update_fields=[key])
