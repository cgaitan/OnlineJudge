"""
Helpers for activities (roadmap ACT-5, ACT-6, ACT-6b): per-student problem order, the
access code and result codes printed on the exam sheet, and the printed sheet itself.

Codes are random strings from an alphabet without lookalikes (no I, L, 1, O, 0). Only
their HMAC is stored (ActivityParticipant). Plain codes exist only in the sheet that
is returned once when the professor prints; printing again replaces them.
"""
import hashlib
import hmac
import random
import secrets

from django.conf import settings
from django.utils.html import escape

from .kinds import get_kind

CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
ACCESS_CODE_LENGTH = 8
RESULT_CODE_LENGTH = 5
RESULT_CODE_COUNT = 3


def _random_code(length):
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(length))


def hash_code(code):
    normalized = (code or "").replace("-", "").replace(" ", "").upper()
    return hmac.new(settings.SECRET_KEY.encode(), normalized.encode(), hashlib.sha256).hexdigest()


def same_code(code, stored_hash):
    return bool(stored_hash) and hmac.compare_digest(hash_code(code), stored_hash)


def problem_order(contest, user, problems):
    """
    ``problems`` (a list) in the order ``user`` sees them. Seeded by contest and user, so a
    reload keeps the order and no table is needed (ROADMAP ACT-5). Only when the kind allows
    it and the contest turned ``shuffle_problems`` on; otherwise the order given.
    """
    if not (get_kind(contest.kind).allows_shuffle and contest.shuffle_problems):
        return list(problems)
    # Start from the display id order so the shuffle does not depend on the database's order
    ordered = sorted(problems, key=lambda p: p._id)
    random.Random(f"{contest.id}:{user.id}").shuffle(ordered)
    return ordered


def new_codes():
    """``(access_code, [result_code, ...])``: plain values, to print once."""
    access = _random_code(ACCESS_CODE_LENGTH)
    results = [_random_code(RESULT_CODE_LENGTH) for _ in range(RESULT_CODE_COUNT)]
    return access, results


def sheet_html(contest, participants):
    """
    One printed page per participant: name, username, access code, the three numbered
    result codes and the statements in that participant's order. ``participants`` is a
    list of ``(user, access_code, result_codes, problems)``.
    """
    pages = []
    for user, access_code, result_codes, problems in participants:
        real_name = getattr(getattr(user, "userprofile", None), "real_name", "") or ""
        name = escape(real_name or user.username)
        username = escape(user.username)
        codes = "".join(f"<li>{i}: <code>{escape(c)}</code></li>" for i, c in enumerate(result_codes, 1))
        statements = []
        for problem in problems:
            samples = "".join(
                f"<h4>Input</h4><pre>{escape(s.get("input", ""))}</pre>"
                f"<h4>Output</h4><pre>{escape(s.get("output", ""))}</pre>"
                for s in (problem.samples or []))
            statements.append(
                f"<section class='statement'><h2>{escape(problem._id)} - {escape(problem.title)}</h2>"
                f"<div>{problem.description}</div>"
                f"<h3>Input</h3><div>{problem.input_description}</div>"
                f"<h3>Output</h3><div>{problem.output_description}</div>{samples}</section>")
        pages.append(
            f"<div class='sheet'><div class='watermark'>{name}</div>"
            f"<h1>{escape(contest.title)}</h1>"
            f"<p><b>{name}</b> ({username})</p>"
            f"<p>Access code: <code class='big'>{escape(access_code)}</code></p>"
            f"<p>Result codes (one at random is asked when you open your results):</p><ol>{codes}</ol>"
            f"<div class='statements'>{"".join(statements)}</div></div>")
    style = ("body{font-family:sans-serif} .sheet{position:relative;page-break-after:always}"
             " .watermark{position:absolute;top:30%;left:10%;font-size:48px;color:rgba(0,0,0,.08);"
             "transform:rotate(-20deg)} .big{font-size:24px;letter-spacing:2px}"
             " pre{background:#f4f4f4;padding:6px;white-space:pre-wrap}")
    return f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{escape(contest.title)}</title>" \
           f"<style>{style}</style></head><body>{"".join(pages)}</body></html>"


# ---------- session state (per browser session, never the database) ----------

ACCESS_SESSION_KEY = "activity_access"        # list of contest ids whose access code was entered
EXAM_CHALLENGE_SESSION_KEY = "exam_challenge"  # {contest id: result code index asked, 1..3}
EXAM_VERIFIED_SESSION_KEY = "exam_verified"    # {contest id: unix time of the last good result code}
EXAM_CODE_TTL_SECONDS = 10 * 60
ACCESS_CODE_REQUIRED = "access-code-required"
EXAM_CODE_REQUIRED = "exam-code-required"


def access_granted(request, contest):
    return str(contest.id) in request.session.get(ACCESS_SESSION_KEY, [])


def grant_access(request, contest):
    granted = list(request.session.get(ACCESS_SESSION_KEY, []))
    if str(contest.id) not in granted:
        granted.append(str(contest.id))
    request.session[ACCESS_SESSION_KEY] = granted


def exam_code_verified(request, contest, now_ts):
    verified_at = request.session.get(EXAM_VERIFIED_SESSION_KEY, {}).get(str(contest.id))
    return verified_at is not None and now_ts - int(verified_at) < EXAM_CODE_TTL_SECONDS


# ---------- wrong codes (brute force) ----------

CODE_FAILURE_LIMIT = 5
CODE_LOCK_SECONDS = 15 * 60


def _lock_key(user, contest, what):
    return f"activity_code_lock:{user.id}:{contest.id}:{what}"


def code_locked(user, contest, what):
    from utils.cache import cache
    return bool(cache.get(_lock_key(user, contest, what)))


def record_code_failure(user, contest, what):
    """Count a wrong code; after CODE_FAILURE_LIMIT wrong tries the student is locked for a while."""
    from utils.cache import cache
    fail_key = f"activity_code_fail:{user.id}:{contest.id}:{what}"
    count = (cache.get(fail_key) or 0) + 1
    cache.set(fail_key, count, CODE_LOCK_SECONDS)
    if count >= CODE_FAILURE_LIMIT:
        cache.set(_lock_key(user, contest, what), True, CODE_LOCK_SECONDS)
        cache.delete(fail_key)
