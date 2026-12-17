"""Leitura e validação das configurações do chatbot a partir de variáveis de ambiente."""

import logging
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

VARIAVEIS_OBRIGATORIAS = (
    "WHATSAPP_TOKEN_ACESSO",
    "WHATSAPP_ID_NUMERO_TELEFONE",
    "WHATSAPP_CHAVE_SECRETA_APP",
    "WHATSAPP_TOKEN_VERIFICACAO",
)
"""Variáveis sem valor padrão: o chatbot não inicia se alguma estiver vazia."""

VERSAO_API_PADRAO = "v27.0"
CAMINHO_BANCO_PADRAO = "dados/chatbot.sqlite3"
FUSO_HORARIO_PADRAO = "America/Sao_Paulo"
HOST_PADRAO = "127.0.0.1"
PORTA_PADRAO = 8000
NIVEL_LOG_PADRAO = "INFO"
MENSAGEM_BOAS_VINDAS_PADRAO = (
    "Olá! Este é o atendimento virtual de financiamento de motos. "
    "Vou pedir seu CPF, sua data de nascimento e os dados da moto que você quer "
    "financiar, para simular o financiamento com a instituição financeira parceira. "
    "Os dados serão usados somente para essa finalidade. Se quiser interromper, "
    "envie CANCELAR a qualquer momento."
)


class ErroConfiguracao(Exception):
    """Variável de ambiente obrigatória ausente ou com valor inválido.

    A mensagem cita apenas o nome das variáveis, nunca os valores.
    """


@dataclass(frozen=True)
class Configuracao:
    """Configurações do chatbot.

    Os segredos ficam fora da representação textual do objeto (``repr``) para
    não aparecerem por acidente em logs ou mensagens de erro.

    Atributos:
        token_acesso: token da Graph API usado para enviar mensagens.
        id_numero_telefone: ID do número do WhatsApp Business (Phone number ID).
        chave_secreta_app: chave secreta do app na Meta (App Secret), usada
            para validar a assinatura dos eventos.
        token_verificacao: texto combinado com a Meta para verificar o webhook.
        versao_api: versão da Graph API, como ``v27.0``.
        caminho_banco: arquivo SQLite com sessões e coletas.
        mensagem_boas_vindas: apresentação enviada no primeiro contato, com a
            finalidade da coleta.
        fuso_horario: fuso usado para saber qual é o dia atual.
        host: endereço em que o servidor HTTP escuta.
        porta: porta em que o servidor HTTP escuta.
        nivel_log: nível mínimo dos logs.
    """

    token_acesso: str = field(repr=False)
    id_numero_telefone: str
    chave_secreta_app: str = field(repr=False)
    token_verificacao: str = field(repr=False)
    versao_api: str
    caminho_banco: Path
    mensagem_boas_vindas: str
    fuso_horario: ZoneInfo
    host: str
    porta: int
    nivel_log: str


def carregar_configuracao(ambiente: Mapping[str, str] | None = None) -> Configuracao:
    """Monta a configuração a partir das variáveis de ambiente.

    Na variável ``MENSAGEM_BOAS_VINDAS``, a sequência ``\\n`` vira quebra de
    linha. Caminhos relativos em ``CAMINHO_BANCO_DADOS`` partem da pasta em que
    o chatbot é executado.

    Parâmetros:
        ambiente: variáveis a usar; se omitido, usa ``os.environ``.

    Retorna:
        A configuração validada.

    Exceções:
        ErroConfiguracao: se faltar alguma variável obrigatória ou se algum
            valor for inválido.
    """
    variaveis = os.environ if ambiente is None else ambiente
    faltando = [nome for nome in VARIAVEIS_OBRIGATORIAS if not _ler(variaveis, nome)]
    if faltando:
        raise ErroConfiguracao(
            "Defina as variáveis de ambiente obrigatórias: " + ", ".join(faltando) + "."
        )

    versao_api = _ler(variaveis, "WHATSAPP_VERSAO_API", VERSAO_API_PADRAO)
    if not re.fullmatch(r"v[0-9]+\.[0-9]+", versao_api):
        raise ErroConfiguracao("WHATSAPP_VERSAO_API deve ter o formato vNN.N, como v27.0.")

    texto_porta = _ler(variaveis, "PORTA", str(PORTA_PADRAO))
    if not re.fullmatch(r"[0-9]{1,5}", texto_porta) or not 1 <= int(texto_porta) <= 65535:
        raise ErroConfiguracao("PORTA deve ser um número inteiro entre 1 e 65535.")

    try:
        fuso_horario = ZoneInfo(_ler(variaveis, "FUSO_HORARIO", FUSO_HORARIO_PADRAO))
    except (ZoneInfoNotFoundError, ValueError):
        raise ErroConfiguracao(
            "FUSO_HORARIO deve ser um fuso horário IANA válido, como America/Sao_Paulo."
        ) from None

    nivel_log = _ler(variaveis, "NIVEL_LOG", NIVEL_LOG_PADRAO).upper()
    if nivel_log not in logging.getLevelNamesMapping():
        raise ErroConfiguracao("NIVEL_LOG deve ser DEBUG, INFO, WARNING, ERROR ou CRITICAL.")

    return Configuracao(
        token_acesso=_ler(variaveis, "WHATSAPP_TOKEN_ACESSO"),
        id_numero_telefone=_ler(variaveis, "WHATSAPP_ID_NUMERO_TELEFONE"),
        chave_secreta_app=_ler(variaveis, "WHATSAPP_CHAVE_SECRETA_APP"),
        token_verificacao=_ler(variaveis, "WHATSAPP_TOKEN_VERIFICACAO"),
        versao_api=versao_api,
        caminho_banco=Path(_ler(variaveis, "CAMINHO_BANCO_DADOS", CAMINHO_BANCO_PADRAO)),
        mensagem_boas_vindas=_ler(
            variaveis, "MENSAGEM_BOAS_VINDAS", MENSAGEM_BOAS_VINDAS_PADRAO
        ).replace("\\n", "\n"),
        fuso_horario=fuso_horario,
        host=_ler(variaveis, "HOST", HOST_PADRAO),
        porta=int(texto_porta),
        nivel_log=nivel_log,
    )


def _ler(variaveis: Mapping[str, str], nome: str, padrao: str = "") -> str:
    """Lê uma variável de ambiente sem espaços nas extremidades.

    Parâmetros:
        variaveis: conjunto de variáveis de ambiente.
        nome: nome da variável.
        padrao: valor usado quando a variável não existe ou está vazia.

    Retorna:
        O valor da variável ou, se estiver ausente ou em branco, ``padrao``.
    """
    return variaveis.get(nome, "").strip() or padrao
