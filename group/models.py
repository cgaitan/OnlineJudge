"""
Student groups (course sections). Roadmap GRP-1.

A group has one or more professors and any number of students. Membership is the
base of every later permission (problem banks, activities, submissions, ranks), so
the rules live in ``account/access.py``, not here.

Removing a member sets ``GroupMembership.is_active = False`` and keeps the row: the
professors keep seeing that student's history (decision 2026-12-05). A removed
member no longer sees the group, its rank, or its problems.
"""
from django.db import models

from account.models import User


class GroupRole(object):
    PROFESSOR = "professor"
    STUDENT = "student"


class Group(models.Model):
    name = models.TextField()
    term = models.TextField(default="")
    created_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name="created_groups")
    # A closed group keeps its history and stops granting access
    is_active = models.BooleanField(default=True)
    create_time = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "group"
        ordering = ("-create_time",)


class GroupMembership(models.Model):
    group = models.ForeignKey(Group, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="group_memberships")
    role = models.TextField()
    # False after removal; the row is kept on purpose (see module docstring)
    is_active = models.BooleanField(default=True)
    create_time = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "group_membership"
        unique_together = (("group", "user"),)
