from django.urls import path

from . import views

urlpatterns = [
    path("store", views.StoreProfileView.as_view(), name="store-profile"),
    path("store/opening-hours", views.OpeningHoursView.as_view(), name="store-opening-hours"),
    path(
        "store/scheduled-pauses", views.ScheduledPausesView.as_view(), name="store-scheduled-pauses"
    ),
    path("store/settings", views.StoreSettingsView.as_view(), name="store-settings"),
    path("store/delivery-area", views.DeliveryAreaView.as_view(), name="store-delivery-area"),
    path(
        "public/stores/by-slug/<slug:slug>",
        views.PublicStoreBySlugView.as_view(),
        name="public-store-by-slug",
    ),
    path(
        "public/stores/<uuid:store_id>/settings",
        views.PublicStoreSettingsView.as_view(),
        name="public-store-settings",
    ),
    path(
        "public/stores/<uuid:store_id>/delivery-area",
        views.PublicDeliveryAreaView.as_view(),
        name="public-store-delivery-area",
    ),
]
