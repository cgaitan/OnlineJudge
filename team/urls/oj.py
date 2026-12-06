from django.conf.urls import url

from ..views import TeamAPI

urlpatterns = [
    url(r"^team/?$", TeamAPI.as_view(), name="team_api"),
]
