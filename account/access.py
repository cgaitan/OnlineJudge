"""
Who may see what. Every view that lists or opens a problem source, a submission or
its result must go through these helpers instead of writing its own filter, so a new
view cannot leak data by forgetting one condition (roadmap SEC-4).

Rules (see .ai/tasks/ROADMAP.md, Phase 0 and Phase 1):

- A submission (code and verdict) is visible to:
  - its author;
  - the super admin (each such read is audited);
  - the admins of the contest it was made in;
  - a professor of a group the author belongs to or belonged to, for practice
    submissions only (history is kept when a student leaves the group);
  - a member of the author's team, inside that activity (roadmap OPS-2, the one
    exception to "nobody else").
  Nobody else. Sharing is disabled.
- A problem source (statement while hidden, test cases, export, copy) is visible to:
  - the super admin;
  - for a contest problem, the admins of that contest only;
  - for a group bank problem, the professors of that group;
  - for a public problem, whoever manages it, or any professor when it is visible in
    the public repository (the source of copies, never of a contest problem).
- Clarifications (OPS-1): the activity's admins see all; a participant sees their own
  questions and the public answers. Nothing else.
- Groups: a group is visible to its active members and to the super admin; it is
  managed by its active professors and the super admin.
- The public repository is a problem with no contest and no group (``PUBLIC_PROBLEM_Q``).
"""
from django.db.models import Q


def _is_authenticated(user):
    return user is not None and user.is_authenticated


# ---------- groups ----------

def professor_group_ids(user):
    """Ids of the active groups in which ``user`` is an active professor."""
    if not _is_authenticated(user):
        return []
    from group.models import GroupMembership, GroupRole
    return list(GroupMembership.objects.filter(user_id=user.id, role=GroupRole.PROFESSOR, is_active=True,
                                               group__is_active=True).values_list("group_id", flat=True))


def is_group_professor(user, group_id):
    if not _is_authenticated(user) or not user.is_admin_role():
        return False
    if user.is_super_admin():
        return True
    return group_id in professor_group_ids(user)


def is_group_member(user, group_id):
    """Active member of the group, in any role."""
    if not _is_authenticated(user):
        return False
    if user.is_super_admin():
        return True
    from group.models import GroupMembership
    return GroupMembership.objects.filter(group_id=group_id, user_id=user.id, is_active=True,
                                          group__is_active=True).exists()


def visible_groups(user):
    from group.models import Group
    if not _is_authenticated(user):
        return Group.objects.none()
    if user.is_super_admin():
        return Group.objects.all()
    return Group.objects.filter(memberships__user_id=user.id, memberships__is_active=True,
                                is_active=True).distinct()


def manageable_groups(user):
    from group.models import Group
    if not _is_authenticated(user) or not user.is_admin_role():
        return Group.objects.none()
    if user.is_super_admin():
        return Group.objects.all()
    return Group.objects.filter(id__in=professor_group_ids(user))


def supervised_student_ids(user):
    """
    User ids of every student who is or was in a group ``user`` professes. Removed
    students stay here on purpose: their history is still the professor's to see.
    """
    if not _is_authenticated(user) or not user.is_admin_role():
        return []
    ids = professor_group_ids(user)
    if not ids:
        return []
    from group.models import GroupMembership, GroupRole
    return list(GroupMembership.objects.filter(group_id__in=ids, role=GroupRole.STUDENT)
                .values_list("user_id", flat=True).distinct())


# ---------- submissions ----------

def user_team_ids(user, contest=None):
    """Ids of the teams ``user`` is a member of (in ``contest`` when given)."""
    if not _is_authenticated(user):
        return []
    from team.models import TeamMember
    members = TeamMember.objects.filter(user_id=user.id)
    if contest is not None:
        members = members.filter(contest_id=contest.id)
    return list(members.values_list("team_id", flat=True))


def submission_q(user):
    """Q filter for Submission rows ``user`` may see (code and verdict)."""
    if not _is_authenticated(user):
        return Q(pk__in=[])
    if user.is_super_admin():
        return Q()
    q = Q(user_id=user.id) | Q(contest__created_by_id=user.id)
    students = supervised_student_ids(user)
    if students:
        q |= Q(user_id__in=students, contest__isnull=True)
    teams = user_team_ids(user)
    if teams:
        q |= Q(team_id__in=teams)
    return q


def visible_submissions(user, queryset=None):
    from submission.models import Submission
    queryset = Submission.objects.all() if queryset is None else queryset
    return queryset.filter(submission_q(user))


def can_view_submission(user, submission):
    if not _is_authenticated(user):
        return False
    if submission.user_id == user.id or user.is_super_admin():
        return True
    if submission.team_id is not None and submission.team_id in user_team_ids(user):
        return True
    if submission.contest_id is not None:
        # Creator, super admin and the professors of the activity's groups (task 0011: a professor
        # sees the failed attempts of the group in an activity, not only in the creator's contest)
        return user.is_contest_admin(submission.contest)
    return submission.user_id in supervised_student_ids(user)


def is_submission_reviewer(user, submission):
    """True when ``user`` sees ``submission`` as staff (not as its author); such reads are audited."""
    return _is_authenticated(user) and submission.user_id != user.id and can_view_submission(user, submission)


# ---------- problems ----------

# The public repository: what students and the public list. Contest problems and
# group banks are excluded from every public list and every public detail view.
PUBLIC_PROBLEM_Q = Q(contest__isnull=True, group__isnull=True)


def can_manage_problem(user, problem):
    """Edit, see test cases, export. Contest problems belong to the contest admins."""
    if not (_is_authenticated(user) and user.is_admin_role()):
        return False
    if user.is_super_admin():
        return True
    if problem.contest_id is not None:
        return problem.contest.created_by_id == user.id
    if problem.group_id is not None:
        return is_group_professor(user, problem.group_id)
    return user.can_mgmt_all_problem() or problem.created_by_id == user.id


def can_copy_problem(user, problem):
    """
    Use ``problem`` as the source of a copy (into a contest, the public repository or a
    group bank). A public problem can be copied by any professor when it is visible.
    An exam's problem is never a source (ROADMAP ACT-4), not even for its creator.
    """
    if problem.contest_id is not None and problem.contest.kind_info.hides_statements:
        return False
    if can_manage_problem(user, problem):
        return True
    return (_is_authenticated(user) and user.is_admin_role()
            and problem.contest_id is None and problem.group_id is None and problem.visible)


def can_manage_contest(user, contest):
    return _is_authenticated(user) and user.is_admin_role() and \
        (user.is_super_admin() or contest.created_by_id == user.id)


# ---------- activities (contests, workshops, exams) ----------

def active_group_ids(user):
    """Ids of every group where ``user`` is an active member, in any role."""
    if not _is_authenticated(user):
        return []
    from group.models import GroupMembership
    return list(GroupMembership.objects.filter(user_id=user.id, is_active=True, group__is_active=True)
                .values_list("group_id", flat=True))


def is_contest_professor(user, contest):
    """An active professor of one of the contest's participant groups (admin role only)."""
    if not _is_authenticated(user) or not user.is_admin_role():
        return False
    ids = professor_group_ids(user)
    if not ids or contest.pk is None:
        return False
    return contest.participant_groups.filter(id__in=ids).exists()


def is_contest_participant(user, contest):
    """
    May ``user`` take part in ``contest``? An activity without participant groups is open
    only if its kind allows it (contests); otherwise the groups decide. Super admins and
    the contest's admins always may (see ``Contest`` / ``User.is_contest_admin``).
    """
    if not _is_authenticated(user):
        return False
    if user.is_super_admin() or user.is_contest_admin(contest):
        return True
    has_groups = contest.participant_groups.exists()
    if not has_groups:
        return not contest.kind_info.requires_groups
    return contest.participant_groups.filter(id__in=active_group_ids(user)).exists()


def visible_contests(user, queryset=None):
    """
    Contests and activities ``user`` may see in lists and detail views. Open contests
    (no participant groups) are visible to everybody; the rest only to members of their
    groups and to the activity's admins.
    """
    from contest.models import Contest
    queryset = Contest.objects.filter(visible=True) if queryset is None else queryset
    if not _is_authenticated(user):
        return queryset.filter(kind="contest").exclude(participant_groups__isnull=False)
    if user.is_super_admin():
        return queryset
    restricted = Contest.participant_groups.through.objects.values("contest_id")
    ids = active_group_ids(user)
    q = Q(created_by_id=user.id) | Q(kind="contest") & ~Q(id__in=restricted)
    if ids:
        q |= Q(id__in=Contest.participant_groups.through.objects.filter(group_id__in=ids).values("contest_id"))
    return queryset.filter(q).distinct()


# ---------- clarifications (OPS-1) ----------

def visible_clarifications(user, contest, queryset=None):
    """
    Clarifications of ``contest`` that ``user`` may see. Admins of the activity see all of
    them. A participant sees the questions they asked (answered or not) and the answers
    the admin made public. A private answer never reaches another participant.
    """
    from clarification.models import Clarification
    queryset = Clarification.objects.filter(contest_id=contest.id) if queryset is None else queryset
    if not _is_authenticated(user):
        return queryset.none()
    if user.is_contest_admin(contest):
        return queryset
    return queryset.filter(Q(author_id=user.id) | (Q(is_public=True) & ~Q(answer="")))
