from utils.api import UsernameSerializer, serializers

from .kinds import KIND_CHOICES
from .models import Contest, ContestAnnouncement, ContestRuleType
from .models import ACMContestRank, OIContestRank


# Activity fields (ROADMAP ACT-1, ACT-2, ACT-5) are optional so that old clients keep
# creating plain contests.
class ActivityFieldsSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=KIND_CHOICES, required=False)
    participant_group_ids = serializers.ListField(child=serializers.IntegerField(), required=False)
    shuffle_problems = serializers.BooleanField(required=False)
    team_mode = serializers.BooleanField(required=False)
    # Task 0011: failed test case for ACM submissions, and board freeze N minutes before the end
    show_failed_case = serializers.BooleanField(required=False)
    freeze_minutes = serializers.IntegerField(required=False, allow_null=True, min_value=0, max_value=10080)


class CreateConetestSeriaizer(ActivityFieldsSerializer):
    title = serializers.CharField(max_length=128)
    description = serializers.CharField()
    start_time = serializers.DateTimeField()
    end_time = serializers.DateTimeField()
    # Only ACM for now (OI is disabled)
    rule_type = serializers.ChoiceField(choices=[ContestRuleType.ACM])
    password = serializers.CharField(allow_blank=True, max_length=32)
    visible = serializers.BooleanField()
    real_time_rank = serializers.BooleanField()
    allowed_ip_ranges = serializers.ListField(child=serializers.CharField(max_length=32), allow_empty=True)


class EditConetestSeriaizer(ActivityFieldsSerializer):
    id = serializers.IntegerField()
    title = serializers.CharField(max_length=128)
    description = serializers.CharField()
    start_time = serializers.DateTimeField()
    end_time = serializers.DateTimeField()
    password = serializers.CharField(allow_blank=True, allow_null=True, max_length=32)
    visible = serializers.BooleanField()
    real_time_rank = serializers.BooleanField()
    allowed_ip_ranges = serializers.ListField(child=serializers.CharField(max_length=32))


class ContestAdminSerializer(serializers.ModelSerializer):
    created_by = UsernameSerializer()
    status = serializers.CharField()
    contest_type = serializers.CharField()

    class Meta:
        model = Contest
        fields = "__all__"


class ContestSerializer(ContestAdminSerializer):
    class Meta:
        model = Contest
        exclude = ("password", "visible", "allowed_ip_ranges", "participant_groups")


class ContestAnnouncementSerializer(serializers.ModelSerializer):
    created_by = UsernameSerializer()

    class Meta:
        model = ContestAnnouncement
        fields = "__all__"


class CreateContestAnnouncementSerializer(serializers.Serializer):
    contest_id = serializers.IntegerField()
    title = serializers.CharField(max_length=128)
    content = serializers.CharField()
    visible = serializers.BooleanField()


class EditContestAnnouncementSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    title = serializers.CharField(max_length=128, required=False)
    content = serializers.CharField(required=False, allow_blank=True)
    visible = serializers.BooleanField(required=False)


class ContestPasswordVerifySerializer(serializers.Serializer):
    contest_id = serializers.IntegerField()
    password = serializers.CharField(max_length=30, required=True)


def rank_user(rank, is_contest_admin):
    """A student's row shows the student; a team's row (team mode, OPS-2) shows the team name."""
    if rank.user_id is None:
        return {"id": None, "username": rank.team.name, "real_name": "", "is_team": True}
    return UsernameSerializer(rank.user, need_real_name=is_contest_admin).data


class ACMContestRankSerializer(serializers.ModelSerializer):
    user = serializers.SerializerMethodField()

    class Meta:
        model = ACMContestRank
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        self.is_contest_admin = kwargs.pop("is_contest_admin", False)
        super().__init__(*args, **kwargs)

    def get_user(self, obj):
        return rank_user(obj, self.is_contest_admin)


class OIContestRankSerializer(serializers.ModelSerializer):
    user = serializers.SerializerMethodField()

    class Meta:
        model = OIContestRank
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        self.is_contest_admin = kwargs.pop("is_contest_admin", False)
        super().__init__(*args, **kwargs)

    def get_user(self, obj):
        return rank_user(obj, self.is_contest_admin)


class ACMContesHelperSerializer(serializers.Serializer):
    contest_id = serializers.IntegerField()
    problem_id = serializers.CharField()
    rank_id = serializers.IntegerField()
    checked = serializers.BooleanField()
