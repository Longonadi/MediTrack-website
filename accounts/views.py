from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from audit.models import AuditLog
from audit.services import client_ip, record
from core.permissions import assignable_roles, require_capability
from core.tenancy import get_for_business_or_404

from . import throttle
from .forms import (BusinessSettingsForm, LoginForm, RegistrationForm, StaffCreateForm, StaffEditForm,
                    StaffPasswordForm)
from .models import Branch, Business, User


def register(request):
    if request.user.is_authenticated and request.user.business_id:
        return redirect("core:dashboard")
    form = RegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        with transaction.atomic():
            business = Business.objects.create(
                name=d["business_name"], business_type=d["business_type"], licence_number=d["licence_number"],
                superintendent_name=d["superintendent_name"], superintendent_reg_no=d["superintendent_reg_no"],
                phone=d["phone"], address=d["address"], email=d["email"])
            branch = Branch.objects.create(business=business, name="Main branch", address=d["address"])
            user = User.objects.create_user(
                email=d["email"], password=d["password1"], full_name=d["full_name"], business=business,
                default_branch=branch, role=User.Role.OWNER, is_registered_pharmacist=d["is_registered_pharmacist"],
                pharmacist_reg_no=d["pharmacist_reg_no"])
            record(AuditLog.Action.BUSINESS_REGISTERED, f"{business.name} registered as {business.get_business_type_display()}",
                   request=request, business=business, user=user, obj=business)
        login(request, user, backend="accounts.backends.EmailBackend")
        messages.success(request, f"{business.name} is set up. Add your first products, or invite staff.")
        return redirect("core:dashboard")
    return render(request, "accounts/register.html", {"form": form})


def login_view(request):
    if request.user.is_authenticated and request.user.business_id:
        return redirect("core:dashboard")
    form = LoginForm(request.POST or None)
    ip = client_ip(request)
    locked = False
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"].lower()
        if throttle.is_locked("login", email, ip):
            locked = True
            form.add_error(None, f"Too many failed attempts. Wait {throttle.lockout_minutes()} minutes and try again.")
        else:
            user = authenticate(request, email=email, password=form.cleaned_data["password"])
            if user is not None and user.business_id:
                throttle.reset("login", email, ip)
                login(request, user)
                record(AuditLog.Action.LOGIN, f"{user.full_name} signed in", request=request, business=user.business, user=user)
                nxt = request.POST.get("next") or request.GET.get("next")
                if nxt and url_has_allowed_host_and_scheme(nxt, {request.get_host()}, require_https=request.is_secure()):
                    return redirect(nxt)
                return redirect("core:dashboard")
            throttle.register_failure("login", email, ip)
            known = User.objects.filter(email=email).select_related("business").first()
            record(AuditLog.Action.LOGIN_FAILED, f"Failed sign-in for {email}", request=request,
                   business=known.business if known else None, user=None)
            form.add_error(None, "That email and password do not match an active account.")
    return render(request, "accounts/login.html", {"form": form, "locked": locked, "next": request.GET.get("next", "")})


@require_POST
def logout_view(request):
    if request.user.is_authenticated:
        record(AuditLog.Action.LOGOUT, f"{request.user.full_name} signed out", request=request)
    logout(request)
    messages.info(request, "You have signed out.")
    return redirect("accounts:login")


@login_required
def password_change(request):
    form = PasswordChangeForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        record(AuditLog.Action.PASSWORD_RESET, f"{user.full_name} changed their password", request=request, obj=user)
        messages.success(request, "Your password has been changed.")
        return redirect("core:dashboard")
    return render(request, "accounts/password_change.html", {"form": form})


@require_capability("staff.manage")
def staff_list(request):
    staff = User.objects.filter(business=request.business).order_by("-is_active", "full_name")
    return render(request, "accounts/staff_list.html", {"staff": staff})


@require_capability("staff.manage")
def staff_create(request):
    form = StaffCreateForm(request.POST or None, actor=request.user)
    if request.method == "POST" and form.is_valid():
        user = form.save(commit=False)
        user.business = request.business
        user.default_branch = request.branch
        user.set_password(form.cleaned_data["password1"])
        user.save()
        record(AuditLog.Action.STAFF_CREATED, f"Added {user.full_name} as {user.get_role_display()}", request=request, obj=user)
        messages.success(request, f"{user.full_name} can now sign in with {user.email}. Share the password with them in person.")
        return redirect("accounts:staff")
    return render(request, "accounts/staff_form.html", {"form": form, "creating": True})


def _editable_staff(request, pk):
    member = get_for_business_or_404(User, request.business, pk=pk)
    if member.role not in assignable_roles(request.user) and member.pk != request.user.pk:
        messages.error(request, "Only an owner can change an owner's account.")
        return None
    return member


@require_capability("staff.manage")
def staff_edit(request, pk):
    member = _editable_staff(request, pk)
    if member is None:
        return redirect("accounts:staff")
    form = StaffEditForm(request.POST or None, instance=member, actor=request.user)
    if request.method == "POST" and form.is_valid():
        changed = form.changed_data
        form.save()
        record(AuditLog.Action.STAFF_CHANGED, f"Updated {member.full_name}: {', '.join(changed) or 'no changes'}",
               request=request, obj=member, data={"changed": changed})
        messages.success(request, f"{member.full_name}'s account has been saved.")
        return redirect("accounts:staff")
    return render(request, "accounts/staff_form.html", {"form": form, "member": member, "creating": False})


@require_capability("staff.manage")
def staff_password(request, pk):
    member = _editable_staff(request, pk)
    if member is None:
        return redirect("accounts:staff")
    form = StaffPasswordForm(request.POST or None, user=member)
    if request.method == "POST" and form.is_valid():
        member.set_password(form.cleaned_data["password1"])
        member.save(update_fields=["password"])
        record(AuditLog.Action.PASSWORD_RESET, f"Reset password for {member.full_name}", request=request, obj=member)
        messages.success(request, f"{member.full_name}'s password has been reset. They will need it at their next sign-in.")
        return redirect("accounts:staff")
    return render(request, "accounts/staff_password.html", {"form": form, "member": member})


@require_capability("business.settings")
def business_settings(request):
    form = BusinessSettingsForm(request.POST or None, instance=request.business)
    if request.method == "POST" and form.is_valid():
        changed = form.changed_data
        form.save()
        record(AuditLog.Action.SETTINGS_CHANGED, f"Business settings changed: {', '.join(changed) or 'no changes'}",
               request=request, obj=request.business, data={"changed": changed})
        messages.success(request, "Business settings saved.")
        return redirect(reverse("accounts:settings"))
    return render(request, "accounts/settings.html", {"form": form})
