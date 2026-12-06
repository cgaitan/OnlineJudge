"""
Activity kinds (roadmap ACT-1). Single source for what each kind of activity does.

- ``contest``: ACM/OI contest, as before. Open to everyone unless it has participant
  groups (ACT-2). Has a scoreboard. No 2FA.
- ``workshop``: practice for a group. No scoreboard for students (ACT-3), 2FA (TOTP),
  shuffled problem order (ACT-5), no hidden statements.
- ``exam``: everything of a workshop plus hidden statements (ACT-4), a printed sheet
  with the access code and 3 result codes (ACT-6, ACT-6b), and the exam problems are
  never published or copied out (account/access.py).

Views read the flags below, never ``kind == ...``. Add a flag here before using it
anywhere, and add a case to contest/test_activities.py.
"""
from dataclasses import dataclass


class ActivityKind(object):
    CONTEST = "contest"
    WORKSHOP = "workshop"
    EXAM = "exam"


@dataclass(frozen=True)
class Kind:
    key: str
    label: str
    # Students and non-admins see the scoreboard and problem statistics
    scoreboard: bool
    # Needs 2FA (TOTP) to see own submissions/results outside contests (account/tfa.py)
    requires_2fa: bool
    # Must be attached to at least one group (participant_groups)
    requires_groups: bool
    # Statements are hidden from non-admins: only id, display id, title and languages
    hides_statements: bool
    # Problem order is shuffled per student (ACT-5)
    allows_shuffle: bool
    # Entering needs the access code from the printed sheet (ACT-6)
    requires_access_code: bool
    # Viewing own results while running needs one of 3 short codes (ACT-6b)
    result_codes: bool
    # One connection per user while the activity runs (OPS-3, account/single_session.py)
    single_session: bool
    # Team mode can be switched on (OPS-2); teams only make sense with a scoreboard
    allows_teams: bool
    # The failed test case of an ACM submission is never shown while the activity runs (task 0011,
    # an exam's test cases must not leak); a contest or workshop shows it when its show_failed_case is on
    hides_failed_case_until_end: bool = False


KINDS = {k.key: k for k in [
    Kind(key=ActivityKind.CONTEST, label="Contest", scoreboard=True, requires_2fa=False,
         requires_groups=False, hides_statements=False, allows_shuffle=False,
         requires_access_code=False, result_codes=False, single_session=False, allows_teams=True),
    Kind(key=ActivityKind.WORKSHOP, label="Workshop", scoreboard=False, requires_2fa=True,
         requires_groups=True, hides_statements=False, allows_shuffle=True,
         requires_access_code=False, result_codes=False, single_session=False, allows_teams=False),
    Kind(key=ActivityKind.EXAM, label="Exam", scoreboard=False, requires_2fa=True,
         requires_groups=True, hides_statements=True, allows_shuffle=True,
         requires_access_code=True, result_codes=True, single_session=True, allows_teams=False,
         hides_failed_case_until_end=True),
]}

KIND_CHOICES = list(KINDS.keys())


def get_kind(key):
    """Kind for ``key``; unknown or empty keys are plain contests (rows from before ACT-1)."""
    return KINDS.get(key) or KINDS[ActivityKind.CONTEST]
