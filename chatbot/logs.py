"""Configuração dos logs e utilitário para mantê-los sem dados pessoais.

Regra do projeto: os logs registram apenas IDs de mensagens, tipos de
mensagem, códigos de erro e identificadores mascarados. CPF, data de
nascimento e conteúdo das mensagens nunca são registrados.
"""

import logging

FORMATO_LOG = "%(asctime)s %(levelname)s [%(name)s] %(message)s"


def configurar_logs(nivel: str) -> None:
    """Define o formato e o nível mínimo dos logs do processo.

    Parâmetros:
        nivel: nome do nível mínimo, como ``INFO`` ou ``DEBUG``.

    Efeitos colaterais:
        Altera a configuração global do módulo ``logging``.
    """
    logging.basicConfig(level=nivel.upper(), format=FORMATO_LOG)


def mascarar_identificador(valor: str) -> str:
    """Oculta um telefone ou BSUID para uso em logs, mantendo só o final.

    Parâmetros:
        valor: identificador completo do usuário.

    Retorna:
        Texto como ``"***0001"``; identificadores curtos são ocultados por
        completo.
    """
    if len(valor) <= 8:
        return "***"
    return "***" + valor[-4:]
