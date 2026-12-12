from django.contrib.auth import logout
from django.shortcuts import redirect


class TenantMiddleware:
    """Attach request.business and request.branch for signed-in staff.

    Platform operators (no business) may use the Django admin only. Staff whose business has been
    deactivated are signed out.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.business = None
        request.branch = None
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and user.business_id:
            business = user.business
            if not business.is_active or not user.is_active:
                logout(request)
                return redirect("accounts:login")
            request.business = business
            branch = user.default_branch if user.default_branch_id and user.default_branch.business_id == business.id else None
            if branch is None:
                branch = business.branches.filter(is_active=True).order_by("id").first()
            request.branch = branch
        return self.get_response(request)
