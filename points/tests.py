"""
Points (roadmap PTS-1 and PTS-2): points per group, first Accepted only, practice only, hints, the professor's
redemptions with a reason, the ledger rules and who may see what.
"""
import os
import shutil
import tempfile
from datetime import timedelta
from types import SimpleNamespace

from django.test import override_settings
from django.utils import timezone

from audit.models import AuditEvent
from contest.models import Contest
from group.models import Group, GroupMembership, GroupRole
from points.models import (GroupPointRule, GroupProblem, PointReason, PointTransaction, balance_of)
from points.services import award_first_accepted, redeem, unlock_test_case
from problem.models import Problem
from submission.models import JudgeStatus, Submission
from utils.api import APIError
from utils.api.tests import APITestCase


class PointsBase(APITestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.case_dir = os.path.join(self.tmp, "tc1")
        os.makedirs(self.case_dir)
        with open(os.path.join(self.case_dir, "1.in"), "w") as f:
            f.write("1 2\n")
        with open(os.path.join(self.case_dir, "1.out"), "w") as f:
            f.write("3\n")
        self.override = override_settings(TEST_CASE_DIR=self.tmp)
        self.override.enable()
        self.professor = self.create_admin(username="prof", password="pass", login=False)
        self.student = self.create_user("student", "pass", login=False)
        self.other = self.create_user("other", "pass", login=False)
        self.group = Group.objects.create(name="A", term="2026-2", created_by=self.professor)
        GroupMembership.objects.create(group=self.group, user=self.student, role=GroupRole.STUDENT)
        GroupMembership.objects.create(group=self.group, user=self.other, role=GroupRole.STUDENT)
        GroupMembership.objects.create(group=self.group, user=self.professor, role=GroupRole.PROFESSOR)
        self.problem = self.make_problem("P1", "Low")
        GroupProblem.objects.create(group=self.group, problem=self.problem)

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make_problem(self, _id, difficulty, test_case_id="tc1", **extra):
        values = dict(_id=_id, title=_id, description="", input_description="", output_description="",
                      samples=[], test_case_id=test_case_id, test_case_score=[{"input_name": "1.in",
                                                                               "output_name": "1.out",
                                                                               "score": 0}],
                      languages=["C++"], template={}, created_by=self.professor, time_limit=1000,
                      memory_limit=256, rule_type="ACM", difficulty=difficulty)
        values.update(extra)
        return Problem.objects.create(**values)

    def submit(self, user, result, problem=None, contest=None):
        return Submission.objects.create(problem=problem or self.problem, user_id=user.id, username=user.username,
                                         code="x", language="C++", result=result, contest=contest)

    def balance(self, user, group=None):
        return balance_of(user, group or self.group)


class FirstAcceptedTest(PointsBase):
    def test_first_accepted_pays_the_group_table_once(self):
        self.assertEqual(award_first_accepted(self.submit(self.student, JudgeStatus.ACCEPTED), self.problem),
                         [self.group.id])
        self.assertEqual(award_first_accepted(self.submit(self.student, JudgeStatus.ACCEPTED), self.problem), [])
        self.assertEqual(self.balance(self.student), 5)  # Low = 5 by default

    def test_group_table_changes_the_points_of_later_problems(self):
        GroupPointRule.objects.create(group=self.group, difficulty="Mid", points=12)
        mid = self.make_problem("P2", "Mid", test_case_id="tc2")
        GroupProblem.objects.create(group=self.group, problem=mid)
        award_first_accepted(self.submit(self.student, JudgeStatus.ACCEPTED, problem=mid), mid)
        self.assertEqual(self.balance(self.student), 12)

    def test_override_per_problem_wins_over_the_table(self):
        GroupProblem.objects.filter(problem=self.problem).update(points_override=3)
        award_first_accepted(self.submit(self.student, JudgeStatus.ACCEPTED), self.problem)
        self.assertEqual(self.balance(self.student), 3)

    def test_wrong_answer_then_accepted_pays(self):
        self.assertEqual(award_first_accepted(self.submit(self.student, JudgeStatus.WRONG_ANSWER), self.problem), [])
        award_first_accepted(self.submit(self.student, JudgeStatus.ACCEPTED), self.problem)
        self.assertEqual(self.balance(self.student), 5)

    def test_contest_submission_never_pays(self):
        # The guard runs before any query, so a plain object is enough here
        contest_ac = SimpleNamespace(contest_id=1, result=JudgeStatus.ACCEPTED, user_id=self.student.id, id="x")
        self.assertEqual(award_first_accepted(contest_ac, self.problem), [])
        self.assertEqual(self.balance(self.student), 0)

    def test_problem_not_in_group_practice_pays_nothing(self):
        loose = self.make_problem("P9", "High", test_case_id="tc9")
        award_first_accepted(self.submit(self.student, JudgeStatus.ACCEPTED, problem=loose), loose)
        self.assertEqual(self.balance(self.student), 0)

    def test_professor_and_outsiders_do_not_earn(self):
        outsider = self.create_user("outsider", "pass", login=False)
        award_first_accepted(self.submit(outsider, JudgeStatus.ACCEPTED), self.problem)
        award_first_accepted(self.submit(self.professor, JudgeStatus.ACCEPTED), self.problem)
        self.assertEqual(self.balance(outsider), 0)
        self.assertEqual(self.balance(self.professor), 0)

    def test_points_are_separate_per_group(self):
        other_group = Group.objects.create(name="B", term="2026-2", created_by=self.professor)
        GroupMembership.objects.create(group=other_group, user=self.student, role=GroupRole.STUDENT)
        GroupProblem.objects.create(group=other_group, problem=self.problem, points_override=8)
        award_first_accepted(self.submit(self.student, JudgeStatus.ACCEPTED), self.problem)
        self.assertEqual(self.balance(self.student, self.group), 5)
        self.assertEqual(self.balance(self.student, other_group), 8)

    def test_one_row_per_user_problem_and_group(self):
        PointTransaction.objects.create(user_id=self.student.id, group=self.group, amount=5,
                                        reason=PointReason.FIRST_ACCEPTED, problem_id=self.problem.id)
        from django.db import IntegrityError, transaction
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                PointTransaction.objects.create(user_id=self.student.id, group=self.group, amount=5,
                                                reason=PointReason.FIRST_ACCEPTED, problem_id=self.problem.id)


class LedgerTest(PointsBase):
    def test_ledger_is_append_only(self):
        row = PointTransaction.objects.create(user_id=self.student.id, group=self.group, amount=5, reason="manual")
        row.amount = 500
        with self.assertRaises(PermissionError):
            row.save()
        with self.assertRaises(PermissionError):
            row.delete()
        self.assertEqual(PointTransaction.objects.get(id=row.id).amount, 5)


class RedeemTest(PointsBase):
    def earn(self, user, amount=5):
        PointTransaction.objects.create(user_id=user.id, group=self.group, amount=amount,
                                        reason=PointReason.FIRST_ACCEPTED, problem_id=self.problem.id)

    def test_professor_redeems_with_a_reason(self):
        self.earn(self.student, 10)
        row = redeem(self.professor, self.group, self.student, 4, "  Bonus quiz 3  ")
        self.assertEqual(row.amount, -4)
        self.assertEqual(row.reason, PointReason.REDEMPTION)
        self.assertEqual(row.actor_id, self.professor.id)
        self.assertEqual(row.note, "Bonus quiz 3")
        self.assertEqual(self.balance(self.student), 6)

    def test_cannot_redeem_more_than_the_group_balance(self):
        self.earn(self.student, 5)
        with self.assertRaises(APIError) as ctx:
            redeem(self.professor, self.group, self.student, 6, "too much")
        self.assertEqual(ctx.exception.err, "insufficient-points")
        self.assertEqual(self.balance(self.student), 5)

    def test_balance_of_one_group_cannot_pay_another(self):
        other_group = Group.objects.create(name="B", term="2026-2", created_by=self.professor)
        GroupMembership.objects.create(group=other_group, user=self.student, role=GroupRole.STUDENT)
        self.earn(self.student, 5)
        with self.assertRaises(APIError):
            redeem(self.professor, other_group, self.student, 1, "wrong group")

    def test_reason_and_amount_are_required(self):
        self.earn(self.student, 5)
        for amount, note in ((0, "x"), (2, ""), (2, "   "), (2.5, "x")):
            with self.assertRaises(APIError):
                redeem(self.professor, self.group, self.student, amount, note)
        self.assertEqual(self.balance(self.student), 5)

    def test_only_active_students_of_the_group(self):
        self.earn(self.student, 5)
        outsider = self.create_user("outsider", "pass", login=False)
        with self.assertRaises(APIError) as ctx:
            redeem(self.professor, self.group, outsider, 1, "not in the group")
        self.assertEqual(ctx.exception.err, "not-a-student")

    def test_professor_api_and_audit(self):
        self.earn(self.student, 5)
        self.client.login(username="prof", password="pass")
        self.mark_tfa_verified()
        resp = self.client.post(self.reverse("points_redeem_api"),
                                {"group_id": self.group.id, "username": "student", "amount": 3, "note": "Exam bonus"},
                                format="json")
        self.assertSuccess(resp)
        self.assertEqual(self.balance(self.student), 2)
        self.assertTrue(AuditEvent.objects.filter(kind="points_redeemed").exists())
        self.assertNotIn("Exam bonus", str(list(AuditEvent.objects.values_list("data", flat=True))))

    def test_student_cannot_redeem(self):
        self.earn(self.student, 5)
        self.client.login(username="student", password="pass")
        self.mark_tfa_verified()
        resp = self.client.post(self.reverse("points_redeem_api"),
                                {"group_id": self.group.id, "username": "student", "amount": 1, "note": "me"},
                                format="json")
        self.assertFailed(resp)
        self.assertEqual(self.balance(self.student), 5)


class HintTest(PointsBase):
    def setUp(self):
        super().setUp()
        self.problem.buyable_cases = {"1.in": 4}
        self.problem.save()
        self.earn(self.student, 10)

    def earn(self, user, amount):
        PointTransaction.objects.create(user_id=user.id, group=self.group, amount=amount,
                                        reason=PointReason.FIRST_ACCEPTED, problem_id=self.problem.id)

    def test_buying_a_case_takes_points_and_returns_it(self):
        content = unlock_test_case(None, self.student, self.problem, self.group, "1.in")
        self.assertEqual(content["input"], "1 2\n")
        self.assertEqual(content["output"], "3\n")
        self.assertEqual(self.balance(self.student), 6)
        row = PointTransaction.objects.get(reason=PointReason.TEST_CASE_UNLOCK)
        self.assertEqual((row.amount, row.test_case_name, row.actor_id, row.group_id),
                         (-4, "1.in", self.student.id, self.group.id))

    def test_buying_again_is_free(self):
        unlock_test_case(None, self.student, self.problem, self.group, "1.in")
        unlock_test_case(None, self.student, self.problem, self.group, "1.in")
        self.assertEqual(self.balance(self.student), 6)

    def test_refused_without_enough_points_and_nothing_is_written(self):
        GroupProblem.objects.filter(problem=self.problem).delete()
        PointTransaction.objects.filter(user_id=self.student.id).delete()
        self.earn(self.student, 3)
        with self.assertRaises(APIError) as ctx:
            unlock_test_case(None, self.student, self.problem, self.group, "1.in")
        self.assertEqual(ctx.exception.err, "insufficient-points")
        self.assertEqual(self.balance(self.student), 3)
        self.assertFalse(PointTransaction.objects.filter(reason=PointReason.TEST_CASE_UNLOCK).exists())

    def test_only_cases_marked_for_sale(self):
        with self.assertRaises(APIError) as ctx:
            unlock_test_case(None, self.student, self.problem, self.group, "2.in")
        self.assertEqual(ctx.exception.err, "not-buyable")

    def test_never_for_activity_problems(self):
        contest = Contest.objects.create(title="c", description="d", real_time_rank=False, password=None,
                                         rule_type="ACM", kind="workshop", created_by=self.professor,
                                         start_time=timezone.now(), end_time=timezone.now() + timedelta(hours=1))
        copy = self.make_problem("P1c", "Low", test_case_id="tc1", contest=contest, buyable_cases={"1.in": 1})
        with self.assertRaises(APIError) as ctx:
            unlock_test_case(None, self.student, copy, self.group, "1.in")
        self.assertEqual(ctx.exception.err, "hints-not-allowed")

    def test_refused_while_an_exam_sharing_the_cases_is_not_finished(self):
        exam = Contest.objects.create(title="e", description="d", real_time_rank=False, password=None,
                                      rule_type="ACM", kind="exam", created_by=self.professor,
                                      start_time=timezone.now() - timedelta(hours=1),
                                      end_time=timezone.now() + timedelta(hours=1))
        self.make_problem("EX1", "Low", test_case_id="tc1", contest=exam)
        with self.assertRaises(APIError) as ctx:
            unlock_test_case(None, self.student, self.problem, self.group, "1.in")
        self.assertEqual(ctx.exception.err, "hint-locked")
        exam.end_time = timezone.now() - timedelta(minutes=1)
        exam.save()
        unlock_test_case(None, self.student, self.problem, self.group, "1.in")
        self.assertEqual(self.balance(self.student), 6)

    def test_only_active_students_of_the_group(self):
        with self.assertRaises(APIError) as ctx:
            unlock_test_case(None, self.professor, self.problem, self.group, "1.in")
        self.assertEqual(ctx.exception.err, "not-a-student")

    def test_hints_api_shows_content_only_of_bought_cases(self):
        self.client.login(username="student", password="pass")
        self.mark_tfa_verified()
        resp = self.client.get(self.reverse("points_hints_api"), {"problem_id": self.problem.id})
        self.assertSuccess(resp)
        self.assertFalse(resp.data["data"]["cases"][0]["unlocked"])
        self.assertNotIn("input", resp.data["data"]["cases"][0])
        resp = self.client.post(self.reverse("points_hint_unlock_api"),
                                {"problem_id": self.problem.id, "group_id": self.group.id, "input_name": "1.in"},
                                format="json")
        self.assertSuccess(resp)
        resp = self.client.get(self.reverse("points_hints_api"), {"problem_id": self.problem.id})
        self.assertTrue(resp.data["data"]["cases"][0]["unlocked"])
        self.assertEqual(resp.data["data"]["cases"][0]["output"], "3\n")


class ProfessorViewTest(PointsBase):
    def test_professor_sees_each_student_balance_earned_and_spent(self):
        PointTransaction.objects.create(user_id=self.student.id, group=self.group, amount=10,
                                        reason=PointReason.FIRST_ACCEPTED, problem_id=self.problem.id)
        redeem(self.professor, self.group, self.student, 4, "quiz bonus")
        self.client.login(username="prof", password="pass")
        self.mark_tfa_verified()
        data = self.client.get(self.reverse("points_group_api"), {"group_id": self.group.id}).data["data"]
        row = [s for s in data["students"] if s["username"] == "student"][0]
        self.assertEqual((row["balance"], row["earned"], row["spent"]), (6, 10, -4))
        ledger = self.client.get(self.reverse("points_ledger_api"),
                                 {"group_id": self.group.id, "reason": "redemption"}).data["data"]
        self.assertEqual(ledger["total"], 1)
        self.assertEqual(ledger["results"][0]["note"], "quiz bonus")
        self.assertEqual(ledger["results"][0]["username"], "student")

    def test_other_professors_and_students_are_refused(self):
        self.create_admin(username="prof2", password="pass", login=False)
        self.client.login(username="prof2", password="pass")
        self.mark_tfa_verified()
        resp = self.client.get(self.reverse("points_group_api"), {"group_id": self.group.id})
        self.assertFailed(resp)

    def test_student_balances_are_listed_per_group(self):
        PointTransaction.objects.create(user_id=self.student.id, group=self.group, amount=5,
                                        reason=PointReason.FIRST_ACCEPTED, problem_id=self.problem.id)
        self.client.login(username="student", password="pass")
        self.mark_tfa_verified()
        data = self.client.get(self.reverse("points_api")).data["data"]
        self.assertEqual(data["groups"], [{"id": self.group.id, "name": "A", "term": "2026-2", "balance": 5}])
