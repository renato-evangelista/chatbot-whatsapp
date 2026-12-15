"""Ponto de entrada do chatbot: ``python -m chatbot``."""

import logging
import sys
from pathlib import Path

from dotenv import load_dotenv
from waitress import serve

from chatbot.app import criar_app
from chatbot.config import ErroConfiguracao, carregar_configuracao
from chatbot.logs import configurar_logs

logger = logging.getLogger("chatbot")


def iniciar() -> int:
    """Carrega a configuração, prepara o banco e inicia o servidor HTTP.

    Lê o arquivo ``.env`` da pasta atual, se existir. Variáveis já definidas
    no ambiente têm prioridade sobre as do arquivo.

    Retorna:
        Código de saída do processo: 0 quando o servidor é encerrado com
        Ctrl+C e 1 quando a configuração é inválida.

    Efeitos colaterais:
        Carrega as variáveis do ``.env`` no ambiente do processo, configura os
        logs, cria o banco de dados, se necessário, e abre a porta configurada
        para receber o webhook.
    """
    load_dotenv(Path.cwd() / ".env")
    try:
        configuracao = carregar_configuracao()
    except ErroConfiguracao as erro:
        print(f"Erro de configuração: {erro}", file=sys.stderr)
        return 1
    configurar_logs(configuracao.nivel_log)
    app = criar_app(configuracao)
    logger.info(
        "Chatbot iniciado em http://%s:%d; o webhook fica na rota /webhook.",
        configuracao.host,
        configuracao.porta,
    )
    try:
        serve(app, host=configuracao.host, port=configuracao.porta)
    except KeyboardInterrupt:
        logger.info("Chatbot encerrado.")
    return 0


if __name__ == "__main__":
    sys.exit(iniciar())
