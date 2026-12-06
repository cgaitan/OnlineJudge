"""
Professor side (roadmap PTS-1/PTS-2 rework): the points of each student of a group, the group's table per
difficulty, its practice problems, and the redemptions (bonuses) the professor gives.

Only a professor of the group (or a super admin) sees or changes a group's points.
"""
from django.db.models import Q, Sum

from account.access import is_group_professor
from account.models import User
from audit.models import AuditKind, record
from group.models import Group, GroupMembership, GroupRole
from problem.models import Problem, ProblemDifficulty
from utils.api import APIError, APIView
from .models import DEFAULT_POINTS_BY_DIFFICULTY, GroupPointRule, GroupProblem, PointTransaction, points_for
from .serializers import PointTransactionSerializer
from .services import redeem

DIFFICULTIES = [ProblemDifficulty.Low, ProblemDifficulty.Mid, ProblemDifficulty.High]


def _professor_group(user, group_id):
    try:
        group = Group.objects.get(id=group_id)
    except (Group.DoesNotExist, ValueError, TypeError):
        raise APIError("Group does not exist", err="group-not-found")
    if not is_group_professor(user, group.id):
        raise APIError("Only a professor of this group can manage its points", err="permission-denied")
    return group


def _rules(group):
    custom = dict(GroupPointRule.objects.filter(group=group).values_list("difficulty", "points"))
    return {d: custom.get(d, DEFAULT_POINTS_BY_DIFFICULTY[d]) for d in DIFFICULTIES}


class GroupPointsAPI(APIView):
    """
    Everything the professor needs for the group's points: the table per difficulty, the practice problems
    with their points, and each student's balance with what was earned and spent in this group.
    """

    def get(self, request):
        group = _professor_group(request.user, request.GET.get("group_id"))
        practice = []
        for link in GroupProblem.objects.filter(group=group).select_related("problem").order_by("id"):
            practice.append({"problem_id": link.problem_id, "_id": link.problem._id, "title": link.problem.title,
                             "difficulty": link.problem.difficulty, "points_override": link.points_override,
                             "points": points_for(group, link.problem)})
        totals = {row["user_id"]: row for row in PointTransaction.objects.filter(group=group).order_by()
                  .values("user_id").annotate(balance=Sum("amount"), earned=Sum("amount", filter=Q(amount__gt=0)),
                            spent=Sum("amount", filter=Q(amount__lt=0)))}
        memberships = GroupMembership.objects.filter(group=group, role=GroupRole.STUDENT) \
            .select_related("user").order_by("user__username")
        students = []
        for m in memberships:
            row = totals.get(m.user_id, {})
            students.append({"user_id": m.user_id, "username": m.user.username, "is_active": m.is_active,
                             "balance": row.get("balance") or 0, "earned": row.get("earned") or 0,
                             "spent": row.get("spent") or 0})
        return self.success({"group": {"id": group.id, "name": group.name}, "rules": _rules(group),
                             "practice": practice, "students": students})


class GroupRulesAPI(APIView):
    """Set the points per difficulty of a group. Body: {group_id, rules: {Low, Mid, High}}."""

    def post(self, request):
        data = request.data
        group = _professor_group(request.user, data.get("group_id"))
        rules = data.get("rules") or {}
        for difficulty in DIFFICULTIES:
            value = rules.get(difficulty)
            if not isinstance(value, int) or value < 0 or value > 1000:
                return self.error(f"Points for {difficulty} must be a whole number from 0 to 1000",
                                  err="invalid-points")
        for difficulty in DIFFICULTIES:
            GroupPointRule.objects.update_or_create(group=group, difficulty=difficulty,
                                                    defaults={"points": rules[difficulty]})
        return self.success(_rules(group))


class GroupPracticeAPI(APIView):
    """Add a practice problem to a group, or change its points. Body: {group_id, problem_id, points_override}."""

    def post(self, request):
        data = request.data
        group = _professor_group(request.user, data.get("group_id"))
        override = data.get("points_override")
        if override is not None and (not isinstance(override, int) or override < 0 or override > 1000):
            return self.error("Points must be a whole number from 0 to 1000", err="invalid-points")
        problem = Problem.objects.filter(id=data.get("problem_id"), contest__isnull=True).first()
        if problem is None:
            return self.error("Problem does not exist")
        GroupProblem.objects.update_or_create(group=group, problem=problem,
                                              defaults={"points_override": override})
        return self.success({"problem_id": problem.id})

    def delete(self, request):
        group = _professor_group(request.user, request.GET.get("group_id"))
        GroupProblem.objects.filter(group=group, problem_id=request.GET.get("problem_id")).delete()
        return self.success()


class RedeemAPI(APIView):
    """
    The professor redeems points of a student of the group for a bonus (quiz, exam, other).
    Body: {group_id, username, amount, note}. The note (the reason) is required and kept in the ledger.
    """

    def post(self, request):
        data = request.data
        group = _professor_group(request.user, data.get("group_id"))
        student = User.objects.filter(username=data.get("username")).first()
        if student is None:
            return self.error("User does not exist")
        try:
            row = redeem(request.user, group, student, data.get("amount"), data.get("note"))
        except APIError as e:
            return self.error(e.msg, err=e.err)
        record(request, AuditKind.POINTS_REDEEMED,
               {"group_id": group.id, "user_id": student.id, "points": -row.amount, "ledger_id": row.id})
        return self.success(PointTransactionSerializer(row).data)


class LedgerAPI(APIView):
    """The ledger of a group, for the professor: filters username and reason (e.g. redemption)."""

    def get(self, request):
        group = _professor_group(request.user, request.GET.get("group_id"))
        rows = PointTransaction.objects.filter(group=group)
        username = request.GET.get("username")
        if username:
            user = User.objects.filter(username=username).first()
            rows = rows.filter(user_id=user.id if user else -1)
        reason = request.GET.get("reason")
        if reason:
            rows = rows.filter(reason=reason)
        data = self.paginate_data(request, rows, PointTransactionSerializer)
        ids = {r["user_id"] for r in data["results"]} | {r["actor_id"] for r in data["results"] if r["actor_id"]}
        names = dict(User.objects.filter(id__in=ids).values_list("id", "username"))
        for r in data["results"]:
            r["username"] = names.get(r["user_id"], "")
            r["actor"] = names.get(r["actor_id"], "")
        return self.success(data)
