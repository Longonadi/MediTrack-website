from django import forms
from django.forms import BaseInlineFormSet, inlineformset_factory
from django.utils import timezone

from inventory.forms import DATE, MONEY_ATTRS
from inventory.models import Product, ProductSchedule

from .models import Purchase, PurchaseLine, Supplier


class SupplierForm(forms.ModelForm):
    class Meta:
        model = Supplier
        fields = ["name", "contact_person", "phone", "email", "address", "registration_number", "notes", "is_active"]
        labels = {"name": "Supplier name", "registration_number": "Licence or registration number", "is_active": "Active supplier"}
        widgets = {
            "phone": forms.TextInput(attrs={"type": "tel", "inputmode": "tel", "autocomplete": "tel"}),
            "email": forms.EmailInput(attrs={"autocomplete": "email"}),
            "address": forms.Textarea(attrs={"rows": 3}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, business, **kwargs):
        super().__init__(*args, **kwargs)
        self.business = business

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        qs = Supplier.objects.for_business(self.business).filter(name__iexact=name)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError("You already have a supplier with this name.")
        return name

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.business = self.business
        if commit:
            obj.save()
        return obj


class PurchaseForm(forms.ModelForm):
    class Meta:
        model = Purchase
        fields = ["supplier", "invoice_ref", "ordered_on", "notes"]
        labels = {"ordered_on": "Invoice date"}
        widgets = {"ordered_on": DATE, "notes": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, business, **kwargs):
        super().__init__(*args, **kwargs)
        self.business = business
        self.fields["supplier"].queryset = Supplier.objects.for_business(business).filter(is_active=True)

    def clean_ordered_on(self):
        d = self.cleaned_data["ordered_on"]
        if d > timezone.localdate():
            raise forms.ValidationError("The invoice date cannot be in the future.")
        return d


class PurchaseLineForm(forms.ModelForm):
    class Meta:
        model = PurchaseLine
        fields = ["product", "quantity", "unit_cost", "batch_number", "manufactured_on", "expires_on"]
        labels = {"unit_cost": "Cost per unit", "manufactured_on": "Manufactured", "expires_on": "Expiry date"}
        widgets = {
            "quantity": forms.NumberInput(attrs={"min": "1", "inputmode": "numeric"}),
            "unit_cost": forms.NumberInput(attrs=MONEY_ATTRS),
            "batch_number": forms.TextInput(attrs={"autocomplete": "off"}),
            "manufactured_on": DATE,
            "expires_on": DATE,
        }

    def __init__(self, *args, business=None, **kwargs):
        super().__init__(*args, **kwargs)
        field = "allowed_for_ppmv" if business.is_ppmv else "allowed_for_pharmacy"
        allowed = ProductSchedule.objects.filter(**{field: True})
        self.fields["product"].queryset = (Product.objects.for_business(business)
                                           .filter(status=Product.Status.ACTIVE, schedule__in=allowed))

    def clean(self):
        cleaned = super().clean()
        exp, mfd = cleaned.get("expires_on"), cleaned.get("manufactured_on")
        today = timezone.localdate()
        if exp and exp <= today:
            self.add_error("expires_on", "Already expired. Expired stock cannot be received; return it to the supplier.")
        if exp and mfd and mfd >= exp:
            self.add_error("manufactured_on", "Must be before the expiry date.")
        if mfd and mfd > today:
            self.add_error("manufactured_on", "Cannot be in the future.")
        return cleaned


class BaseLineFormSet(BaseInlineFormSet):
    def __init__(self, *args, business=None, **kwargs):
        self.business = business
        super().__init__(*args, **kwargs)

    def get_form_kwargs(self, index):
        kwargs = super().get_form_kwargs(index)
        kwargs["business"] = self.business
        return kwargs

    @property
    def empty_form(self):
        form = self.form(auto_id=self.auto_id, prefix=self.add_prefix("__prefix__"), empty_permitted=True,
                         use_required_attribute=False, business=self.business, renderer=self.renderer)
        self.add_fields(form, None)
        return form

    def clean(self):
        super().clean()
        if any(self.errors):
            return
        live = [f for f in self.forms if f.cleaned_data and not f.cleaned_data.get("DELETE")]
        if not live:
            raise forms.ValidationError("Add at least one line to the purchase.")


LineFormSet = inlineformset_factory(
    Purchase, PurchaseLine, form=PurchaseLineForm, formset=BaseLineFormSet, extra=1, can_delete=True, min_num=0)
