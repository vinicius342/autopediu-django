from drf_spectacular.generators import SchemaGenerator


def _schema():
    return SchemaGenerator().get_schema(request=None, public=True)


def test_sucesso_embrulhado_no_envelope():
    schema = _schema()
    ok = schema["paths"]["/api/v1/store"]["get"]["responses"]["200"]
    body = ok["content"]["application/json"]["schema"]
    assert body["required"] == ["ok", "data"]
    assert body["properties"]["ok"]["enum"] == [True]
    assert body["properties"]["data"] == {"$ref": "#/components/schemas/StoreProfile"}


def test_erros_documentados_com_componentes():
    schema = _schema()
    components = schema["components"]["schemas"]
    assert {"ErrorResponse", "SessionErrorResponse"} <= set(components)
    put = schema["paths"]["/api/v1/store"]["put"]["responses"]
    assert {"200", "400", "401", "403", "429"} <= set(put)
    assert put["401"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/SessionErrorResponse"
    }
    public = schema["paths"]["/api/v1/public/stores/by-slug/{slug}"]["get"]["responses"]
    assert {"200", "404", "429"} <= set(public)
    assert "401" not in public


def test_descricoes_nao_vazam_docstrings_internas():
    for path, item in _schema()["paths"].items():
        for method, operation in item.items():
            description = operation.get("description", "")
            assert "StoreScopedMixin" not in description, (method, path)
            assert "get_queryset" not in description, (method, path)
            assert description, (method, path)
