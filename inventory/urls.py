from django.urls import path

from . import views

app_name = "inventory"

urlpatterns = [
    path("products/", views.product_list, name="products"),
    path("products/new/", views.product_create, name="product_create"),
    path("products/<int:pk>/", views.product_detail, name="product_detail"),
    path("products/<int:pk>/edit/", views.product_edit, name="product_edit"),
    path("batches/", views.batch_list, name="batches"),
    path("batches/receive/", views.batch_receive, name="batch_receive"),
    path("batches/<int:pk>/adjust/", views.batch_adjust, name="batch_adjust"),
    path("movements/", views.movement_list, name="movements"),
    path("api/search/", views.product_search_api, name="search_api"),
]
