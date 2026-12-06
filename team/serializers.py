from utils.api import serializers


class CreateTeamSerializer(serializers.Serializer):
    contest_id = serializers.IntegerField()
    name = serializers.CharField(max_length=64)
    usernames = serializers.ListField(child=serializers.CharField(max_length=64), allow_empty=True)


class EditTeamSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField(max_length=64)
    usernames = serializers.ListField(child=serializers.CharField(max_length=64), allow_empty=True)
