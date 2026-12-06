from account.access import is_group_professor, manageable_groups
from account.decorators import admin_role_required
from account.models import Capability, User
from audit.models import AuditKind, record as audit
from submission.models import Submission
from utils.api import APIView, validate_serializer

from ..models import Group, GroupMembership, GroupRole
from ..serializers import (AddMembersSerializer, CreateGroupSerializer, EditGroupSerializer,
                           GroupMemberSerializer, GroupSerializer, GroupSubmissionSerializer)


class GroupAPI(APIView):
    @admin_role_required
    def get(self, request):
        """List the groups the user manages, or one group with its members (id=)."""
        user = request.user
        group_id = request.GET.get("id")
        if group_id:
            if not is_group_professor(user, int(group_id)):
                return self.error("Group does not exist")
            group = Group.objects.filter(id=group_id).first()
            if group is None:
                return self.error("Group does not exist")
            data = GroupSerializer(group).data
            members = GroupMembership.objects.filter(group=group).select_related("user__userprofile") \
                .order_by("role", "user__username")
            data["members"] = GroupMemberSerializer(members, many=True).data
            return self.success(data)

        groups = manageable_groups(user)
        keyword = request.GET.get("keyword", "").strip()
        if keyword:
            groups = groups.filter(name__icontains=keyword)
        return self.success(self.paginate_data(request, groups, GroupSerializer))

    @admin_role_required
    @validate_serializer(CreateGroupSerializer)
    def post(self, request):
        user = request.user
        if not user.has_capability(Capability.MANAGE_GROUPS):
            return self.error("Your profile cannot manage groups")
        group = Group.objects.create(name=request.data["name"], term=request.data["term"], created_by=user)
        # The creator is the first professor of the group
        GroupMembership.objects.create(group=group, user=user, role=GroupRole.PROFESSOR)
        audit(request, AuditKind.GROUP_CHANGED, {"group_id": group.id, "action": "created"})
        return self.success(GroupSerializer(group).data)

    @admin_role_required
    @validate_serializer(EditGroupSerializer)
    def put(self, request):
        data = request.data
        if not is_group_professor(request.user, data["id"]):
            return self.error("Group does not exist")
        group = Group.objects.get(id=data["id"])
        group.name = data["name"]
        group.term = data["term"]
        if "is_active" in data:
            group.is_active = data["is_active"]
        group.save()
        audit(request, AuditKind.GROUP_CHANGED, {"group_id": group.id, "action": "edited"})
        return self.success(GroupSerializer(group).data)


class GroupMemberAPI(APIView):
    @admin_role_required
    @validate_serializer(AddMembersSerializer)
    def post(self, request):
        """
        Add users by username, as student or professor. Re-adding a removed member
        reactivates the row. Professors must be admin-role accounts; students must not be.
        """
        data = request.data
        group_id = data["group_id"]
        if not is_group_professor(request.user, group_id):
            return self.error("Group does not exist")
        group = Group.objects.get(id=group_id)
        role = data["role"]
        added, not_found, rejected = [], [], []
        for username in data["usernames"]:
            username = username.strip()
            if not username:
                continue
            target = User.objects.filter(username=username).first()
            if target is None:
                not_found.append(username)
                continue
            if role == GroupRole.PROFESSOR and not target.is_admin_role():
                rejected.append(username)
                continue
            if role == GroupRole.STUDENT and target.is_admin_role():
                rejected.append(username)
                continue
            GroupMembership.objects.update_or_create(group=group, user=target,
                                                     defaults={"role": role, "is_active": True})
            added.append(username)
        audit(request, AuditKind.GROUP_CHANGED, {"group_id": group.id, "action": "members_added",
                                                 "role": role, "count": len(added)})
        return self.success({"added": added, "not_found": not_found, "rejected": rejected})

    @admin_role_required
    def delete(self, request):
        """Remove a member (group_id, user_id). The row is kept so the history stays visible."""
        group_id = request.GET.get("group_id")
        user_id = request.GET.get("user_id")
        if not group_id or not user_id:
            return self.error("Parameter error, group_id and user_id are required")
        if not is_group_professor(request.user, int(group_id)):
            return self.error("Group does not exist")
        try:
            membership = GroupMembership.objects.get(group_id=group_id, user_id=user_id, is_active=True)
        except GroupMembership.DoesNotExist:
            return self.error("Member does not exist")
        if membership.role == GroupRole.PROFESSOR:
            other_professors = GroupMembership.objects.filter(group_id=group_id, role=GroupRole.PROFESSOR,
                                                              is_active=True).exclude(id=membership.id)
            if not other_professors.exists():
                return self.error("A group needs at least one professor")
        membership.is_active = False
        membership.save(update_fields=["is_active"])
        audit(request, AuditKind.GROUP_CHANGED, {"group_id": int(group_id), "action": "member_removed",
                                                 "user_id": int(user_id)})
        return self.success()


class GroupSubmissionListAPI(APIView):
    """Practice submissions of the students of a group (history included). Roadmap GRP-1."""

    @admin_role_required
    def get(self, request):
        group_id = request.GET.get("group_id")
        if not group_id:
            return self.error("Parameter error, group_id is required")
        if not is_group_professor(request.user, int(group_id)):
            return self.error("Group does not exist")
        student_ids = GroupMembership.objects.filter(group_id=group_id, role=GroupRole.STUDENT) \
            .values_list("user_id", flat=True)
        submissions = Submission.objects.filter(user_id__in=student_ids, contest__isnull=True) \
            .select_related("problem").order_by("-create_time")
        username = request.GET.get("username", "").strip()
        if username:
            submissions = submissions.filter(username__icontains=username)
        result = request.GET.get("result")
        if result:
            submissions = submissions.filter(result=result)
        audit(request, AuditKind.GROUP_SUBMISSIONS_VIEWED, {"group_id": int(group_id)})
        return self.success(self.paginate_data(request, submissions, GroupSubmissionSerializer))
