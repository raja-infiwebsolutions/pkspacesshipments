from django.urls import path , include
from . import views

urlpatterns = [
    path("countries/sync/", views.sync_countries_view, name="country-sync-alt"),
    path("projects/sync/", views.sync_projects_view, name="projects-sync"),
    path("products/sync/", views.sync_products_view, name="products-sync"),
    path("invoices/sync/", views.sync_invoices_view, name="invoices-sync"),
]