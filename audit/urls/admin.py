from django.conf.urls import url

from ..views import AuditEventListAPI

urlpatterns = [
    url(r"^audit_events/?$", AuditEventListAPI.as_view(), name="audit_event_list_api"),
]
