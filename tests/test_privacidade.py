"""Testes que garantem que CPF, data de nascimento e conteúdo das mensagens ficam fora dos logs."""

import logging

import pytest
from flask.testing import FlaskClient

from tests.apoio import (
    BSUID_FICTICIO,
    CEP_FICTICIO,
    CEP_FICTICIO_DIGITOS,
    CPF_FICTICIO,
    CPF_FICTICIO_DIGITOS,
    DATA_FICTICIA,
    DATA_FICTICIA_ISO,
    ENTRADA_FICTICIA,
    MODELO_FICTICIO,
    TELEFONE_FICTICIO,
    VALOR_FICTICIO,
    ConversaDeTeste,
    EnviadorFalso,
    falhar_ao_gravar,
    item_texto,
    montar_evento,
    postar_evento,
)

PRIMEIRA_MENSAGEM = "Oi, tudo bem? Quero me cadastrar"
CPF_ERRADO = "123.456.789-00"
DADOS_SENSIVEIS = (
    PRIMEIRA_MENSAGEM,
    CPF_FICTICIO,
    CPF_FICTICIO_DIGITOS,
    CPF_ERRADO,
    "12345678900",
    DATA_FICTICIA,
    DATA_FICTICIA_ISO,
    MODELO_FICTICIO,
    TELEFONE_FICTICIO,
    BSUID_FICTICIO,
    CEP_FICTICIO,
    CEP_FICTICIO_DIGITOS,
)


def conferir_ausencia_de_dados(texto_dos_logs: str) -> None:
    """Confere que nenhum dado pessoal ou conteúdo de mensagem aparece no texto dos logs.

    Parâmetros:
        texto_dos_logs: tudo o que foi registrado durante o teste.

    Exceções:
        AssertionError: se algum dado sensível aparecer.
    """
    for dado in DADOS_SENSIVEIS:
        assert dado not in texto_dos_logs, f"dado sensível encontrado nos logs: {dado!r}"


def test_logs_do_fluxo_completo_nao_trazem_dados_pessoais(
    conversa: ConversaDeTeste, caplog: pytest.LogCaptureFixture
) -> None:
    """Uma coleta completa, com uma resposta inválida no meio, não vaza dados nos logs.

    Parâmetros:
        conversa: usuário fictício conversando pelo webhook.
        caplog: captura dos logs feita pelo pytest.
    """
    caplog.set_level(logging.DEBUG)
    for texto in (
        PRIMEIRA_MENSAGEM,
        "autorizo",
        CPF_ERRADO,
        CPF_FICTICIO,
        DATA_FICTICIA,
        CEP_FICTICIO,
        MODELO_FICTICIO,
        "usada",
        "2021",
        VALOR_FICTICIO,
        ENTRADA_FICTICIA,
        "sim",
    ):
        conversa.enviar_texto(texto)
    assert "Coleta concluída" in caplog.text
    conferir_ausencia_de_dados(caplog.text)


def test_logs_de_falhas_nao_trazem_dados_pessoais(
    cliente: FlaskClient,
    enviador: EnviadorFalso,
    conversa: ConversaDeTeste,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Falhas de envio e de gravação são registradas sem dados pessoais.

    Parâmetros:
        cliente: cliente HTTP de testes.
        enviador: substituto do cliente da Cloud API.
        conversa: usuário fictício conversando pelo webhook.
        caplog: captura dos logs feita pelo pytest.
        monkeypatch: utilitário do pytest para substituir funções.
    """
    caplog.set_level(logging.DEBUG)
    conversa.iniciar(PRIMEIRA_MENSAGEM)
    conversa.enviar_texto(CPF_FICTICIO)

    enviador.falhar = True
    postar_evento(cliente, montar_evento(item_texto(DATA_FICTICIA)))
    enviador.falhar = False
    for texto in (CEP_FICTICIO, MODELO_FICTICIO, "usada", "2021", VALOR_FICTICIO, ENTRADA_FICTICIA):
        conversa.enviar_texto(texto)
    monkeypatch.setattr("chatbot.atendimento.salvar_coleta", falhar_ao_gravar)
    assert postar_evento(cliente, montar_evento(item_texto("sim"))).status_code == 500

    assert "não foi enviada" in caplog.text
    assert "Falha ao processar" in caplog.text
    conferir_ausencia_de_dados(caplog.text)
