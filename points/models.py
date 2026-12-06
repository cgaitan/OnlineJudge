"""
Points ledger (roadmap PTS-1 and PTS-2). Append-only: a row is written once and never changed or deleted.

Every row belongs to one group: points are a currency of a group, a student never sees or spends
another group's points. The balance of (user, group) is the sum of ``amount`` over those rows.
Negative amounts are spending: test case hints (``test_case_unlock``) and the professor's redemptions
(``redemption``, e.g. a bonus on a quiz). ``actor_id`` says who did the action (the student who bought a
hint, or the professor who redeemed); ``note`` is the professor's reason for a redemption.

Never store code, statements, test case contents or passwords here: ids, short labels and the reason only.
"""
from django.db import models
from django.db.models import Q, Sum

from account.models import User
from problem.models import ProblemDifficulty


class PointReason:
    FIRST_ACCEPTED = "first_accepted"      # first Accepted of a problem in practice (earned)
    TEST_CASE_UNLOCK = "test_case_unlock"  # a buyable test case was bought as a hint (spent)
    REDEMPTION = "redemption"              # the professor redeemed points for a bonus (spent)


# Points per difficulty when a group has not changed its table (the professor can change it per group)
DEFAULT_POINTS_BY_DIFFICULTY = {
    ProblemDifficulty.Low: 5,
    ProblemDifficulty.Mid: 10,
    ProblemDifficulty.High: 20,
}


class PointTransaction(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="point_transactions")
    # PROTECT: a group that has points is closed (is_active), never deleted.
    # NULL only for rows written before groups existed (PTS-1 prototype): they belong to no group.
    group = models.ForeignKey("group.Group", null=True, blank=True, on_delete=models.PROTECT,
                              related_name="point_transactions")
    amount = models.IntegerField()
    reason = models.TextField()
    # Plain ids, no foreign keys: the ledger keeps its history when a problem or a user changes.
    problem_id = models.IntegerField(null=True)
    test_case_name = models.TextField(null=True)
    actor_id = models.IntegerField(null=True)
    # The professor's reason for a redemption (required there, max 200 characters)
    note = models.TextField(default="")
    create_time = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "points_transaction"
        ordering = ("-id",)
        constraints = [
            # A problem pays its points once per user and group (the first Accepted)
            models.UniqueConstraint(fields=["user", "problem_id", "group", "reason"],
                                    condition=Q(reason=PointReason.FIRST_ACCEPTED),
                                    name="points_one_first_accepted_per_group"),
            # A test case is bought once per user; later views are free
            models.UniqueConstraint(fields=["user", "problem_id", "test_case_name"],
                                    condition=Q(reason=PointReason.TEST_CASE_UNLOCK),
                                    name="points_one_unlock_per_case"),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("Point transactions are append-only")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Point transactions are append-only")


class GroupPointRule(models.Model):
    """Points a practice problem gives in a group, by difficulty. Missing rows use DEFAULT_POINTS_BY_DIFFICULTY."""
    group = models.ForeignKey("group.Group", on_delete=models.CASCADE, related_name="point_rules")
    difficulty = models.TextField()
    points = models.IntegerField()

    class Meta:
        db_table = "points_group_rule"
        unique_together = (("group", "difficulty"),)


class GroupProblem(models.Model):
    """A practice problem of a group: solving it first earns points in that group."""
    group = models.ForeignKey("group.Group", on_delete=models.CASCADE, related_name="practice_problems")
    problem = models.ForeignKey("problem.Problem", on_delete=models.CASCADE, related_name="practice_groups")
    # NULL = the group's table for the problem's difficulty
    points_override = models.IntegerField(null=True, blank=True)
    create_time = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "points_group_problem"
        unique_together = (("group", "problem"),)


def balance_of(user, group):
    """Points of ``user`` in ``group`` (0 when none)."""
    return PointTransaction.objects.filter(user_id=user.id, group=group).aggregate(total=Sum("amount"))["total"] or 0


def points_for(group, problem):
    """Points a first Accepted of ``problem`` gives in ``group``."""
    link = GroupProblem.objects.filter(group=group, problem=problem).first()
    if link is None:
        return 0
    if link.points_override is not None:
        return link.points_override
    rule = GroupPointRule.objects.filter(group=group, difficulty=problem.difficulty).first()
    if rule is not None:
        return rule.points
    return DEFAULT_POINTS_BY_DIFFICULTY.get(problem.difficulty, 0)
