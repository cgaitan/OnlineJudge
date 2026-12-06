from rest_framework import serializers

from .models import PointTransaction


class PointTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = PointTransaction
        fields = ("id", "user_id", "group_id", "amount", "reason", "problem_id", "test_case_name", "actor_id", "note",
                  "create_time")
