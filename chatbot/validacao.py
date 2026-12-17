"""Validação das respostas enviadas pelo usuário em cada etapa da coleta."""

import re
from datetime import date

from chatbot import mensagens
from chatbot.catalogo import ANO_MINIMO, normalizar

_CARACTERES_CPF = re.compile(r"[0-9.\-\s]+")
_FORMATO_DATA = re.compile(r"([0-9]{2})/([0-9]{2})/([0-9]{4})")
_FORMATO_ANO = re.compile(r"[0-9]{4}")
_ANO_NO_TEXTO = re.compile(r"\b(19[5-9][0-9]|20[0-9]{2})\b")
_ZERO_KM_NO_TEXTO = re.compile(r"\b(0|zero) km\b")
_SEMINOVA_NO_TEXTO = re.compile(r"\bsemi ?nov[ao]s?\b")
_PALAVRAS_ZERO_KM = frozenset({"zero", "okm", "nova", "novo", "novinha", "zerada", "zerinho"})
_PALAVRAS_USADA = frozenset({"usada", "usado", "usadas", "usados"})
_RESPOSTAS_SIM = frozenset(
    {"sim", "s", "isso", "confirmo", "confirmar", "confirmado", "certo", "ok", "correto",
     "exato", "pode", "beleza", "blz", "perfeito"}
)
_RESPOSTAS_NAO = frozenset(
    {"nao", "n", "corrigir", "corrige", "errado", "errada", "incorreto", "mudar", "alterar"}
)
_AUTORIZA = frozenset({"sim", "s", "autorizo", "aceito", "concordo", "ok", "pode", "claro"})
_NAO_AUTORIZA = frozenset({"nao", "n", "recuso", "negativo"})
_CARACTERES_CEP = re.compile(r"[0-9.\-\s]+")
_CARACTERES_TELEFONE = re.compile(r"[0-9()+.\-\s]+")
_VALOR_EM_REAIS = re.compile(r"([0-9][0-9.,]*)\s*(mil|k)?")
_SEM_VALOR = frozenset({"nao sei", "nao sei ainda", "ainda nao sei", "sei nao", "nao tenho certeza"})
_SEM_ENTRADA = frozenset(
    {"sem entrada", "nenhuma", "nenhum", "zero", "nada", "nao", "nao vou dar", "sem"}
)

VALOR_MINIMO_CENTAVOS = 50_000
"""Menor valor de moto aceito: R$ 500,00."""
VALOR_MAXIMO_CENTAVOS = 100_000_000
"""Maior valor de moto aceito: R$ 1.000.000,00."""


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


def validar_ano_modelo(texto: str, hoje: date) -> int:
    """Valida o ano do modelo da moto, com quatro dígitos.

    O ano-modelo pode ser o seguinte ao atual: motos 0 km costumam ser
    vendidas com o modelo do ano seguinte.

    Parâmetros:
        texto: resposta digitada, como ``"2021"``.
        hoje: data atual no fuso configurado.

    Retorna:
        O ano, entre ``ANO_MINIMO`` e o ano seguinte ao atual.

    Exceções:
        ErroValidacao: se a resposta não tiver quatro dígitos ou se o ano
            estiver fora do intervalo aceito.
    """
    candidato = texto.strip()
    if not _FORMATO_ANO.fullmatch(candidato):
        raise ErroValidacao(mensagens.ERRO_ANO_FORMATO)
    ano = int(candidato)
    maximo = hoje.year + 1
    if not ANO_MINIMO <= ano <= maximo:
        raise ErroValidacao(
            mensagens.ERRO_ANO_FORA_DO_INTERVALO.format(minimo=ANO_MINIMO, maximo=maximo)
        )
    return ano


def extrair_ano(texto: str, hoje: date) -> int | None:
    """Procura o ano do modelo dentro da descrição livre da moto.

    Em ``"2023/2024"`` (ano de fabricação e ano do modelo), vale o último.

    Parâmetros:
        texto: descrição da moto, como ``"CG 160 Titan 2024"``.
        hoje: data atual, que limita o maior ano aceito.

    Retorna:
        O ano encontrado, ou ``None`` se não houver um ano válido no texto.
    """
    anos = [int(ano) for ano in _ANO_NO_TEXTO.findall(normalizar(texto))]
    validos = [ano for ano in anos if ANO_MINIMO <= ano <= hoje.year + 1]
    return validos[-1] if validos else None


def extrair_condicao(texto: str) -> bool | None:
    """Reconhece no texto se a moto é 0 km ou usada.

    Parâmetros:
        texto: resposta ou descrição livre, como ``"0km"``, ``"usada"`` ou
            ``"Biz 125 seminova"``.

    Retorna:
        ``True`` para 0 km, ``False`` para usada e ``None`` se o texto não
        indicar a condição ou indicar as duas.
    """
    normalizado = normalizar(texto)
    usada = bool(_SEMINOVA_NO_TEXTO.search(normalizado))
    normalizado = _SEMINOVA_NO_TEXTO.sub(" ", normalizado)
    palavras = set(normalizado.split())
    usada = usada or bool(palavras & _PALAVRAS_USADA)
    zero_km = bool(_ZERO_KM_NO_TEXTO.search(normalizado)) or bool(palavras & _PALAVRAS_ZERO_KM)
    if zero_km == usada:
        return None
    return zero_km


def interpretar_condicao(texto: str) -> bool:
    """Interpreta a resposta à pergunta "a moto é 0 km ou usada?".

    Parâmetros:
        texto: resposta digitada.

    Retorna:
        ``True`` para 0 km e ``False`` para usada.

    Exceções:
        ErroValidacao: se a resposta não indicar uma das duas condições.
    """
    condicao = extrair_condicao(texto)
    if condicao is None:
        raise ErroValidacao(mensagens.ERRO_CONDICAO)
    return condicao


def interpretar_confirmacao(texto: str) -> bool:
    """Interpreta a resposta ao resumo dos dados da moto.

    Considera a primeira palavra: "sim", "ok", "certo" e semelhantes
    confirmam; "não" e "corrigir" pedem correção.

    Parâmetros:
        texto: resposta digitada.

    Retorna:
        ``True`` para confirmar e ``False`` para corrigir.

    Exceções:
        ErroValidacao: se a resposta não for nem confirmação nem pedido de
            correção.
    """
    palavras = normalizar(texto).split()
    primeira = palavras[0] if palavras else ""
    if primeira in _RESPOSTAS_SIM:
        return True
    if primeira in _RESPOSTAS_NAO:
        return False
    raise ErroValidacao(mensagens.ERRO_CONFIRMACAO)


def interpretar_autorizacao(texto: str) -> bool:
    """Interpreta a resposta ao pedido de autorização da consulta de crédito.

    Considera a primeira palavra: "autorizo", "sim", "aceito" e semelhantes
    autorizam; "não" recusa.

    Parâmetros:
        texto: resposta digitada.

    Retorna:
        ``True`` se a pessoa autorizou e ``False`` se recusou.

    Exceções:
        ErroValidacao: se a resposta não for nem autorização nem recusa.
    """
    palavras = normalizar(texto).split()
    primeira = palavras[0] if palavras else ""
    if primeira in _AUTORIZA:
        return True
    if primeira in _NAO_AUTORIZA:
        return False
    raise ErroValidacao(mensagens.ERRO_AUTORIZACAO)


def validar_cep(texto: str) -> str:
    """Valida o CEP, com ou sem hífen e pontos.

    Parâmetros:
        texto: resposta digitada, como ``"01310-100"``.

    Retorna:
        Os 8 dígitos do CEP, em texto.

    Exceções:
        ErroValidacao: se a resposta não tiver 8 dígitos, trouxer outros
            caracteres ou repetir o mesmo dígito (como ``00000-000``).
    """
    candidato = texto.strip()
    if not _CARACTERES_CEP.fullmatch(candidato):
        raise ErroValidacao(mensagens.ERRO_CEP)
    digitos = "".join(caractere for caractere in candidato if caractere in "0123456789")
    if len(digitos) != 8 or len(set(digitos)) == 1:
        raise ErroValidacao(mensagens.ERRO_CEP)
    return digitos


def validar_celular(texto: str) -> str:
    """Valida um celular brasileiro com DDD.

    Aceita máscara, espaços e o código do país (55).

    Parâmetros:
        texto: resposta digitada, como ``"(11) 98765-4321"``.

    Retorna:
        Os 11 dígitos (DDD e número), como ``"11987654321"``.

    Exceções:
        ErroValidacao: se a resposta não tiver DDD válido e 9 dígitos
            começando por 9.
    """
    candidato = texto.strip()
    if not _CARACTERES_TELEFONE.fullmatch(candidato):
        raise ErroValidacao(mensagens.ERRO_CELULAR)
    digitos = "".join(caractere for caractere in candidato if caractere in "0123456789")
    if len(digitos) == 13 and digitos.startswith("55"):
        digitos = digitos[2:]
    if len(digitos) != 11 or "0" in digitos[:2] or digitos[2] != "9":
        raise ErroValidacao(mensagens.ERRO_CELULAR)
    return digitos


def interpretar_valor(texto: str) -> int | None:
    """Lê o valor da moto em reais, aceitando os jeitos comuns de escrever.

    Aceita ``"R$ 18.500,00"``, ``"18500"``, ``"18.500"``, ``"18,5 mil"`` e
    ``"18k"``. "Não sei" indica que a pessoa não sabe o valor; nesse caso a
    simulação usa o valor de referência da tabela do banco.

    Parâmetros:
        texto: resposta digitada.

    Retorna:
        O valor em centavos, ou ``None`` se a pessoa disse que não sabe.

    Exceções:
        ErroValidacao: se o valor não puder ser lido ou estiver fora do
            intervalo aceito.
    """
    if normalizar(texto) in _SEM_VALOR:
        return None
    centavos = _ler_reais(texto)
    if centavos is None:
        raise ErroValidacao(mensagens.ERRO_VALOR_FORMATO)
    if not VALOR_MINIMO_CENTAVOS <= centavos <= VALOR_MAXIMO_CENTAVOS:
        raise ErroValidacao(
            mensagens.ERRO_VALOR_FORA_DO_INTERVALO.format(
                minimo=formatar_reais(VALOR_MINIMO_CENTAVOS),
                maximo=formatar_reais(VALOR_MAXIMO_CENTAVOS),
            )
        )
    return centavos


def interpretar_entrada(texto: str, valor_centavos: int | None) -> int:
    """Lê o valor de entrada em reais; "sem entrada" vale zero.

    Parâmetros:
        texto: resposta digitada.
        valor_centavos: valor da moto em centavos, se a pessoa o informou; a
            entrada precisa ser menor que ele.

    Retorna:
        A entrada em centavos.

    Exceções:
        ErroValidacao: se o valor não puder ser lido, passar do limite ou não
            for menor que o valor da moto.
    """
    if normalizar(texto) in _SEM_ENTRADA:
        return 0
    centavos = _ler_reais(texto)
    if centavos is None or centavos > VALOR_MAXIMO_CENTAVOS:
        raise ErroValidacao(mensagens.ERRO_ENTRADA_FORMATO)
    if valor_centavos is not None and centavos >= valor_centavos:
        raise ErroValidacao(
            mensagens.ERRO_ENTRADA_MAIOR_QUE_VALOR.format(valor=formatar_reais(valor_centavos))
        )
    return centavos


def formatar_reais(centavos: int) -> str:
    """Formata um valor em centavos como moeda brasileira.

    Parâmetros:
        centavos: valor em centavos.

    Retorna:
        Texto como ``"R$ 18.500,00"``.
    """
    reais, resto = divmod(centavos, 100)
    return f"R$ {reais:,}".replace(",", ".") + f",{resto:02d}"


def _ler_reais(texto: str) -> int | None:
    """Converte um valor em reais escrito livremente para centavos.

    Ponto ou vírgula seguidos de três dígitos separam milhares; seguidos de
    um ou dois dígitos, separam os centavos. "mil" e "k" multiplicam por mil.

    Parâmetros:
        texto: valor digitado, com ou sem "R$".

    Retorna:
        O valor em centavos, ou ``None`` se o texto não for um valor.
    """
    limpo = texto.strip().lower().replace("r$", "").replace("reais", "").strip()
    correspondencia = _VALOR_EM_REAIS.fullmatch(limpo)
    if correspondencia is None:
        return None
    numero, multiplicador = correspondencia.group(1), correspondencia.group(2)
    inteiro, decimal = numero, ""
    ultimo = max(numero.rfind(","), numero.rfind("."))
    if ultimo >= 0 and 1 <= len(numero) - ultimo - 1 <= 2:
        inteiro, decimal = numero[:ultimo], numero[ultimo + 1 :]
    partes = re.split(r"[.,]", inteiro)
    if any(len(parte) != 3 for parte in partes[1:]) or not partes[0]:
        return None
    inteiro = "".join(partes)
    if not inteiro.isdigit() or (decimal and not decimal.isdigit()):
        return None
    centavos = int(inteiro) * 100 + int(decimal.ljust(2, "0"))
    return centavos * 1000 if multiplicador else centavos
