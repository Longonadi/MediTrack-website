from .models import AuditLog


def client_ip(request):
    if request is None:
        return None
    # Only trust REMOTE_ADDR; a proxy-supplied header can be spoofed unless the proxy is configured.
    return request.META.get("REMOTE_ADDR") or None


def record(action, summary, *, request=None, business=None, user=None, obj=None, data=None):
    if request is not None:
        user = user if user is not None else (request.user if request.user.is_authenticated else None)
        business = business if business is not None else getattr(request, "business", None)
    return AuditLog.objects.create(
        business=business,
        user=user,
        action=action,
        object_type=obj._meta.label if obj is not None else "",
        object_id=str(obj.pk) if obj is not None else "",
        summary=summary[:300],
        data=data or {},
        ip_address=client_ip(request),
    )
