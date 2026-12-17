"""Testes do cliente da API do PAN, com respostas no formato da documentação e sem internet."""

import base64
import json
from datetime import date, datetime, timedelta, timezone
from typing import Any

import pytest
import requests

from chatbot.pan import (
    URL_PRODUCAO,
    URL_SANDBOX,
    ClientePan,
    ConfiguracaoPan,
    ErroConfiguracaoPan,
    ErroPan,
    OpcaoFinanciamento,
    PedidoSimulacao,
    PreAnalise,
    VersaoPan,
    carregar_configuracao_pan,
)

CONFIGURACAO = ConfiguracaoPan(
    url_base="https://sandbox.exemplo",
    api_key="chave-ficticia",
    secret_key="segredo-ficticio",
    usuario="00000000001_000001",
    senha="senha-ficticia",
    id_loja="000129",
    codigo_produto="200001",
    uf_licenciamento="SP",
)
AGORA = datetime(2026, 11, 19, 15, 0, tzinfo=timezone.utc)
TOKEN = {"token": "token-ficticio", "expires_in": "2026-11-19T16:00:00.000Z"}
PEDIDO = PedidoSimulacao(
    cpf="12345678909",
    data_nascimento=date(1990, 3, 7),
    ddd="11",
    celular="900000001",
    cep="01310100",
    codigo_veiculo="053081018",
    ano_modelo=2024,
    zero_km=True,
    valor_venda_centavos=1_590_000,
    entrada_centavos=300_000,
)


def resposta(status: int, conteudo: object = None) -> requests.Response:
    """Monta uma resposta HTTP com corpo JSON.

    Parâmetros:
        status: código de status HTTP.
        conteudo: objeto a serializar; ``None`` deixa o corpo vazio.

    Retorna:
        A resposta pronta.
    """
    pronta = requests.Response()
    pronta.status_code = status
    pronta._content = b"" if conteudo is None else json.dumps(conteudo).encode("utf-8")
    return pronta


class SessaoFalsa:
    """Substitui ``requests.Session``: devolve respostas na ordem e guarda as chamadas."""

    def __init__(self, *resultados: requests.Response | requests.RequestException) -> None:
        """Define as respostas.

        Parâmetros:
            resultados: respostas ou exceções de rede, na ordem das chamadas.
        """
        self.resultados = list(resultados)
        self.chamadas: list[dict[str, Any]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        """Registra a chamada e devolve o próximo resultado.

        Parâmetros:
            method: método HTTP.
            url: endereço.
            kwargs: cabeçalhos, parâmetros e corpo.

        Retorna:
            A próxima resposta.

        Exceções:
            requests.RequestException: quando configurada para falhar.
        """
        self.chamadas.append({"metodo": method, "url": url, **kwargs})
        resultado = self.resultados.pop(0)
        if isinstance(resultado, requests.RequestException):
            raise resultado
        return resultado


class Relogio:
    """Relógio ajustável dos testes."""

    def __init__(self) -> None:
        """Começa em ``AGORA``."""
        self.agora = AGORA

    def __call__(self) -> datetime:
        """Devolve o instante atual.

        Retorna:
            A data e a hora.
        """
        return self.agora


def criar_cliente(*resultados: requests.Response | requests.RequestException) -> tuple[ClientePan, SessaoFalsa, Relogio]:
    """Cria o cliente com sessão HTTP e relógio falsos.

    Parâmetros:
        resultados: respostas, na ordem das chamadas (a primeira costuma ser o token).

    Retorna:
        O cliente, a sessão e o relógio.
    """
    sessao = SessaoFalsa(*resultados)
    relogio = Relogio()
    return ClientePan(CONFIGURACAO, sessao, relogio), sessao, relogio


def test_autenticacao_usa_apikey_e_basic_com_as_credenciais() -> None:
    """O token é pedido com ``ApiKey``, Basic de ``APIKEY:SECRET_KEY`` e o usuário de integração."""
    cliente, sessao, _ = criar_cliente(resposta(200, TOKEN), resposta(200, ["HONDA"]))
    cliente.marcas()
    pedido_token, chamada = sessao.chamadas
    assert (pedido_token["metodo"], pedido_token["url"]) == ("POST", "https://sandbox.exemplo/veiculos/v0/tokens")
    esperado = base64.b64encode(b"chave-ficticia:segredo-ficticio").decode()
    assert pedido_token["headers"]["Authorization"] == f"Basic {esperado}"
    assert pedido_token["headers"]["ApiKey"] == "chave-ficticia"
    assert pedido_token["json"] == {
        "username": "00000000001_000001",
        "password": "senha-ficticia",
        "grant_type": "client_credentials+password",
    }
    assert chamada["headers"]["Authorization"] == "Bearer token-ficticio"
    assert chamada["headers"]["ApiKey"] == "chave-ficticia"


def test_token_e_reaproveitado_ate_perto_de_expirar() -> None:
    """O limite é de 5 tokens por minuto: o cliente só pede outro perto da expiração."""
    novo = {"token": "token-novo", "expires_in": "2026-11-19T17:00:00.000Z"}
    cliente, sessao, relogio = criar_cliente(
        resposta(200, TOKEN), resposta(200, []), resposta(200, []), resposta(200, novo), resposta(200, [])
    )
    cliente.marcas()
    cliente.modelos("HONDA")
    relogio.agora = AGORA + timedelta(minutes=59)
    cliente.marcas()
    pedidos_de_token = [chamada for chamada in sessao.chamadas if chamada["url"].endswith("/tokens")]
    assert len(pedidos_de_token) == 2
    assert sessao.chamadas[-1]["headers"]["Authorization"] == "Bearer token-novo"


def test_token_recusado_e_renovado_uma_vez() -> None:
    """Um 401 numa chamada leva a um token novo e a uma única repetição."""
    cliente, sessao, _ = criar_cliente(
        resposta(200, TOKEN),
        resposta(401, {"codigo": "401", "mensagem": "Invalid or missing credentials"}),
        resposta(200, {"token": "outro", "expires_in": "2026-11-19T16:00:00.000Z"}),
        resposta(200, ["HONDA"]),
    )
    assert cliente.marcas() == ["HONDA"]
    assert len(sessao.chamadas) == 4


def test_preanalise_le_o_farol_e_os_campos_exigidos() -> None:
    """A pré-análise usa a loja, o CPF e a categoria de motos."""
    farol = {
        "camposRequeridos": [
            {"campo": "CPF", "requerido": True},
            {"campo": "Renda (mês)", "requerido": False},
        ],
        "descricaoPA": "Até R$ 12.373,00. Parcela até R$ 1.050,00. Prazo até 48x e zero de entrada.",
        "codigo": 2,
        "descricao": "Pré-Aprovado",
    }
    cliente, sessao, _ = criar_cliente(resposta(200, TOKEN), resposta(200, farol))
    resultado = cliente.preanalise("12345678909")
    assert resultado == PreAnalise(
        2, "Pré-Aprovado", farol["descricaoPA"], {"CPF": True, "Renda (mês)": False}
    )
    assert resultado.elegivel
    chamada = sessao.chamadas[1]
    assert chamada["url"] == "https://sandbox.exemplo/veiculos/v0/lojas/000129/preanalise"
    assert chamada["params"] == {"cpf": "12345678909", "categoriaVeiculo": "MOTOS"}


def test_catalogo_de_marcas_modelos_e_versoes() -> None:
    """Marcas sem espaços sobrando; versões Molicar com código e valor em centavos."""
    versoes = [
        {"codigoMolicar": "053081018", "valorMolicar": 15900.0, "descricaoVersao": "TITAN S  FLEXONE "},
        {"codigoMolicar": "", "valorMolicar": 1.0, "descricaoVersao": "sem código"},
    ]
    cliente, sessao, _ = criar_cliente(
        resposta(200, TOKEN),
        resposta(200, ["HONDA  ", "", "YAMAHA"]),
        resposta(200, ["CG 160", "NXR 160 BROS"]),
        resposta(200, versoes),
    )
    assert cliente.marcas() == ["HONDA", "YAMAHA"]
    assert cliente.modelos("HONDA") == ["CG 160", "NXR 160 BROS"]
    assert cliente.versoes("HONDA", "CG 160", 2024) == [VersaoPan("053081018", "TITAN S FLEXONE", 1_590_000)]
    assert sessao.chamadas[1]["params"] == {"categoriaVeiculo": "Motocicletas"}
    assert sessao.chamadas[2]["params"] == {"descricaoCategoria": "Motocicletas", "nomeMarca": "HONDA"}
    assert sessao.chamadas[3]["params"] == {
        "descricaoCategoria": "Motocicletas",
        "nomeMarca": "HONDA",
        "descricaoModelo": "CG 160",
        "anoModelo": "2024",
        "ufLicenciamento": "SP",
    }


def test_simulacao_monta_o_corpo_e_le_as_condicoes() -> None:
    """O corpo segue o exemplo de motos; só as condições com sucesso viram opções."""
    retorno = {
        "identificadorSimulacao": "63cae7ce1779330007098585",
        "simulacoes": [
            {
                "prazo": 48,
                "valorParcela": 522.99,
                "entradaAnalisada": 3000,
                "status": {"sucesso": True, "mensagem": None},
                "dadosOperacao": {"taxaJurosAoMes": 1.61, "taxaCETAoMes": 2.81},
            },
            {
                "prazo": 24,
                "valorParcela": 891.58,
                "entradaAnalisada": 3000,
                "status": {"sucesso": True, "mensagem": None},
                "dadosOperacao": {"taxaJurosAoMes": 1.63, "taxaCETAoMes": 3.83},
            },
            {"prazo": 60, "valorParcela": 0, "status": {"sucesso": False, "mensagem": "Prazo indisponível"}},
        ],
    }
    cliente, sessao, _ = criar_cliente(resposta(200, TOKEN), resposta(200, retorno))
    resultado = cliente.simular(PEDIDO)
    assert resultado.identificador == "63cae7ce1779330007098585"
    assert resultado.opcoes == (
        OpcaoFinanciamento(24, 89_158, 300_000, 1.63, 3.83),
        OpcaoFinanciamento(48, 52_299, 300_000, 1.61, 2.81),
    )
    assert resultado.mensagens == ("Prazo indisponível",)
    corpo = sessao.chamadas[1]["json"]
    assert sessao.chamadas[1]["url"] == "https://sandbox.exemplo/openapi/veiculos/v1/simulacao"
    assert corpo["dadosBasicos"] == {"tipoIdLoja": "CODIGO_LOJA", "idLoja": "000129", "codigoProduto": "200001"}
    assert corpo["dadosCliente"] == {
        "cpf": "12345678909",
        "dataNascimento": "1990-03-07",
        "ddd": "11",
        "celular": "900000001",
        "cep": "01310-100",
        "taxistaPne": False,
    }
    assert corpo["dadosVeiculos"] == [
        {
            "categoria": "MOTOS",
            "codigoVeiculo": "053081018",
            "zeroKm": True,
            "anoModelo": 2024,
            "ufLicenciamento": "SP",
            "valorVenda": 15900.0,
        }
    ]
    assert corpo["simulacao"] == {"tipoCalculo": "Multiplos", "valorEntrada": 3000.0, "prazos": [{}]}


@pytest.mark.parametrize(
    ("resultado", "status", "temporario"),
    [
        (resposta(400, {"codigo": "Erro", "mensagem": "CPF 12345678909 inválido"}), 400, False),
        (resposta(400, [{"codigo": "Erro", "mensagem": "Campo CNPJ_LOJA inválido"}]), 400, False),
        (resposta(503), 503, True),
        (resposta(429, {"codigo": "429"}), 429, True),
        (requests.ConnectionError("sem rede"), None, True),
    ],
)
def test_falhas_viram_erro_pan_sem_dados_pessoais(
    resultado: requests.Response | requests.RequestException, status: int | None, temporario: bool
) -> None:
    """Erros guardam status e se são temporários; números longos (como CPFs) são ocultados.

    Parâmetros:
        resultado: resposta ou exceção da chamada.
        status: status esperado no erro.
        temporario: se o erro deve permitir nova tentativa.
    """
    cliente, _, _ = criar_cliente(resposta(200, TOKEN), resultado)
    with pytest.raises(ErroPan) as erro:
        cliente.preanalise("12345678909")
    assert (erro.value.status, erro.value.temporario) == (status, temporario)
    assert "12345678909" not in str(erro.value)


def test_autenticacao_recusada_vira_erro() -> None:
    """Usuário ou senha errados (HTTP 400 no token) interrompem a chamada."""
    erro_token = {"codigo": "400", "mensagem": "Ocorreu um erro.", "detalhes": ["Usuário ou senha incorreta."]}
    cliente, _, _ = criar_cliente(resposta(400, erro_token))
    with pytest.raises(ErroPan, match="HTTP 400"):
        cliente.marcas()


AMBIENTE_PAN = {
    "PAN_API_KEY": "chave",
    "PAN_SECRET_KEY": "segredo",
    "PAN_USUARIO": "usuario",
    "PAN_SENHA": "senha",
    "PAN_ID_LOJA": "000129",
    "PAN_CODIGO_PRODUTO": "200001",
    "PAN_UF_LICENCIAMENTO": "sp",
}


def test_configuracao_do_pan() -> None:
    """Sandbox é o padrão; produção e endereço próprio são opcionais; segredos fora do repr."""
    sandbox = carregar_configuracao_pan(AMBIENTE_PAN)
    assert (sandbox.url_base, sandbox.uf_licenciamento) == (URL_SANDBOX, "SP")
    assert carregar_configuracao_pan({**AMBIENTE_PAN, "PAN_AMBIENTE": "producao"}).url_base == URL_PRODUCAO
    assert carregar_configuracao_pan({**AMBIENTE_PAN, "PAN_URL_BASE": "https://outro/"}).url_base == "https://outro"
    texto = repr(sandbox)
    assert "segredo" not in texto and "senha" not in texto and "'chave'" not in texto


@pytest.mark.parametrize(
    ("mudanca", "trecho"),
    [
        ({"PAN_API_KEY": ""}, "PAN_API_KEY"),
        ({"PAN_AMBIENTE": "teste"}, "PAN_AMBIENTE"),
        ({"PAN_UF_LICENCIAMENTO": "São Paulo"}, "PAN_UF_LICENCIAMENTO"),
    ],
)
def test_configuracao_invalida_do_pan(mudanca: dict[str, str], trecho: str) -> None:
    """Variáveis ausentes ou inválidas impedem o processo de começar.

    Parâmetros:
        mudanca: variáveis alteradas.
        trecho: variável que deve ser citada no erro.
    """
    with pytest.raises(ErroConfiguracaoPan, match=trecho):
        carregar_configuracao_pan({**AMBIENTE_PAN, **mudanca})
