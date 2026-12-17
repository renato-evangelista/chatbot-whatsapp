"""Testes do reenvio de eventos pela Meta e de falhas na gravação ou no envio das respostas."""

import pytest
from flask.testing import FlaskClient

from chatbot import mensagens
from chatbot.config import Configuracao
from tests.apoio import (
    BSUID_FICTICIO,
    CPF_FICTICIO,
    CPF_FICTICIO_DIGITOS,
    DATA_FICTICIA,
    DATA_FICTICIA_ISO,
    ENTRADA_FICTICIA,
    MODELO_FICTICIO,
    PRIMEIRA_PERGUNTA,
    VALOR_FICTICIO,
    ConversaDeTeste,
    EnviadorFalso,
    etapa_atual,
    falhar_ao_gravar,
    item_texto,
    ler_coletas,
    ler_sessao,
    montar_evento,
    postar_evento,
)


def ate_a_confirmacao(conversa: ConversaDeTeste) -> None:
    """Responde todas as perguntas até o resumo, que fica esperando a confirmação.

    Parâmetros:
        conversa: usuário fictício conversando pelo webhook.
    """
    conversa.ate_o_modelo()
    for texto in (MODELO_FICTICIO, "usada", "2021", VALOR_FICTICIO, ENTRADA_FICTICIA):
        conversa.enviar_texto(texto)


def test_reenvio_do_mesmo_evento_nao_avanca_a_etapa_de_novo(
    cliente: FlaskClient, enviador: EnviadorFalso, configuracao: Configuracao
) -> None:
    """Sem deduplicação, a data reenviada seria tratada como o CEP.

    Parâmetros:
        cliente: cliente HTTP de testes.
        enviador: substituto do cliente da Cloud API.
        configuracao: configuração de teste, com o caminho do banco.
    """
    conversa = ConversaDeTeste(cliente, enviador)
    conversa.iniciar()
    conversa.enviar_texto(CPF_FICTICIO)
    evento = montar_evento(item_texto(DATA_FICTICIA, id_mensagem="wamid.REENVIO.DATA"))
    for _ in range(3):
        assert postar_evento(cliente, evento).status_code == 200

    assert enviador.textos.count(mensagens.PERGUNTA_CEP) == 1
    assert etapa_atual(configuracao.caminho_banco) == "cep"
    assert ler_coletas(configuracao.caminho_banco) == []


def test_reenvio_do_evento_final_nao_duplica_a_coleta(
    cliente: FlaskClient, enviador: EnviadorFalso, configuracao: Configuracao
) -> None:
    """A mensagem que conclui a coleta, se reenviada, não gera outro registro nem outra confirmação.

    Parâmetros:
        cliente: cliente HTTP de testes.
        enviador: substituto do cliente da Cloud API.
        configuracao: configuração de teste, com o caminho do banco.
    """
    conversa = ConversaDeTeste(cliente, enviador)
    ate_a_confirmacao(conversa)
    evento = montar_evento(item_texto("sim", id_mensagem="wamid.REENVIO.CONFIRMACAO"))
    assert postar_evento(cliente, evento).status_code == 200
    assert postar_evento(cliente, evento).status_code == 200

    assert len(ler_coletas(configuracao.caminho_banco)) == 1
    assert enviador.textos.count(mensagens.CONFIRMACAO) == 1
    assert enviador.textos[-1] == mensagens.CONFIRMACAO


def test_mensagem_repetida_no_mesmo_evento_e_tratada_uma_vez(
    cliente: FlaskClient, enviador: EnviadorFalso
) -> None:
    """Um payload com o mesmo ID duas vezes gera uma única resposta.

    Parâmetros:
        cliente: cliente HTTP de testes.
        enviador: substituto do cliente da Cloud API.
    """
    item = item_texto("Oi", id_mensagem="wamid.REPETIDA")
    assert postar_evento(cliente, montar_evento(item, item)).status_code == 200
    assert enviador.textos == [PRIMEIRA_PERGUNTA]


def test_falha_ao_gravar_a_coleta_desfaz_a_conclusao(
    cliente: FlaskClient,
    enviador: EnviadorFalso,
    configuracao: Configuracao,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Conclusão e registro são gravados juntos: se o registro falha, nada é gravado.

    O webhook responde 500 para a Meta reenviar o evento; no reenvio, com o
    banco funcionando, a coleta é concluída normalmente.

    Parâmetros:
        cliente: cliente HTTP de testes.
        enviador: substituto do cliente da Cloud API.
        configuracao: configuração de teste, com o caminho do banco.
        monkeypatch: utilitário do pytest para substituir funções.
    """
    conversa = ConversaDeTeste(cliente, enviador)
    ate_a_confirmacao(conversa)
    evento = montar_evento(item_texto("sim", id_mensagem="wamid.FALHA.CONFIRMACAO"))
    respostas_antes = len(enviador.enviadas)

    monkeypatch.setattr("chatbot.atendimento.salvar_coleta", falhar_ao_gravar)
    assert postar_evento(cliente, evento).status_code == 500
    assert len(enviador.enviadas) == respostas_antes
    sessao = ler_sessao(configuracao.caminho_banco, BSUID_FICTICIO)
    assert sessao is not None
    assert (sessao["etapa"], sessao["cpf"], sessao["data_nascimento"]) == (
        "confirmacao",
        CPF_FICTICIO_DIGITOS,
        DATA_FICTICIA_ISO,
    )
    assert sessao["moto"] is not None
    assert ler_coletas(configuracao.caminho_banco) == []

    monkeypatch.undo()
    assert postar_evento(cliente, evento).status_code == 200
    assert enviador.textos[-1] == mensagens.CONFIRMACAO
    assert len(ler_coletas(configuracao.caminho_banco)) == 1
    assert etapa_atual(configuracao.caminho_banco) == "concluida"


def test_falha_no_envio_mantem_o_estado_gravado(
    cliente: FlaskClient, enviador: EnviadorFalso, configuracao: Configuracao
) -> None:
    """Se a Graph API falhar, o estado continua gravado e a pessoa pode retomar a conversa.

    Parâmetros:
        cliente: cliente HTTP de testes.
        enviador: substituto do cliente da Cloud API.
        configuracao: configuração de teste, com o caminho do banco.
    """
    conversa = ConversaDeTeste(cliente, enviador)
    conversa.iniciar()
    enviador.falhar = True
    assert postar_evento(cliente, montar_evento(item_texto(CPF_FICTICIO))).status_code == 200
    assert etapa_atual(configuracao.caminho_banco) == "data_nascimento"

    enviador.falhar = False
    assert conversa.enviar_texto("oi?") == (
        f"{mensagens.ERRO_DATA_FORMATO}\n\n{mensagens.PERGUNTA_DATA_NASCIMENTO}"
    )
