"""
Clarifications: a participant asks the activity's admins a question and only that
participant sees the answer. Nobody publishes questions or answers (no public answers).

Visibility lives in ``account/access.py::visible_clarifications``; the views only call it.
Questions and answers are plain text: the frontend shows them as text, never as HTML.
"""
from django.db import models

from account.models import User
from contest.models import Contest
from problem.models import Problem


class Clarification(models.Model):
    contest = models.ForeignKey(Contest, on_delete=models.CASCADE, related_name="clarifications")
    # Reserved for a question about one problem of the activity (roadmap OPS-1); not used yet
    problem = models.ForeignKey(Problem, null=True, blank=True, on_delete=models.CASCADE,
                                related_name="clarifications")
    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name="clarification_questions")
    question = models.TextField()
    answer = models.TextField(default="")
    answered_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="clarification_answers")
    # Read marks: the asker reads the answer (author_read); an admin reads the question (admin_read)
    author_read = models.BooleanField(default=False)
    admin_read = models.BooleanField(default=False)
    create_time = models.DateTimeField(auto_now_add=True)
    answer_time = models.DateTimeField(null=True, blank=True)
    # Changes on every write; the polling endpoint uses it with ``since``
    update_time = models.DateTimeField(auto_now=True, db_index=True)

    @property
    def answered(self):
        return bool(self.answer)

    class Meta:
        db_table = "clarification"
        ordering = ("create_time",)
