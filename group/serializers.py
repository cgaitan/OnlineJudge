from rest_framework import serializers

from .models import Group, GroupMembership


class CreateGroupSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=128)
    term = serializers.CharField(max_length=32, allow_blank=True, required=False, default="")


class EditGroupSerializer(CreateGroupSerializer):
    id = serializers.IntegerField()
    is_active = serializers.BooleanField(required=False)


class AddMembersSerializer(serializers.Serializer):
    group_id = serializers.IntegerField()
    role = serializers.ChoiceField(choices=["student", "professor"])
    usernames = serializers.ListField(child=serializers.CharField(max_length=64), allow_empty=False, max_length=500)


class GroupSerializer(serializers.ModelSerializer):
    created_by_username = serializers.CharField(source="created_by.username", read_only=True)

    class Meta:
        model = Group
        fields = ("id", "name", "term", "is_active", "create_time", "created_by_username")


class GroupMemberSerializer(serializers.ModelSerializer):
    user_id = serializers.IntegerField(source="user.id", read_only=True)
    username = serializers.CharField(source="user.username", read_only=True)
    real_name = serializers.SerializerMethodField()

    def get_real_name(self, obj):
        return getattr(obj.user.userprofile, "real_name", None)

    class Meta:
        model = GroupMembership
        fields = ("user_id", "username", "real_name", "role", "is_active", "create_time")


class GroupSubmissionSerializer(serializers.Serializer):
    id = serializers.CharField()
    user_id = serializers.IntegerField()
    username = serializers.CharField()
    problem_id = serializers.IntegerField(source="problem.id")
    problem_display_id = serializers.CharField(source="problem._id")
    result = serializers.IntegerField()
    language = serializers.CharField()
    create_time = serializers.DateTimeField()
