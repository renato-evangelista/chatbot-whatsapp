"""Testes do fluxo da conversa pelo webhook: etapas, validações, mídia, comandos e sessões."""

from datetime import datetime, timezone

import pytest
from flask.testing import FlaskClient

from chatbot import mensagens
from chatbot.app import criar_app
from chatbot.config import Configuracao
from tests.apoio import (
    BOAS_VINDAS_COM_PERGUNTA,
    BSUID_FICTICIO,
    CPF_COM_ZEROS,
    CPF_COM_ZEROS_DIGITOS,
    CPF_FICTICIO,
    CPF_FICTICIO_DIGITOS,
    DATA_FICTICIA,
    DATA_FICTICIA_ISO,
    MODELO_FICTICIO,
    TELEFONE_FICTICIO,
    ConversaDeTeste,
    EnviadorFalso,
    etapa_atual,
    ler_coletas,
    ler_sessao,
    relogio_fixo,
)


def test_fluxo_completo_salva_os_tres_campos(
    conversa: ConversaDeTeste, configuracao: Configuracao
) -> None:
    """Percorre as etapas na ordem e confere perguntas, confirmação e registro gravado.

    Parâmetros:
        conversa: usuário fictício conversando pelo webhook.
        configuracao: configuração de teste, com o caminho do banco.
    """
    assert conversa.enviar_texto("Oi") == BOAS_VINDAS_COM_PERGUNTA
    assert conversa.enviar_texto(CPF_COM_ZEROS) == mensagens.PERGUNTA_DATA_NASCIMENTO
    assert conversa.enviar_texto(DATA_FICTICIA) == mensagens.PERGUNTA_MODELO
    assert conversa.enviar_texto(f"  {MODELO_FICTICIO}  ") == mensagens.CONFIRMACAO

    coletas = ler_coletas(configuracao.caminho_banco)
    assert len(coletas) == 1
    coleta = coletas[0]
    assert coleta["remetente"] == BSUID_FICTICIO
    assert (coleta["cpf"], coleta["tipo_cpf"]) == (CPF_COM_ZEROS_DIGITOS, "text")
    assert coleta["data_nascimento"] == DATA_FICTICIA_ISO
    assert coleta["modelo_motocicleta"] == MODELO_FICTICIO
    sessao = ler_sessao(configuracao.caminho_banco, BSUID_FICTICIO)
    assert sessao is not None
    assert (sessao["etapa"], sessao["cpf"], sessao["data_nascimento"]) == ("concluida", None, None)


def test_primeira_mensagem_de_midia_tambem_recebe_as_boas_vindas(
    conversa: ConversaDeTeste,
) -> None:
    """O primeiro contato apresenta o atendimento seja qual for o tipo da mensagem.

    Parâmetros:
        conversa: usuário fictício conversando pelo webhook.
    """
    assert conversa.enviar_sem_texto("image") == BOAS_VINDAS_COM_PERGUNTA


def test_cpf_invalido_explica_e_repete_a_pergunta(
    conversa: ConversaDeTeste, configuracao: Configuracao
) -> None:
    """Cada tipo de CPF inválido recebe sua orientação, seguida da mesma pergunta.

    Parâmetros:
        conversa: usuário fictício conversando pelo webhook.
        configuracao: configuração de teste, com o caminho do banco.
    """
    conversa.enviar_texto("Oi")
    assert conversa.enviar_texto("123.456.789-00") == (
        f"{mensagens.ERRO_CPF_VERIFICADOR}\n\n{mensagens.PERGUNTA_CPF}"
    )
    assert conversa.enviar_texto("111.111.111-11") == (
        f"{mensagens.ERRO_CPF_DIGITOS_IGUAIS}\n\n{mensagens.PERGUNTA_CPF}"
    )
    assert conversa.enviar_texto("meu CPF") == f"{mensagens.ERRO_CPF_FORMATO}\n\n{mensagens.PERGUNTA_CPF}"
    assert etapa_atual(configuracao.caminho_banco) == "cpf"
    assert conversa.enviar_texto(CPF_FICTICIO) == mensagens.PERGUNTA_DATA_NASCIMENTO


@pytest.mark.parametrize(
    ("entrada", "orientacao"),
    [
        ("7/3/1990", mensagens.ERRO_DATA_FORMATO),
        ("31/02/1990", mensagens.ERRO_DATA_INEXISTENTE),
        ("20/11/2026", mensagens.ERRO_DATA_FUTURA),
    ],
)
def test_data_invalida_explica_e_repete_a_pergunta(
    conversa: ConversaDeTeste, configuracao: Configuracao, entrada: str, orientacao: str
) -> None:
    """Data fora do formato, inexistente ou futura mantém a etapa e o CPF já informado.

    Parâmetros:
        conversa: usuário fictício conversando pelo webhook.
        configuracao: configuração de teste, com o caminho do banco.
        entrada: data inválida enviada.
        orientacao: orientação de correção esperada.
    """
    conversa.enviar_texto("Oi")
    conversa.enviar_texto(CPF_FICTICIO)
    assert conversa.enviar_texto(entrada) == f"{orientacao}\n\n{mensagens.PERGUNTA_DATA_NASCIMENTO}"
    sessao = ler_sessao(configuracao.caminho_banco, BSUID_FICTICIO)
    assert sessao is not None
    assert (sessao["etapa"], sessao["cpf"], sessao["data_nascimento"]) == (
        "data_nascimento",
        CPF_FICTICIO_DIGITOS,
        None,
    )


def test_modelo_em_branco_explica_e_repete_a_pergunta(
    conversa: ConversaDeTeste, configuracao: Configuracao
) -> None:
    """Modelo só com espaços não conclui a coleta.

    Parâmetros:
        conversa: usuário fictício conversando pelo webhook.
        configuracao: configuração de teste, com o caminho do banco.
    """
    conversa.enviar_texto("Oi")
    conversa.enviar_texto(CPF_FICTICIO)
    conversa.enviar_texto(DATA_FICTICIA)
    assert conversa.enviar_texto("   ") == f"{mensagens.ERRO_MODELO_VAZIO}\n\n{mensagens.PERGUNTA_MODELO}"
    assert etapa_atual(configuracao.caminho_banco) == "modelo"
    assert ler_coletas(configuracao.caminho_banco) == []


@pytest.mark.parametrize(
    "tipo", ["image", "audio", "video", "document", "sticker", "location", "contacts", "unsupported"]
)
def test_mensagem_sem_texto_pede_texto_e_mantem_a_etapa(
    conversa: ConversaDeTeste, configuracao: Configuracao, tipo: str
) -> None:
    """Mídia e outros tipos sem texto recebem o pedido de resposta em texto.

    Parâmetros:
        conversa: usuário fictício conversando pelo webhook.
        configuracao: configuração de teste, com o caminho do banco.
        tipo: tipo da mensagem enviada.
    """
    conversa.enviar_texto("Oi")
    conversa.enviar_texto(CPF_FICTICIO)
    assert conversa.enviar_sem_texto(tipo) == (
        f"{mensagens.APENAS_TEXTO}\n\n{mensagens.PERGUNTA_DATA_NASCIMENTO}"
    )
    sessao = ler_sessao(configuracao.caminho_banco, BSUID_FICTICIO)
    assert sessao is not None
    assert (sessao["etapa"], sessao["cpf"]) == ("data_nascimento", CPF_FICTICIO_DIGITOS)


def test_cancelar_descarta_os_dados_parciais_e_iniciar_recomeca(
    conversa: ConversaDeTeste, configuracao: Configuracao
) -> None:
    """CANCELAR apaga CPF e data guardados; depois disso, só INICIAR abre nova coleta.

    Parâmetros:
        conversa: usuário fictício conversando pelo webhook.
        configuracao: configuração de teste, com o caminho do banco.
    """
    conversa.enviar_texto("Oi")
    conversa.enviar_texto(CPF_FICTICIO)
    conversa.enviar_texto(DATA_FICTICIA)
    assert conversa.enviar_texto(" cancelar ") == mensagens.CANCELAMENTO

    sessao = ler_sessao(configuracao.caminho_banco, BSUID_FICTICIO)
    assert sessao is not None
    assert (sessao["etapa"], sessao["cpf"], sessao["data_nascimento"]) == ("cancelada", None, None)
    assert ler_coletas(configuracao.caminho_banco) == []

    assert conversa.enviar_texto(MODELO_FICTICIO) == mensagens.SEM_COLETA_EM_ANDAMENTO
    assert conversa.enviar_sem_texto("audio") == (
        f"{mensagens.APENAS_TEXTO}\n\n{mensagens.SEM_COLETA_EM_ANDAMENTO}"
    )
    assert conversa.enviar_texto("INICIAR") == f"{mensagens.NOVA_COLETA}\n\n{mensagens.PERGUNTA_CPF}"
    assert etapa_atual(configuracao.caminho_banco) == "cpf"


def test_iniciar_apos_concluir_comeca_outra_coleta(
    conversa: ConversaDeTeste, configuracao: Configuracao
) -> None:
    """Depois da confirmação, INICIAR abre uma nova coleta, gravada em outro registro.

    Parâmetros:
        conversa: usuário fictício conversando pelo webhook.
        configuracao: configuração de teste, com o caminho do banco.
    """
    conversa.percorrer_coleta()
    assert conversa.enviar_texto("Oi") == mensagens.SEM_COLETA_EM_ANDAMENTO
    respostas = conversa.percorrer_coleta(
        "iniciar", cpf=CPF_COM_ZEROS, data_nascimento="19/11/2026", modelo="Honda Biz 125"
    )
    assert respostas == [
        f"{mensagens.NOVA_COLETA}\n\n{mensagens.PERGUNTA_CPF}",
        mensagens.PERGUNTA_DATA_NASCIMENTO,
        mensagens.PERGUNTA_MODELO,
        mensagens.CONFIRMACAO,
    ]
    coletas = ler_coletas(configuracao.caminho_banco)
    assert [(c["cpf"], c["data_nascimento"], c["modelo_motocicleta"]) for c in coletas] == [
        (CPF_FICTICIO_DIGITOS, DATA_FICTICIA_ISO, MODELO_FICTICIO),
        (CPF_COM_ZEROS_DIGITOS, "2026-11-19", "Honda Biz 125"),
    ]


def test_iniciar_durante_a_coleta_nao_vira_resposta(
    conversa: ConversaDeTeste, configuracao: Configuracao
) -> None:
    """INICIAR no meio da coleta só avisa que ela está em andamento, mesmo na etapa do modelo.

    Parâmetros:
        conversa: usuário fictício conversando pelo webhook.
        configuracao: configuração de teste, com o caminho do banco.
    """
    conversa.enviar_texto("Oi")
    conversa.enviar_texto(CPF_FICTICIO)
    conversa.enviar_texto(DATA_FICTICIA)
    assert conversa.enviar_texto("INICIAR") == (
        f"{mensagens.COLETA_EM_ANDAMENTO}\n\n{mensagens.PERGUNTA_MODELO}"
    )
    assert etapa_atual(configuracao.caminho_banco) == "modelo"
    assert ler_coletas(configuracao.caminho_banco) == []


def test_sessoes_sao_separadas_por_remetente(
    cliente: FlaskClient, enviador: EnviadorFalso
) -> None:
    """Duas pessoas conversando ao mesmo tempo não interferem uma na outra.

    Parâmetros:
        cliente: cliente HTTP de testes.
        enviador: substituto do cliente da Cloud API.
    """
    primeira = ConversaDeTeste(cliente, enviador, "5500900000011", "BR.0000000000000000011")
    segunda = ConversaDeTeste(cliente, enviador, "5500900000022", "BR.0000000000000000022")
    primeira.enviar_texto("Oi")
    primeira.enviar_texto(CPF_FICTICIO)
    assert segunda.enviar_texto("Oi") == BOAS_VINDAS_COM_PERGUNTA
    assert primeira.enviar_texto(DATA_FICTICIA) == mensagens.PERGUNTA_MODELO
    assert segunda.enviar_texto(CPF_COM_ZEROS) == mensagens.PERGUNTA_DATA_NASCIMENTO


def test_estado_e_mantido_apos_reiniciar_o_aplicativo(
    configuracao: Configuracao, enviador: EnviadorFalso
) -> None:
    """Uma nova instância do aplicativo continua a conversa de onde ela parou.

    Parâmetros:
        configuracao: configuração de teste, com o caminho do banco.
        enviador: substituto do cliente da Cloud API.
    """
    antes = ConversaDeTeste(criar_app(configuracao, enviador, relogio_fixo).test_client(), enviador)
    antes.enviar_texto("Oi")
    antes.enviar_texto(CPF_FICTICIO)

    depois = ConversaDeTeste(criar_app(configuracao, enviador, relogio_fixo).test_client(), enviador)
    assert depois.enviar_texto(DATA_FICTICIA) == mensagens.PERGUNTA_MODELO
    assert depois.enviar_texto(MODELO_FICTICIO) == mensagens.CONFIRMACAO
    assert [coleta["cpf"] for coleta in ler_coletas(configuracao.caminho_banco)] == [
        CPF_FICTICIO_DIGITOS
    ]


def test_usuario_sem_telefone_e_respondido_pelo_bsuid(
    cliente: FlaskClient, enviador: EnviadorFalso
) -> None:
    """Quando a Meta omite o telefone, a resposta é endereçada ao BSUID.

    Parâmetros:
        cliente: cliente HTTP de testes.
        enviador: substituto do cliente da Cloud API.
    """
    assert ConversaDeTeste(cliente, enviador, telefone=None).enviar_texto("Oi") == (
        BOAS_VINDAS_COM_PERGUNTA
    )
    usuario, _ = enviador.enviadas[-1]
    assert (usuario.id_usuario, usuario.telefone) == (BSUID_FICTICIO, None)


def test_sessao_continua_quando_o_telefone_deixa_de_vir(
    cliente: FlaskClient, enviador: EnviadorFalso
) -> None:
    """A sessão é identificada pelo BSUID, que não muda se o telefone for omitido.

    Parâmetros:
        cliente: cliente HTTP de testes.
        enviador: substituto do cliente da Cloud API.
    """
    ConversaDeTeste(cliente, enviador).enviar_texto("Oi")
    assert ConversaDeTeste(cliente, enviador, telefone=None).enviar_texto(CPF_FICTICIO) == (
        mensagens.PERGUNTA_DATA_NASCIMENTO
    )


def test_evento_sem_bsuid_usa_o_telefone_como_chave(
    cliente: FlaskClient, enviador: EnviadorFalso, configuracao: Configuracao
) -> None:
    """Eventos sem ``from_user_id`` continuam funcionando, identificados pelo telefone.

    Parâmetros:
        cliente: cliente HTTP de testes.
        enviador: substituto do cliente da Cloud API.
        configuracao: configuração de teste, com o caminho do banco.
    """
    ConversaDeTeste(cliente, enviador, id_usuario=None).enviar_texto("Oi")
    assert etapa_atual(configuracao.caminho_banco, TELEFONE_FICTICIO) == "cpf"


def test_dia_atual_segue_o_fuso_configurado(
    configuracao: Configuracao, enviador: EnviadorFalso
) -> None:
    """Às 22h de 19/11 em São Paulo (1h de 20/11 em UTC), 20/11/2026 ainda é data futura.

    Parâmetros:
        configuracao: configuração de teste, com fuso America/Sao_Paulo.
        enviador: substituto do cliente da Cloud API.
    """

    def relogio_noite() -> datetime:
        """Devolve 20/11/2026 à 1h em UTC, que ainda é 19/11 em São Paulo.

        Retorna:
            A data e a hora simuladas.
        """
        return datetime(2026, 11, 20, 1, 0, tzinfo=timezone.utc)

    conversa = ConversaDeTeste(criar_app(configuracao, enviador, relogio_noite).test_client(), enviador)
    conversa.enviar_texto("Oi")
    conversa.enviar_texto(CPF_FICTICIO)
    assert conversa.enviar_texto("20/11/2026") == (
        f"{mensagens.ERRO_DATA_FUTURA}\n\n{mensagens.PERGUNTA_DATA_NASCIMENTO}"
    )
    assert conversa.enviar_texto("19/11/2026") == mensagens.PERGUNTA_MODELO
