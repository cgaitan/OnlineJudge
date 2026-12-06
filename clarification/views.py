"""
Clarifications API (roadmap OPS-1). Polling, not websockets: the list takes ``since`` and
returns only the rows changed after it, plus ``server_time`` for the next call.

Participants ask; the activity's admins answer, privately, to the asker. Nothing is public.
Visibility is decided by ``account/access.py::visible_clarifications``; the author name
is returned to the activity's admins only.
"""
from datetime import datetime, timezone as dt_timezone

from django.utils.timezone import now

from account.access import visible_clarifications
from account.decorators import check_contest_permission, login_required
from audit.models import AuditKind, record as audit
from contest.models import Contest
from utils.api import APIView
from utils.constants import ContestStatus

from .models import Clarification

QUESTION_MAX_LENGTH = 1000
ANSWER_MAX_LENGTH = 2000


def _timestamp(value):
    return value.timestamp() if value else None


def serialize(clarification, user, is_admin):
    data = {
        "id": clarification.id,
        "question": clarification.question,
        "answer": clarification.answer,
        "answered": clarification.answered,
        "status": "answered" if clarification.answered else "pending",
        # Admins: whether they read the question. Participants: whether they read the answer
        "read": clarification.admin_read if is_admin else clarification.author_read,
        "mine": clarification.author_id == user.id,
        "create_time": _timestamp(clarification.create_time),
        "answer_time": _timestamp(clarification.answer_time),
        "update_time": _timestamp(clarification.update_time),
    }
    if is_admin:
        data["author"] = clarification.author.username
        data["answered_by"] = clarification.answered_by.username if clarification.answered_by else None
    return data


def parse_since(value):
    """Epoch seconds from the client (``server_time`` of an earlier call); None if absent or bad."""
    if not value:
        return None
    try:
        return datetime.fromtimestamp(float(value), tz=dt_timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


class ClarificationAPI(APIView):
    @check_contest_permission(check_type="clarifications")
    def get(self, request):
        contest = self.contest
        is_admin = request.user.is_contest_admin(contest)
        rows = visible_clarifications(request.user, contest).select_related("author", "answered_by")
        since = parse_since(request.GET.get("since"))
        if since is not None:
            rows = rows.filter(update_time__gt=since)
        data = [serialize(row, request.user, is_admin) for row in rows]
        return self.success({"results": data, "server_time": now().timestamp(), "is_admin": is_admin})

    @check_contest_permission(check_type="clarifications")
    def post(self, request):
        """A participant asks a question. The activity's admins answer; they do not ask."""
        contest = self.contest
        if request.user.is_contest_admin(contest):
            return self.error("Admins answer questions, they do not ask them")
        question = (request.data.get("question") or "").strip()
        if not question or len(question) > QUESTION_MAX_LENGTH:
            return self.error(f"The question must have between 1 and {QUESTION_MAX_LENGTH} characters")
        if contest.status == ContestStatus.CONTEST_ENDED:
            return self.error("The activity has ended")
        clarification = Clarification.objects.create(contest=contest, author=request.user, question=question)
        return self.success(serialize(clarification, request.user, False))


class ClarificationAnswerAPI(APIView):
    """Admins of the activity answer a question. The answer goes only to the person who asked."""

    @login_required
    def post(self, request):
        try:
            contest = Contest.objects.get(id=request.data.get("contest_id"), visible=True)
        except (Contest.DoesNotExist, ValueError, TypeError):
            return self.error("Contest does not exist")
        if not request.user.is_contest_admin(contest):
            return self.error("Contest does not exist")
        answer = (request.data.get("answer") or "").strip()
        if not answer or len(answer) > ANSWER_MAX_LENGTH:
            return self.error(f"The answer must have between 1 and {ANSWER_MAX_LENGTH} characters")
        try:
            clarification = Clarification.objects.select_related("author", "answered_by").get(
                id=request.data.get("id"), contest=contest)
        except (Clarification.DoesNotExist, ValueError, TypeError):
            return self.error("Clarification does not exist")
        clarification.answer = answer
        clarification.answered_by = request.user
        clarification.answer_time = now()
        # The asker has a new answer to read; the admin has seen the question
        clarification.author_read = False
        clarification.admin_read = True
        clarification.save()
        audit(request, AuditKind.CLARIFICATION_ANSWERED,
              {"contest_id": contest.id, "clarification_id": clarification.id})
        return self.success(serialize(clarification, request.user, True))


class ClarificationReadAPI(APIView):
    """Marks a question as read for an admin, or an answer as read for the person who asked."""

    @check_contest_permission(check_type="clarifications")
    def post(self, request):
        is_admin = request.user.is_contest_admin(self.contest)
        clarification = visible_clarifications(request.user, self.contest).filter(
            id=request.data.get("id")).first()
        if clarification is None:
            return self.error("Clarification does not exist")
        if is_admin:
            clarification.admin_read = True
        else:
            clarification.author_read = True
        clarification.save()
        return self.success()
