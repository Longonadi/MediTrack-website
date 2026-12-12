from django.urls import path

from . import views

app_name = "sales"

urlpatterns = [
    path("pos/", views.pos, name="pos"),
    path("pos/complete/", views.pos_complete, name="pos_complete"),
    path("", views.sale_list, name="list"),
    path("<int:pk>/", views.sale_detail, name="sale_detail"),
    path("<int:pk>/receipt/", views.receipt, name="receipt"),
    path("<int:pk>/return/", views.return_create, name="sale_return"),
]
