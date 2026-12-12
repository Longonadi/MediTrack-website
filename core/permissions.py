"""Single source of truth for what each role may do.

Views:     @require_capability("inventory.manage") or CapabilityRequiredMixin
Templates: {% if perms_mt.inventory_manage %} (dots become underscores)
"""
from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied

OWNER, ADMIN, PHARMACIST, ATTENDANT = "owner", "admin", "pharmacist", "attendant"
ALL = {OWNER, ADMIN, PHARMACIST, ATTENDANT}
MANAGERS = {OWNER, ADMIN}
CLINICAL = {OWNER, ADMIN, PHARMACIST}

CAPABILITIES = {
    "dashboard.view": ALL,
    "pos.sell": ALL,
    "sales.view_all": CLINICAL,
    "sales.return": CLINICAL,
    "inventory.view": ALL,
    "inventory.manage": CLINICAL,
    "inventory.adjust": CLINICAL,
    "purchasing.manage": CLINICAL,
    "reports.view": CLINICAL,
    "audit.view": MANAGERS,
    "staff.manage": MANAGERS,
    "business.settings": {OWNER},
}


def has_capability(user, capability):
    if not user or not user.is_authenticated or not user.is_active or not user.business_id:
        return False
    try:
        return user.role in CAPABILITIES[capability]
    except KeyError:
        raise ValueError(f"Unknown capability {capability!r}")


def assignable_roles(user):
    """Roles this user may give to other staff."""
    if user.role == OWNER:
        return [OWNER, ADMIN, PHARMACIST, ATTENDANT]
    if user.role == ADMIN:
        return [ADMIN, PHARMACIST, ATTENDANT]
    return []


def require_capability(capability):
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if not has_capability(request.user, capability):
                raise PermissionDenied
            return view(request, *args, **kwargs)
        return wrapped
    return decorator


class CapabilityMap:
    """Template helper: perms_mt.inventory_manage -> bool."""

    def __init__(self, user):
        self.user = user

    def __getattr__(self, name):
        cap = name.replace("_", ".", 1)
        if cap not in CAPABILITIES:
            raise AttributeError(name)
        return has_capability(self.user, cap)

    def __getitem__(self, name):
        return getattr(self, name)
