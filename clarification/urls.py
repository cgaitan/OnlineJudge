from django.conf.urls import url

from .views import ClarificationAPI, ClarificationAnswerAPI, ClarificationReadAPI

urlpatterns = [
    url(r"^contest/clarifications/?$", ClarificationAPI.as_view(), name="clarification_api"),
    url(r"^contest/clarification/answer/?$", ClarificationAnswerAPI.as_view(), name="clarification_answer_api"),
    url(r"^contest/clarification/read/?$", ClarificationReadAPI.as_view(), name="clarification_read_api"),
]
