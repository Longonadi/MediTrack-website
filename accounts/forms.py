from django import forms
from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError

from core.permissions import assignable_roles

from .models import Business, User


def _password_pair_clean(form, user=None):
    p1 = form.cleaned_data.get("password1")
    p2 = form.cleaned_data.get("password2")
    if p1 and p2 and p1 != p2:
        form.add_error("password2", "The two passwords do not match.")
    elif p1:
        try:
            password_validation.validate_password(p1, user)
        except ValidationError as exc:
            form.add_error("password1", exc)


class PasswordPairMixin(forms.Form):
    password1 = forms.CharField(
        label="Password", strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password", "minlength": 10}),
        help_text="At least 10 characters. Avoid common words and number-only passwords.")
    password2 = forms.CharField(
        label="Repeat password", strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password", "minlength": 10}))


class RegistrationForm(PasswordPairMixin):
    business_type = forms.ChoiceField(
        label="Business type", choices=Business.Type.choices, widget=forms.RadioSelect)
    business_name = forms.CharField(label="Business name", max_length=160,
                                    widget=forms.TextInput(attrs={"autocomplete": "organization"}))
    licence_number = forms.CharField(label="Premises or vendor licence number", max_length=80, required=False,
                                     help_text="As printed on your licence certificate.")
    superintendent_name = forms.CharField(label="Superintendent pharmacist", max_length=160, required=False,
                                          help_text="Licensed pharmacies only.")
    superintendent_reg_no = forms.CharField(label="Superintendent registration number", max_length=80, required=False)
    phone = forms.CharField(label="Business phone", max_length=40, required=False,
                            widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel", "inputmode": "tel"}))
    address = forms.CharField(label="Premises address", required=False, widget=forms.Textarea(attrs={"rows": 3, "autocomplete": "street-address"}))
    full_name = forms.CharField(label="Your full name", max_length=160, widget=forms.TextInput(attrs={"autocomplete": "name"}))
    email = forms.EmailField(label="Your email", help_text="You will sign in with this address.",
                             widget=forms.EmailInput(attrs={"autocomplete": "email"}))
    is_registered_pharmacist = forms.BooleanField(
        label="I am a registered pharmacist", required=False,
        help_text="Lets you supervise prescription-only sales yourself.")
    pharmacist_reg_no = forms.CharField(label="Your pharmacist registration number", max_length=80, required=False)

    field_order = ["business_type", "business_name", "licence_number", "superintendent_name", "superintendent_reg_no",
                   "phone", "address", "full_name", "email", "password1", "password2",
                   "is_registered_pharmacist", "pharmacist_reg_no"]

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email=email).exists():
            raise ValidationError("An account with this email already exists. Sign in instead, or use another email.")
        return email

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("business_type") == Business.Type.PPMV:
            cleaned["superintendent_name"] = ""
            cleaned["superintendent_reg_no"] = ""
        if cleaned.get("is_registered_pharmacist") and not cleaned.get("pharmacist_reg_no"):
            self.add_error("pharmacist_reg_no", "Enter your registration number, or untick “I am a registered pharmacist”.")
        _password_pair_clean(self, User(email=cleaned.get("email", ""), full_name=cleaned.get("full_name", "")))
        return cleaned


class LoginForm(forms.Form):
    email = forms.EmailField(label="Email", widget=forms.EmailInput(attrs={"autocomplete": "username", "autofocus": True}))
    password = forms.CharField(label="Password", strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))


class StaffBaseForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["full_name", "email", "phone", "role", "is_registered_pharmacist", "pharmacist_reg_no"]
        widgets = {
            "email": forms.EmailInput(attrs={"autocomplete": "off"}),
            "phone": forms.TextInput(attrs={"type": "tel", "inputmode": "tel"}),
        }
        labels = {"full_name": "Full name", "is_registered_pharmacist": "Registered pharmacist"}

    def __init__(self, *args, actor, **kwargs):
        super().__init__(*args, **kwargs)
        self.actor = actor
        roles = assignable_roles(actor)
        self.fields["role"].choices = [(v, l) for v, l in User.Role.choices if v in roles]
        self.fields["role"].help_text = ("Sales attendants sell and see their own sales. Pharmacists also manage stock, "
                                         "returns and reports. Administrators also manage staff and see the audit log.")
        self.fields["is_registered_pharmacist"].help_text = "Pharmacists are always registered. Tick for an owner or administrator who is also a registered pharmacist."

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        qs = User.objects.filter(email=email)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError("This email is already used by another account.")
        return email

    def clean(self):
        cleaned = super().clean()
        role = cleaned.get("role")
        reg = cleaned.get("is_registered_pharmacist") or role == User.Role.PHARMACIST
        if reg and not cleaned.get("pharmacist_reg_no"):
            self.add_error("pharmacist_reg_no", "Enter the pharmacist registration number.")
        return cleaned


class StaffCreateForm(StaffBaseForm, PasswordPairMixin):
    def clean(self):
        cleaned = super().clean()
        _password_pair_clean(self, User(email=cleaned.get("email", ""), full_name=cleaned.get("full_name", "")))
        return cleaned


class StaffEditForm(StaffBaseForm):
    class Meta(StaffBaseForm.Meta):
        fields = StaffBaseForm.Meta.fields + ["is_active"]
        labels = {**StaffBaseForm.Meta.labels, "is_active": "Account active"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["is_active"].help_text = "Inactive staff cannot sign in. Their sales and audit history stay."

    def clean(self):
        cleaned = super().clean()
        if self.instance.pk == self.actor.pk:
            if not cleaned.get("is_active", True):
                self.add_error("is_active", "You cannot deactivate your own account.")
            if cleaned.get("role") != self.actor.role:
                self.add_error("role", "You cannot change your own role.")
        if self.instance.role == User.Role.OWNER and (cleaned.get("role") != User.Role.OWNER or not cleaned.get("is_active", True)):
            others = User.objects.filter(business=self.instance.business, role=User.Role.OWNER, is_active=True).exclude(pk=self.instance.pk)
            if not others.exists():
                self.add_error("role", "The business must keep at least one active owner.")
        return cleaned


class StaffPasswordForm(PasswordPairMixin):
    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean(self):
        cleaned = super().clean()
        _password_pair_clean(self, self.user)
        return cleaned


class BusinessSettingsForm(forms.ModelForm):
    class Meta:
        model = Business
        fields = ["name", "licence_number", "superintendent_name", "superintendent_reg_no", "phone", "email", "address",
                  "currency_symbol", "expiry_alert_days", "attendant_max_discount", "pharmacist_max_discount", "receipt_footer"]
        labels = {
            "name": "Business name",
            "licence_number": "Premises or vendor licence number",
            "expiry_alert_days": "Expiry warning period (days)",
            "attendant_max_discount": "Sales attendant discount limit (%)",
            "pharmacist_max_discount": "Pharmacist discount limit (%)",
            "receipt_footer": "Receipt footer",
        }
        widgets = {
            "address": forms.Textarea(attrs={"rows": 3}),
            "phone": forms.TextInput(attrs={"type": "tel", "inputmode": "tel"}),
            "attendant_max_discount": forms.NumberInput(attrs={"step": "0.5", "min": 0, "max": 100, "inputmode": "decimal"}),
            "pharmacist_max_discount": forms.NumberInput(attrs={"step": "0.5", "min": 0, "max": 100, "inputmode": "decimal"}),
            "expiry_alert_days": forms.NumberInput(attrs={"min": 1, "max": 730, "inputmode": "numeric"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.is_ppmv:
            del self.fields["superintendent_name"]
            del self.fields["superintendent_reg_no"]
        self.fields["receipt_footer"].help_text = "A short line printed at the bottom of every receipt."
