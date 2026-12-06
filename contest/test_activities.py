"""
Activities (roadmap ACT-1 to ACT-6b). Each rule of "who sees what" for contests,
workshops and exams has its case here. Fixture: group G (professor prof, students s1
and s2), an exam for G, a student s4 outside G, a student s3 without 2FA.
"""
from datetime import timedelta

from django.utils import timezone

from account.access import can_copy_problem
from audit.models import AuditEvent, AuditKind
from contest.activity import hash_code, problem_order
from contest.kinds import ActivityKind, get_kind
from contest.models import ActivityParticipant, Contest
from group.models import Group, GroupMembership, GroupRole
from problem.models import Problem
from utils.api.tests import APITestCase
from utils.constants import ContestRuleType

PROBLEM = {"_id": "P1", "title": "t", "description": "<p>statement</p>", "input_description": "i",
           "output_description": "o", "time_limit": 1000, "memory_limit": 256, "difficulty": "Low",
           "visible": True, "languages": ["C++"], "template": {}, "samples": [{"input": "1", "output": "1"}],
           "spj": False, "test_case_id": "x", "test_case_score": [], "rule_type": "ACM", "hint": "", "source": ""}

ACCESS = "ABCDEFGH"
RESULT_CODES = ["AAAAA", "BBBBB", "CCCCC"]


class ActivityFixture(APITestCase):
    def setUp(self):
        self.prof = self.create_admin("prof", "pass", login=False)
        self.s1 = self.create_user("s1", "pass", login=False)
        self.s2 = self.create_user("s2", "pass", login=False)
        self.s3 = self.create_user("s3", "pass", login=False, tfa=False)
        self.s4 = self.create_user("s4", "pass", login=False)
        self.group = Group.objects.create(name="G", created_by=self.prof)
        GroupMembership.objects.create(group=self.group, user=self.prof, role=GroupRole.PROFESSOR)
        for student in (self.s1, self.s2, self.s3):
            GroupMembership.objects.create(group=self.group, user=student, role=GroupRole.STUDENT)
        self.exam = self.make_activity(ActivityKind.EXAM)
        self.problem = Problem.objects.create(created_by=self.prof, contest=self.exam, **PROBLEM)
        ActivityParticipant.objects.create(
            contest=self.exam, user=self.s1, access_code_hash=hash_code(ACCESS),
            result_code_hashes=[hash_code(c) for c in RESULT_CODES])

    def make_activity(self, kind, running=True, shuffle=False, groups=True, ip_ranges=None):
        start, end = (timezone.now() - timedelta(hours=1), timezone.now() + timedelta(hours=1)) if running \
            else (timezone.now() + timedelta(hours=1), timezone.now() + timedelta(hours=2))
        contest = Contest.objects.create(title=f"{kind} test", description="d", real_time_rank=True,
                                         rule_type=ContestRuleType.ACM, start_time=start, end_time=end,
                                         created_by=self.prof, kind=kind, shuffle_problems=shuffle,
                                         visible=True, allowed_ip_ranges=ip_ranges or [])
        if groups:
            contest.participant_groups.add(self.group)
        return contest

    def login(self, user, tfa=True):
        self.client.logout()
        self.client.force_login(user)
        if tfa:
            self.mark_tfa_verified()

    def enter_exam(self):
        return self.client.post(self.reverse("activity_access_code_api"),
                                data={"contest_id": self.exam.id, "code": ACCESS}, format="json")


class KindsTest(ActivityFixture):
    def test_unknown_kind_is_a_contest(self):
        self.assertEqual(get_kind("bogus").key, ActivityKind.CONTEST)
        self.assertEqual(get_kind("").key, ActivityKind.CONTEST)

    def test_exam_flags(self):
        flags = get_kind(ActivityKind.EXAM)
        self.assertFalse(flags.scoreboard)
        self.assertTrue(flags.hides_statements)
        self.assertTrue(flags.requires_access_code)
        self.assertTrue(flags.result_codes)

    def test_problem_order_is_stable_and_shuffled_only_when_on(self):
        problems = [Problem.objects.create(created_by=self.prof, contest=self.exam, _id=f"P{i}",
                                           **{k: v for k, v in PROBLEM.items() if k != "_id"})
                    for i in range(2, 8)]
        first = [p._id for p in problem_order(self.exam, self.s1, problems)]
        again = [p._id for p in problem_order(self.exam, self.s1, problems)]
        self.assertEqual(first, again)
        plain = self.make_activity(ActivityKind.WORKSHOP, shuffle=False)
        self.assertEqual([p._id for p in problem_order(plain, self.s1, problems)], [p._id for p in problems])
        mixed = self.make_activity(ActivityKind.WORKSHOP, shuffle=True)
        shuffled = [p._id for p in problem_order(mixed, self.s1, problems)]
        self.assertEqual(sorted(shuffled), sorted(p._id for p in problems))


class VisibilityTest(ActivityFixture):
    def test_member_sees_exam_in_list_outsider_does_not(self):
        self.login(self.s1)
        resp = self.client.get(self.reverse("contest_list_api"), data={"limit": 50})
        ids = [c["id"] for c in resp.data["data"]["results"]]
        self.assertIn(self.exam.id, ids)
        self.login(self.s4)
        resp = self.client.get(self.reverse("contest_list_api"), data={"limit": 50})
        ids = [c["id"] for c in resp.data["data"]["results"]]
        self.assertNotIn(self.exam.id, ids)
        resp = self.client.get(self.reverse("contest_api"), data={"id": self.exam.id})
        self.assertFailed(resp, "Contest does not exist")

    def test_exam_problem_never_copied_out(self):
        self.assertFalse(can_copy_problem(self.prof, self.problem))
        self.assertFalse(can_copy_problem(self.s1, self.problem))

    def test_ip_range_applies_to_problems(self):
        ranged = self.make_activity(ActivityKind.WORKSHOP, ip_ranges=["10.0.0.0/8"])
        self.login(self.s1)
        resp = self.client.get(self.reverse("contest_problem_api"), data={"contest_id": ranged.id})
        self.assertFailed(resp, "Your IP is not allowed in this contest")


class ExamAccessTest(ActivityFixture):
    def test_statements_hidden_then_shown_to_professor(self):
        self.login(self.s1)
        self.assertSuccess(self.enter_exam())
        resp = self.client.get(self.reverse("contest_problem_api"), data={"contest_id": self.exam.id})
        self.assertSuccess(resp)
        self.assertNotIn("description", resp.data["data"][0])
        self.assertIn("languages", resp.data["data"][0])
        self.login(self.prof)
        resp = self.client.get(self.reverse("contest_problem_api"), data={"contest_id": self.exam.id})
        self.assertIn("description", resp.data["data"][0])

    def test_problems_need_the_access_code(self):
        self.login(self.s1)
        resp = self.client.get(self.reverse("contest_problem_api"), data={"contest_id": self.exam.id})
        self.assertFailed(resp, "access-code-required")

    def test_wrong_access_code_refused(self):
        self.login(self.s1)
        resp = self.client.post(self.reverse("activity_access_code_api"),
                                data={"contest_id": self.exam.id, "code": "ZZZZZZZZ"}, format="json")
        self.assertFailed(resp, "Wrong access code")
        self.assertTrue(AuditEvent.objects.filter(kind=AuditKind.ACTIVITY_CODE_CHECKED).exists())

    def test_student_without_participant_row_cannot_enter(self):
        self.login(self.s2)
        resp = self.client.post(self.reverse("activity_access_code_api"),
                                data={"contest_id": self.exam.id, "code": ACCESS}, format="json")
        self.assertFailed(resp)

    def test_print_sheets_replace_codes(self):
        self.login(self.prof)
        resp = self.client.post(self.reverse("activity_print_sheets_api"),
                                data={"contest_id": self.exam.id}, format="json")
        self.assertSuccess(resp)
        self.assertEqual(resp.data["data"]["count"], 3)
        html = resp.data["data"]["html"]
        self.assertIn("Access code", html)
        self.assertIn("statement", html)
        old = ActivityParticipant.objects.get(contest=self.exam, user=self.s1).access_code_hash
        self.assertNotEqual(old, hash_code(ACCESS))
        self.assertNotIn(old, html)
        self.client.post(self.reverse("activity_print_sheets_api"), data={"contest_id": self.exam.id}, format="json")
        self.assertNotEqual(ActivityParticipant.objects.get(contest=self.exam, user=self.s1).access_code_hash, old)

    def test_student_cannot_print_sheets(self):
        self.login(self.s1)
        resp = self.client.post(self.reverse("activity_print_sheets_api"),
                                data={"contest_id": self.exam.id}, format="json")
        self.assertFailed(resp)


class ResultsTest(ActivityFixture):
    def test_workshop_has_no_scoreboard_for_students(self):
        workshop = self.make_activity(ActivityKind.WORKSHOP)
        self.login(self.s1)
        resp = self.client.get(self.reverse("contest_rank_api"), data={"contest_id": workshop.id})
        self.assertFailed(resp, "This activity has no scoreboard")
        self.login(self.prof)
        resp = self.client.get(self.reverse("contest_rank_api"), data={"contest_id": workshop.id})
        self.assertSuccess(resp)

    def test_exam_result_code_asked_during_exam(self):
        self.login(self.s1)
        self.assertSuccess(self.enter_exam())
        resp = self.client.get(self.reverse("contest_submission_list_api"),
                               data={"limit": 10, "contest_id": self.exam.id})
        self.assertEqual(resp.data["error"], "exam-code-required")
        index = resp.data["data"]["index"]
        self.assertIn(index, (1, 2, 3))
        wrong = self.client.post(self.reverse("exam_result_code_api"),
                                 data={"contest_id": self.exam.id, "code": "ZZZZZ"}, format="json")
        self.assertFailed(wrong)
        ok = self.client.post(self.reverse("exam_result_code_api"),
                              data={"contest_id": self.exam.id, "code": RESULT_CODES[index - 1]}, format="json")
        self.assertSuccess(ok)
        resp = self.client.get(self.reverse("contest_submission_list_api"),
                               data={"limit": 10, "contest_id": self.exam.id})
        self.assertSuccess(resp)

    def test_workshop_needs_2fa_setup(self):
        workshop = self.make_activity(ActivityKind.WORKSHOP)
        self.login(self.s3, tfa=False)
        resp = self.client.get(self.reverse("contest_submission_list_api"),
                               data={"limit": 10, "contest_id": workshop.id})
        self.assertEqual(resp.data["error"], "tfa-setup-required")

    def test_contest_needs_no_2fa(self):
        plain = self.make_activity(ActivityKind.CONTEST, groups=False)
        self.login(self.s3, tfa=False)
        resp = self.client.get(self.reverse("contest_submission_list_api"),
                               data={"limit": 10, "contest_id": plain.id})
        self.assertSuccess(resp)
