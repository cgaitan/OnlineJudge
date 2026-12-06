"""
User profiles: the single place that says what each kind of user is and can do.

A profile is what the admin UI shows as "user type" (Admin, Professor, Student,
Competitor). It maps to:

- ``admin_type``: the upstream permission tier (REGULAR_USER / ADMIN / SUPER_ADMIN),
  still used by decorators, middleware and queries across the code base;
- ``capabilities``: feature switches checked with ``user.has_capability(...)``;
- ``language_tags`` / ``denied_languages``: which programming languages of the
  judge the profile may submit in. ``language_tags=None`` means every language;
  a set means only languages carrying at least one of those tags (each language
  declares its tags in ``judge/languages.py``, e.g. ``icpc``). ``denied_languages``
  removes languages by name on top of that.

To add a profile: add a ``Profile`` to ``PROFILES`` below. No migration is needed
(``User.profile`` is a free text column). To add a capability: add a constant to
``Capability``, list it in the profiles that have it and check it where the
feature lives. See ``.ai/projects/EXTENDING.md``.
"""
from dataclasses import dataclass, field
from typing import FrozenSet, Optional


class AdminType(object):
    REGULAR_USER = "Regular User"
    ADMIN = "Admin"
    SUPER_ADMIN = "Super Admin"


class Capability(object):
    # Code editor allows copy, cut, paste and drop (enforced by the frontend)
    COPY_PASTE = "copy_paste"
    # Can create users of the profiles listed in Profile.can_create
    CREATE_USERS = "create_users"
    # Must have two-factor authentication, and a 2FA-verified session, to see
    # submissions and results (outside contests) and to use the admin panel (account/tfa.py)
    REQUIRE_2FA = "require_2fa"
    # Can create groups and manage their members (group/)
    MANAGE_GROUPS = "manage_groups"
    # One connection at a time: a new login closes the others (account/single_session.py, OPS-3).
    # No profile has it by default; exams always require it (contest/kinds.py).
    SINGLE_SESSION = "single_session"


class ProfileKey(object):
    ADMIN = "admin"
    PROFESSOR = "professor"
    STUDENT = "student"
    COMPETITOR = "competitor"


class LanguageTag(object):
    # Language allowed by ICPC rules (World Finals programming environment)
    ICPC = "icpc"


@dataclass(frozen=True)
class Profile:
    key: str
    label: str
    admin_type: str
    capabilities: FrozenSet[str] = field(default_factory=frozenset)
    # None = all languages; otherwise the language must carry one of these tags
    language_tags: Optional[FrozenSet[str]] = None
    # Language names (judge.languages) never allowed, applied after language_tags
    denied_languages: FrozenSet[str] = field(default_factory=frozenset)
    # Profiles a user with this profile may create (needs Capability.CREATE_USERS)
    can_create: FrozenSet[str] = field(default_factory=frozenset)

    def has_capability(self, capability):
        return capability in self.capabilities

    def allows_language(self, language):
        """``language`` is a dict from ``judge.languages.languages``."""
        if language["name"] in self.denied_languages:
            return False
        if self.language_tags is None:
            return True
        return bool(self.language_tags & set(language.get("tags", ())))

    def to_dict(self):
        return {
            "key": self.key,
            "label": self.label,
            "admin_type": self.admin_type,
            "capabilities": sorted(self.capabilities),
            "language_tags": sorted(self.language_tags) if self.language_tags is not None else None,
            "denied_languages": sorted(self.denied_languages),
            "can_create": sorted(self.can_create),
        }


_ALL_REGULAR = frozenset({ProfileKey.STUDENT, ProfileKey.COMPETITOR})

PROFILES = {p.key: p for p in [
    Profile(key=ProfileKey.ADMIN, label="Admin", admin_type=AdminType.SUPER_ADMIN,
            capabilities=frozenset({Capability.COPY_PASTE, Capability.CREATE_USERS, Capability.REQUIRE_2FA,
                                    Capability.MANAGE_GROUPS}),
            can_create=frozenset({ProfileKey.ADMIN, ProfileKey.PROFESSOR}) | _ALL_REGULAR),
    Profile(key=ProfileKey.PROFESSOR, label="Professor", admin_type=AdminType.ADMIN,
            capabilities=frozenset({Capability.COPY_PASTE, Capability.CREATE_USERS, Capability.REQUIRE_2FA,
                                    Capability.MANAGE_GROUPS}),
            can_create=_ALL_REGULAR),
    Profile(key=ProfileKey.STUDENT, label="Student", admin_type=AdminType.REGULAR_USER,
            capabilities=frozenset({Capability.REQUIRE_2FA})),
    # Competitors train for ICPC: only languages tagged "icpc" in judge/languages.py
    # (C, C++, Java, Python3/PyPy). Golang and JavaScript are not ICPC languages.
    # 2FA is required outside contests too; inside a contest it never is (account/tfa.py).
    Profile(key=ProfileKey.COMPETITOR, label="Competitor", admin_type=AdminType.REGULAR_USER,
            capabilities=frozenset({Capability.COPY_PASTE, Capability.REQUIRE_2FA}),
            language_tags=frozenset({LanguageTag.ICPC})),
]}

DEFAULT_PROFILE = ProfileKey.COMPETITOR


def get_profile(key):
    """Profile for ``key``; unknown keys fall back to the default profile."""
    return PROFILES.get(key) or PROFILES[DEFAULT_PROFILE]


def profile_for_legacy(admin_type, copy_paste_enabled=True):
    """
    Profile implied by the pre-profile fields. Used by the data migration and when
    code sets ``admin_type`` directly (inituser, tests, upstream paths).
    """
    if admin_type == AdminType.SUPER_ADMIN:
        return ProfileKey.ADMIN
    if admin_type == AdminType.ADMIN:
        return ProfileKey.PROFESSOR
    return ProfileKey.COMPETITOR if copy_paste_enabled else ProfileKey.STUDENT
