from account.access import is_submission_reviewer, user_team_ids, visible_submissions
from account.decorators import login_required, check_contest_permission
from account.tfa import contest_tfa_response, tfa_error, tfa_error_response
from audit.models import AuditKind, record as audit
from contest.models import ContestStatus
from team.models import TeamMember
from judge.languages import is_language_allowed
from judge.tasks import judge_task
from options.options import SysOptions
# from judge.dispatcher import JudgeDispatcher
from problem.models import Problem, ProblemRuleType
from utils.api import APIView, validate_serializer
from utils.cache import cache
from utils.captcha import Captcha
from utils.throttling import TokenBucket
from django.db.models import Q

from ..models import Submission
from ..serializers import (CreateSubmissionSerializer, SubmissionModelSerializer,
                           ShareSubmissionSerializer)
from ..serializers import SubmissionSafeModelSerializer, SubmissionListSerializer
from ..failed_case import failed_case_info


class SubmissionAPI(APIView):
    def throttling(self, request):
        # 使用 open_api 的请求暂不做限制
        auth_method = getattr(request, "auth_method", "")
        if auth_method == "api_key":
            return
        user_bucket = TokenBucket(key=str(request.user.id),
                                  redis_conn=cache, **SysOptions.throttling["user"])
        can_consume, wait = user_bucket.consume()
        if not can_consume:
            return "Please wait %d seconds" % (int(wait))

        # ip_bucket = TokenBucket(key=request.session["ip"],
        #                         redis_conn=cache, **SysOptions.throttling["ip"])
        # can_consume, wait = ip_bucket.consume()
        # if not can_consume:
        #     return "Captcha is required"

    @check_contest_permission(check_type="problems")
    def check_contest_permission(self, request):
        contest = self.contest
        if contest.status == ContestStatus.CONTEST_ENDED:
            return self.error("The contest have ended")
        # The IP ranges are checked by check_contest_permission (account/decorators.py)

    @validate_serializer(CreateSubmissionSerializer)
    @login_required
    def post(self, request):
        data = request.data
        hide_id = False
        if data.get("contest_id"):
            error = self.check_contest_permission(request)
            if error:
                return error
            contest = self.contest
            if not contest.problem_details_permission(request.user):
                hide_id = True

        if data.get("captcha"):
            if not Captcha(request).check(data["captcha"]):
                return self.error("Invalid captcha")
        error = self.throttling(request)
        if error:
            return self.error(error)

        try:
            problem = Problem.objects.get(id=data["problem_id"], contest_id=data.get("contest_id"), visible=True)
        except Problem.DoesNotExist:
            return self.error("Problem not exist")
        if data["language"] not in problem.languages:
            return self.error(f"{data['language']} is not allowed in the problem")
        # Per-profile language policy (account/profiles.py), e.g. competitors get ICPC languages only
        if not is_language_allowed(request.user, data["language"]):
            return self.error("%s is not allowed for your user profile" % data["language"])
        # Team mode (OPS-2): a student submits as a member of their team; the team's rank counts it
        team_id = None
        if data.get("contest_id") and self.contest.team_mode and not request.user.is_contest_admin(self.contest):
            membership = TeamMember.objects.filter(contest_id=self.contest.id, user_id=request.user.id).first()
            if membership is None:
                return self.error("Join a team of this activity before submitting")
            team_id = membership.team_id
        submission = Submission.objects.create(user_id=request.user.id,
                                               username=request.user.username,
                                               language=data["language"],
                                               code=data["code"],
                                               problem_id=problem.id,
                                               ip=request.session["ip"],
                                               contest_id=data.get("contest_id"),
                                               team_id=team_id)
        # use this for debug
        # JudgeDispatcher(submission.id, problem.id).judge()
        judge_task.send(submission.id, problem.id)
        if hide_id:
            return self.success()
        else:
            return self.success({"submission_id": submission.id})

    @login_required
    def get(self, request):
        submission_id = request.GET.get("id")
        if not submission_id:
            return self.error("Parameter id doesn't exist")
        try:
            submission = Submission.objects.select_related("problem").get(id=submission_id)
        except Submission.DoesNotExist:
            return self.error("Submission doesn't exist")
        if not submission.check_user_permission(request.user):
            return self.error("No permission for this submission")
        # Results need a 2FA-verified session (account/tfa.py); activities have their own rule
        if submission.contest_id is not None:
            response = contest_tfa_response(request, submission.contest)
            if response:
                return response
        else:
            error = tfa_error(request)
            if error:
                return tfa_error_response(error)
        if is_submission_reviewer(request.user, submission):
            audit(request, AuditKind.SUBMISSION_VIEWED, {"submission_id": submission.id, "author_id": submission.user_id})

        if submission.problem.rule_type == ProblemRuleType.OI or request.user.is_admin_role():
            submission_data = SubmissionModelSerializer(submission).data
        else:
            submission_data = SubmissionSafeModelSerializer(submission).data
            # ACM: the first failed case only, when the activity allows it (task 0011)
            if submission.problem.rule_type == ProblemRuleType.ACM:
                failed = failed_case_info(submission)
                if failed:
                    submission_data["info"] = failed
        # Sharing is disabled (account/access.py): the frontend must not offer it
        submission_data["can_unshare"] = False
        submission_data["shared"] = False
        return self.success(submission_data)

    @validate_serializer(ShareSubmissionSerializer)
    @login_required
    def put(self, request):
        """
        Share submission: disabled. Nobody but the author and their professor may see a submission.
        """
        return self.error("Sharing submissions is disabled")


class SubmissionListAPI(APIView):
    @login_required
    def get(self, request):
        if not request.GET.get("limit"):
            return self.error("Limit is needed")
        if request.GET.get("contest_id"):
            return self.error("Parameter error")
        error = tfa_error(request)
        if error:
            return tfa_error_response(error)

        # Practice submissions: the user's own, always (account/access.py). The old
        # "show all submissions" option, "myself" and "username" filters are ignored.
        submissions = visible_submissions(request.user).filter(contest_id__isnull=True, user_id=request.user.id)\
            .select_related("problem__created_by")
        problem_id = request.GET.get("problem_id")
        result = request.GET.get("result")
        if problem_id:
            try:
                problem = Problem.objects.get(_id=problem_id, contest_id__isnull=True, group_id__isnull=True, visible=True)
            except Problem.DoesNotExist:
                return self.error("Problem doesn't exist")
            submissions = submissions.filter(problem=problem)
        if result:
            submissions = submissions.filter(result=result)
        data = self.paginate_data(request, submissions)
        data["results"] = SubmissionListSerializer(data["results"], many=True, user=request.user).data
        return self.success(data)


class ContestSubmissionListAPI(APIView):
    @check_contest_permission(check_type="submissions")
    def get(self, request):
        if not request.GET.get("limit"):
            return self.error("Limit is needed")

        contest = self.contest
        # Workshops and exams: 2FA, or a result code during a running exam (ROADMAP ACT-6b)
        response = contest_tfa_response(request, contest)
        if response:
            return response
        submissions = visible_submissions(request.user).filter(contest_id=contest.id)\
            .select_related("problem__created_by")
        is_contest_admin = request.user.is_contest_admin(contest)
        problem_id = request.GET.get("problem_id")
        myself = request.GET.get("myself")
        result = request.GET.get("result")
        # Only contest admins may look at other users' submissions (results of others
        # are visible to participants only through the scoreboard)
        username = request.GET.get("username") if is_contest_admin else None
        if problem_id:
            try:
                problem = Problem.objects.get(_id=problem_id, contest_id=contest.id, visible=True)
            except Problem.DoesNotExist:
                return self.error("Problem doesn't exist")
            submissions = submissions.filter(problem=problem)

        if myself and myself == "1":
            submissions = submissions.filter(user_id=request.user.id)
        elif username:
            submissions = submissions.filter(username__icontains=username)
        if result:
            submissions = submissions.filter(result=result)

        # filter the test submissions submitted before contest start
        if contest.status != ContestStatus.CONTEST_NOT_START:
            submissions = submissions.filter(create_time__gte=contest.start_time)

        if not is_contest_admin:
            # Own submissions, and the team's (teammates see each other's in the activity, OPS-2)
            submissions = submissions.filter(Q(user_id=request.user.id) |
                                             Q(team_id__in=user_team_ids(request.user, contest)))

        data = self.paginate_data(request, submissions)
        data["results"] = SubmissionListSerializer(data["results"], many=True, user=request.user).data
        return self.success(data)


class SubmissionExistsAPI(APIView):
    def get(self, request):
        if not request.GET.get("problem_id"):
            return self.error("Parameter error, problem_id is required")
        return self.success(request.user.is_authenticated and
                            Submission.objects.filter(problem_id=request.GET["problem_id"],
                                                      user_id=request.user.id).exists())
