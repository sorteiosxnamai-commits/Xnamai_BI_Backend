from app.routers.store import trim_product


def test_catalogo_publico_guarda_nome_foto_e_codigo_da_variacao():
    item = trim_product({
        "produto_id": 10,
        "nome": "  Película  ",
        "codigo": "",
        "unidade": "UN",
        "imagem": "https://arquivos.mercos.com/foto.png",
        "grades_v3": [{"codigo": "2.1.001"}],
    })
    assert item == {
        "id": "10",
        "name": "Película",
        "code": "2.1.001",
        "image": "https://arquivos.mercos.com/foto.png",
        "unit": "UN",
    }


def test_catalogo_publico_ignora_item_sem_nome():
    assert trim_product({"produto_id": 1, "nome": "  "}) is None
