"""Business-level data isolation primitives.

Every model owned by a business inherits TenantModel. Views must reach tenant objects through
`Model.objects.for_business(request.business)`; `get_for_business_or_404` is the shortcut.
"""
from django.db import models
from django.http import Http404


class TenantQuerySet(models.QuerySet):
    def for_business(self, business):
        if business is None:
            return self.none()
        return self.filter(business=business)


class TenantManager(models.Manager.from_queryset(TenantQuerySet)):
    pass


class TenantModel(models.Model):
    business = models.ForeignKey("accounts.Business", on_delete=models.CASCADE, related_name="+", editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = TenantManager()

    class Meta:
        abstract = True


def get_for_business_or_404(model_or_qs, business, **lookup):
    qs = model_or_qs if isinstance(model_or_qs, models.QuerySet) else model_or_qs.objects.all()
    try:
        return qs.filter(business=business).get(**lookup)
    except (qs.model.DoesNotExist, ValueError, TypeError):
        raise Http404("Not found")
