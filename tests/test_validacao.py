"""Testes das validações de CPF, data de nascimento e modelo da motocicleta."""

from datetime import date

import pytest

from chatbot import mensagens
from chatbot.validacao import (
    ErroValidacao,
    calcular_digitos_verificadores,
    extrair_ano,
    extrair_condicao,
    interpretar_condicao,
    interpretar_confirmacao,
    validar_ano_modelo,
    validar_cpf,
    validar_data_nascimento,
    validar_modelo,
)

HOJE = date(2026, 11, 19)


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [
        ("123.456.789-09", "12345678909"),
        ("12345678909", "12345678909"),
        ("  123.456.789-09 \n", "12345678909"),
        ("123 456 789 09", "12345678909"),
        ("000.000.001-91", "00000000191"),
        ("00000000191", "00000000191"),
    ],
)
def test_cpf_valido_com_ou_sem_mascara(entrada: str, esperado: str) -> None:
    """Aceita CPF com ou sem máscara e devolve 11 dígitos em texto, com zeros à esquerda.

    Parâmetros:
        entrada: CPF como o usuário digitaria.
        esperado: CPF normalizado.
    """
    assert validar_cpf(entrada) == esperado


@pytest.mark.parametrize("digito", list("0123456789"))
def test_cpf_com_todos_os_digitos_iguais_e_rejeitado(digito: str) -> None:
    """Rejeita sequências repetidas, que passariam no cálculo dos verificadores.

    Parâmetros:
        digito: dígito repetido nas 11 posições.
    """
    assert calcular_digitos_verificadores(digito * 9) == digito * 2
    with pytest.raises(ErroValidacao) as erro:
        validar_cpf(digito * 11)
    assert erro.value.orientacao == mensagens.ERRO_CPF_DIGITOS_IGUAIS


@pytest.mark.parametrize("entrada", ["123.456.789-00", "123.456.789-19", "00000000190"])
def test_cpf_com_digito_verificador_errado_e_rejeitado(entrada: str) -> None:
    """Rejeita CPF cujos dígitos verificadores não conferem.

    Parâmetros:
        entrada: CPF com verificador incorreto.
    """
    with pytest.raises(ErroValidacao) as erro:
        validar_cpf(entrada)
    assert erro.value.orientacao == mensagens.ERRO_CPF_VERIFICADOR


@pytest.mark.parametrize(
    "entrada",
    [
        "",
        "   ",
        "1234567890",
        "123456789012",
        "123.456.789-0",
        "abc.def.ghi-jk",
        "CPF 12345678909",
        "123.456.789/09",
        "１２３４５６７８９０９",
    ],
)
def test_cpf_com_formato_invalido_e_rejeitado(entrada: str) -> None:
    """Rejeita respostas que não têm 11 dígitos ou que trazem outros caracteres.

    Parâmetros:
        entrada: resposta em formato inválido.
    """
    with pytest.raises(ErroValidacao) as erro:
        validar_cpf(entrada)
    assert erro.value.orientacao == mensagens.ERRO_CPF_FORMATO


def test_erro_de_validacao_nao_contem_o_valor_digitado() -> None:
    """A mensagem da exceção é só a orientação, sem o CPF digitado."""
    with pytest.raises(ErroValidacao) as erro:
        validar_cpf("123.456.789-00")
    assert "123.456.789-00" not in str(erro.value)
    assert "12345678900" not in str(erro.value)


@pytest.mark.parametrize(("base", "esperado"), [("123456789", "09"), ("000000001", "91")])
def test_calculo_dos_digitos_verificadores(base: str, esperado: str) -> None:
    """Calcula os verificadores conforme o algoritmo de módulo 11.

    Parâmetros:
        base: nove primeiros dígitos.
        esperado: verificadores corretos.
    """
    assert calcular_digitos_verificadores(base) == esperado


@pytest.mark.parametrize("base", ["12345678", "1234567890", "12345678a", "１２３４５６７８９"])
def test_calculo_exige_nove_digitos(base: str) -> None:
    """Recusa bases com tamanho errado ou caracteres que não são dígitos de 0 a 9.

    Parâmetros:
        base: base inválida.
    """
    with pytest.raises(ValueError):
        calcular_digitos_verificadores(base)


@pytest.mark.parametrize(
    ("entrada", "esperada"),
    [
        ("07/03/1990", date(1990, 3, 7)),
        (" 07/03/1990 ", date(1990, 3, 7)),
        ("29/02/2000", date(2000, 2, 29)),
        ("19/11/2026", HOJE),
    ],
)
def test_data_valida_e_aceita(entrada: str, esperada: date) -> None:
    """Aceita datas existentes no formato DD/MM/AAAA até o dia atual, inclusive.

    Parâmetros:
        entrada: data digitada.
        esperada: data reconhecida.
    """
    assert validar_data_nascimento(entrada, HOJE) == esperada


@pytest.mark.parametrize(
    "entrada",
    [
        "7/3/1990",
        "07/3/1990",
        "07-03-1990",
        "1990-03-07",
        "07/03/90",
        "07031990",
        "",
        "sete de março",
        "07/03/1990 10:00",
        "０７/０３/１９９０",
    ],
)
def test_data_fora_do_formato_e_rejeitada(entrada: str) -> None:
    """Exige exatamente o formato DD/MM/AAAA.

    Parâmetros:
        entrada: data em outro formato.
    """
    with pytest.raises(ErroValidacao) as erro:
        validar_data_nascimento(entrada, HOJE)
    assert erro.value.orientacao == mensagens.ERRO_DATA_FORMATO


@pytest.mark.parametrize(
    "entrada",
    ["31/02/1990", "29/02/2001", "31/04/2020", "00/01/2000", "15/13/2000", "10/00/2000", "01/01/0000"],
)
def test_data_inexistente_e_rejeitada(entrada: str) -> None:
    """Rejeita datas que não existem no calendário.

    Parâmetros:
        entrada: data inexistente no formato correto.
    """
    with pytest.raises(ErroValidacao) as erro:
        validar_data_nascimento(entrada, HOJE)
    assert erro.value.orientacao == mensagens.ERRO_DATA_INEXISTENTE


@pytest.mark.parametrize("entrada", ["20/11/2026", "01/01/2027"])
def test_data_futura_e_rejeitada(entrada: str) -> None:
    """Rejeita datas posteriores ao dia atual.

    Parâmetros:
        entrada: data no futuro.
    """
    with pytest.raises(ErroValidacao) as erro:
        validar_data_nascimento(entrada, HOJE)
    assert erro.value.orientacao == mensagens.ERRO_DATA_FUTURA


def test_modelo_perde_apenas_os_espacos_das_extremidades() -> None:
    """Remove espaços nas pontas e preserva o restante do texto livre."""
    assert validar_modelo("  Yamaha Fazer 250 \n") == "Yamaha Fazer 250"
    assert validar_modelo("CB  500") == "CB  500"


@pytest.mark.parametrize("entrada", ["", "   ", "\n\t "])
def test_modelo_em_branco_e_rejeitado(entrada: str) -> None:
    """Exige um modelo preenchido.

    Parâmetros:
        entrada: resposta vazia ou só com espaços.
    """
    with pytest.raises(ErroValidacao) as erro:
        validar_modelo(entrada)
    assert erro.value.orientacao == mensagens.ERRO_MODELO_VAZIO


@pytest.mark.parametrize(("entrada", "esperado"), [("2021", 2021), (" 1950 ", 1950), ("2027", 2027)])
def test_ano_do_modelo_valido(entrada: str, esperado: int) -> None:
    """Aceita anos de 1950 até o ano seguinte ao atual (modelo do próximo ano).

    Parâmetros:
        entrada: ano digitado.
        esperado: ano reconhecido.
    """
    assert validar_ano_modelo(entrada, HOJE) == esperado


@pytest.mark.parametrize(
    ("entrada", "orientacao"),
    [
        ("21", mensagens.ERRO_ANO_FORMATO),
        ("2021/2022", mensagens.ERRO_ANO_FORMATO),
        ("２０２１", mensagens.ERRO_ANO_FORMATO),
        ("1949", mensagens.ERRO_ANO_FORA_DO_INTERVALO.format(minimo=1950, maximo=2027)),
        ("2028", mensagens.ERRO_ANO_FORA_DO_INTERVALO.format(minimo=1950, maximo=2027)),
    ],
)
def test_ano_do_modelo_invalido(entrada: str, orientacao: str) -> None:
    """Exige quatro dígitos e um ano dentro do intervalo.

    Parâmetros:
        entrada: ano inválido.
        orientacao: orientação esperada.
    """
    with pytest.raises(ErroValidacao) as erro:
        validar_ano_modelo(entrada, HOJE)
    assert erro.value.orientacao == orientacao


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("CG 160 Titan 2024", 2024),
        ("titan 2023/2024", 2024),
        ("biz 125 ano 2019 usada", 2019),
        ("CG 160 Titan 2030", None),
        ("R 1250 GS", None),
        ("CB 1000R", None),
        ("titan", None),
    ],
)
def test_ano_escrito_junto_com_o_modelo(texto: str, esperado: int | None) -> None:
    """Encontra o ano do modelo na descrição livre; em "2023/2024" vale o último.

    Parâmetros:
        texto: descrição da moto.
        esperado: ano encontrado, ou ``None``.
    """
    assert extrair_ano(texto, HOJE) == esperado


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("0km", True),
        ("0 KM", True),
        ("zero", True),
        ("Moto nova", True),
        ("OKM", True),
        ("usada", False),
        ("Usado", False),
        ("seminova", False),
        ("semi nova", False),
        ("nova ou usada", None),
        ("titan 160", None),
    ],
)
def test_condicao_da_moto(texto: str, esperado: bool | None) -> None:
    """Reconhece 0 km e usada; "seminova" é usada, e textos ambíguos não decidem.

    Parâmetros:
        texto: resposta ou descrição.
        esperado: ``True`` (0 km), ``False`` (usada) ou ``None``.
    """
    assert extrair_condicao(texto) is esperado


def test_condicao_nao_reconhecida_explica_como_responder() -> None:
    """Sem indicar a condição, a resposta recebe a orientação dos botões."""
    with pytest.raises(ErroValidacao) as erro:
        interpretar_condicao("talvez")
    assert erro.value.orientacao == mensagens.ERRO_CONDICAO


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [("Sim, está certo", True), ("ok", True), ("CERTO", True), ("não", False), ("Corrigir", False)],
)
def test_confirmacao_do_resumo(texto: str, esperado: bool) -> None:
    """A primeira palavra decide entre confirmar e corrigir.

    Parâmetros:
        texto: resposta ao resumo.
        esperado: ``True`` para confirmar, ``False`` para corrigir.
    """
    assert interpretar_confirmacao(texto) is esperado


@pytest.mark.parametrize("texto", ["talvez", "", "   "])
def test_confirmacao_ambigua_e_recusada(texto: str) -> None:
    """Respostas que não são sim nem não recebem a orientação dos botões.

    Parâmetros:
        texto: resposta ambígua.
    """
    with pytest.raises(ErroValidacao) as erro:
        interpretar_confirmacao(texto)
    assert erro.value.orientacao == mensagens.ERRO_CONFIRMACAO
