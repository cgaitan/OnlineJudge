import io

import xlsxwriter
from django.http import HttpResponse
from django.utils.timezone import now
from django.core.cache import cache

from audit.models import AuditKind, record as audit
from problem.models import Problem
from utils.api import APIView, validate_serializer
from utils.constants import CacheKey, CONTEST_PASSWORD_SESSION_KEY
from utils.shortcuts import datetime2str, check_is_id
from account.access import visible_contests
from account.models import AdminType
from account.decorators import login_required, check_contest_permission, check_contest_password

from utils.constants import ContestRuleType, ContestStatus
from ..activity import (access_granted, code_locked, grant_access, record_code_failure, same_code,
                        EXAM_CHALLENGE_SESSION_KEY, EXAM_VERIFIED_SESSION_KEY)
from ..models import ContestAnnouncement, ContestAnnouncementRead, Contest, OIContestRank, ACMContestRank, ActivityParticipant
from ..serializers import ContestAnnouncementSerializer
from ..serializers import ContestSerializer, ContestPasswordVerifySerializer
from ..serializers import OIContestRankSerializer, ACMContestRankSerializer
from ..freeze import frozen_rank_rows, is_frozen


class ContestAnnouncementListAPI(APIView):
    @check_contest_permission(check_type="announcements")
    def get(self, request):
        contest_id = request.GET.get("contest_id")
        if not contest_id:
            return self.error("Invalid parameter, contest_id is required")
        data = ContestAnnouncement.objects.select_related("created_by").filter(contest_id=contest_id, visible=True)
        max_id = request.GET.get("max_id")
        if max_id:
            data = data.filter(id__gt=max_id)
        read_ids = set(ContestAnnouncementRead.objects.filter(user=request.user, announcement__in=data)
                       .values_list("announcement_id", flat=True))
        result = ContestAnnouncementSerializer(data, many=True).data
        for item in result:
            item["is_read"] = item["id"] in read_ids
        return self.success(result)


class ContestAnnouncementReadAPI(APIView):
    @check_contest_permission(check_type="announcements")
    def post(self, request):
        announcement = ContestAnnouncement.objects.filter(contest=self.contest, visible=True,
                                                          id=request.data.get("id")).first()
        if announcement is None:
            return self.error("Announcement does not exist")
        ContestAnnouncementRead.objects.get_or_create(announcement=announcement, user=request.user)
        return self.success()


class ContestAnnouncementUnreadAPI(APIView):
    """How many announcements of the activity the user has not read yet (the red dot)."""

    @check_contest_permission(check_type="announcements")
    def get(self, request):
        read = ContestAnnouncementRead.objects.filter(user=request.user).values("announcement_id")
        count = ContestAnnouncement.objects.filter(contest=self.contest, visible=True).exclude(id__in=read).count()
        return self.success({"unread": count})


class ContestAPI(APIView):
    def get(self, request):
        id = request.GET.get("id")
        if not id or not check_is_id(id):
            return self.error("Invalid parameter, id is required")
        try:
            contest = visible_contests(request.user).get(id=id)
        except Contest.DoesNotExist:
            return self.error("Contest does not exist")
        data = ContestSerializer(contest).data
        data["now"] = datetime2str(now())
        return self.success(data)


class ContestListAPI(APIView):
    def get(self, request):
        # Activities a user may not take part in are not listed (ROADMAP ACT-2)
        contests = visible_contests(request.user).select_related("created_by")
        keyword = request.GET.get("keyword")
        rule_type = request.GET.get("rule_type")
        kind = request.GET.get("kind")
        status = request.GET.get("status")
        if kind:
            contests = contests.filter(kind=kind)
        if keyword:
            contests = contests.filter(title__contains=keyword)
        if rule_type:
            contests = contests.filter(rule_type=rule_type)
        if status:
            cur = now()
            if status == ContestStatus.CONTEST_NOT_START:
                contests = contests.filter(start_time__gt=cur)
            elif status == ContestStatus.CONTEST_ENDED:
                contests = contests.filter(end_time__lt=cur)
            else:
                contests = contests.filter(start_time__lte=cur, end_time__gte=cur)
        return self.success(self.paginate_data(request, contests, ContestSerializer))


class ContestPasswordVerifyAPI(APIView):
    @validate_serializer(ContestPasswordVerifySerializer)
    @login_required
    def post(self, request):
        data = request.data
        try:
            contest = Contest.objects.get(id=data["contest_id"], visible=True, password__isnull=False)
        except Contest.DoesNotExist:
            return self.error("Contest does not exist")
        if not check_contest_password(data["password"], contest.password):
            return self.error("Wrong password or password expired")

        # password verify OK.
        if CONTEST_PASSWORD_SESSION_KEY not in request.session:
            request.session[CONTEST_PASSWORD_SESSION_KEY] = {}
        request.session[CONTEST_PASSWORD_SESSION_KEY][contest.id] = data["password"]
        # https://docs.djangoproject.com/en/dev/topics/http/sessions/#when-sessions-are-saved
        request.session.modified = True
        return self.success(True)


class ContestAccessAPI(APIView):
    @login_required
    def get(self, request):
        contest_id = request.GET.get("contest_id")
        if not contest_id:
            return self.error()
        try:
            contest = visible_contests(request.user).get(id=contest_id)
        except Contest.DoesNotExist:
            return self.error("Contest does not exist")
        if contest.kind_info.requires_access_code:
            # Exams: the access code from the printed sheet (ROADMAP ACT-6)
            return self.success({"access": access_granted(request, contest)})
        if not contest.password:
            return self.error("Contest does not exist")
        session_pass = request.session.get(CONTEST_PASSWORD_SESSION_KEY, {}).get(contest.id)
        return self.success({"access": check_contest_password(session_pass, contest.password)})


class ActivityAccessCodeAPI(APIView):
    """Enter the access code from the exam sheet (ROADMAP ACT-6)."""

    @login_required
    def post(self, request):
        try:
            contest = visible_contests(request.user).get(id=request.data.get("contest_id"))
        except (Contest.DoesNotExist, ValueError, TypeError):
            return self.error("Contest does not exist")
        if not contest.kind_info.requires_access_code:
            return self.error("Contest does not exist")
        if code_locked(request.user, contest, "access"):
            return self.error("Too many wrong codes, ask your professor")
        participant = ActivityParticipant.objects.filter(contest=contest, user=request.user).first()
        if participant is None or not same_code(request.data.get("code"), participant.access_code_hash):
            record_code_failure(request.user, contest, "access")
            audit(request, AuditKind.ACTIVITY_CODE_CHECKED, {"contest_id": contest.id, "what": "access", "ok": False})
            return self.error("Wrong access code")
        grant_access(request, contest)
        audit(request, AuditKind.ACTIVITY_CODE_CHECKED, {"contest_id": contest.id, "what": "access", "ok": True})
        return self.success(True)


class ExamResultCodeAPI(APIView):
    """Enter the result code the exam asked for, to see results during the exam (ROADMAP ACT-6b)."""

    @login_required
    def post(self, request):
        try:
            contest = visible_contests(request.user).get(id=request.data.get("contest_id"))
        except (Contest.DoesNotExist, ValueError, TypeError):
            return self.error("Contest does not exist")
        if not contest.kind_info.result_codes or contest.status != ContestStatus.CONTEST_UNDERWAY:
            return self.error("No result code is needed now")
        if code_locked(request.user, contest, "result"):
            return self.error("Too many wrong codes, ask your professor")
        index = request.session.get(EXAM_CHALLENGE_SESSION_KEY, {}).get(str(contest.id))
        if not index:
            return self.error("Ask for a result code first")
        participant = ActivityParticipant.objects.filter(contest=contest, user=request.user).first()
        hashes = participant.result_code_hashes if participant else []
        if participant is None or index > len(hashes) or \
                not same_code(request.data.get("code"), hashes[index - 1]):
            record_code_failure(request.user, contest, "result")
            audit(request, AuditKind.ACTIVITY_CODE_CHECKED, {"contest_id": contest.id, "what": "result", "ok": False})
            return self.error("Wrong code")
        verified = dict(request.session.get(EXAM_VERIFIED_SESSION_KEY, {}))
        verified[str(contest.id)] = int(now().timestamp())
        request.session[EXAM_VERIFIED_SESSION_KEY] = verified
        challenge = dict(request.session.get(EXAM_CHALLENGE_SESSION_KEY, {}))
        challenge.pop(str(contest.id), None)
        request.session[EXAM_CHALLENGE_SESSION_KEY] = challenge
        audit(request, AuditKind.ACTIVITY_CODE_CHECKED, {"contest_id": contest.id, "what": "result", "ok": True})
        return self.success(True)


class ContestRankAPI(APIView):
    def get_rank(self):
        # Team mode: one row per team (team set); otherwise one row per student (team NULL) (OPS-2)
        if self.contest.team_mode:
            base = dict(contest=self.contest, team__isnull=False)
            related = "team"
        else:
            base = dict(contest=self.contest, team__isnull=True, user__admin_type=AdminType.REGULAR_USER,
                        user__is_disabled=False)
            related = "user"
        if self.contest.rule_type == ContestRuleType.ACM:
            return ACMContestRank.objects.filter(**base).select_related(related)                .order_by("-accepted_number", "total_time")
        else:
            return OIContestRank.objects.filter(**base).select_related(related).order_by("-total_score")

    def column_string(self, n):
        string = ""
        while n > 0:
            n, remainder = divmod(n - 1, 26)
            string = chr(65 + remainder) + string
        return string

    @check_contest_permission(check_type="ranks")
    def get(self, request):
        download_csv = request.GET.get("download_csv")
        force_refresh = request.GET.get("force_refresh")
        is_contest_admin = request.user.is_authenticated and request.user.is_contest_admin(self.contest)
        # Workshops and exams: the scoreboard is for the professors only (ROADMAP ACT-3)
        if not is_contest_admin and not self.contest.kind_info.scoreboard:
            return self.error("This activity has no scoreboard")
        if self.contest.rule_type == ContestRuleType.OI:
            serializer = OIContestRankSerializer
        else:
            serializer = ACMContestRankSerializer

        if not is_contest_admin and is_frozen(self.contest):
            # Board freeze (task 0011): the ranking as it stood at freeze_at, never cached
            qs = frozen_rank_rows(self.contest)
        elif force_refresh == "1" and is_contest_admin:
            qs = self.get_rank()
        else:
            cache_key = f"{CacheKey.contest_rank_cache}:{self.contest.id}"
            qs = cache.get(cache_key)
            if not qs:
                qs = self.get_rank()
                cache.set(cache_key, qs)

        if download_csv:
            data = serializer(qs, many=True, is_contest_admin=is_contest_admin).data
            contest_problems = Problem.objects.filter(contest=self.contest, visible=True).order_by("_id")
            problem_ids = [item.id for item in contest_problems]

            f = io.BytesIO()
            workbook = xlsxwriter.Workbook(f)
            worksheet = workbook.add_worksheet()
            worksheet.write("A1", "User ID")
            worksheet.write("B1", "Username")
            worksheet.write("C1", "Real Name")
            if self.contest.rule_type == ContestRuleType.OI:
                worksheet.write("D1", "Total Score")
                for item in range(contest_problems.count()):
                    worksheet.write(self.column_string(5 + item) + "1", f"{contest_problems[item].title}")
                for index, item in enumerate(data):
                    worksheet.write_string(index + 1, 0, str(item["user"]["id"]))
                    worksheet.write_string(index + 1, 1, item["user"]["username"])
                    worksheet.write_string(index + 1, 2, item["user"]["real_name"] or "")
                    worksheet.write_string(index + 1, 3, str(item["total_score"]))
                    for k, v in item["submission_info"].items():
                        worksheet.write_string(index + 1, 4 + problem_ids.index(int(k)), str(v))
            else:
                worksheet.write("D1", "AC")
                worksheet.write("E1", "Total Submission")
                worksheet.write("F1", "Total Time")
                for item in range(contest_problems.count()):
                    worksheet.write(self.column_string(7 + item) + "1", f"{contest_problems[item].title}")

                for index, item in enumerate(data):
                    worksheet.write_string(index + 1, 0, str(item["user"]["id"]))
                    worksheet.write_string(index + 1, 1, item["user"]["username"])
                    worksheet.write_string(index + 1, 2, item["user"]["real_name"] or "")
                    worksheet.write_string(index + 1, 3, str(item["accepted_number"]))
                    worksheet.write_string(index + 1, 4, str(item["submission_number"]))
                    worksheet.write_string(index + 1, 5, str(item["total_time"]))
                    for k, v in item["submission_info"].items():
                        worksheet.write_string(index + 1, 6 + problem_ids.index(int(k)), str(v["is_ac"]))

            workbook.close()
            f.seek(0)
            response = HttpResponse(f.read())
            response["Content-Disposition"] = f"attachment; filename=content-{self.contest.id}-rank.xlsx"
            response["Content-Type"] = "application/xlsx"
            return response

        page_qs = self.paginate_data(request, qs)
        page_qs["results"] = serializer(page_qs["results"], many=True, is_contest_admin=is_contest_admin).data
        # Board freeze (task 0011): the page tells the student that the ranking is frozen
        page_qs["frozen"] = not is_contest_admin and is_frozen(self.contest)
        return self.success(page_qs)
