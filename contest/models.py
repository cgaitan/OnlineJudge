from utils.constants import ContestRuleType  # noqa
from datetime import timedelta

from django.db import models
from django.db.models import Q
from django.utils.timezone import now
from utils.models import JSONField

from utils.constants import ContestStatus, ContestType
from account.models import User
from utils.models import RichTextField
from .kinds import ActivityKind, get_kind


class Contest(models.Model):
    title = models.TextField()
    description = RichTextField()
    # show real time rank or cached rank
    real_time_rank = models.BooleanField()
    password = models.TextField(null=True)
    # enum of ContestRuleType
    rule_type = models.TextField()
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()
    create_time = models.DateTimeField(auto_now_add=True)
    last_update_time = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    # 是否可见 false的话相当于删除
    visible = models.BooleanField(default=True)
    allowed_ip_ranges = JSONField(default=list)
    # Activity kind (contest/kinds.py): contest, workshop or exam (roadmap ACT-1)
    kind = models.TextField(default=ActivityKind.CONTEST)
    # Empty = open to everyone (kind contest only). Otherwise only members of these groups (ACT-2)
    participant_groups = models.ManyToManyField("group.Group", blank=True, related_name="activities")
    # Problem order per student (ACT-5); only kinds with allows_shuffle use it
    shuffle_problems = models.BooleanField(default=False)
    # Teams of 2-3 students score together (roadmap OPS-2); only kinds with allows_teams
    team_mode = models.BooleanField(default=False)
    # Task 0011: ACM practice/activity feedback. True = students see the first failed test case
    # (number, verdict, time, memory) of their own ACM submission; False = only the verdict.
    show_failed_case = models.BooleanField(default=False)
    # Task 0011 (roadmap board freeze): the scoreboard stops moving this many minutes before
    # the end for everybody but the activity's admins. None = no freeze.
    freeze_minutes = models.IntegerField(null=True, blank=True)

    @property
    def freeze_at(self):
        if not self.freeze_minutes or self.freeze_minutes <= 0:
            return None
        return self.end_time - timedelta(minutes=self.freeze_minutes)

    @property
    def status(self):
        if self.start_time > now():
            # 没有开始 返回1
            return ContestStatus.CONTEST_NOT_START
        elif self.end_time < now():
            # 已经结束 返回-1
            return ContestStatus.CONTEST_ENDED
        else:
            # 正在进行 返回0
            return ContestStatus.CONTEST_UNDERWAY

    @property
    def contest_type(self):
        if self.password:
            return ContestType.PASSWORD_PROTECTED_CONTEST
        return ContestType.PUBLIC_CONTEST

    @property
    def kind_info(self):
        return get_kind(self.kind)

    # 是否有权查看problem 的一些统计信息 诸如submission_number, accepted_number 等
    def problem_details_permission(self, user):
        if user.is_authenticated and user.is_contest_admin(self):
            return True
        # Board freeze (task 0011, decision 4): the statistics freeze with the ranking, or the
        # accepted counts would show what the frozen board hides from the students
        from .freeze import is_frozen
        if is_frozen(self):
            return False
        if not self.kind_info.scoreboard:
            # Workshops and exams have no scoreboard: statistics are for the activity admins only (ROADMAP ACT-3)
            return False
        return self.rule_type == ContestRuleType.ACM or \
               self.status == ContestStatus.CONTEST_ENDED or \
               self.real_time_rank

    class Meta:
        db_table = "contest"
        ordering = ("-start_time",)


class ActivityParticipant(models.Model):
    """
    One student of an exam or workshop (ROADMAP ACT-6, ACT-6b). Only HMACs of the codes
    are stored; the plain codes exist only on the sheet printed by the professor.
    Printing again replaces both hashes, so the previous sheet stops working.
    """
    contest = models.ForeignKey(Contest, on_delete=models.CASCADE, related_name="participants")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="activity_participations")
    # Entered on the exam entry page instead of the shared password
    access_code_hash = models.TextField(default="")
    # Three codes; one of them is asked at random when the student opens results during an exam
    result_code_hashes = JSONField(default=list)
    printed_at = models.DateTimeField(null=True)

    class Meta:
        db_table = "activity_participant"
        unique_together = (("contest", "user"),)


class AbstractContestRank(models.Model):
    # A rank row is either a student's (user) or, in team mode, a team's (team). OPS-2
    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.CASCADE)
    team = models.ForeignKey("team.Team", null=True, blank=True, on_delete=models.CASCADE)
    contest = models.ForeignKey(Contest, on_delete=models.CASCADE)
    submission_number = models.IntegerField(default=0)

    class Meta:
        abstract = True


def rank_constraints(prefix):
    """One row per student (individual) and one per team (team mode) and activity."""
    return [
        models.UniqueConstraint(fields=["user", "contest"], condition=Q(team__isnull=True),
                                name=f"{prefix}_user_contest"),
        models.UniqueConstraint(fields=["team", "contest"], condition=Q(team__isnull=False),
                                name=f"{prefix}_team_contest"),
    ]


class ACMContestRank(AbstractContestRank):
    accepted_number = models.IntegerField(default=0)
    # total_time is only for ACM contest, total_time =  ac time + none-ac times * 20 * 60
    total_time = models.IntegerField(default=0)
    # {"23": {"is_ac": True, "ac_time": 8999, "error_number": 2, "is_first_ac": True}}
    # key is problem id
    submission_info = JSONField(default=dict)

    class Meta:
        db_table = "acm_contest_rank"
        constraints = rank_constraints("acm_rank")


class OIContestRank(AbstractContestRank):
    total_score = models.IntegerField(default=0)
    # {"23": 333}
    # key is problem id, value is current score
    submission_info = JSONField(default=dict)

    class Meta:
        db_table = "oi_contest_rank"
        constraints = rank_constraints("oi_rank")


class ContestAnnouncementRead(models.Model):
    """One row per user who marked an activity announcement as read (the red dot in the menu)."""
    announcement = models.ForeignKey("ContestAnnouncement", on_delete=models.CASCADE, related_name="reads")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="announcement_reads")
    read_time = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "contest_announcement_read"
        unique_together = (("announcement", "user"),)


class ContestAnnouncement(models.Model):
    contest = models.ForeignKey(Contest, on_delete=models.CASCADE)
    title = models.TextField()
    content = RichTextField()
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    visible = models.BooleanField(default=True)
    create_time = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "contest_announcement"
        ordering = ("-create_time",)
