"""Fixtures compartilhadas pelos testes."""

from pathlib import Path

import pytest

pytest.register_assert_rewrite("tests.apoio")

from flask import Flask  # noqa: E402
from flask.testing import FlaskClient  # noqa: E402

from chatbot.app import criar_app  # noqa: E402
from chatbot.config import Configuracao, carregar_configuracao  # noqa: E402
from tests.apoio import (  # noqa: E402
    ConversaDeTeste,
    EnviadorFalso,
    ambiente_de_teste,
    preparar_catalogo,
    relogio_fixo,
)


@pytest.fixture
def configuracao(tmp_path: Path) -> Configuracao:
    """Configuração com credenciais fictícias e banco em uma pasta temporária.

    O banco já vem criado e com o catálogo de motos de teste
    (``tests.apoio.MODELOS_FICTICIOS``).

    Parâmetros:
        tmp_path: pasta temporária exclusiva do teste, criada pelo pytest.

    Retorna:
        A configuração de teste.

    Efeitos colaterais:
        Cria o banco de teste na pasta temporária.
    """
    configuracao = carregar_configuracao(ambiente_de_teste(tmp_path / "dados" / "chatbot.sqlite3"))
    preparar_catalogo(configuracao.caminho_banco)
    return configuracao


@pytest.fixture
def enviador() -> EnviadorFalso:
    """Substituto do cliente da Cloud API, que guarda as respostas em memória.

    Retorna:
        Um enviador falso sem respostas guardadas.
    """
    return EnviadorFalso()


@pytest.fixture
def app(configuracao: Configuracao, enviador: EnviadorFalso) -> Flask:
    """Aplicação Flask de teste, com enviador falso e relógio fixo.

    Parâmetros:
        configuracao: configuração de teste.
        enviador: substituto do cliente da Cloud API.

    Retorna:
        A aplicação, com o banco já inicializado.

    Efeitos colaterais:
        Cria o banco de teste na pasta temporária.
    """
    return criar_app(configuracao, enviador=enviador, relogio=relogio_fixo)


@pytest.fixture
def cliente(app: Flask) -> FlaskClient:
    """Cliente HTTP de testes da aplicação.

    Parâmetros:
        app: aplicação Flask de teste.

    Retorna:
        O cliente de testes do Flask.
    """
    return app.test_client()


@pytest.fixture
def conversa(cliente: FlaskClient, enviador: EnviadorFalso) -> ConversaDeTeste:
    """Usuário fictício, com telefone e BSUID, conversando pelo webhook.

    Parâmetros:
        cliente: cliente HTTP de testes.
        enviador: substituto do cliente da Cloud API.

    Retorna:
        O simulador da conversa.
    """
    return ConversaDeTeste(cliente, enviador)
