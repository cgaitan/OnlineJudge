"""
Task 0011: failed test case for ACM (per activity), the professor sees the failed attempts of
an activity, and the board freeze. Fixture: ActivityFixture (group G, professor prof, students
s1, s2, s3, s4 outside the group, an exam and its problem).
"""
from datetime import timedelta

from django.utils import timezone

from account.access import can_view_submission
from contest.freeze import frozen_rank_rows, is_frozen
from contest.kinds import ActivityKind
from contest.models import Contest
from contest.serializers import ActivityFieldsSerializer  # noqa: F401  (import check)
from contest.test_activities import ActivityFixture
from contest.views.admin import check_freeze
from submission.failed_case import failed_case_info, failed_case_visible, first_failed_case
from submission.models import JudgeStatus, Submission
from utils.constants import ContestRuleType, ContestStatus

CASES_WITH_OUTPUT = [
    {"test_case": 1, "result": 0, "cpu_time": 5, "real_time": 9, "memory": 1000, "signal": 0, "output": "SECRET"},
    {"test_case": 2, "result": -1, "cpu_time": 7, "real_time": 11, "memory": 2000, "signal": 0,
     "output": "SECRET2", "output_md5": "abc", "input_name": "2.in"},
    {"test_case": 3, "result": -1, "cpu_time": 8, "real_time": 12, "memory": 3000, "signal": 0},
]


class FailedCaseRules(ActivityFixture):
    def sub(self, contest, info=None, result=JudgeStatus.WRONG_ANSWER, user=None):
        return Submission.objects.create(contest=contest, problem=self.problem, user_id=(user or self.s1).id,
                                         username="x", code="c", language="C++", result=result,
                                         info=info or {"err": None, "data": CASES_WITH_OUTPUT})

    def test_practice_always_shows(self):
        practice = Submission.objects.create(problem=self.problem, user_id=self.s1.id, username="s1",
                                             code="c", language="C++", result=-1, info={"data": CASES_WITH_OUTPUT})
        self.assertTrue(failed_case_visible(practice))

    def test_contest_needs_the_flag(self):
        contest = self.make_activity(ActivityKind.CONTEST)
        self.assertFalse(failed_case_visible(self.sub(contest)))
        contest.show_failed_case = True
        contest.save()
        self.assertTrue(failed_case_visible(self.sub(contest)))

    def test_exam_hides_the_case_until_it_ends(self):
        self.exam.show_failed_case = True
        self.exam.save()
        self.assertFalse(failed_case_visible(self.sub(self.exam)))
        Contest.objects.filter(id=self.exam.id).update(end_time=timezone.now() - timedelta(minutes=1))
        self.exam.refresh_from_db()
        self.assertEqual(self.exam.status, ContestStatus.CONTEST_ENDED)
        self.assertTrue(failed_case_visible(self.sub(self.exam)))

    def test_only_the_first_failed_case_without_content(self):
        case = first_failed_case(self.sub(None, info={"data": CASES_WITH_OUTPUT}))
        self.assertEqual(case["test_case"], 2)
        self.assertEqual(set(case), {"test_case", "result", "cpu_time", "real_time", "memory", "signal"})

    def test_accepted_has_nothing_to_show(self):
        accepted = {"data": [dict(CASES_WITH_OUTPUT[0])]}
        self.assertIsNone(failed_case_info(self.sub(None, info=accepted, result=JudgeStatus.ACCEPTED)))

    def test_professor_of_the_group_sees_activity_attempts(self):
        attempt = self.sub(self.exam)
        self.assertTrue(can_view_submission(self.prof, attempt))
        self.assertFalse(can_view_submission(self.s2, attempt))
        self.assertFalse(can_view_submission(self.s4, attempt))


class FreezeRules(ActivityFixture):
    def timed_contest(self, freeze_minutes, start_h=2, end_h=1):
        contest = self.make_activity(ActivityKind.CONTEST)
        contest.start_time = timezone.now() - timedelta(hours=start_h)
        contest.end_time = timezone.now() + timedelta(hours=end_h)
        contest.freeze_minutes = freeze_minutes
        contest.rule_type = ContestRuleType.ACM
        contest.save()
        return contest

    def at(self, contest, minutes_from_start, user, result):
        sub = Submission.objects.create(contest=contest, problem=self.problem, user_id=user.id, username=user.username,
                                        code="c", language="C++", result=result, info={})
        Submission.objects.filter(id=sub.id).update(create_time=contest.start_time + timedelta(minutes=minutes_from_start))
        return sub

    def test_freeze_window(self):
        contest = self.timed_contest(freeze_minutes=90)  # freeze started 30 minutes ago
        self.assertTrue(is_frozen(contest))
        self.assertFalse(is_frozen(self.timed_contest(freeze_minutes=None)))
        self.assertFalse(is_frozen(self.timed_contest(freeze_minutes=30)))  # freeze not started yet

    def test_ranking_is_the_one_at_the_freeze(self):
        contest = self.timed_contest(freeze_minutes=90)  # freeze at start + 90 min
        self.at(contest, 10, self.s1, JudgeStatus.ACCEPTED)
        self.at(contest, 60, self.s2, JudgeStatus.ACCEPTED)
        self.at(contest, 100, self.s2, JudgeStatus.ACCEPTED)  # after the freeze: not counted
        self.at(contest, 110, self.s1, JudgeStatus.WRONG_ANSWER)  # after the freeze: not counted
        rows = frozen_rank_rows(contest)
        by_user = {row.user_id: row for row in rows}
        self.assertEqual(rows[0].user_id, self.s1.id)  # 10 minutes beats 60 minutes
        self.assertEqual(by_user[self.s1.id].accepted_number, 1)
        self.assertEqual(by_user[self.s1.id].total_time, 10 * 60)
        self.assertEqual(by_user[self.s2.id].total_time, 60 * 60)
        self.assertEqual(by_user[self.s1.id].submission_info[str(self.problem.id)]["error_number"], 0)

    def test_wrong_attempts_before_ac_are_penalised(self):
        contest = self.timed_contest(freeze_minutes=90)
        self.at(contest, 5, self.s1, JudgeStatus.WRONG_ANSWER)
        self.at(contest, 10, self.s1, JudgeStatus.ACCEPTED)
        row = frozen_rank_rows(contest)[0]
        self.assertEqual(row.total_time, 10 * 60 + 20 * 60)

    def test_oi_ranking_is_the_one_at_the_freeze(self):
        # ROADMAP 0011 item 3: OI replays the latest score per problem, cut at freeze_at
        contest = self.timed_contest(freeze_minutes=90)
        contest.rule_type = ContestRuleType.OI
        contest.save()
        self.at_oi(contest, 10, self.s1, 40)
        self.at_oi(contest, 20, self.s1, 70)  # latest before the freeze: 70 counts
        self.at_oi(contest, 100, self.s1, 100)  # after the freeze: not counted
        self.at_oi(contest, 30, self.s2, 90)
        rows = frozen_rank_rows(contest)
        by_user = {row.user_id: row for row in rows}
        self.assertEqual(by_user[self.s1.id].total_score, 70)
        self.assertEqual(by_user[self.s2.id].total_score, 90)
        self.assertEqual(rows[0].user_id, self.s2.id)

    def at_oi(self, contest, minutes_from_start, user, score):
        sub = Submission.objects.create(contest=contest, problem=self.problem, user_id=user.id, username=user.username,
                                        code="c", language="C++", result=JudgeStatus.ACCEPTED, info={},
                                        statistic_info={"score": score})
        Submission.objects.filter(id=sub.id).update(create_time=contest.start_time + timedelta(minutes=minutes_from_start))
        return sub

    def test_problem_statistics_stand_still_while_frozen(self):
        # Decision 4 (task 0011): accepted counts of the problems freeze too
        frozen = self.timed_contest(freeze_minutes=90)
        self.assertFalse(frozen.problem_details_permission(self.s1))
        self.assertTrue(frozen.problem_details_permission(self.prof))
        self.assertTrue(self.timed_contest(freeze_minutes=None).problem_details_permission(self.s1))

    def test_check_freeze_must_start_inside_the_activity(self):
        start = timezone.now()
        end = start + timedelta(hours=1)
        self.assertIsNone(check_freeze(None, start, end))
        self.assertIsNone(check_freeze(30, start, end))
        self.assertIsNotNone(check_freeze(60, start, end))
        self.assertIsNotNone(check_freeze(120, start, end))


class FieldsAreOptional(ActivityFixture):
    def test_serializer_accepts_missing_new_fields(self):
        serializer = ActivityFieldsSerializer(data={})
        self.assertTrue(serializer.is_valid(), serializer.errors)
