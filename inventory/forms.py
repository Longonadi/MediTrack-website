from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone

from purchasing.models import Supplier

from .models import Batch, Category, Product, ProductSchedule

MONEY_ATTRS = {"step": "0.01", "min": "0", "inputmode": "decimal"}
DATE = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class ProductForm(forms.ModelForm):
    new_category = forms.CharField(label="Or add a new category", max_length=100, required=False)

    class Meta:
        model = Product
        fields = ["brand_name", "generic_name", "strength", "dosage_form", "unit", "pack_size", "category", "new_category",
                  "schedule", "barcode", "purchase_price", "selling_price", "reorder_level", "preferred_supplier",
                  "status", "notes"]
        labels = {
            "brand_name": "Brand or product name",
            "generic_name": "Generic name",
            "schedule": "Product schedule",
            "purchase_price": "Usual purchase price",
            "selling_price": "Selling price",
            "reorder_level": "Reorder level",
            "preferred_supplier": "Preferred supplier",
        }
        widgets = {
            "purchase_price": forms.NumberInput(attrs=MONEY_ATTRS),
            "selling_price": forms.NumberInput(attrs=MONEY_ATTRS),
            "reorder_level": forms.NumberInput(attrs={"min": "0", "inputmode": "numeric"}),
            "barcode": forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "off"}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }
        help_texts = {
            "reorder_level": "You are warned when sellable stock falls to this number or below.",
            "barcode": "Scan the pack or type the number under the barcode.",
            "selling_price": "Price per unit you sell in.",
        }

    def __init__(self, *args, business, **kwargs):
        super().__init__(*args, **kwargs)
        self.business = business
        self.fields["category"].queryset = Category.objects.for_business(business)
        self.fields["preferred_supplier"].queryset = Supplier.objects.for_business(business).filter(is_active=True)
        self.fields["schedule"].queryset = ProductSchedule.available_to(business)
        self.fields["schedule"].empty_label = None
        if business.is_ppmv:
            self.fields["schedule"].help_text = "PPMVs can only stock schedules permitted for vendors."
        else:
            self.fields["schedule"].help_text = "Decides whether a prescription or pharmacist is needed at the point of sale."

    def clean_barcode(self):
        code = (self.cleaned_data.get("barcode") or "").strip()
        if code:
            qs = Product.objects.for_business(self.business).filter(barcode=code)
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            clash = qs.first()
            if clash:
                raise ValidationError(f"This barcode is already used by {clash.display_name}.")
        return code

    def clean(self):
        cleaned = super().clean()
        name = (cleaned.get("new_category") or "").strip()
        if name:
            cleaned["category"], _ = Category.objects.get_or_create(business=self.business, name=name)
        schedule = cleaned.get("schedule")
        if schedule and not schedule.allowed_for(self.business):
            self.add_error("schedule", "This schedule is not permitted for your business type.")
        return cleaned

    def save(self, commit=True):
        product = super().save(commit=False)
        product.business = self.business
        product.category = self.cleaned_data.get("category")
        if commit:
            product.save()
        return product


class ReceiveBatchForm(forms.Form):
    """Receive stock without a purchase record, e.g. opening stock when you start using MediTrack."""

    product = forms.ModelChoiceField(queryset=Product.objects.none(), label="Product")
    batch_number = forms.CharField(label="Batch number", max_length=60, widget=forms.TextInput(attrs={"autocomplete": "off"}))
    manufactured_on = forms.DateField(label="Manufacturing date", required=False, widget=DATE)
    expires_on = forms.DateField(label="Expiry date", widget=DATE)
    quantity = forms.IntegerField(label="Quantity", min_value=1, widget=forms.NumberInput(attrs={"inputmode": "numeric"}))
    unit_cost = forms.DecimalField(label="Cost per unit", min_value=0, max_digits=12, decimal_places=2, widget=forms.NumberInput(attrs=MONEY_ATTRS))
    supplier = forms.ModelChoiceField(queryset=Supplier.objects.none(), required=False, label="Supplier")
    note = forms.CharField(label="Note", max_length=300, required=False, help_text="For example: opening stock count.")

    def __init__(self, *args, business, **kwargs):
        super().__init__(*args, **kwargs)
        self.business = business
        self.fields["product"].queryset = Product.objects.for_business(business).filter(status=Product.Status.ACTIVE).select_related("schedule")
        self.fields["supplier"].queryset = Supplier.objects.for_business(business).filter(is_active=True)

    def clean(self):
        cleaned = super().clean()
        exp, mfd = cleaned.get("expires_on"), cleaned.get("manufactured_on")
        today = timezone.localdate()
        if exp and exp <= today:
            self.add_error("expires_on", "This batch has already expired. Expired stock cannot be received.")
        if exp and mfd and mfd >= exp:
            self.add_error("manufactured_on", "The manufacturing date must be before the expiry date.")
        if mfd and mfd > today:
            self.add_error("manufactured_on", "The manufacturing date cannot be in the future.")
        product = cleaned.get("product")
        if product and not product.schedule.allowed_for(self.business):
            self.add_error("product", "This product's schedule is not permitted for your business type.")
        return cleaned


class AdjustBatchForm(forms.Form):
    MODE_CHOICES = [("count", "Correct the count"), ("write_off", "Write off units")]
    mode = forms.ChoiceField(label="Type of change", choices=MODE_CHOICES, widget=forms.RadioSelect, initial="count")
    quantity = forms.IntegerField(label="Quantity", min_value=0, widget=forms.NumberInput(attrs={"inputmode": "numeric"}),
                                  help_text="For a count: the number you counted on the shelf. For a write-off: how many units to remove.")
    reason = forms.CharField(label="Reason", max_length=300,
                             help_text="Recorded in the stock history and audit log, for example: damaged in storage, expired, recount.")

    def __init__(self, *args, batch, **kwargs):
        super().__init__(*args, **kwargs)
        self.batch = batch

    def clean(self):
        cleaned = super().clean()
        mode, qty = cleaned.get("mode"), cleaned.get("quantity")
        if qty is None:
            return cleaned
        if mode == "write_off":
            if qty < 1:
                self.add_error("quantity", "Write off at least 1 unit.")
            elif qty > self.batch.quantity_on_hand:
                self.add_error("quantity", f"Only {self.batch.quantity_on_hand} in this batch.")
        elif mode == "count" and qty == self.batch.quantity_on_hand:
            self.add_error("quantity", "That matches the current quantity, so there is nothing to change.")
        elif mode == "count" and qty > self.batch.quantity_on_hand and self.batch.is_expired():
            self.add_error("quantity", "Stock cannot be added to an expired batch.")
        return cleaned
