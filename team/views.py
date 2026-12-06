"""
Teams for team-mode activities (roadmap OPS-2).

- Admins of the activity (its creator, the super admin, the professors of its groups)
  create teams, rename them and set their members, by username.
- A participant reads their own team with ``GET /api/team``.

A member must be a student who takes part in the activity and is not in another team of
the same activity. A team has 2 to 3 members (``TEAM_MIN_MEMBERS``, ``TEAM_MAX_MEMBERS``).
"""
from django.db import transaction

from account.access import is_contest_participant
from account.models import User
from account.decorators import check_contest_permission
from audit.models import AuditKind, record as audit
from contest.kinds import get_kind
from contest.models import Contest
from utils.api import APIView, validate_serializer

from .models import Team, TeamMember, TEAM_MAX_MEMBERS, TEAM_MIN_MEMBERS
from .serializers import CreateTeamSerializer, EditTeamSerializer


def team_payload(team):
    members = team.members.select_related("user__userprofile").order_by("user__username")
    return {
        "id": team.id,
        "name": team.name,
        "members": [{
            "id": m.user_id,
            "username": m.user.username,
            "real_name": getattr(getattr(m.user, "userprofile", None), "real_name", "") or "",
        } for m in members],
    }


def check_members(contest, usernames, team=None):
    """``(error, users)``. Usernames are checked against the activity and the other teams."""
    wanted = sorted({name.strip().lower() for name in usernames if name.strip()})
    if not (TEAM_MIN_MEMBERS <= len(wanted) <= TEAM_MAX_MEMBERS):
        return f"A team has between {TEAM_MIN_MEMBERS} and {TEAM_MAX_MEMBERS} members", None
    users = list(User.objects.filter(username__in=wanted))
    if len(users) != len(wanted):
        known = {u.username for u in users}
        missing = [name for name in wanted if name not in known]
        return f"Unknown user: {missing[0]}", None
    for user in users:
        if user.is_contest_admin(contest) or not is_contest_participant(user, contest):
            return f"{user.username} does not take part in this activity", None
    taken = TeamMember.objects.filter(contest=contest, user__in=users)
    if team is not None:
        taken = taken.exclude(team=team)
    if taken.exists():
        return f"{taken.first().user.username} is already in another team", None
    return None, users


def set_members(team, users):
    team.members.all().delete()
    TeamMember.objects.bulk_create([TeamMember(contest=team.contest, team=team, user=u) for u in users])


class TeamAdminAPI(APIView):
    def get(self, request):
        contest_id = request.GET.get("contest_id")
        try:
            contest = Contest.objects.get(id=contest_id)
        except (Contest.DoesNotExist, ValueError, TypeError):
            return self.error("Contest does not exist")
        if not request.user.is_contest_admin(contest):
            return self.error("Contest does not exist")
        teams = Team.objects.filter(contest=contest).order_by("create_time")
        return self.success([team_payload(t) for t in teams])

    @validate_serializer(CreateTeamSerializer)
    def post(self, request):
        data = request.data
        try:
            contest = Contest.objects.get(id=data["contest_id"], visible=True)
        except Contest.DoesNotExist:
            return self.error("Contest does not exist")
        if not request.user.is_contest_admin(contest):
            return self.error("Contest does not exist")
        if not (contest.team_mode and get_kind(contest.kind).allows_teams):
            return self.error("Teams are not enabled for this activity")
        error, users = check_members(contest, data["usernames"])
        if error:
            return self.error(error)
        with transaction.atomic():
            team = Team.objects.create(contest=contest, name=data["name"].strip(), created_by=request.user)
            set_members(team, users)
        audit(request, AuditKind.TEAM_CHANGED, {"contest_id": contest.id, "team_id": team.id, "action": "create",
                                                "members": len(users)})
        return self.success(team_payload(team))

    @validate_serializer(EditTeamSerializer)
    def put(self, request):
        data = request.data
        try:
            team = Team.objects.select_related("contest").get(id=data["id"])
        except Team.DoesNotExist:
            return self.error("Team does not exist")
        contest = team.contest
        if not request.user.is_contest_admin(contest):
            return self.error("Team does not exist")
        error, users = check_members(contest, data["usernames"], team=team)
        if error:
            return self.error(error)
        with transaction.atomic():
            team.name = data["name"].strip()
            team.save()
            set_members(team, users)
        audit(request, AuditKind.TEAM_CHANGED, {"contest_id": contest.id, "team_id": team.id, "action": "edit",
                                                "members": len(users)})
        return self.success(team_payload(team))

    def delete(self, request):
        try:
            team = Team.objects.select_related("contest").get(id=request.GET.get("id"))
        except (Team.DoesNotExist, ValueError, TypeError):
            return self.error("Team does not exist")
        if not request.user.is_contest_admin(team.contest):
            return self.error("Team does not exist")
        audit(request, AuditKind.TEAM_CHANGED, {"contest_id": team.contest_id, "team_id": team.id,
                                                "action": "delete"})
        team.delete()
        return self.success("Succeeded")


class TeamAPI(APIView):
    """The caller's own team in an activity (null when they have none)."""

    @check_contest_permission(check_type="details")
    def get(self, request):
        membership = TeamMember.objects.filter(contest=self.contest, user=request.user).select_related("team").first()
        if membership is None:
            return self.success(None)
        return self.success(team_payload(membership.team))
