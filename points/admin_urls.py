from django.conf.urls import url

from .admin_views import GroupPointsAPI, GroupPracticeAPI, GroupRulesAPI, LedgerAPI, RedeemAPI

urlpatterns = [
    url(r"^points/group/?$", GroupPointsAPI.as_view(), name="points_group_api"),
    url(r"^points/rules/?$", GroupRulesAPI.as_view(), name="points_rules_api"),
    url(r"^points/practice/?$", GroupPracticeAPI.as_view(), name="points_practice_api"),
    url(r"^points/redeem/?$", RedeemAPI.as_view(), name="points_redeem_api"),
    url(r"^points/ledger/?$", LedgerAPI.as_view(), name="points_ledger_api"),
]
