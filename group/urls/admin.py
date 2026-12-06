from django.conf.urls import url

from ..views.admin import GroupAPI, GroupMemberAPI, GroupSubmissionListAPI

urlpatterns = [
    url(r"^group/?$", GroupAPI.as_view(), name="group_admin_api"),
    url(r"^group/member/?$", GroupMemberAPI.as_view(), name="group_member_admin_api"),
    url(r"^group/submissions/?$", GroupSubmissionListAPI.as_view(), name="group_submissions_admin_api"),
]
