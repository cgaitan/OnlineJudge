from account.access import can_view_submission
from account.decorators import admin_role_required
from judge.tasks import judge_task
from utils.api import APIView
from ..models import Submission


class SubmissionRejudgeAPI(APIView):
    """
    Judge a submission again.
    - Practice: a super admin may rejudge any of them; a professor the ones they can see
      (their own and their students', account/access.py).
    - Activity: only the activity's admins (creator, super admin, professors of its groups).
      The activity's results are recalculated from its submissions (contest/rejudge.py).
    """

    @admin_role_required
    def get(self, request):
        id = request.GET.get("id")
        if not id:
            return self.error("Parameter error, id is required")
        try:
            submission = Submission.objects.select_related("problem", "contest").get(id=id)
        except Submission.DoesNotExist:
            return self.error("Submission does not exists")
        if submission.contest_id is not None:
            allowed = request.user.is_contest_admin(submission.contest)
        else:
            allowed = can_view_submission(request.user, submission)
        if not allowed:
            return self.error("Submission does not exists")
        submission.statistic_info = {}
        submission.save()

        judge_task.send(submission.id, submission.problem.id)
        return self.success()
