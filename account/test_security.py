"""
Security baseline (roadmap Phase 0): who sees submissions, problem copy rules,
mandatory 2FA, audit log.
"""
from copy import deepcopy
from datetime import timedelta

from django.utils import timezone
from otpauth import OtpAuth

from account.models import ProblemPermission, User
from account.tfa import RECOVERY_CODE_COUNT
from audit.models import AuditEvent, AuditKind
from contest.models import Contest
from problem.models import Problem
from submission.models import Submission
from utils.api.tests import APITestCase
from utils.constants import ContestRuleType

PROBLEM = {"_id": "P1", "title": "t", "description": "<p>d</p>", "input_description": "i",
           "output_description": "o", "time_limit": 1000, "memory_limit": 256, "difficulty": "Low",
           "visible": True, "languages": ["C++"], "template": {}, "samples": [{"input": "1", "output": "1"}],
           "spj": False, "test_case_id": "x", "test_case_score": [], "rule_type": "ACM", "hint": "", "source": ""}


class SecurityFixture(APITestCase):
    """Two professors, two students, a super admin; a public problem and a contest of professor A."""

    def setUp(self):
        self.root = self.create_super_admin("root", "root", login=False)
        self.prof_a = self.create_admin("prof_a", "pass", login=False)
        self.prof_b = self.create_admin("prof_b", "pass", login=False)
        self.prof_all = self.create_admin("prof_all", "pass", login=False)
        self.prof_all.problem_permission = ProblemPermission.ALL
        self.prof_all.save()
        self.s1 = self.create_user("s1", "pass", login=False)
        self.s2 = self.create_user("s2", "pass", login=False)

        self.public_problem = Problem.objects.create(created_by=self.prof_a, **PROBLEM)
        now = timezone.now()
        self.contest = Contest.objects.create(title="c", description="d", real_time_rank=True, password=None,
                                              rule_type=ContestRuleType.ACM, start_time=now - timedelta(hours=1),
                                              end_time=now + timedelta(hours=1), created_by=self.prof_a,
                                              allowed_ip_ranges=[])
        contest_problem = deepcopy(PROBLEM)
        contest_problem["_id"] = "C1"
        self.contest_problem = Problem.objects.create(created_by=self.prof_a, contest=self.contest, **contest_problem)

        self.practice_sub = Submission.objects.create(user_id=self.s1.id, username="s1", code="secret code",
                                                      language="C++", problem=self.public_problem)
        self.contest_sub = Submission.objects.create(user_id=self.s1.id, username="s1", code="secret contest code",
                                                     language="C++", problem=self.contest_problem,
                                                     contest=self.contest)

    def login(self, username, verified=True):
        self.client.logout()
        self.client.login(username=username, password="root" if username == "root" else "pass")
        self.mark_tfa_verified(verified)

    def get_submission(self, submission):
        return self.client.get(self.reverse("submission_api"), data={"id": submission.id})


class SubmissionPrivacyTest(SecurityFixture):
    def test_author_sees_own_practice_submission(self):
        self.login("s1")
        resp = self.get_submission(self.practice_sub)
        self.assertSuccess(resp)
        self.assertEqual(resp.data["data"]["code"], "secret code")

    def test_nobody_else_sees_practice_submission(self):
        # other student, problem creator, professor with "All" permission
        for username in ("s2", "prof_a", "prof_all"):
            self.login(username)
            self.assertFailed(self.get_submission(self.practice_sub), "No permission for this submission")

    def test_sharing_is_ignored_and_disabled(self):
        self.practice_sub.shared = True
        self.practice_sub.save()
        self.public_problem.share_submission = True
        self.public_problem.save()
        self.login("s2")
        self.assertFailed(self.get_submission(self.practice_sub))
        self.login("s1")
        resp = self.client.put(self.reverse("submission_api"), data={"id": self.practice_sub.id, "shared": True})
        self.assertFailed(resp, "Sharing submissions is disabled")

    def test_super_admin_sees_and_is_audited(self):
        self.login("root")
        self.assertSuccess(self.get_submission(self.practice_sub))
        self.assertTrue(AuditEvent.objects.filter(kind=AuditKind.SUBMISSION_VIEWED, username="root").exists())

    def test_contest_owner_sees_contest_submission_other_professor_does_not(self):
        self.login("prof_a")
        self.assertSuccess(self.get_submission(self.contest_sub))
        self.login("prof_b")
        self.assertFailed(self.get_submission(self.contest_sub))
        self.login("s2")
        self.assertFailed(self.get_submission(self.contest_sub))

    def test_practice_list_only_own_even_with_username_filter(self):
        self.login("s2")
        resp = self.client.get(self.reverse("submission_list_api"),
                               data={"limit": 10, "username": "s1", "myself": "0"})
        self.assertSuccess(resp)
        self.assertEqual(resp.data["data"]["total"], 0)

    def test_practice_list_requires_login(self):
        self.client.logout()
        resp = self.client.get(self.reverse("submission_list_api"), data={"limit": 10})
        self.assertFailed(resp)

    def test_contest_list_participant_sees_only_own(self):
        self.login("s2")
        resp = self.client.get(self.reverse("contest_submission_list_api"),
                               data={"limit": 10, "contest_id": self.contest.id, "username": "s1"})
        self.assertSuccess(resp)
        self.assertEqual(resp.data["data"]["total"], 0)
        self.login("prof_a")
        resp = self.client.get(self.reverse("contest_submission_list_api"),
                               data={"limit": 10, "contest_id": self.contest.id})
        self.assertEqual(resp.data["data"]["total"], 1)

    def test_other_users_profile_hides_results_and_email(self):
        self.s1.email = "s1@example.com"
        self.s1.save()
        self.s1.userprofile.acm_problems_status = {"problems": {"1": {"status": 0}}}
        self.s1.userprofile.save()
        self.login("s2")
        data = self.client.get(self.reverse("user_profile_api"), data={"username": "s1"}).data["data"]
        self.assertEqual(data["acm_problems_status"], {})
        self.assertNotIn("email", data["user"])


class ProblemCopyTest(SecurityFixture):
    url_name = "add_contest_problem_from_public_api"

    def setUp(self):
        super().setUp()
        now = timezone.now()
        self.contest_b = Contest.objects.create(title="b", description="d", real_time_rank=True, password=None,
                                                rule_type=ContestRuleType.ACM, start_time=now,
                                                end_time=now + timedelta(hours=2), created_by=self.prof_b,
                                                allowed_ip_ranges=[])

    def add(self, contest, problem, display_id="X1"):
        return self.client.post(self.reverse(self.url_name),
                                data={"contest_id": contest.id, "problem_id": problem.id, "display_id": display_id})

    def test_cannot_copy_another_professors_contest_problem(self):
        self.login("prof_b")
        self.assertFailed(self.add(self.contest_b, self.contest_problem))
        self.assertFalse(Problem.objects.filter(contest=self.contest_b).exists())

    def test_cannot_add_into_another_professors_contest(self):
        self.login("prof_b")
        self.assertFailed(self.add(self.contest, self.public_problem))

    def test_can_copy_visible_public_problem_into_own_contest(self):
        self.login("prof_b")
        self.assertSuccess(self.add(self.contest_b, self.public_problem))
        self.assertTrue(AuditEvent.objects.filter(kind=AuditKind.PROBLEM_COPIED, username="prof_b").exists())

    def test_cannot_copy_hidden_public_problem_of_someone_else(self):
        self.public_problem.visible = False
        self.public_problem.save()
        self.login("prof_b")
        self.assertFailed(self.add(self.contest_b, self.public_problem))

    def test_cannot_make_another_professors_contest_problem_public(self):
        self.login("prof_b")
        resp = self.client.post(self.reverse("make_public_api"),
                                data={"id": self.contest_problem.id, "display_id": "NEW1"})
        self.assertFailed(resp)
        self.assertFalse(Problem.objects.filter(_id="NEW1").exists())


class MandatoryTFATest(SecurityFixture):
    def test_practice_results_need_2fa_setup(self):
        self.s1.two_factor_auth = False
        self.s1.save()
        self.login("s1", verified=False)
        resp = self.get_submission(self.practice_sub)
        self.assertEqual(resp.data["error"], "tfa-setup-required")
        resp = self.client.get(self.reverse("submission_list_api"), data={"limit": 10})
        self.assertEqual(resp.data["error"], "tfa-setup-required")

    def test_practice_results_need_verified_session(self):
        self.login("s1", verified=False)
        self.assertEqual(self.get_submission(self.practice_sub).data["error"], "tfa-required")

    def test_contests_do_not_need_2fa(self):
        self.s1.two_factor_auth = False
        self.s1.save()
        self.login("s1", verified=False)
        self.assertSuccess(self.get_submission(self.contest_sub))
        resp = self.client.get(self.reverse("contest_submission_list_api"),
                               data={"limit": 10, "contest_id": self.contest.id})
        self.assertSuccess(resp)

    def test_admin_panel_needs_2fa(self):
        self.prof_a.two_factor_auth = False
        self.prof_a.save()
        self.login("prof_a", verified=False)
        self.assertEqual(self.client.get(self.reverse("problem_admin_api")).data["error"], "tfa-setup-required")
        self.prof_a.two_factor_auth = True
        self.prof_a.save()
        self.assertEqual(self.client.get(self.reverse("problem_admin_api")).data["error"], "tfa-required")
        self.mark_tfa_verified()
        self.assertSuccess(self.client.get(self.reverse("problem_admin_api"), data={"limit": 10}))

    def test_login_with_totp_verifies_session(self):
        self.client.logout()
        code = OtpAuth(self.s1.tfa_token).totp()
        resp = self.client.post(self.reverse("user_login_api"),
                                data={"username": "s1", "password": "pass", "tfa_code": str(code).zfill(6)})
        self.assertSuccess(resp)
        self.assertSuccess(self.get_submission(self.practice_sub))
        self.assertTrue(AuditEvent.objects.filter(kind=AuditKind.LOGIN, username="s1").exists())

    def test_setup_returns_recovery_codes_and_one_works_once(self):
        self.s2.two_factor_auth = False
        self.s2.save()
        self.login("s2", verified=False)
        setup = self.client.get(self.reverse("two_factor_auth_api")).data["data"]
        self.assertIn("secret", setup)
        token = User.objects.get(id=self.s2.id).tfa_token
        resp = self.client.post(self.reverse("two_factor_auth_api"),
                                data={"code": str(OtpAuth(token).totp()).zfill(6)})
        self.assertSuccess(resp)
        codes = resp.data["data"]["recovery_codes"]
        self.assertEqual(len(codes), RECOVERY_CODE_COUNT)
        for c in codes:
            self.assertFalse(set(c) & set("Il1O0"))

        self.client.logout()
        login = {"username": "s2", "password": "pass", "tfa_code": codes[0]}
        self.assertSuccess(self.client.post(self.reverse("user_login_api"), data=login))
        self.client.logout()
        self.assertFailed(self.client.post(self.reverse("user_login_api"), data=login))

    def test_mandatory_2fa_cannot_be_turned_off(self):
        self.login("s1")
        code = str(OtpAuth(self.s1.tfa_token).totp()).zfill(6)
        resp = self.client.put(self.reverse("two_factor_auth_api"), data={"code": code})
        self.assertFailed(resp, "Two-factor authentication is mandatory for your account")

    def test_professor_resets_student_2fa_not_admins(self):
        self.login("prof_a")
        self.assertSuccess(self.client.post(self.reverse("reset_tfa_api"), data={"id": self.s1.id}))
        self.assertFalse(User.objects.get(id=self.s1.id).two_factor_auth)
        self.assertTrue(AuditEvent.objects.filter(kind=AuditKind.TFA_RESET).exists())
        self.assertFailed(self.client.post(self.reverse("reset_tfa_api"), data={"id": self.prof_b.id}))

    def test_admin_edit_cannot_turn_2fa_on(self):
        self.s2.two_factor_auth = False
        self.s2.save()
        self.login("root")
        data = {"id": self.s2.id, "username": "s2", "real_name": "", "email": "s2@example.com", "password": "",
                "profile": "student", "problem_permission": "None", "open_api": False,
                "two_factor_auth": True, "is_disabled": False}
        self.assertSuccess(self.client.put(self.reverse("user_admin_api"), data=data))
        self.assertFalse(User.objects.get(id=self.s2.id).two_factor_auth)


class AuditLogTest(SecurityFixture):
    def test_only_super_admin_lists_events(self):
        self.login("prof_a")
        self.client.get(self.reverse("audit_event_list_api"))
        self.assertFailed(self.client.get(self.reverse("audit_event_list_api"), data={"limit": 10}))
        self.login("root")
        self.assertSuccess(self.client.get(self.reverse("audit_event_list_api"), data={"limit": 10}))

    def test_events_are_append_only(self):
        from audit.models import record
        record(None, AuditKind.LOGIN, {"x": 1})
        event = AuditEvent.objects.first()
        with self.assertRaises(RuntimeError):
            event.save()
        with self.assertRaises(RuntimeError):
            event.delete()
