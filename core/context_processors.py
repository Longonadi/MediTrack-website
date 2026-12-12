from .permissions import CapabilityMap


def workspace(request):
    user = getattr(request, "user", None)
    return {
        "business": getattr(request, "business", None),
        "branch": getattr(request, "branch", None),
        "perms_mt": CapabilityMap(user) if user is not None else None,
    }
