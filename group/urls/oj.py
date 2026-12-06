from django.conf.urls import url

from ..views.oj import GroupRankAPI, MyGroupsAPI

urlpatterns = [
    url(r"^groups/mine/?$", MyGroupsAPI.as_view(), name="my_groups_api"),
    url(r"^group/rank/?$", GroupRankAPI.as_view(), name="group_rank_api"),
]
