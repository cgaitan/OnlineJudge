"""
Teams for team-mode activities (roadmap OPS-2): who forms them, who may submit as a
member, who sees a team's submissions, and that the team's rank row counts them.
"""
from unittest import mock

from account.access import can_view_submission, visible_submissions
from contest.kinds import ActivityKind
from contest.test_activities import ActivityFixture
from judge.dispatcher import JudgeDispatcher
from contest.models import ACMContestRank
from problem.models import Problem
from submission.models import JudgeStatus, Submission
from contest.test_activities import PROBLEM
from team.models import Team


class TeamFixture(ActivityFixture):
    def setUp(self):
        super().setUp()
        self.team_contest = self.make_activity(ActivityKind.CONTEST)
        self.team_contest.team_mode = True
        self.team_contest.save()
        self.problem2 = Problem.objects.create(created_by=self.prof, contest=self.team_contest, **PROBLEM)

    def create_team(self, usernames, name="A", contest=None):
        return self.client.post(self.reverse("team_admin_api"),
                                data={"contest_id": (contest or self.team_contest).id, "name": name,
                                      "usernames": usernames}, format="json")


class TeamFormationTest(TeamFixture):
    def test_professor_forms_a_team_of_two(self):
        self.login(self.prof)
        resp = self.create_team(["s1", "s2"])
        self.assertSuccess(resp)
        self.assertEqual(sorted(m["username"] for m in resp.data["data"]["members"]), ["s1", "s2"])
        self.assertEqual(Team.objects.filter(contest=self.team_contest).count(), 1)

    def test_team_needs_two_or_three_members(self):
        self.login(self.prof)
        self.assertFailed(self.create_team(["s1"]))

    def test_student_in_one_team_cannot_join_another(self):
        self.login(self.prof)
        self.assertSuccess(self.create_team(["s1", "s2"]))
        self.assertFailed(self.create_team(["s1", "s3"], name="B"))

    def test_outsider_or_admin_cannot_be_a_member(self):
        self.login(self.prof)
        resp = self.create_team(["s1", "s4"])
        self.assertFailed(resp, "s4 does not take part in this activity")
        resp = self.create_team(["s1", "prof"])
        self.assertFailed(resp, "prof does not take part in this activity")

    def test_student_cannot_form_teams(self):
        self.login(self.s1)
        self.assertFailed(self.create_team(["s1", "s2"]))

    def test_teams_need_team_mode(self):
        self.login(self.prof)
        self.team_contest.team_mode = False
        self.team_contest.save()
        self.assertFailed(self.create_team(["s1", "s2"]), "Teams are not enabled for this activity")

    def test_student_sees_own_team(self):
        self.login(self.prof)
        self.assertSuccess(self.create_team(["s1", "s2"]))
        self.login(self.s1)
        resp = self.client.get(self.reverse("team_api"), data={"contest_id": self.team_contest.id})
        self.assertSuccess(resp)
        self.assertEqual(resp.data["data"]["name"], "A")
        self.login(self.s3)
        resp = self.client.get(self.reverse("team_api"), data={"contest_id": self.team_contest.id})
        self.assertSuccess(resp)
        self.assertIsNone(resp.data["data"])


class TeamSubmissionTest(TeamFixture):
    def setUp(self):
        super().setUp()
        self.login(self.prof)
        self.assertSuccess(self.create_team(["s1", "s2"]))
        self.team = Team.objects.get(contest=self.team_contest)

    def submit(self, user_login):
        self.login(user_login)
        with mock.patch("submission.views.oj.judge_task"), \
                mock.patch("submission.views.oj.SubmissionAPI.throttling", return_value=None):
            return self.client.post(self.reverse("submission_api"),
                                    data={"problem_id": self.problem2.id, "language": "C++",
                                          "code": "int main(){}", "contest_id": self.team_contest.id},
                                    format="json")

    def test_only_members_submit_and_the_submission_has_the_team(self):
        self.assertFailed(self.submit(self.s3), "Join a team of this activity before submitting")
        self.assertSuccess(self.submit(self.s1))
        sub = Submission.objects.get(contest=self.team_contest, user_id=self.s1.id)
        self.assertEqual(sub.team_id, self.team.id)

    def test_teammate_sees_the_submission_and_others_do_not(self):
        sub = Submission.objects.create(contest=self.team_contest, problem=self.problem2, user_id=self.s1.id,
                                        username="s1", code="x", language="C++", team=self.team)
        self.assertTrue(can_view_submission(self.s2, sub))
        self.assertTrue(visible_submissions(self.s2).filter(id=sub.id).exists())
        self.assertFalse(can_view_submission(self.s3, sub))
        self.assertFalse(visible_submissions(self.s3).filter(id=sub.id).exists())

    def test_team_rank_row_counts_member_submissions_only(self):
        Submission.objects.create(contest=self.team_contest, problem=self.problem2, user_id=self.s1.id,
                                  username="s1", code="x", language="C++", result=JudgeStatus.ACCEPTED,
                                  team=self.team)
        Submission.objects.create(contest=self.team_contest, problem=self.problem2, user_id=self.s3.id,
                                  username="s3", code="x", language="C++", result=JudgeStatus.ACCEPTED)
        for sub in Submission.objects.filter(contest=self.team_contest):
            JudgeDispatcher(sub.id, self.problem2.id).update_contest_rank()
        rows = ACMContestRank.objects.filter(contest=self.team_contest)
        self.assertEqual(rows.count(), 1)
        self.assertEqual(rows.first().team_id, self.team.id)
        self.assertIsNone(rows.first().user_id)
        self.assertEqual(rows.first().accepted_number, 1)

    def test_scoreboard_shows_teams(self):
        Submission.objects.create(contest=self.team_contest, problem=self.problem2, user_id=self.s1.id,
                                  username="s1", code="x", language="C++", result=JudgeStatus.ACCEPTED,
                                  team=self.team)
        JudgeDispatcher(Submission.objects.get(contest=self.team_contest).id, self.problem2.id).update_contest_rank()
        self.login(self.prof)
        resp = self.client.get(self.reverse("contest_rank_api"), data={"contest_id": self.team_contest.id})
        self.assertSuccess(resp)
        rows = resp.data["data"]["results"]
        self.assertEqual([(r["user"]["username"], r["user"]["is_team"]) for r in rows], [("A", True)])
