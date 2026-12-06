"""
Clarifications (roadmap OPS-1). Nothing is public: students ask, admins answer privately
to the asker. Read marks drive the red dot and the answer popup.
"""
from datetime import timedelta

from django.utils import timezone

from contest.kinds import ActivityKind
from contest.models import ContestAnnouncement, ContestAnnouncementRead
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

    def answer(self, question, text):
        return self.client.post(self.reverse("clarification_answer_api"),
                                data={"contest_id": self.activity.id, "id": question.id, "answer": text},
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
        self.assertSuccess(self.answer(question, "secret answer"))
        self.login(self.s2)
        self.assertEqual(self.listing().data["data"]["results"], [])
        self.login(self.s1)
        mine = self.listing().data["data"]["results"]
        self.assertEqual([c["answer"] for c in mine], ["secret answer"])
        self.assertEqual(mine[0]["status"], "answered")
        self.assertFalse(mine[0]["read"])
        self.assertNotIn("author", mine[0])

    def test_pending_question_has_status_pending(self):
        self.login(self.s1)
        self.assertSuccess(self.ask("still open"))
        rows = self.listing().data["data"]["results"]
        self.assertEqual([(c["question"], c["status"]) for c in rows], [("still open", "pending")])

    def test_admin_cannot_ask_and_nobody_can_post_a_public_answer(self):
        self.login(self.prof)
        self.assertFailed(self.ask("admin question"), "Admins answer questions, they do not ask them")
        self.login(self.s1)
        self.ask("student question")
        question = Clarification.objects.get(question="student question")
        self.login(self.prof)
        self.client.post(self.reverse("clarification_answer_api"),
                         data={"contest_id": self.activity.id, "id": question.id,
                               "answer": "P1", "is_public": True}, format="json")
        self.login(self.s2)
        self.assertEqual(self.listing().data["data"]["results"], [])

    def test_admin_sees_every_question_and_the_author(self):
        self.login(self.s1)
        self.ask("question from s1")
        self.login(self.s2)
        self.ask("question from s2")
        self.login(self.prof)
        rows = self.listing().data["data"]
        self.assertTrue(rows["is_admin"])
        self.assertEqual({c["author"] for c in rows["results"]}, {"s1", "s2"})
        self.assertFalse(any(c["read"] for c in rows["results"]))

    def test_outsider_cannot_ask_or_list(self):
        self.login(self.s4)
        self.assertFailed(self.ask("hello"), "Contest %s doesn't exist" % self.activity.id)
        self.assertFailed(self.listing(), "Contest %s doesn't exist" % self.activity.id)

    def test_student_cannot_answer(self):
        self.login(self.s1)
        self.ask("a question")
        question = Clarification.objects.get(question="a question")
        resp = self.answer(question, "nope")
        self.assertFailed(resp)
        question.refresh_from_db()
        self.assertEqual(question.answer, "")

    def test_read_marks_for_asker_and_for_admin(self):
        self.login(self.s1)
        self.ask("when is the exam?")
        question = Clarification.objects.get(question="when is the exam?")
        self.login(self.prof)
        self.assertSuccess(self.answer(question, "at 10"))
        question.refresh_from_db()
        self.assertTrue(question.admin_read)
        self.assertFalse(question.author_read)
        self.login(self.s1)
        self.assertSuccess(self.client.post(self.reverse("clarification_read_api"),
                                            data={"contest_id": self.activity.id, "id": question.id}, format="json"))
        question.refresh_from_db()
        self.assertTrue(question.author_read)

    def test_admin_read_mark_on_a_question(self):
        self.login(self.s1)
        self.ask("unread question")
        question = Clarification.objects.get(question="unread question")
        self.login(self.prof)
        self.assertSuccess(self.client.post(self.reverse("clarification_read_api"),
                                            data={"contest_id": self.activity.id, "id": question.id}, format="json"))
        question.refresh_from_db()
        self.assertTrue(question.admin_read)

    def test_student_cannot_mark_someone_elses_question_read(self):
        self.login(self.s1)
        self.ask("mine")
        question = Clarification.objects.get(question="mine")
        self.login(self.s2)
        self.assertFailed(self.client.post(self.reverse("clarification_read_api"),
                                           data={"contest_id": self.activity.id, "id": question.id}, format="json"))

    def test_since_returns_only_changed_rows(self):
        self.login(self.s1)
        self.ask("first")
        server_time = self.listing().data["data"]["server_time"]
        self.assertEqual(self.listing(since=server_time).data["data"]["results"], [])
        self.login(self.prof)
        question = Clarification.objects.get(question="first")
        self.answer(question, "done")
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

    def test_announcement_read_mark_and_unread_count(self):
        announcement = ContestAnnouncement.objects.create(contest=self.activity, title="Aviso",
                                                          content="<p>hola</p>", created_by=self.prof)
        self.login(self.s1)
        unread = self.client.get(self.reverse("contest_announcement_unread_api"),
                                 data={"contest_id": self.activity.id})
        self.assertEqual(unread.data["data"]["unread"], 1)
        rows = self.client.get(self.reverse("contest_announcement_api"),
                               data={"contest_id": self.activity.id}).data["data"]
        self.assertEqual([r["is_read"] for r in rows], [False])
        self.assertSuccess(self.client.post(self.reverse("contest_announcement_read_api"),
                                            data={"contest_id": self.activity.id, "id": announcement.id},
                                            format="json"))
        self.assertTrue(ContestAnnouncementRead.objects.filter(announcement=announcement, user=self.s1).exists())
        unread = self.client.get(self.reverse("contest_announcement_unread_api"),
                                 data={"contest_id": self.activity.id})
        self.assertEqual(unread.data["data"]["unread"], 0)
