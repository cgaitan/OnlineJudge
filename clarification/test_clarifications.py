"""
Clarifications (roadmap OPS-1). The privacy rule is the important one: a private answer
never shows up in another participant's list.
"""
from datetime import timedelta

from django.utils import timezone

from contest.kinds import ActivityKind
from contest.test_activities import ActivityFixture
from clarification.models import Clarification


class ClarificationTest(ActivityFixture):
    def setUp(self):
        super().setUp()
        # A workshop: no access code, so the students of the group can ask without one
        self.activity = self.make_activity(ActivityKind.WORKSHOP)

    def ask(self, question, contest=None):
        return self.client.post(self.reverse("clarification_api"),
                                data={"contest_id": (contest or self.activity).id, "question": question},
                                format="json")

    def listing(self, contest=None, **params):
        data = {"contest_id": (contest or self.activity).id}
        data.update(params)
        return self.client.get(self.reverse("clarification_api"), data=data)

    def test_private_answer_is_not_shown_to_another_participant(self):
        self.login(self.s1)
        self.assertSuccess(self.ask("is the exam long?"))
        question = Clarification.objects.get(question="is the exam long?")
        self.login(self.prof)
        self.assertSuccess(self.client.post(self.reverse("clarification_answer_api"),
                                            data={"contest_id": self.activity.id, "id": question.id,
                                                  "answer": "secret answer", "is_public": False}, format="json"))
        self.login(self.s2)
        self.assertEqual(self.listing().data["data"]["results"], [])
        self.login(self.s1)
        mine = self.listing().data["data"]["results"]
        self.assertEqual([c["answer"] for c in mine], ["secret answer"])
        self.assertTrue(mine[0]["mine"])
        self.assertNotIn("author", mine[0])

    def test_public_answer_is_shown_to_everybody_without_the_author(self):
        self.login(self.s1)
        self.assertSuccess(self.ask("which problem first?"))
        question = Clarification.objects.get(question="which problem first?")
        self.login(self.prof)
        self.assertSuccess(self.client.post(self.reverse("clarification_answer_api"),
                                            data={"contest_id": self.activity.id, "id": question.id,
                                                  "answer": "P1", "is_public": True}, format="json"))
        self.login(self.s2)
        rows = self.listing().data["data"]["results"]
        self.assertEqual([(c["answer"], c["mine"]) for c in rows], [("P1", False)])
        self.assertNotIn("author", rows[0])

    def test_admin_sees_every_question_and_the_author(self):
        self.login(self.s1)
        self.ask("question from s1")
        self.login(self.s2)
        self.ask("question from s2")
        self.login(self.prof)
        rows = self.listing().data["data"]
        self.assertTrue(rows["is_admin"])
        self.assertEqual({c["author"] for c in rows["results"]}, {"s1", "s2"})

    def test_outsider_cannot_ask_or_list(self):
        self.login(self.s4)
        self.assertFailed(self.ask("hello"), "Contest %s doesn't exist" % self.activity.id)
        self.assertFailed(self.listing(), "Contest %s doesn't exist" % self.activity.id)

    def test_student_cannot_answer(self):
        self.login(self.s1)
        self.ask("a question")
        question = Clarification.objects.get(question="a question")
        resp = self.client.post(self.reverse("clarification_answer_api"),
                                data={"contest_id": self.activity.id, "id": question.id,
                                      "answer": "nope", "is_public": True}, format="json")
        self.assertFailed(resp)
        question.refresh_from_db()
        self.assertEqual(question.answer, "")

    def test_since_returns_only_changed_rows(self):
        self.login(self.s1)
        self.ask("first")
        server_time = self.listing().data["data"]["server_time"]
        self.assertEqual(self.listing(since=server_time).data["data"]["results"], [])
        self.login(self.prof)
        question = Clarification.objects.get(question="first")
        self.client.post(self.reverse("clarification_answer_api"),
                         data={"contest_id": self.activity.id, "id": question.id,
                               "answer": "done", "is_public": False}, format="json")
        self.login(self.s1)
        changed = self.listing(since=server_time).data["data"]["results"]
        self.assertEqual([c["answer"] for c in changed], ["done"])

    def test_no_questions_after_the_activity_ended(self):
        self.login(self.s1)
        ended = self.make_activity(ActivityKind.WORKSHOP, running=False)
        ended.start_time = timezone.now() - timedelta(hours=3)
        ended.end_time = timezone.now() - timedelta(hours=2)
        ended.save()
        self.assertFailed(self.ask("too late", contest=ended), "The activity has ended")
