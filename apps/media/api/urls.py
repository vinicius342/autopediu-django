from django.urls import path

from . import views

urlpatterns = [
    path("uploads/images", views.ImageUploadView.as_view(), name="image-upload"),
]
