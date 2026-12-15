"""Testes da verificação do webhook, da assinatura dos eventos e dos eventos ignorados."""

import json

import pytest
from flask.testing import FlaskClient

from chatbot.config import Configuracao
from tests.apoio import (
    BSUID_FICTICIO,
    TELEFONE_FICTICIO,
    TOKEN_VERIFICACAO_TESTE,
    EnviadorFalso,
    assinar,
    item_sem_texto,
    item_texto,
    ler_sessao,
    montar_evento,
    postar_evento,
)

CORPO_ASSINADO = json.dumps(montar_evento(item_texto("Oi", id_mensagem="wamid.ASSINATURA"))).encode()
DESAFIO = "1158201444"


def test_rota_de_saude_responde_ok(cliente: FlaskClient) -> None:
    """A rota ``/saude`` serve para conferir se o túnel HTTPS chega ao chatbot.

    Parâmetros:
        cliente: cliente HTTP de testes.
    """
    resposta = cliente.get("/saude")
    assert (resposta.status_code, resposta.get_data(as_text=True)) == (200, "ok")


def test_verificacao_com_token_correto_devolve_o_desafio(cliente: FlaskClient) -> None:
    """A verificação da Meta recebe de volta o valor de ``hub.challenge``.

    Parâmetros:
        cliente: cliente HTTP de testes.
    """
    resposta = cliente.get(
        "/webhook",
        query_string={
            "hub.mode": "subscribe",
            "hub.verify_token": TOKEN_VERIFICACAO_TESTE,
            "hub.challenge": DESAFIO,
        },
    )
    assert resposta.status_code == 200
    assert resposta.get_data(as_text=True) == DESAFIO


@pytest.mark.parametrize(
    "parametros",
    [
        {"hub.mode": "subscribe", "hub.verify_token": "token-errado", "hub.challenge": DESAFIO},
        {"hub.mode": "unsubscribe", "hub.verify_token": TOKEN_VERIFICACAO_TESTE, "hub.challenge": DESAFIO},
        {"hub.mode": "subscribe", "hub.verify_token": TOKEN_VERIFICACAO_TESTE},
        {},
    ],
)
def test_verificacao_invalida_e_recusada(cliente: FlaskClient, parametros: dict[str, str]) -> None:
    """Token errado, modo diferente de ``subscribe`` ou desafio ausente recebem 403.

    Parâmetros:
        cliente: cliente HTTP de testes.
        parametros: parâmetros da requisição de verificação.
    """
    resposta = cliente.get("/webhook", query_string=parametros)
    assert resposta.status_code == 403
    assert DESAFIO not in resposta.get_data(as_text=True)


@pytest.mark.parametrize(
    "assinatura",
    [
        None,
        "",
        assinar(CORPO_ASSINADO, "outra-chave-secreta"),
        assinar(CORPO_ASSINADO + b" "),
        "sha256=" + "0" * 64,
        assinar(CORPO_ASSINADO).replace("sha256=", "sha1="),
    ],
)
def test_evento_sem_assinatura_valida_e_recusado(
    cliente: FlaskClient,
    enviador: EnviadorFalso,
    configuracao: Configuracao,
    assinatura: str | None,
) -> None:
    """Eventos sem assinatura, assinados com outra chave ou com corpo alterado são recusados.

    Parâmetros:
        cliente: cliente HTTP de testes.
        enviador: substituto do cliente da Cloud API.
        configuracao: configuração de teste, com o caminho do banco.
        assinatura: valor do cabeçalho ``X-Hub-Signature-256``; ``None`` o omite.
    """
    cabecalhos = {"Content-Type": "application/json"}
    if assinatura is not None:
        cabecalhos["X-Hub-Signature-256"] = assinatura
    resposta = cliente.post("/webhook", data=CORPO_ASSINADO, headers=cabecalhos)
    assert resposta.status_code == 403
    assert enviador.enviadas == []
    assert ler_sessao(configuracao.caminho_banco, BSUID_FICTICIO) is None


def test_corpo_que_nao_e_json_e_recusado(cliente: FlaskClient, enviador: EnviadorFalso) -> None:
    """Um corpo assinado corretamente, mas que não é JSON, recebe 400.

    Parâmetros:
        cliente: cliente HTTP de testes.
        enviador: substituto do cliente da Cloud API.
    """
    corpo = b"isto nao e json"
    resposta = cliente.post("/webhook", data=corpo, headers={"X-Hub-Signature-256": assinar(corpo)})
    assert resposta.status_code == 400
    assert enviador.enviadas == []


def test_atualizacao_de_status_e_ignorada(
    cliente: FlaskClient, enviador: EnviadorFalso, configuracao: Configuracao
) -> None:
    """Avisos de entrega das mensagens enviadas (``statuses``) não são mensagens recebidas.

    Parâmetros:
        cliente: cliente HTTP de testes.
        enviador: substituto do cliente da Cloud API.
        configuracao: configuração de teste, com o caminho do banco.
    """
    evento = montar_evento()
    valor = evento["entry"][0]["changes"][0]["value"]
    del valor["messages"]
    valor["statuses"] = [
        {
            "id": "wamid.ENVIADA",
            "status": "delivered",
            "timestamp": "1795100000",
            "recipient_id": TELEFONE_FICTICIO,
            "recipient_user_id": BSUID_FICTICIO,
        }
    ]
    assert postar_evento(cliente, evento).status_code == 200
    assert enviador.enviadas == []
    assert ler_sessao(configuracao.caminho_banco, BSUID_FICTICIO) is None


@pytest.mark.parametrize("tipo", ["reaction", "edit", "revoke", "system"])
def test_itens_que_nao_sao_novas_mensagens_sao_ignorados(
    cliente: FlaskClient, enviador: EnviadorFalso, configuracao: Configuracao, tipo: str
) -> None:
    """Reações, edições, mensagens apagadas e avisos do sistema não geram resposta.

    Parâmetros:
        cliente: cliente HTTP de testes.
        enviador: substituto do cliente da Cloud API.
        configuracao: configuração de teste, com o caminho do banco.
        tipo: tipo do item recebido.
    """
    assert postar_evento(cliente, montar_evento(item_sem_texto(tipo))).status_code == 200
    assert enviador.enviadas == []
    assert ler_sessao(configuracao.caminho_banco, BSUID_FICTICIO) is None


def test_mensagens_de_outro_numero_sao_ignoradas(
    cliente: FlaskClient, enviador: EnviadorFalso, configuracao: Configuracao
) -> None:
    """Eventos de outro ``phone_number_id`` não são respondidos por este número.

    Parâmetros:
        cliente: cliente HTTP de testes.
        enviador: substituto do cliente da Cloud API.
        configuracao: configuração de teste, com o caminho do banco.
    """
    evento = montar_evento(item_texto("Oi"), id_numero="999999999999999")
    assert postar_evento(cliente, evento).status_code == 200
    assert enviador.enviadas == []
    assert ler_sessao(configuracao.caminho_banco, BSUID_FICTICIO) is None


def test_eventos_de_outros_campos_sao_ignorados(
    cliente: FlaskClient, enviador: EnviadorFalso
) -> None:
    """Só o campo ``messages`` do webhook é tratado.

    Parâmetros:
        cliente: cliente HTTP de testes.
        enviador: substituto do cliente da Cloud API.
    """
    evento = montar_evento(item_texto("Oi"))
    evento["entry"][0]["changes"][0]["field"] = "account_update"
    assert postar_evento(cliente, evento).status_code == 200
    assert enviador.enviadas == []
