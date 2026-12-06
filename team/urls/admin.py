from django.conf.urls import url

from ..views import TeamAdminAPI

urlpatterns = [
    url(r"^team/?$", TeamAdminAPI.as_view(), name="team_admin_api"),
]
