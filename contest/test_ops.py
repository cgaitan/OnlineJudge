"""
Contest operations, OPS-4: submissions by IP per activity, for the activity's admins.
"""
from audit.models import AuditEvent, AuditKind
from account.single_session import SESSION_REPLACED
from submission.models import Submission
from contest.kinds import ActivityKind
from contest.test_activities import ActivityFixture, PROBLEM
from problem.models import Problem


class IpReportTest(ActivityFixture):
    def setUp(self):
        super().setUp()
        self.activity = self.make_activity(ActivityKind.WORKSHOP)
        problem = Problem.objects.create(created_by=self.prof, contest=self.activity, **PROBLEM)
        for user, ip in [(self.s1, "10.1.1.1"), (self.s1, "10.1.1.1"), (self.s2, "10.1.1.1"),
                         (self.s3, "10.2.2.2")]:
            Submission.objects.create(contest=self.activity, problem=problem, user_id=user.id,
                                      username=user.username, code="x", language="C++", ip=ip)

    def test_ip_used_by_two_students_is_flagged(self):
        self.login(self.prof)
        resp = self.client.get(self.reverse("activity_ip_report_api"), data={"contest_id": self.activity.id})
        self.assertSuccess(resp)
        rows = resp.data["data"]
        self.assertEqual(rows[0]["ip"], "10.1.1.1")
        self.assertTrue(rows[0]["flagged"])
        self.assertEqual(rows[0]["users"], ["s1", "s2"])
        self.assertEqual(rows[0]["submissions"], 3)
        self.assertFalse(rows[1]["flagged"])

    def test_csv_download(self):
        self.login(self.prof)
        resp = self.client.get(self.reverse("activity_ip_report_api"),
                               data={"contest_id": self.activity.id, "download_csv": 1})
        text = resp.content.decode()
        self.assertIn("10.1.1.1,3,2,yes,s1;s2", text)

    def test_student_cannot_read_the_report(self):
        self.login(self.s1)
        resp = self.client.get(self.reverse("activity_ip_report_api"), data={"contest_id": self.activity.id})
        self.assertFailed(resp)


class ResetSessionTest(ActivityFixture):
    """An activity admin closes a student's sessions (roadmap OPS-3, so a student can switch computers or teams)."""

    def setUp(self):
        super().setUp()
        self.activity = self.make_activity(ActivityKind.WORKSHOP)
        self.login_url = self.reverse("user_login_api")
        self.profile_url = self.reverse("user_profile_api")
        self.reset_url = self.reverse("activity_reset_session_api")

    def student_browser(self, username):
        from rest_framework.test import APIClient
        browser = APIClient()
        browser.post(self.login_url, data={"username": username, "password": "pass"}, format="json")
        browser.get(self.profile_url)
        return browser

    def test_professor_closes_the_student_sessions(self):
        browser = self.student_browser("s3")
        self.assertTrue(browser.get(self.profile_url).data["data"]["user"])
        self.login(self.prof)
        resp = self.client.post(self.reset_url, data={"contest_id": self.activity.id, "username": "s3"},
                                format="json")
        self.assertSuccess(resp)
        self.assertEqual(resp.data["data"]["closed"], 1)
        self.assertEqual(browser.get(self.profile_url).data["error"], SESSION_REPLACED)
        self.assertTrue(AuditEvent.objects.filter(kind=AuditKind.SESSION_RESET, data__target_id=self.s3.id).exists())

    def test_reset_frees_the_student_for_a_new_login_during_an_exam(self):
        from contest.models import ActivityParticipant
        from contest.activity import hash_code
        exam = self.make_activity(ActivityKind.EXAM)
        ActivityParticipant.objects.create(contest=exam, user=self.s3, access_code_hash=hash_code("ABCDEFGH"),
                                           result_code_hashes=[])
        self.student_browser("s3")
        self.login(self.prof)
        self.assertFailed(self.client.post(self.reset_url, data={"contest_id": exam.id, "username": "s4"},
                                           format="json"))
        self.assertSuccess(self.client.post(self.reset_url, data={"contest_id": exam.id, "username": "s3"},
                                            format="json"))
        from rest_framework.test import APIClient
        resp = APIClient().post(self.login_url, data={"username": "s3", "password": "pass"}, format="json")
        self.assertSuccess(resp)

    def test_student_cannot_reset_and_outsider_is_refused(self):
        self.login(self.s1)
        self.assertFailed(self.client.post(self.reset_url, data={"contest_id": self.activity.id, "username": "s2"},
                                           format="json"))
        self.login(self.prof)
        self.assertFailed(self.client.post(self.reset_url, data={"contest_id": self.activity.id, "username": "s4"},
                                           format="json"))
