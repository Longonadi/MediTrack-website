from django.urls import path

from . import views

app_name = "purchasing"

urlpatterns = [
    path("", views.purchase_list, name="purchases"),
    path("new/", views.purchase_create, name="purchase_create"),
    path("<int:pk>/", views.purchase_detail, name="purchase_detail"),
    path("<int:pk>/edit/", views.purchase_edit, name="purchase_edit"),
    path("<int:pk>/receive/", views.purchase_receive, name="purchase_receive"),
    path("<int:pk>/cancel/", views.purchase_cancel, name="purchase_cancel"),
    path("suppliers/", views.supplier_list, name="suppliers"),
    path("suppliers/new/", views.supplier_form, name="supplier_create"),
    path("suppliers/<int:pk>/", views.supplier_detail, name="supplier_detail"),
    path("suppliers/<int:pk>/edit/", views.supplier_form, name="supplier_edit"),
]
