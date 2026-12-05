"""
Who may see what. Every view that lists or opens a problem source, a submission or
its result must go through these helpers instead of writing its own filter, so a new
view cannot leak data by forgetting one condition (roadmap SEC-4).

Rules today (before groups exist, see .ai/tasks/ROADMAP.md):

- A submission (code and verdict) is visible to its author, to the super admin, and
  to the admins of the contest it was made in. Nobody else: sharing is disabled, a
  professor with "All" problem permission no longer sees every submission, and the
  creator of a public problem does not see the practice submissions of other users.
- The source of a problem (statement while hidden, test cases, export, copy into
  another contest) is available to the super admin; for a contest problem only to the
  admins of that contest; for a public problem to whoever manages it, or to any
  professor when the problem is visible in the public repository.

When groups land (GRP-1), "admins of the contest" and "manages it" become "professor
of the group"; change it here only.
"""
from django.db.models import Q


def _is_authenticated(user):
    return user is not None and user.is_authenticated


# ---------- submissions ----------

def submission_q(user):
    """Q filter for Submission rows ``user`` may see (code and verdict)."""
    if not _is_authenticated(user):
        return Q(pk__in=[])
    if user.is_super_admin():
        return Q()
    return Q(user_id=user.id) | Q(contest__created_by_id=user.id)


def visible_submissions(user, queryset=None):
    from submission.models import Submission
    queryset = Submission.objects.all() if queryset is None else queryset
    return queryset.filter(submission_q(user))


def can_view_submission(user, submission):
    if not _is_authenticated(user):
        return False
    if submission.user_id == user.id or user.is_super_admin():
        return True
    return submission.contest_id is not None and submission.contest.created_by_id == user.id


def is_submission_reviewer(user, submission):
    """True when ``user`` sees ``submission`` as staff (not as its author); such reads are audited."""
    return _is_authenticated(user) and submission.user_id != user.id and can_view_submission(user, submission)


# ---------- problems ----------

def can_manage_problem(user, problem):
    """Edit, see test cases, export. Contest problems belong to the contest admins."""
    if not (_is_authenticated(user) and user.is_admin_role()):
        return False
    if user.is_super_admin():
        return True
    if problem.contest_id is not None:
        return problem.contest.created_by_id == user.id
    return user.can_mgmt_all_problem() or problem.created_by_id == user.id


def can_copy_problem(user, problem):
    """
    Use ``problem`` as the source of a copy (into a contest or to the public repository).
    A problem of somebody else's contest (e.g. an exam) is never a valid source.
    """
    if can_manage_problem(user, problem):
        return True
    return (_is_authenticated(user) and user.is_admin_role()
            and problem.contest_id is None and problem.visible)


def can_manage_contest(user, contest):
    return _is_authenticated(user) and user.is_admin_role() and \
        (user.is_super_admin() or contest.created_by_id == user.id)
