from rest_framework import serializers

from account.decorators import super_admin_required
from utils.api import APIView
from .models import AuditEvent


class AuditEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditEvent
        fields = ("id", "username", "kind", "ip", "user_agent", "data", "create_time")


class AuditEventListAPI(APIView):
    """Read-only list for the super admin; filters: username, kind."""

    @super_admin_required
    def get(self, request):
        events = AuditEvent.objects.all()
        username = request.GET.get("username")
        kind = request.GET.get("kind")
        if username:
            events = events.filter(username__icontains=username)
        if kind:
            events = events.filter(kind=kind)
        return self.success(self.paginate_data(request, events, AuditEventSerializer))
