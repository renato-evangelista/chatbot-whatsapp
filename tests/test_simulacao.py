"""Testes das regras da simulação automática: catálogo do PAN, situações e mensagem ao cliente."""

from dataclasses import replace
from datetime import date, timedelta

import pytest

from chatbot import mensagens
from chatbot.pan import ErroPan, PreAnalise, ResultadoSimulacaoPan, VersaoPan
from chatbot.simulacao import (
    CatalogoPan,
    ColetaParaSimular,
    ResultadoSimulacaoColeta,
    Situacao,
    campos_nao_coletados,
    dentro_da_janela,
    escolher_marca,
    escolher_modelo,
    escolher_versao,
    mensagem_ao_cliente,
    processar_coleta,
    separar_celular,
)
from tests.apoio import CPF_FICTICIO_DIGITOS, MOMENTO_FIXO, ApiPanFalsa

COLETA = ColetaParaSimular(
    id=1,
    remetente="BR.0000000000000000001",
    telefone="5511900000001",
    celular=None,
    cpf=CPF_FICTICIO_DIGITOS,
    data_nascimento=date(1990, 3, 7),
    cep="01310100",
    marca="HONDA",
    modelo="CG 160 TITAN S Flex",
    ano_modelo=2024,
    zero_km=True,
    valor_centavos=1_650_000,
    entrada_centavos=300_000,
    concluida_em=MOMENTO_FIXO,
)


def processar(coleta: ColetaParaSimular, api: ApiPanFalsa) -> ResultadoSimulacaoColeta:
    """Processa uma coleta com um catálogo novo.

    Parâmetros:
        coleta: coleta a simular.
        api: API do PAN falsa.

    Retorna:
        O resultado.
    """
    return processar_coleta(coleta, api, CatalogoPan(api))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("celular", "telefone", "esperado"),
    [
        ("11900000001", None, ("11", "900000001")),
        (None, "5511900000001", ("11", "900000001")),
        (None, "551187654321", ("11", "987654321")),
        (None, "5500900000001", None),
        (None, "BR.123", None),
        (None, None, None),
    ],
)
def test_celular_para_a_simulacao(celular: str | None, telefone: str | None, esperado: tuple[str, str] | None) -> None:
    """Usa o celular digitado ou o telefone do WhatsApp, com o 9 nos números antigos.

    Parâmetros:
        celular: celular digitado pelo cliente.
        telefone: telefone informado pela Meta.
        esperado: DDD e número esperados, ou ``None``.
    """
    assert separar_celular(replace(COLETA, celular=celular, telefone=telefone)) == esperado


def test_campos_exigidos_que_o_chatbot_nao_coleta() -> None:
    """CPF, data de nascimento e celular são enviados; ocupação e renda ficam pendentes."""
    campos = {
        "CPF": True,
        "Data de Nascimento": True,
        "DDD/Celular": True,
        "Ocupação (deverá apresentar o código)": True,
        "Renda (mês)": False,
    }
    assert campos_nao_coletados(campos) == ["Ocupação (deverá apresentar o código)"]


def test_escolha_da_marca_e_do_modelo_no_catalogo_do_pan() -> None:
    """A marca precisa ser igual; o modelo do PAN mais específico contido no nome da FIPE vence."""
    assert escolher_marca(["HONDA", "HARLEY DAVIDSON"], "HARLEY-DAVIDSON") == "HARLEY DAVIDSON"
    assert escolher_marca(["HONDA"], "Honda") == "HONDA"
    assert escolher_marca(["HONDA"], "YAMAHA") is None
    modelos = ["CG 160", "CG 160 TITAN", "NXR 160 BROS", "CG 150"]
    assert escolher_modelo(modelos, "CG 160 TITAN S Flex") == "CG 160 TITAN"
    assert escolher_modelo(modelos, "CG 160 START") == "CG 160"
    assert escolher_modelo(modelos, "PCX 160") is None
    assert escolher_modelo(["CG 160 TITAN", "CG 160 FLEX"], "CG 160 TITAN FLEX") is None


def test_escolha_da_versao_molicar() -> None:
    """Só uma versão claramente melhor é aceita; com uma versão só, ela é usada."""
    titan_s = VersaoPan("1", "TITAN S FLEXONE", 1)
    titan = VersaoPan("2", "TITAN FLEXONE", 1)
    fan = VersaoPan("3", "FAN FLEXONE", 1)
    assert escolher_versao([titan_s, titan, fan], "CG 160 TITAN S Flex", "CG 160") == titan_s
    assert escolher_versao([titan, VersaoPan("4", "TITAN EX", 1)], "CG 160 TITAN", "CG 160") is None
    assert escolher_versao([fan, titan], "CG 160 START", "CG 160") is None
    assert escolher_versao([fan], "CG 160 START", "CG 160") == fan
    assert escolher_versao([], "CG 160 START", "CG 160") is None


def test_coleta_simulada_com_os_dados_do_cliente_e_da_versao() -> None:
    """Pré-aprovado: traduz a moto, simula com o valor do cliente e guarda as condições."""
    api = ApiPanFalsa()
    resultado = processar(COLETA, api)
    assert resultado.situacao is Situacao.SIMULADA
    assert (resultado.codigo_farol, resultado.codigo_veiculo) == (2, "053081018")
    assert resultado.descricao_veiculo == "HONDA CG 160 TITAN S FLEXONE"
    assert (resultado.valor_venda_centavos, len(resultado.opcoes)) == (1_650_000, 2)
    assert resultado.identificador_simulacao == "639cb668e782e60008484e6e"
    [(_, pedido)] = [chamada for chamada in api.chamadas if chamada[0] == "simular"]
    assert (pedido.ddd, pedido.celular, pedido.cep, pedido.codigo_veiculo) == (  # type: ignore[attr-defined]
        "11",
        "900000001",
        "01310100",
        "053081018",
    )
    assert (pedido.valor_venda_centavos, pedido.entrada_centavos, pedido.zero_km) == (  # type: ignore[attr-defined]
        1_650_000,
        300_000,
        True,
    )


def test_valor_desconhecido_usa_o_valor_de_referencia() -> None:
    """Sem valor informado, a simulação usa o valor Molicar da versão."""
    resultado = processar(replace(COLETA, valor_centavos=None), ApiPanFalsa())
    assert (resultado.situacao, resultado.valor_venda_centavos) == (Situacao.SIMULADA, 1_590_000)


def test_entrada_maior_que_a_referencia_fica_pendente() -> None:
    """Sem valor informado, uma entrada acima da referência precisa de um atendente."""
    resultado = processar(replace(COLETA, valor_centavos=None, entrada_centavos=2_000_000), ApiPanFalsa())
    assert resultado.situacao is Situacao.DADOS_PENDENTES


def test_cliente_nao_elegivel_nao_chega_a_simular() -> None:
    """Farol vermelho encerra na pré-análise, sem consultar o catálogo nem simular."""
    api = ApiPanFalsa()
    api.farol = PreAnalise(4, "Não Elegivel", "Infelizmente seu cliente não se encaixa.", {})
    resultado = processar(COLETA, api)
    assert (resultado.situacao, resultado.codigo_farol) == (Situacao.NAO_ELEGIVEL, 4)
    assert [nome for nome, _ in api.chamadas] == ["preanalise"]


def test_farol_sem_decisao_e_erro() -> None:
    """Código desconhecido (como sistema indisponível) é tratado como erro, para nova tentativa."""
    api = ApiPanFalsa()
    api.farol = PreAnalise(5, "Sistema Indisponível", "", {})
    assert processar(COLETA, api).situacao is Situacao.ERRO


def test_renda_exigida_deixa_a_coleta_pendente() -> None:
    """Se a pré-análise exigir renda, um atendente completa os dados."""
    api = ApiPanFalsa()
    api.farol = PreAnalise(3, "Elegivel", "Preencha os dados.", {"CPF": True, "Renda (mês)": True})
    resultado = processar(COLETA, api)
    assert resultado.situacao is Situacao.DADOS_PENDENTES
    assert resultado.detalhe == "o PAN exige: Renda (mês)"


def test_celular_invalido_deixa_a_coleta_pendente() -> None:
    """Sem celular brasileiro válido não há simulação, e nem a pré-análise é feita."""
    api = ApiPanFalsa()
    resultado = processar(replace(COLETA, telefone="5500900000001"), api)
    assert resultado.situacao is Situacao.DADOS_PENDENTES
    assert api.chamadas == []


@pytest.mark.parametrize(
    ("marcas", "modelos", "versoes", "trecho"),
    [
        (["YAMAHA"], {}, None, "marca"),
        (["HONDA"], {"HONDA": ["PCX 160"]}, None, "modelo"),
        (["HONDA"], {"HONDA": ["CG 160"]}, [], "versão"),
    ],
)
def test_moto_sem_correspondencia_vai_para_revisao(
    marcas: list[str], modelos: dict[str, list[str]], versoes: list[VersaoPan] | None, trecho: str
) -> None:
    """Sem marca, modelo ou versão correspondente, a coleta não é simulada com outra moto.

    Parâmetros:
        marcas: marcas do catálogo do PAN.
        modelos: modelos por marca.
        versoes: versões do modelo (``None`` mantém o padrão).
        trecho: palavra esperada na explicação.
    """
    api = ApiPanFalsa()
    api.lista_marcas, api.lista_modelos = marcas, modelos
    if versoes is not None:
        api.lista_versoes = versoes
    resultado = processar(COLETA, api)
    assert resultado.situacao is Situacao.REVISAO_VEICULO
    assert trecho in (resultado.detalhe or "")
    assert "simular" not in [nome for nome, _ in api.chamadas]


def test_simulacao_sem_condicoes_e_falha_de_comunicacao() -> None:
    """Sem condições aprovadas a situação é "sem opções"; falha do PAN vira erro."""
    api = ApiPanFalsa()
    api.resultado = ResultadoSimulacaoPan("abc", (), ("Prazo indisponível",))
    sem_opcoes = processar(COLETA, api)
    assert (sem_opcoes.situacao, sem_opcoes.detalhe) == (Situacao.SEM_OPCOES, "Prazo indisponível")
    api.erro = ErroPan("HTTP 503 em /openapi/veiculos/v1/simulacao", status=503)
    assert processar(COLETA, api).situacao is Situacao.ERRO


def test_catalogo_do_pan_e_consultado_uma_vez_por_rodada() -> None:
    """Marcas, modelos e versões repetidos não geram novas chamadas ao PAN."""
    api = ApiPanFalsa()
    catalogo = CatalogoPan(api)  # type: ignore[arg-type]
    processar_coleta(COLETA, api, catalogo)  # type: ignore[arg-type]
    processar_coleta(replace(COLETA, id=2), api, catalogo)  # type: ignore[arg-type]
    nomes = [nome for nome, _ in api.chamadas]
    assert (nomes.count("marcas"), nomes.count("modelos"), nomes.count("versoes")) == (1, 1, 1)


def test_mensagem_com_as_parcelas() -> None:
    """A mensagem traz a moto, o valor, a entrada, as parcelas com CET e os juros."""
    resultado = processar(COLETA, ApiPanFalsa())
    assert mensagem_ao_cliente(COLETA, resultado) == "\n".join(
        [
            mensagens.SIMULACAO_FEITA.format(moto="HONDA CG 160 TITAN S Flex 2024"),
            "",
            "Valor da moto: R$ 16.500,00",
            "Entrada: R$ 3.000,00",
            "",
            "• 24x de R$ 891,58 (CET de 3,83% ao mês)",
            "• 48x de R$ 522,99 (CET de 2,81% ao mês)",
            "",
            "Taxa de juros de 1,61% a 1,63% ao mês.",
            "",
            mensagens.SIMULACAO_AVISO,
        ]
    )


def test_mensagens_das_demais_situacoes() -> None:
    """Não elegível e sem opções têm mensagem; revisão, pendência e erro ficam com o atendente."""
    assert mensagem_ao_cliente(COLETA, ResultadoSimulacaoColeta(Situacao.NAO_ELEGIVEL)) == (
        mensagens.SIMULACAO_NAO_ELEGIVEL
    )
    assert mensagem_ao_cliente(COLETA, ResultadoSimulacaoColeta(Situacao.SEM_OPCOES)) == (
        mensagens.SIMULACAO_SEM_OPCOES
    )
    for situacao in (Situacao.REVISAO_VEICULO, Situacao.DADOS_PENDENTES, Situacao.ERRO):
        assert mensagem_ao_cliente(COLETA, ResultadoSimulacaoColeta(situacao)) is None


def test_janela_de_24_horas() -> None:
    """Depois de quase 24 horas da última mensagem, só um modelo aprovado poderia ser enviado."""
    assert dentro_da_janela(COLETA, MOMENTO_FIXO + timedelta(hours=23))
    assert not dentro_da_janela(COLETA, MOMENTO_FIXO + timedelta(hours=24))
