"""
Teams of 2 or 3 students for a team-mode activity (roadmap OPS-2).

A team belongs to one activity (``contest``). A student is in at most one team per
activity (``TeamMember`` is unique per contest and user). Submissions made by a member
inside the activity carry the team (``Submission.team``) and count for the team's rank
row; the rules of who sees what live in ``account/access.py``.
"""
from django.db import models

from account.models import User
from contest.models import Contest

TEAM_MIN_MEMBERS = 2
TEAM_MAX_MEMBERS = 3


class Team(models.Model):
    contest = models.ForeignKey(Contest, on_delete=models.CASCADE, related_name="teams")
    name = models.TextField()
    max_size = models.IntegerField(default=TEAM_MAX_MEMBERS)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name="created_teams")
    create_time = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "team"
        ordering = ("create_time",)


class TeamMember(models.Model):
    # ``contest`` is repeated from the team so one student can be in one team per activity
    contest = models.ForeignKey(Contest, on_delete=models.CASCADE, related_name="team_members")
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="team_memberships")
    create_time = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "team_member"
        unique_together = (("contest", "user"),)
