"""
Rejudge of an activity submission: the activity's results are replayed from its submissions
(contest/rejudge.py), so a rejudged submission is counted once, with its new result.
"""
from copy import deepcopy
from datetime import timedelta

from contest.kinds import ActivityKind
from contest.models import ACMContestRank
from contest.rejudge import rebuild_contest_results
from contest.test_activities import ActivityFixture
from problem.models import Problem
from submission.models import JudgeStatus, Submission
from submission.tests import DEFAULT_PROBLEM_DATA, DEFAULT_SUBMISSION_DATA


class RebuildContestResultsTest(ActivityFixture):
    def setUp(self):
        super().setUp()
        self.contest = self.make_activity(ActivityKind.CONTEST)
        data = deepcopy(DEFAULT_PROBLEM_DATA)
        data.pop("tags")
        data.update(contest=self.contest, created_by=self.prof, _id="P1", rule_type="ACM")
        self.problem = Problem.objects.create(**data)

    def submit(self, user, result, minutes):
        sub = Submission.objects.create(**dict(deepcopy(DEFAULT_SUBMISSION_DATA), problem_id=self.problem.id,
                                               user_id=user.id, username=user.username,
                                               contest=self.contest, result=result, info={"judged": True}))
        # The window of the activity: submissions created at a given minute after the start
        Submission.objects.filter(id=sub.id).update(create_time=self.contest.start_time + timedelta(minutes=minutes))
        return sub

    def rank(self, user):
        return ACMContestRank.objects.get(contest=self.contest, user=user)

    def test_replay_counts_each_submission_once(self):
        wrong_first = self.submit(self.s1, JudgeStatus.WRONG_ANSWER, 10)
        self.submit(self.s2, JudgeStatus.ACCEPTED, 20)
        self.submit(self.s1, JudgeStatus.ACCEPTED, 30)
        rebuild_contest_results(self.contest)
        r1, r2 = self.rank(self.s1), self.rank(self.s2)
        self.assertEqual((r1.accepted_number, r1.submission_number, r1.total_time), (1, 2, 30 * 60 + 20 * 60))
        self.assertEqual((r2.accepted_number, r2.submission_number, r2.total_time), (1, 1, 20 * 60))
        self.problem.refresh_from_db()
        self.assertEqual((self.problem.submission_number, self.problem.accepted_number), (3, 2))
        self.assertEqual(self.problem.statistic_info, {"-1": 1, "0": 2})
        self.assertTrue(wrong_first.id)

    def test_rejudged_result_replaces_the_old_one(self):
        self.submit(self.s1, JudgeStatus.WRONG_ANSWER, 10)
        ac_s2 = self.submit(self.s2, JudgeStatus.ACCEPTED, 20)
        self.submit(self.s1, JudgeStatus.ACCEPTED, 30)
        rebuild_contest_results(self.contest)
        # The admin found the problem was wrong: s2's submission is now a wrong answer
        Submission.objects.filter(id=ac_s2.id).update(result=JudgeStatus.WRONG_ANSWER)
        rebuild_contest_results(self.contest)
        r2 = self.rank(self.s2)
        self.assertEqual((r2.accepted_number, r2.total_time), (0, 0))
        # s1 is now the first to solve it
        r1 = self.rank(self.s1)
        self.assertTrue(r1.submission_info["%s" % self.problem.id]["is_first_ac"])
        self.problem.refresh_from_db()
        self.assertEqual(self.problem.accepted_number, 1)

    def test_admins_and_submissions_outside_the_window_are_not_counted(self):
        self.submit(self.prof, JudgeStatus.ACCEPTED, 5)
        self.submit(self.s1, JudgeStatus.ACCEPTED, -5)
        rebuild_contest_results(self.contest)
        self.assertFalse(ACMContestRank.objects.filter(contest=self.contest, user=self.prof).exists())
        self.assertFalse(ACMContestRank.objects.filter(contest=self.contest, user=self.s1).exists())
