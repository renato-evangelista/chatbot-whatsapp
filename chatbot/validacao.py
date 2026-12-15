"""Validação das respostas enviadas pelo usuário em cada etapa da coleta."""

import re
from datetime import date

from chatbot import mensagens

_CARACTERES_CPF = re.compile(r"[0-9.\-\s]+")
_FORMATO_DATA = re.compile(r"([0-9]{2})/([0-9]{2})/([0-9]{4})")


class ErroValidacao(ValueError):
    """Resposta inválida, com a orientação de correção que será enviada ao usuário.

    A mensagem da exceção é sempre um texto fixo de orientação, nunca o valor
    digitado, para que dados pessoais não apareçam em logs ou rastreamentos.
    """

    def __init__(self, orientacao: str) -> None:
        """Cria o erro com a orientação de correção.

        Parâmetros:
            orientacao: texto que explica ao usuário como corrigir a resposta.
        """
        super().__init__(orientacao)
        self.orientacao = orientacao


def calcular_digitos_verificadores(base: str) -> str:
    """Calcula os dois dígitos verificadores de um CPF.

    Aplica o algoritmo de módulo 11: cada dígito é multiplicado por pesos
    decrescentes e o resto da divisão da soma por 11 define o verificador
    (resto 10 vale 0). O primeiro verificador entra no cálculo do segundo.

    Parâmetros:
        base: os nove primeiros dígitos do CPF, somente números.

    Retorna:
        Texto com os dois dígitos verificadores, por exemplo ``"09"``.

    Exceções:
        ValueError: se ``base`` não tiver exatamente nove dígitos de 0 a 9.
    """
    if len(base) != 9 or not base.isascii() or not base.isdigit():
        raise ValueError("A base do CPF deve ter exatamente nove dígitos.")
    digitos = [int(caractere) for caractere in base]
    for _ in range(2):
        pesos = range(len(digitos) + 1, 1, -1)
        soma = sum(digito * peso for digito, peso in zip(digitos, pesos))
        digitos.append(soma * 10 % 11 % 10)
    return f"{digitos[-2]}{digitos[-1]}"


def validar_cpf(texto: str) -> str:
    """Valida o CPF informado e devolve somente os seus 11 dígitos.

    Aceita o CPF com ou sem máscara (pontos, hífen e espaços), rejeita
    sequências com todos os dígitos iguais e confere os dois dígitos
    verificadores. O resultado é texto, para preservar zeros à esquerda.

    Parâmetros:
        texto: resposta digitada pelo usuário, como ``"123.456.789-09"`` ou
            ``"12345678909"``.

    Retorna:
        O CPF normalizado, com exatamente 11 dígitos, como ``"00000000191"``.

    Exceções:
        ErroValidacao: se a resposta não tiver o formato de um CPF, se todos
            os dígitos forem iguais ou se os dígitos verificadores não
            conferirem.
    """
    candidato = texto.strip()
    if not _CARACTERES_CPF.fullmatch(candidato):
        raise ErroValidacao(mensagens.ERRO_CPF_FORMATO)
    digitos = "".join(caractere for caractere in candidato if caractere in "0123456789")
    if len(digitos) != 11:
        raise ErroValidacao(mensagens.ERRO_CPF_FORMATO)
    if len(set(digitos)) == 1:
        raise ErroValidacao(mensagens.ERRO_CPF_DIGITOS_IGUAIS)
    if calcular_digitos_verificadores(digitos[:9]) != digitos[9:]:
        raise ErroValidacao(mensagens.ERRO_CPF_VERIFICADOR)
    return digitos


def validar_data_nascimento(texto: str, hoje: date) -> date:
    """Valida a data de nascimento no formato DD/MM/AAAA.

    Exige dia e mês com dois dígitos e ano com quatro, aceita apenas datas
    que existem no calendário (inclusive 29/02 em anos bissextos) e recusa
    datas posteriores ao dia atual.

    Parâmetros:
        texto: resposta digitada pelo usuário, como ``"07/03/1990"``.
        hoje: data atual no fuso horário configurado; é a maior data aceita.

    Retorna:
        A data de nascimento.

    Exceções:
        ErroValidacao: se o formato for diferente de DD/MM/AAAA, se a data
            não existir ou se for posterior a ``hoje``.
    """
    correspondencia = _FORMATO_DATA.fullmatch(texto.strip())
    if correspondencia is None:
        raise ErroValidacao(mensagens.ERRO_DATA_FORMATO)
    dia, mes, ano = (int(parte) for parte in correspondencia.groups())
    try:
        data = date(ano, mes, dia)
    except ValueError:
        raise ErroValidacao(mensagens.ERRO_DATA_INEXISTENTE) from None
    if data > hoje:
        raise ErroValidacao(mensagens.ERRO_DATA_FUTURA)
    return data


def validar_modelo(texto: str) -> str:
    """Valida o modelo da motocicleta, informado em texto livre.

    Parâmetros:
        texto: resposta digitada pelo usuário.

    Retorna:
        O modelo sem espaços nas extremidades.

    Exceções:
        ErroValidacao: se a resposta estiver vazia ou tiver apenas espaços.
    """
    modelo = texto.strip()
    if not modelo:
        raise ErroValidacao(mensagens.ERRO_MODELO_VAZIO)
    return modelo
