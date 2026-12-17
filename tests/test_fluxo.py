"""Testes do fluxo da conversa pelo webhook: etapas, validações, mídia, comandos e sessões."""

from datetime import datetime, timezone

import pytest
from flask.testing import FlaskClient

from chatbot import mensagens
from chatbot.app import criar_app
from chatbot.config import Configuracao
from chatbot.conversa import (
    ID_AUTORIZO,
    ID_CONFIRMAR,
    ID_NAO_AUTORIZO,
    ID_SEM_ENTRADA,
    ID_USADA,
    ID_VALOR_NAO_SEI,
    ID_ZERO_KM,
)
from tests.apoio import (
    ANO_FICTICIO,
    BSUID_FICTICIO,
    CELULAR_FICTICIO_DIGITOS,
    CEP_FICTICIO,
    CEP_FICTICIO_DIGITOS,
    CONDICAO_FICTICIA,
    CPF_COM_ZEROS,
    CPF_COM_ZEROS_DIGITOS,
    CPF_FICTICIO,
    CPF_FICTICIO_DIGITOS,
    DATA_FICTICIA,
    DATA_FICTICIA_ISO,
    ENTRADA_FICTICIA,
    ENTRADA_FICTICIA_CENTAVOS,
    MENSAGEM_BOAS_VINDAS_TESTE,
    MODELO_FICTICIO,
    MODELO_FICTICIO_FIPE,
    PRIMEIRA_PERGUNTA,
    TELEFONE_FICTICIO,
    VALOR_FICTICIO,
    VALOR_FICTICIO_CENTAVOS,
    ConversaDeTeste,
    EnviadorFalso,
    etapa_atual,
    ler_coletas,
    ler_sessao,
    relogio_fixo,
)

RESUMO_FICTICIO = mensagens.PERGUNTA_CONFIRMACAO.format(
    resumo=f"Marca: YAMAHA\nModelo: {MODELO_FICTICIO_FIPE}\nAno do modelo: 2021\nCondição: usada\n"
    "Valor da moto: R$ 18.500,00\nEntrada: R$ 3.000,00"
)
"""Resumo mostrado para a moto, o valor e a entrada fictícios."""


def test_fluxo_completo_salva_os_dados_e_a_moto_identificada(
    conversa: ConversaDeTeste, configuracao: Configuracao
) -> None:
    """Percorre as etapas na ordem e confere perguntas, botões, resumo e registro gravado.

    Parâmetros:
        conversa: usuário fictício conversando pelo webhook.
        configuracao: configuração de teste, com o caminho do banco.
    """
    assert conversa.enviar_texto("Oi") == PRIMEIRA_PERGUNTA
    assert conversa.tocar(ID_AUTORIZO) == mensagens.PERGUNTA_CPF
    assert conversa.enviar_texto(CPF_COM_ZEROS) == mensagens.PERGUNTA_DATA_NASCIMENTO
    assert conversa.enviar_texto(DATA_FICTICIA) == mensagens.PERGUNTA_CEP
    assert conversa.enviar_texto(CEP_FICTICIO) == mensagens.PERGUNTA_MODELO
    assert conversa.enviar_texto(f"  {MODELO_FICTICIO}  ") == mensagens.PERGUNTA_CONDICAO
    assert conversa.ultima_resposta is not None
    assert [opcao.id for opcao in conversa.ultima_resposta.botoes] == [ID_ZERO_KM, ID_USADA]
    assert conversa.tocar(ID_USADA) == mensagens.PERGUNTA_ANO
    assert conversa.enviar_texto(ANO_FICTICIO) == mensagens.PERGUNTA_VALOR
    assert conversa.enviar_texto(VALOR_FICTICIO) == mensagens.PERGUNTA_ENTRADA
    assert conversa.enviar_texto(ENTRADA_FICTICIA) == RESUMO_FICTICIO
    assert conversa.tocar(ID_CONFIRMAR) == mensagens.CONFIRMACAO

    coletas = ler_coletas(configuracao.caminho_banco)
    assert len(coletas) == 1
    coleta = coletas[0]
    assert coleta["remetente"] == BSUID_FICTICIO
    assert (coleta["cpf"], coleta["tipo_cpf"]) == (CPF_COM_ZEROS_DIGITOS, "text")
    assert coleta["data_nascimento"] == DATA_FICTICIA_ISO
    assert (coleta["cep"], coleta["autorizado_em"]) == (CEP_FICTICIO_DIGITOS, "2026-11-19T15:00:00+00:00")
    assert coleta["modelo_motocicleta"] == MODELO_FICTICIO
    assert (coleta["marca"], coleta["codigo_marca_fipe"]) == ("YAMAHA", "101")
    assert (coleta["modelo_fipe"], coleta["codigo_modelo_fipe"]) == (MODELO_FICTICIO_FIPE, "9011")
    assert (coleta["ano_modelo"], coleta["zero_km"], coleta["precisa_revisao"]) == (2021, 0, 0)
    assert (coleta["valor_moto_centavos"], coleta["valor_entrada_centavos"]) == (
        VALOR_FICTICIO_CENTAVOS,
        ENTRADA_FICTICIA_CENTAVOS,
    )
    assert (coleta["telefone"], coleta["celular"]) == (TELEFONE_FICTICIO, None)
    sessao = ler_sessao(configuracao.caminho_banco, BSUID_FICTICIO)
    assert sessao is not None
    assert sessao["etapa"] == "concluida"
    assert all(sessao[coluna] is None for coluna in ("autorizado_em", "cpf", "data_nascimento", "cep", "celular", "moto"))


def test_primeiro_contato_envia_as_boas_vindas_e_pede_autorizacao(
    conversa: ConversaDeTeste, configuracao: Configuracao
) -> None:
    """As boas-vindas vão numa mensagem própria, antes do pedido de autorização com botões.

    Parâmetros:
        conversa: usuário fictício conversando pelo webhook.
        configuracao: configuração de teste, com o caminho do banco.
    """
    assert conversa.enviar_texto("Oi") == PRIMEIRA_PERGUNTA
    assert conversa.ultima_resposta is not None
    assert conversa.ultima_resposta.antes == MENSAGEM_BOAS_VINDAS_TESTE
    assert [opcao.id for opcao in conversa.ultima_resposta.botoes] == [ID_AUTORIZO, ID_NAO_AUTORIZO]
    assert etapa_atual(configuracao.caminho_banco) == "autorizacao"


def test_sem_autorizacao_nada_e_coletado(conversa: ConversaDeTeste, configuracao: Configuracao) -> None:
    """Quem não autoriza a consulta encerra a conversa; INICIAR pede a autorização de novo.

    Parâmetros:
        conversa: usuário fictício conversando pelo webhook.
        configuracao: configuração de teste, com o caminho do banco.
    """
    conversa.enviar_texto("Oi")
    assert conversa.enviar_texto("talvez") == f"{mensagens.ERRO_AUTORIZACAO}\n\n{PRIMEIRA_PERGUNTA}"
    assert conversa.tocar(ID_NAO_AUTORIZO) == mensagens.SEM_AUTORIZACAO
    assert etapa_atual(configuracao.caminho_banco) == "cancelada"
    assert ler_coletas(configuracao.caminho_banco) == []
    assert conversa.enviar_texto("INICIAR") == f"{mensagens.NOVA_COLETA}\n\n{PRIMEIRA_PERGUNTA}"
    assert etapa_atual(configuracao.caminho_banco) == "autorizacao"


def test_escolha_guiada_com_valor_desconhecido_e_sem_entrada(
    conversa: ConversaDeTeste, configuracao: Configuracao
) -> None:
    """"160" leva às listas; os botões completam a moto 0 km, sem valor e sem entrada.

    Parâmetros:
        conversa: usuário fictício conversando pelo webhook.
        configuracao: configuração de teste, com o caminho do banco.
    """
    assert conversa.ate_o_modelo() == mensagens.PERGUNTA_MODELO
    assert conversa.enviar_texto("160") == mensagens.PERGUNTA_FAMILIA
    assert etapa_atual(configuracao.caminho_banco) == "familia"
    assert conversa.tocar("familia:80:cg 160") == mensagens.PERGUNTA_VERSAO.format(familia="CG 160")
    assert conversa.tocar("modelo:80:11667") == mensagens.PERGUNTA_CONDICAO
    assert conversa.tocar(ID_ZERO_KM) == mensagens.PERGUNTA_ANO_ZERO_KM
    assert conversa.ultima_resposta is not None
    assert [opcao.titulo for opcao in conversa.ultima_resposta.botoes] == ["2026", "2027"]
    assert conversa.tocar("ano:2027") == mensagens.PERGUNTA_VALOR
    assert conversa.tocar(ID_VALOR_NAO_SEI) == mensagens.PERGUNTA_ENTRADA
    resumo = conversa.tocar(ID_SEM_ENTRADA)
    assert f"Valor da moto: {mensagens.VALOR_DE_REFERENCIA}" in resumo
    assert f"Entrada: {mensagens.SEM_ENTRADA}" in resumo
    assert conversa.tocar(ID_CONFIRMAR) == mensagens.CONFIRMACAO

    [coleta] = ler_coletas(configuracao.caminho_banco)
    assert coleta["modelo_motocicleta"] == "160"
    assert (coleta["modelo_fipe"], coleta["ano_modelo"], coleta["zero_km"]) == ("CG 160 TITAN", 2027, 1)
    assert (coleta["valor_moto_centavos"], coleta["valor_entrada_centavos"]) == (None, 0)


def test_primeira_mensagem_de_midia_tambem_recebe_as_boas_vindas(
    conversa: ConversaDeTeste,
) -> None:
    """O primeiro contato apresenta o atendimento seja qual for o tipo da mensagem.

    Parâmetros:
        conversa: usuário fictício conversando pelo webhook.
    """
    assert conversa.enviar_sem_texto("image") == PRIMEIRA_PERGUNTA
    assert conversa.ultima_resposta is not None
    assert conversa.ultima_resposta.antes == MENSAGEM_BOAS_VINDAS_TESTE


def test_cpf_invalido_explica_e_repete_a_pergunta(
    conversa: ConversaDeTeste, configuracao: Configuracao
) -> None:
    """Cada tipo de CPF inválido recebe sua orientação, seguida da mesma pergunta.

    Parâmetros:
        conversa: usuário fictício conversando pelo webhook.
        configuracao: configuração de teste, com o caminho do banco.
    """
    assert conversa.iniciar() == mensagens.PERGUNTA_CPF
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
    conversa.iniciar()
    conversa.enviar_texto(CPF_FICTICIO)
    assert conversa.enviar_texto(entrada) == f"{orientacao}\n\n{mensagens.PERGUNTA_DATA_NASCIMENTO}"
    sessao = ler_sessao(configuracao.caminho_banco, BSUID_FICTICIO)
    assert sessao is not None
    assert (sessao["etapa"], sessao["cpf"], sessao["data_nascimento"]) == (
        "data_nascimento",
        CPF_FICTICIO_DIGITOS,
        None,
    )


def test_cep_invalido_explica_e_repete_a_pergunta(
    conversa: ConversaDeTeste, configuracao: Configuracao
) -> None:
    """CEP sem 8 dígitos não avança; o CEP válido é gravado só com os dígitos.

    Parâmetros:
        conversa: usuário fictício conversando pelo webhook.
        configuracao: configuração de teste, com o caminho do banco.
    """
    conversa.iniciar()
    conversa.enviar_texto(CPF_FICTICIO)
    conversa.enviar_texto(DATA_FICTICIA)
    assert conversa.enviar_texto("1310-100") == f"{mensagens.ERRO_CEP}\n\n{mensagens.PERGUNTA_CEP}"
    assert etapa_atual(configuracao.caminho_banco) == "cep"
    assert conversa.enviar_texto(CEP_FICTICIO) == mensagens.PERGUNTA_MODELO
    sessao = ler_sessao(configuracao.caminho_banco, BSUID_FICTICIO)
    assert sessao is not None and sessao["cep"] == CEP_FICTICIO_DIGITOS


def test_modelo_em_branco_explica_e_repete_a_pergunta(
    conversa: ConversaDeTeste, configuracao: Configuracao
) -> None:
    """Modelo só com espaços não avança.

    Parâmetros:
        conversa: usuário fictício conversando pelo webhook.
        configuracao: configuração de teste, com o caminho do banco.
    """
    conversa.ate_o_modelo()
    assert conversa.enviar_texto("   ") == f"{mensagens.ERRO_MODELO_VAZIO}\n\n{mensagens.PERGUNTA_MODELO}"
    assert etapa_atual(configuracao.caminho_banco) == "modelo"
    assert ler_coletas(configuracao.caminho_banco) == []


def test_valor_e_entrada_invalidos_explicam_e_repetem_a_pergunta(
    conversa: ConversaDeTeste, configuracao: Configuracao
) -> None:
    """Valor ilegível ou fora do intervalo e entrada maior que o valor não avançam.

    Parâmetros:
        conversa: usuário fictício conversando pelo webhook.
        configuracao: configuração de teste, com o caminho do banco.
    """
    conversa.ate_o_modelo()
    conversa.enviar_texto(MODELO_FICTICIO)
    conversa.enviar_texto(CONDICAO_FICTICIA)
    conversa.enviar_texto(ANO_FICTICIO)
    assert conversa.enviar_texto("mais ou menos") == (
        f"{mensagens.ERRO_VALOR_FORMATO}\n\n{mensagens.PERGUNTA_VALOR}"
    )
    assert conversa.enviar_texto("100").startswith("O valor da moto precisa estar entre R$ 500,00")
    assert conversa.enviar_texto(VALOR_FICTICIO) == mensagens.PERGUNTA_ENTRADA
    assert conversa.enviar_texto("20 mil") == (
        mensagens.ERRO_ENTRADA_MAIOR_QUE_VALOR.format(valor="R$ 18.500,00")
        + f"\n\n{mensagens.PERGUNTA_ENTRADA}"
    )
    assert etapa_atual(configuracao.caminho_banco) == "entrada"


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
    conversa.iniciar()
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
    """CANCELAR apaga os dados guardados; depois disso, só INICIAR abre nova coleta.

    Parâmetros:
        conversa: usuário fictício conversando pelo webhook.
        configuracao: configuração de teste, com o caminho do banco.
    """
    conversa.ate_o_modelo()
    assert conversa.enviar_texto(" cancelar ") == mensagens.CANCELAMENTO

    sessao = ler_sessao(configuracao.caminho_banco, BSUID_FICTICIO)
    assert sessao is not None
    assert (sessao["etapa"], sessao["cpf"], sessao["data_nascimento"], sessao["cep"]) == (
        "cancelada",
        None,
        None,
        None,
    )
    assert ler_coletas(configuracao.caminho_banco) == []

    assert conversa.enviar_texto(MODELO_FICTICIO) == mensagens.SEM_COLETA_EM_ANDAMENTO
    assert conversa.enviar_sem_texto("audio") == (
        f"{mensagens.APENAS_TEXTO}\n\n{mensagens.SEM_COLETA_EM_ANDAMENTO}"
    )
    assert conversa.enviar_texto("INICIAR") == f"{mensagens.NOVA_COLETA}\n\n{PRIMEIRA_PERGUNTA}"
    assert etapa_atual(configuracao.caminho_banco) == "autorizacao"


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
        "iniciar",
        cpf=CPF_COM_ZEROS,
        data_nascimento="19/11/2026",
        modelo="Honda Biz 125 KS",
        condicao="0 km",
        ano="2027",
    )
    assert respostas == [
        f"{mensagens.NOVA_COLETA}\n\n{PRIMEIRA_PERGUNTA}",
        mensagens.PERGUNTA_CPF,
        mensagens.PERGUNTA_DATA_NASCIMENTO,
        mensagens.PERGUNTA_CEP,
        mensagens.PERGUNTA_MODELO,
        mensagens.PERGUNTA_CONDICAO,
        mensagens.PERGUNTA_ANO_ZERO_KM,
        mensagens.PERGUNTA_VALOR,
        mensagens.PERGUNTA_ENTRADA,
        mensagens.PERGUNTA_CONFIRMACAO.format(
            resumo="Marca: HONDA\nModelo: BIZ 125 KS/ 125 KS FLEX\nAno do modelo: 2027\n"
            "Condição: 0 km\nValor da moto: R$ 18.500,00\nEntrada: R$ 3.000,00"
        ),
        mensagens.CONFIRMACAO,
    ]
    coletas = ler_coletas(configuracao.caminho_banco)
    assert [
        (c["cpf"], c["data_nascimento"], c["modelo_motocicleta"], c["modelo_fipe"]) for c in coletas
    ] == [
        (CPF_FICTICIO_DIGITOS, DATA_FICTICIA_ISO, MODELO_FICTICIO, MODELO_FICTICIO_FIPE),
        (CPF_COM_ZEROS_DIGITOS, "2026-11-19", "Honda Biz 125 KS", "BIZ 125 KS/ 125 KS FLEX"),
    ]


def test_iniciar_durante_a_coleta_nao_vira_resposta(
    conversa: ConversaDeTeste, configuracao: Configuracao
) -> None:
    """INICIAR no meio da coleta só avisa que ela está em andamento, mesmo na etapa do modelo.

    Parâmetros:
        conversa: usuário fictício conversando pelo webhook.
        configuracao: configuração de teste, com o caminho do banco.
    """
    conversa.ate_o_modelo()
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
    primeira.iniciar()
    primeira.enviar_texto(CPF_FICTICIO)
    assert segunda.enviar_texto("Oi") == PRIMEIRA_PERGUNTA
    assert primeira.enviar_texto(DATA_FICTICIA) == mensagens.PERGUNTA_CEP
    assert segunda.tocar(ID_AUTORIZO) == mensagens.PERGUNTA_CPF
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
    assert antes.ate_o_modelo() == mensagens.PERGUNTA_MODELO
    assert antes.enviar_texto("cg 160") == mensagens.PERGUNTA_VERSAO.format(familia="CG 160")

    depois = ConversaDeTeste(criar_app(configuracao, enviador, relogio_fixo).test_client(), enviador)
    assert depois.enviar_texto("start") == mensagens.PERGUNTA_CONDICAO
    assert depois.enviar_texto(CONDICAO_FICTICIA) == mensagens.PERGUNTA_ANO
    depois.enviar_texto(ANO_FICTICIO)
    depois.enviar_texto(VALOR_FICTICIO)
    depois.enviar_texto(ENTRADA_FICTICIA)
    assert depois.enviar_texto("sim") == mensagens.CONFIRMACAO
    assert [
        (coleta["cpf"], coleta["modelo_fipe"]) for coleta in ler_coletas(configuracao.caminho_banco)
    ] == [(CPF_FICTICIO_DIGITOS, "CG 160 START")]


def test_usuario_sem_telefone_informa_o_celular_e_e_respondido_pelo_bsuid(
    cliente: FlaskClient, enviador: EnviadorFalso, configuracao: Configuracao
) -> None:
    """Sem telefone no evento, o chatbot pergunta o celular e responde ao BSUID.

    Parâmetros:
        cliente: cliente HTTP de testes.
        enviador: substituto do cliente da Cloud API.
        configuracao: configuração de teste, com o caminho do banco.
    """
    conversa = ConversaDeTeste(cliente, enviador, telefone=None)
    respostas = conversa.percorrer_coleta()
    assert respostas[4:6] == [mensagens.PERGUNTA_CELULAR, mensagens.PERGUNTA_MODELO]
    assert respostas[-1] == mensagens.CONFIRMACAO
    usuario, _ = enviador.enviadas[-1]
    assert (usuario.id_usuario, usuario.telefone) == (BSUID_FICTICIO, None)
    [coleta] = ler_coletas(configuracao.caminho_banco)
    assert (coleta["telefone"], coleta["celular"]) == (None, CELULAR_FICTICIO_DIGITOS)


def test_sessao_continua_quando_o_telefone_deixa_de_vir(
    cliente: FlaskClient, enviador: EnviadorFalso
) -> None:
    """A sessão é identificada pelo BSUID, que não muda se o telefone for omitido.

    Parâmetros:
        cliente: cliente HTTP de testes.
        enviador: substituto do cliente da Cloud API.
    """
    ConversaDeTeste(cliente, enviador).enviar_texto("Oi")
    assert ConversaDeTeste(cliente, enviador, telefone=None).enviar_texto("autorizo") == (
        mensagens.PERGUNTA_CPF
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
    assert etapa_atual(configuracao.caminho_banco, TELEFONE_FICTICIO) == "autorizacao"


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
    conversa.iniciar()
    conversa.enviar_texto(CPF_FICTICIO)
    assert conversa.enviar_texto("20/11/2026") == (
        f"{mensagens.ERRO_DATA_FUTURA}\n\n{mensagens.PERGUNTA_DATA_NASCIMENTO}"
    )
    assert conversa.enviar_texto("19/11/2026") == mensagens.PERGUNTA_CEP
