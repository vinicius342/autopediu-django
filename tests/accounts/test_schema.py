from drf_spectacular.generators import SchemaGenerator

PUBLIC = [
    "register",
    "login",
    "refresh",
    "password/reset",
    "password/reset/confirm",
]


def _paths():
    return SchemaGenerator().get_schema(request=None, public=True)["paths"]


def test_rotas_publicas_de_auth_sem_security():
    paths = _paths()
    for name in PUBLIC:
        operation = paths[f"/api/v1/auth/{name}"]["post"]
        assert not any(operation.get("security", [])), name


def test_rotas_autenticadas_exigem_bearer():
    paths = _paths()
    assert paths["/api/v1/auth/logout"]["post"]["security"]
    assert paths["/api/v1/auth/me"]["get"]["security"]
    assert paths["/api/v1/auth/password/change"]["post"]["security"]


def test_respostas_documentadas():
    paths = _paths()
    assert "201" in paths["/api/v1/auth/register"]["post"]["responses"]
    assert "204" in paths["/api/v1/auth/logout"]["post"]["responses"]
    assert {"200", "400", "429"} <= set(paths["/api/v1/auth/login"]["post"]["responses"])
    body = paths["/api/v1/auth/register"]["post"]["responses"]["201"]["content"]
    data = body["application/json"]["schema"]["properties"]["data"]
    assert data == {"$ref": "#/components/schemas/RegisterResponse"}
