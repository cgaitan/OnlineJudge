from django.conf.urls import url

from .views import HintsAPI, HintUnlockAPI, PointsAPI

urlpatterns = [
    url(r"^points/?$", PointsAPI.as_view(), name="points_api"),
    url(r"^points/hints/?$", HintsAPI.as_view(), name="points_hints_api"),
    url(r"^points/hint/?$", HintUnlockAPI.as_view(), name="points_hint_unlock_api"),
]
