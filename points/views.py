"""Student side: balances per group, the history, and the hints (PTS-2)."""
from account.decorators import login_required
from group.models import Group, GroupMembership, GroupRole
from problem.models import Problem
from utils.api import APIError, APIView
from .models import PointReason, PointTransaction, balance_of
from .serializers import PointTransactionSerializer
from .services import buyable_cases, case_content, hints_locked_by_exam, unlock_test_case


def student_groups_of(user):
    """The active groups where the user is a student, with the user's balance in each."""
    memberships = GroupMembership.objects.filter(user_id=user.id, role=GroupRole.STUDENT, is_active=True,
                                                 group__is_active=True).select_related("group")
    return [{"id": m.group_id, "name": m.group.name, "term": m.group.term,
             "balance": balance_of(user, m.group)} for m in memberships]


class PointsAPI(APIView):
    """The user's points per group, and their own ledger (newest first). ``group_id`` filters the ledger."""

    @login_required
    def get(self, request):
        rows = PointTransaction.objects.filter(user_id=request.user.id)
        group_id = request.GET.get("group_id")
        if group_id:
            rows = rows.filter(group_id=group_id)
        data = self.paginate_data(request, rows, PointTransactionSerializer)
        data["groups"] = student_groups_of(request.user)
        return self.success(data)


class HintsAPI(APIView):
    """
    The hints of a practice problem: each buyable case with its price, and the content of the cases the
    user already bought. Hints are never offered for activity problems.
    """

    @login_required
    def get(self, request):
        problem = Problem.objects.filter(id=request.GET.get("problem_id"), contest__isnull=True, visible=True).first()
        if problem is None:
            return self.error("Problem does not exist")
        bought = set(PointTransaction.objects.filter(user_id=request.user.id, problem_id=problem.id,
                                                     reason=PointReason.TEST_CASE_UNLOCK)
                     .values_list("test_case_name", flat=True))
        cases = []
        for input_name, output_name, price in buyable_cases(problem):
            item = {"input_name": input_name, "price": price, "unlocked": input_name in bought}
            if item["unlocked"]:
                item.update(case_content(problem, input_name, output_name))
            cases.append(item)
        return self.success({"cases": cases, "locked_by_exam": hints_locked_by_exam(problem),
                             "groups": student_groups_of(request.user)})


class HintUnlockAPI(APIView):
    """Buy a test case as a hint, with the points of one group where the user is a student."""

    @login_required
    def post(self, request):
        data = request.data
        try:
            problem = Problem.objects.get(id=data.get("problem_id"), contest__isnull=True, visible=True)
            group = Group.objects.get(id=data.get("group_id"), is_active=True)
        except (Problem.DoesNotExist, Group.DoesNotExist, ValueError, TypeError):
            return self.error("Problem or group does not exist")
        try:
            content = unlock_test_case(request, request.user, problem, group, str(data.get("input_name", "")))
        except APIError as e:
            return self.error(e.msg, err=e.err)
        return self.success(content)
