"""URLconf so de testes: views que exercitam envelope e exception handler."""

from django.urls import path
from rest_framework import generics, serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.exceptions import DomainError
from apps.core.mixins import StoreScopedMixin
from apps.stores.models import DeliveryCity, DeliveryNeighborhood


class PublicOkView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list[type] = []

    def get(self, request):
        return Response({"restaurant_name": "Pizzaria", "prices_by_size_id": {"a_b": 1}})

    def post(self, request):
        return Response({"id": 1}, status=status.HTTP_201_CREATED)

    def delete(self, request):
        return Response(status=status.HTTP_204_NO_CONTENT)


class InputSerializer(serializers.Serializer):
    restaurant_name = serializers.CharField(max_length=5)
    phone = serializers.CharField()


class ValidationView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list[type] = []

    def post(self, request):
        s = InputSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return Response(s.data)


class DomainErrorView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list[type] = []

    def get(self, request):
        raise DomainError(
            "PRICE_CHANGED",
            "O valor mudou.",
            status_code=409,
            message_key="error",
            total=1234,
            accepted_payment_methods=["pix"],
        )


class ProtectedView(APIView):
    def get(self, request):
        return Response({"id": str(request.user.pk)})


class BoomView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list[type] = []

    def get(self, request):
        raise RuntimeError("boom")


class CitySerializer(serializers.ModelSerializer):
    class Meta:
        model = DeliveryCity
        fields = ["id", "name"]


class ScopedCityView(StoreScopedMixin, generics.RetrieveUpdateAPIView):
    """Exercita StoreScopedMixin (filtro direto por `store`)."""

    queryset = DeliveryCity.objects.all()
    serializer_class = CitySerializer


class NeighborhoodSerializer(serializers.ModelSerializer):
    class Meta:
        model = DeliveryNeighborhood
        fields = ["id", "name"]


class ScopedNeighborhoodListView(StoreScopedMixin, generics.ListAPIView):
    """Exercita StoreScopedMixin com `store_field` aninhado."""

    store_field = "city__store"
    queryset = DeliveryNeighborhood.objects.order_by("id")
    serializer_class = NeighborhoodSerializer
    pagination_class = None


handler400 = "apps.core.views.bad_request"
handler403 = "apps.core.views.permission_denied"
handler404 = "apps.core.views.not_found"
handler500 = "apps.core.views.server_error"

urlpatterns = [
    path("t/ok", PublicOkView.as_view()),
    path("t/validation", ValidationView.as_view()),
    path("t/domain", DomainErrorView.as_view()),
    path("t/protected", ProtectedView.as_view()),
    path("t/boom", BoomView.as_view()),
    path("t/cities/<int:pk>", ScopedCityView.as_view()),
    path("t/neighborhoods", ScopedNeighborhoodListView.as_view()),
]
