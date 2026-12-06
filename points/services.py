"""
Every change of points goes through here. The rules:

- A row is written only inside a transaction that first locks the user row (``select_for_update``), so two
  requests of one user cannot both spend the same points.
- Spending checks the balance of that group first: a user cannot spend more than the group balance.
- Rows are append-only (``points/models.py``); a row always names its group, the action and who did it.
"""
import logging
import os

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from account.models import User
from audit.models import AuditKind, record
from group.models import GroupMembership, GroupRole
from points.models import GroupProblem, PointReason, PointTransaction, balance_of, points_for
from problem.models import Problem
from submission.models import JudgeStatus, Submission
from utils.api import APIError

logger = logging.getLogger(__name__)

MAX_CASE_BYTES = 64 * 1024
MAX_NOTE_LENGTH = 200


def student_group_ids(user_id):
    """Active groups where the user is an active student (points are earned and spent there)."""
    return list(GroupMembership.objects.filter(user_id=user_id, role=GroupRole.STUDENT, is_active=True,
                                               group__is_active=True).values_list("group_id", flat=True))


def award_first_accepted(submission, problem):
    """
    Pay the first Accepted of this user on this problem, once in each group where the problem is a practice
    problem and the user is a student. Practice only (``submission.contest_id is None``).
    Returns the ids of the groups that were paid.

    "First" means the first Accepted of the user in practice, whatever the groups were at that time:
    a problem added to a group practice later pays nothing for an earlier Accepted.
    """
    if submission.contest_id is not None or submission.result != JudgeStatus.ACCEPTED:
        return []
    paid = []
    with transaction.atomic():
        User.objects.select_for_update().get(id=submission.user_id)
        earlier = Submission.objects.filter(user_id=submission.user_id, problem_id=problem.id,
                                            contest_id__isnull=True, result=JudgeStatus.ACCEPTED) \
            .exclude(id=submission.id).exists()
        if earlier:
            return []
        links = GroupProblem.objects.filter(problem_id=problem.id, group_id__in=student_group_ids(submission.user_id))
        for link in links.select_related("group"):
            amount = points_for(link.group, problem)
            if amount <= 0:
                continue
            try:
                with transaction.atomic():
                    PointTransaction.objects.create(user_id=submission.user_id, group=link.group, amount=amount,
                                                    reason=PointReason.FIRST_ACCEPTED, problem_id=problem.id,
                                                    actor_id=submission.user_id)
                paid.append(link.group_id)
            except IntegrityError:
                # Already paid for this group (two judges racing): nothing to do
                pass
    return paid


def _spend(user_id, group, amount, reason, actor_id, problem_id=None, test_case_name=None, note=""):
    """Take ``amount`` points of ``group`` from the user. The caller checks that the user may spend them."""
    with transaction.atomic():
        User.objects.select_for_update().get(id=user_id)
        if balance_of(User(id=user_id), group) < amount:
            raise APIError("Not enough points in this group", err="insufficient-points")
        return PointTransaction.objects.create(user_id=user_id, group=group, amount=-amount, reason=reason,
                                               problem_id=problem_id, test_case_name=test_case_name,
                                               actor_id=actor_id, note=note)


def redeem(professor, group, student, amount, note):
    """The professor redeems points of a student for a bonus (quiz, exam, other). ``note`` is the reason."""
    if not isinstance(amount, int) or amount < 1:
        raise APIError("The amount must be a positive whole number", err="invalid-amount")
    note = (note or "").strip()
    if not note or len(note) > MAX_NOTE_LENGTH:
        raise APIError(f"The reason is required (up to {MAX_NOTE_LENGTH} characters)", err="invalid-note")
    if group.id not in student_group_ids(student.id):
        raise APIError("The student is not an active student of this group", err="not-a-student")
    return _spend(student.id, group, amount, PointReason.REDEMPTION, actor_id=professor.id, note=note)


def buyable_cases(problem):
    """[(input_name, output_name, price)] of the test cases the professor put on sale."""
    prices = problem.buyable_cases or {}
    cases = []
    for case in problem.test_case_score or []:
        input_name = case.get("input_name")
        price = int(prices.get(input_name, 0) or 0)
        if input_name and price > 0:
            cases.append((input_name, case.get("output_name") or input_name.replace(".in", ".out"), price))
    return cases


def _read_file(problem, name):
    path = os.path.join(settings.TEST_CASE_DIR, problem.test_case_id, os.path.basename(name))
    with open(path, "rb") as f:
        data = f.read(MAX_CASE_BYTES + 1)
    return data[:MAX_CASE_BYTES].decode("utf-8", errors="replace"), len(data) > MAX_CASE_BYTES


def case_content(problem, input_name, output_name):
    content_input, cut_input = _read_file(problem, input_name)
    content_output, cut_output = _read_file(problem, output_name)
    return {"input_name": input_name, "input": content_input, "output": content_output,
            "truncated": cut_input or cut_output}


def hints_locked_by_exam(problem):
    """True while a contest that has not ended shares this problem's test case folder (an unfinished exam)."""
    return Problem.objects.filter(test_case_id=problem.test_case_id, contest__isnull=False,
                                  contest__end_time__gt=timezone.now()).exists()


def unlock_test_case(request, user, problem, group, input_name):
    """
    Buy one test case of a practice problem as a hint, with the points of ``group``. Buying a case again
    is free (the purchase is kept). Returns the content of the case.
    """
    if problem.contest_id is not None:
        raise APIError("Hints are only sold for practice problems", err="hints-not-allowed")
    if group.id not in student_group_ids(user.id):
        raise APIError("You are not an active student of this group", err="not-a-student")
    cases = {name: (output, price) for name, output, price in buyable_cases(problem)}
    if input_name not in cases:
        raise APIError("This test case is not for sale", err="not-buyable")
    if hints_locked_by_exam(problem):
        raise APIError("This problem shares test cases with an activity that is not finished", err="hint-locked")
    output_name, price = cases[input_name]

    already = PointTransaction.objects.filter(user_id=user.id, problem_id=problem.id,
                                              test_case_name=input_name,
                                              reason=PointReason.TEST_CASE_UNLOCK).exists()
    if not already:
        try:
            _spend(user.id, group, price, PointReason.TEST_CASE_UNLOCK, actor_id=user.id,
                   problem_id=problem.id, test_case_name=input_name)
        except IntegrityError:
            # Bought by a parallel request in the meantime: the case is unlocked, nothing else to do
            pass
        record(request, AuditKind.POINTS_SPENT, {"problem_id": problem.id, "group_id": group.id,
                                                 "test_case_name": input_name, "points": price}, user=user)
    return case_content(problem, input_name, output_name)
