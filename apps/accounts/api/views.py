from __future__ import annotations

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle
from rest_framework.views import APIView

from apps.accounts.services import auth, password_reset, register, tokens
from apps.core.exceptions import INVALID_SESSION_MESSAGE, DomainError
from apps.core.throttles import FailFastThrottleMixin
from apps.stores import selectors as store_selectors
from apps.stores.models import Store

from .serializers import (
    LoginInputSerializer,
    MeSerializer,
    PasswordChangeSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    RefreshInputSerializer,
    RegisterInputSerializer,
    RegisterResponseSerializer,
    TokenPairSerializer,
)
from .throttles import (
    LoginEmailThrottle,
    LoginThrottle,
    PasswordChangeThrottle,
    PasswordResetEmailThrottle,
    PasswordResetIpThrottle,
    RegisterThrottle,
)


class PublicAuthView(APIView):
    """Base das rotas publicas de auth: sem credencial, sem CSRF/sessao."""

    authentication_classes: list[type] = []
    permission_classes = [AllowAny]


def _store_of(user: object) -> Store | None:
    store: Store | None = getattr(user, "store", None)
    return None if store is None else store_selectors.get_store_profile(store)


class RegisterView(PublicAuthView):
    throttle_classes = [RegisterThrottle]

    @extend_schema(
        operation_id="auth_register",
        description=(
            "Cadastra o lojista: cria usuário, loja, configurações padrão e assinatura em "
            "trial numa única transação. E-mail repetido: 400 EMAIL_IN_USE."
        ),
        request=RegisterInputSerializer,
        responses={201: RegisterResponseSerializer},
    )
    def post(self, request: Request) -> Response:
        serializer = RegisterInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        owner = register.register_owner(
            email=data["email"],
            password=data["password"],
            restaurant_name=data["restaurant_name"],
            phone=data["phone"],
        )
        pair = tokens.issue_token_pair(owner.user, touch_last_login=True)
        body = {
            "access": pair.access,
            "refresh": pair.refresh,
            "user": owner.user,
            "store": store_selectors.get_store_profile(owner.store),
        }
        return Response(RegisterResponseSerializer(body).data, status=status.HTTP_201_CREATED)


class LoginView(FailFastThrottleMixin, PublicAuthView):
    throttle_classes = [AnonRateThrottle, LoginThrottle, LoginEmailThrottle]

    @extend_schema(
        operation_id="auth_login",
        description="Login por e-mail e senha. Falha: 401 INVALID_CREDENTIALS (mesma resposta "
        "para conta inexistente).",
        request=LoginInputSerializer,
        responses={
            200: TokenPairSerializer,
            401: OpenApiResponse(description="Credenciais inválidas."),
        },
    )
    def post(self, request: Request) -> Response:
        serializer = LoginInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        _, pair = auth.login(data["email"], data["password"])
        return Response(TokenPairSerializer({"access": pair.access, "refresh": pair.refresh}).data)


class RefreshView(PublicAuthView):
    throttle_classes = [AnonRateThrottle]

    @extend_schema(
        operation_id="auth_refresh",
        description="Troca o refresh por um par novo (rotação: o refresh usado deixa de valer).",
        request=RefreshInputSerializer,
        responses={200: TokenPairSerializer, 401: OpenApiResponse(description="Refresh inválido.")},
    )
    def post(self, request: Request) -> Response:
        serializer = RefreshInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            pair = tokens.rotate_refresh_token(serializer.validated_data["refresh"])
        except tokens.InvalidRefreshToken:
            raise DomainError(
                "INVALID_REFRESH_TOKEN",
                INVALID_SESSION_MESSAGE,
                status_code=status.HTTP_401_UNAUTHORIZED,
            ) from None
        return Response(TokenPairSerializer({"access": pair.access, "refresh": pair.refresh}).data)


class AuthenticatedView(APIView):
    """Rotas de auth que exigem so um usuario autenticado (nao precisam de loja)."""

    permission_classes = [IsAuthenticated]


class LogoutView(PublicAuthView):
    """Logout so com o refresh: funciona com o access ja vencido (o front nao precisa renovar
    antes). Sem autenticacao: um `Authorization` vencido no header e ignorado, nao gera 401."""

    throttle_classes = [AnonRateThrottle]

    @extend_schema(
        operation_id="auth_logout",
        description=(
            "Revoga o refresh informado (idempotente; refresh inválido, vencido ou já revogado "
            "também responde 204). Não exige access: a posse do refresh basta."
        ),
        request=RefreshInputSerializer,
        responses={
            204: OpenApiResponse(description="Sessão encerrada."),
            400: OpenApiResponse(description="Corpo inválido."),
            429: OpenApiResponse(description="Muitas requisições."),
        },
    )
    def post(self, request: Request) -> Response:
        serializer = RefreshInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tokens.revoke_refresh_token(serializer.validated_data["refresh"])
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(AuthenticatedView):
    @extend_schema(
        operation_id="auth_me",
        description="Usuário autenticado e sua loja (null se a conta não tiver loja).",
        responses=MeSerializer,
    )
    def get(self, request: Request) -> Response:
        user = request.user
        return Response(MeSerializer({"user": user, "store": _store_of(user)}).data)


class PasswordChangeView(AuthenticatedView):
    throttle_classes = [UserRateThrottle, PasswordChangeThrottle]

    @extend_schema(
        operation_id="auth_password_change",
        description=(
            "Troca a senha (exige a senha atual), revoga todas as sessões e devolve um par "
            "novo de tokens para a sessão atual."
        ),
        request=PasswordChangeSerializer,
        responses=TokenPairSerializer,
    )
    def post(self, request: Request) -> Response:
        serializer = PasswordChangeSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        pair = auth.change_password(request.user, data["current_password"], data["new_password"])  # type: ignore[arg-type]
        return Response(TokenPairSerializer({"access": pair.access, "refresh": pair.refresh}).data)


class PasswordResetRequestView(FailFastThrottleMixin, PublicAuthView):
    # IP primeiro: IP bloqueado nao chega a gravar linha por e-mail no cache.
    throttle_classes = [PasswordResetIpThrottle, PasswordResetEmailThrottle]

    @extend_schema(
        operation_id="auth_password_reset",
        description="Pede o e-mail de redefinição. Responde sempre 200, exista ou não a conta.",
        request=PasswordResetRequestSerializer,
        responses={200: OpenApiTypes.BOOL},
    )
    def post(self, request: Request) -> Response:
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        password_reset.request_password_reset(serializer.validated_data["email"])
        return Response(True)


class PasswordResetConfirmView(PublicAuthView):
    throttle_classes = [AnonRateThrottle]

    @extend_schema(
        operation_id="auth_password_reset_confirm",
        description=(
            "Define a nova senha com o uid/token do e-mail. Token inválido, expirado ou já "
            "usado: 400 INVALID_RESET_TOKEN."
        ),
        request=PasswordResetConfirmSerializer,
        responses={200: OpenApiTypes.BOOL},
    )
    def post(self, request: Request) -> Response:
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        password_reset.confirm_password_reset(data["uid"], data["token"], data["new_password"])
        return Response(True)
