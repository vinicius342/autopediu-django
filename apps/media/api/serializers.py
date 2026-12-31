from rest_framework import serializers

from apps.media.services import ALLOWED_KINDS, CONTENT_TYPE_EXTENSIONS, MAX_IMAGE_BYTES


class ImageUploadInputSerializer(serializers.Serializer[dict[str, object]]):
    kind = serializers.ChoiceField(choices=ALLOWED_KINDS)
    content_type = serializers.ChoiceField(
        choices=list(CONTENT_TYPE_EXTENSIONS),
        error_messages={"invalid_choice": "Tipo de imagem inválido. Use JPG, PNG ou WebP."},
    )
    size = serializers.IntegerField(
        min_value=1,
        max_value=MAX_IMAGE_BYTES,
        error_messages={"max_value": "A imagem deve ter no máximo 2 MB."},
    )


class ImageUploadSerializer(serializers.Serializer[object]):
    upload_url = serializers.CharField(read_only=True)
    method = serializers.CharField(read_only=True)
    content_type = serializers.CharField(read_only=True)
    key = serializers.CharField(read_only=True)
    public_url = serializers.CharField(read_only=True)
    expires_in = serializers.IntegerField(read_only=True)
