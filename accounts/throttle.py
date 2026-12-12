"""Cache-based throttle for password checks (sign-in and pharmacist approval).

Uses the default cache. With several server processes in production, configure a shared cache
(Redis or the database cache) so the counts are shared.
"""
import hashlib

from django.conf import settings
from django.core.cache import cache


def _key(scope, identity, ip):
    raw = f"{scope}:{(identity or '').lower()}:{ip or ''}"
    return "throttle:" + hashlib.sha256(raw.encode()).hexdigest()


def is_locked(scope, identity, ip):
    return cache.get(_key(scope, identity, ip), 0) >= settings.LOGIN_MAX_ATTEMPTS


def register_failure(scope, identity, ip):
    key = _key(scope, identity, ip)
    try:
        cache.add(key, 0, settings.LOGIN_LOCKOUT_SECONDS)
        return cache.incr(key)
    except ValueError:
        cache.set(key, 1, settings.LOGIN_LOCKOUT_SECONDS)
        return 1


def reset(scope, identity, ip):
    cache.delete(_key(scope, identity, ip))


def lockout_minutes():
    return max(1, settings.LOGIN_LOCKOUT_SECONDS // 60)
