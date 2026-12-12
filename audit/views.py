from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import render

from accounts.models import User
from core.permissions import require_capability

from .models import AuditLog


@require_capability("audit.view")
def audit_list(request):
    qs = AuditLog.objects.for_business(request.business).select_related("user")
    action = request.GET.get("action", "")
    if action in AuditLog.Action.values:
        qs = qs.filter(action=action)
    who = request.GET.get("user", "")
    if who.isdigit():
        qs = qs.filter(user_id=int(who))
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(summary__icontains=q) | Q(object_id=q))
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "audit/list.html", {
        "page_obj": page, "actions": AuditLog.Action.choices, "action": action, "who": who, "q": q,
        "users": User.objects.filter(business=request.business)})
