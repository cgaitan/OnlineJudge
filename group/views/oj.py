from account.access import is_group_member
from account.decorators import login_required
from account.models import UserProfile
from account.serializers import RankInfoSerializer
from account.tfa import tfa_error, tfa_error_response
from contest.models import ContestRuleType
from utils.api import APIView

from ..models import GroupMembership, GroupRole


class MyGroupsAPI(APIView):
    @login_required
    def get(self, request):
        memberships = GroupMembership.objects.filter(user=request.user, is_active=True, group__is_active=True) \
            .select_related("group").order_by("group__name")
        data = []
        for m in memberships:
            professors = GroupMembership.objects.filter(group=m.group, role=GroupRole.PROFESSOR, is_active=True) \
                .select_related("user")
            data.append({"id": m.group.id, "name": m.group.name, "term": m.group.term, "role": m.role,
                         "professors": [p.user.username for p in professors]})
        return self.success(data)


class GroupRankAPI(APIView):
    """ACM or OI ranking of the active students of one group (replaces the global rank)."""

    @login_required
    def get(self, request):
        error = tfa_error(request)
        if error:
            return tfa_error_response(error)
        group_id = request.GET.get("group_id")
        if not group_id or not group_id.isdigit() or not is_group_member(request.user, int(group_id)):
            return self.error("Group does not exist")
        rule_type = request.GET.get("rule")
        if rule_type not in ContestRuleType.choices():
            rule_type = ContestRuleType.ACM
        student_ids = GroupMembership.objects.filter(group_id=group_id, role=GroupRole.STUDENT, is_active=True) \
            .values_list("user_id", flat=True)
        profiles = UserProfile.objects.filter(user_id__in=student_ids, user__is_disabled=False) \
            .select_related("user")
        if rule_type == ContestRuleType.ACM:
            profiles = profiles.filter(submission_number__gt=0).order_by("-accepted_number", "submission_number")
        else:
            profiles = profiles.filter(total_score__gt=0).order_by("-total_score")
        return self.success(self.paginate_data(request, profiles, RankInfoSerializer))
