from django.conf.urls import url

from ..views.admin import ContestAnnouncementAPI, ContestAPI, ACMContestHelper, DownloadContestSubmissions
from ..views.admin import ActivityPrintSheetsAPI, ActivityIpReportAPI, ActivitySessionResetAPI

urlpatterns = [
    url(r"^contest/?$", ContestAPI.as_view(), name="contest_admin_api"),
    url(r"^contest/announcement/?$", ContestAnnouncementAPI.as_view(), name="contest_announcement_admin_api"),
    url(r"^contest/acm_helper/?$", ACMContestHelper.as_view(), name="acm_contest_helper"),
    url(r"^download_submissions/?$", DownloadContestSubmissions.as_view(), name="acm_contest_helper"),
    url(r"^activity/print_sheets/?$", ActivityPrintSheetsAPI.as_view(), name="activity_print_sheets_api"),
    url(r"^activity/ip_report/?$", ActivityIpReportAPI.as_view(), name="activity_ip_report_api"),
    url(r"^activity/reset_session/?$", ActivitySessionResetAPI.as_view(), name="activity_reset_session_api"),
]
