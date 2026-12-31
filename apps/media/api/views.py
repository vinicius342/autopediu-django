from __future__ import annotations

from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from apps.core.mixins import StoreScopedMixin
from apps.media.services import create_image_upload

from .serializers import ImageUploadInputSerializer, ImageUploadSerializer


class ImageUploadThrottle(UserRateThrottle):
    scope = "image_upload"


class ImageUploadView(StoreScopedMixin, APIView):
    throttle_classes = [UserRateThrottle, ImageUploadThrottle]

    @extend_schema(
        operation_id="media_image_upload_create",
        description=(
            "Autoriza o envio de uma imagem da loja (logo, produto, pizza ou sabor) direto ao "
            "bucket: devolve uma URL PUT pré-assinada válida por `expiresIn` segundos. O cliente "
            "envia o arquivo com `Content-Type` igual a `contentType` e exatamente `size` bytes "
            "e depois grava `publicUrl` no recurso (`logoUrl`/`imageUrl`). Tipos: JPEG, PNG, "
            "WebP; até 2 MB. Sem bucket configurado: 503 UPLOAD_UNAVAILABLE."
        ),
        request=ImageUploadInputSerializer,
        responses={
            201: ImageUploadSerializer,
            503: OpenApiResponse(description="Envio de imagens não configurado."),
        },
    )
    def post(self, request: Request) -> Response:
        serializer = ImageUploadInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        upload = create_image_upload(
            self.store,
            kind=data["kind"],
            content_type=data["content_type"],
            size=data["size"],
        )
        return Response(ImageUploadSerializer(upload).data, status=status.HTTP_201_CREATED)
