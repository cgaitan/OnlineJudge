from django.conf.urls import url

from .views import ClarificationAPI, ClarificationAnswerAPI

urlpatterns = [
    url(r"^contest/clarifications/?$", ClarificationAPI.as_view(), name="clarification_api"),
    url(r"^contest/clarification/answer/?$", ClarificationAnswerAPI.as_view(), name="clarification_answer_api"),
]
