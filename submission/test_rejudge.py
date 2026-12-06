"""
Rejudge of practice submissions: super admins and professors (admin role) may rejudge the
submissions they can see; students may not; activity submissions are never rejudged here.
"""
from copy import deepcopy
from unittest import mock

from group.models import Group, GroupMembership
from problem.models import Problem
from submission.models import Submission
from submission.tests import DEFAULT_PROBLEM_DATA, DEFAULT_SUBMISSION_DATA
from utils.api.tests import APITestCase


class RejudgeTest(APITestCase):
    def setUp(self):
        self.professor = self.create_admin("prof", "prof123", login=False)
        self.student = self.create_user("stu", "stu123", login=False)
        # The professor sees the students of their group (account/access.py)
        group = Group.objects.create(name="g", created_by=self.professor)
        GroupMembership.objects.create(group=group, user=self.professor, role="professor")
        GroupMembership.objects.create(group=group, user=self.student, role="student")
        data = deepcopy(DEFAULT_PROBLEM_DATA)
        data.pop("tags")
        data["created_by"] = self.professor
        self.problem = Problem.objects.create(**data)
        self.submission = Submission.objects.create(**dict(deepcopy(DEFAULT_SUBMISSION_DATA),
                                                           problem_id=self.problem.id, user_id=self.student.id,
                                                           username="stu"))

    def login(self, user):
        self.client.logout()
        self.client.force_login(user)
        self.mark_tfa_verified()

    def rejudge(self, submission):
        return self.client.get(self.reverse("submission_rejudge_api"), data={"id": submission.id})

    @mock.patch("submission.views.admin.judge_task")
    def test_professor_rejudges_a_students_practice_submission(self, judge_task):
        self.login(self.professor)
        self.assertSuccess(self.rejudge(self.submission))
        judge_task.send.assert_called_once()

    @mock.patch("submission.views.admin.judge_task")
    def test_student_cannot_rejudge(self, judge_task):
        self.login(self.student)
        self.assertFailed(self.rejudge(self.submission))
        judge_task.send.assert_not_called()

    @mock.patch("submission.views.admin.judge_task")
    def test_super_admin_rejudges_any_practice_submission(self, judge_task):
        root = self.create_super_admin("root", "root123", login=False)
        self.login(root)
        self.assertSuccess(self.rejudge(self.submission))
        judge_task.send.assert_called_once()
