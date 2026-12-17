"""Aplicação web (Flask) com as rotas do webhook da WhatsApp Cloud API."""

import hmac
import json
import logging
from collections.abc import Callable
from contextlib import closing
from datetime import datetime, timezone

from flask import Flask, Response, request

from chatbot.armazenamento import conectar, inicializar_banco
from chatbot.atendimento import FonteCatalogo, atender_mensagem
from chatbot.config import Configuracao
from chatbot.whatsapp import (
    ClienteWhatsApp,
    EnviadorMensagens,
    assinatura_valida,
    extrair_mensagens,
)

logger = logging.getLogger(__name__)

ROTA_WEBHOOK = "/webhook"
TAMANHO_MAXIMO_CORPO = 4 * 1024 * 1024
"""Limite do corpo das requisições; a Meta envia eventos de até 3 MB."""


def agora_utc() -> datetime:
    """Devolve a data e a hora atuais em UTC.

    Retorna:
        Data e hora com fuso horário UTC.
    """
    return datetime.now(timezone.utc)


def criar_app(
    configuracao: Configuracao,
    enviador: EnviadorMensagens | None = None,
    relogio: Callable[[], datetime] = agora_utc,
) -> Flask:
    """Cria a aplicação Flask com as rotas do webhook e inicializa o banco.

    Parâmetros:
        configuracao: configurações carregadas das variáveis de ambiente.
        enviador: cliente para enviar as respostas; se omitido, usa o cliente
            real da WhatsApp Cloud API. Os testes passam um substituto.
        relogio: função que fornece a data e a hora atuais; os testes passam
            um relógio fixo.

    Retorna:
        A aplicação, pronta para ser servida por um servidor WSGI.

    Exceções:
        OSError: se a pasta do banco não puder ser criada.
        sqlite3.Error: se o banco não puder ser inicializado.

    Efeitos colaterais:
        Cria o arquivo e as tabelas do banco de dados, se ainda não existirem,
        e migra bancos de versões anteriores.
    """
    inicializar_banco(configuracao.caminho_banco)
    fonte_catalogo = FonteCatalogo()
    cliente: EnviadorMensagens = (
        enviador
        if enviador is not None
        else ClienteWhatsApp(
            configuracao.token_acesso, configuracao.id_numero_telefone, configuracao.versao_api
        )
    )
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = TAMANHO_MAXIMO_CORPO

    @app.get("/saude")
    def verificar_saude() -> Response:
        """Informa que o serviço está no ar; útil para testar o túnel HTTPS.

        Retorna:
            Resposta 200 com o texto ``ok``.
        """
        return Response("ok", status=200, mimetype="text/plain")

    @app.get(ROTA_WEBHOOK)
    def verificar_webhook() -> Response:
        """Responde à verificação que a Meta faz ao salvar a URL do webhook.

        A Meta envia ``hub.mode=subscribe``, ``hub.verify_token`` e
        ``hub.challenge``. Se o token for igual a ``WHATSAPP_TOKEN_VERIFICACAO``,
        o valor de ``hub.challenge`` é devolvido; caso contrário, a verificação
        é recusada.

        Retorna:
            200 com o valor de ``hub.challenge`` quando a verificação é válida;
            403 caso contrário.
        """
        modo = request.args.get("hub.mode", "")
        token = request.args.get("hub.verify_token", "")
        desafio = request.args.get("hub.challenge", "")
        if modo == "subscribe" and desafio and _textos_iguais(token, configuracao.token_verificacao):
            logger.info("Webhook verificado pela Meta.")
            return Response(desafio, status=200, mimetype="text/plain")
        logger.warning("Verificação do webhook recusada: modo, token ou desafio inválido.")
        return Response("Verificação recusada.", status=403, mimetype="text/plain")

    @app.post(ROTA_WEBHOOK)
    def receber_evento() -> Response:
        """Recebe uma notificação da Meta, confere a assinatura e trata as mensagens.

        Retorna:
            200 quando o evento foi aceito, inclusive se não houver mensagens a
            tratar ou se for um reenvio; 403 se a assinatura for inválida; 400
            se o corpo não for JSON; 500 se alguma mensagem não puder ser
            gravada, para que a Meta reenvie o evento.

        Efeitos colaterais:
            Grava no banco e envia respostas pelo WhatsApp (veja
            ``chatbot.atendimento.atender_mensagem``).
        """
        corpo = request.get_data()
        assinatura = request.headers.get("X-Hub-Signature-256")
        if not assinatura_valida(corpo, assinatura, configuracao.chave_secreta_app):
            logger.warning("Evento recusado: assinatura X-Hub-Signature-256 ausente ou inválida.")
            return Response("Assinatura inválida.", status=403, mimetype="text/plain")
        try:
            payload = json.loads(corpo)
        except ValueError:
            logger.warning("Evento recusado: o corpo não é um JSON válido.")
            return Response("JSON inválido.", status=400, mimetype="text/plain")

        mensagens = extrair_mensagens(payload, configuracao.id_numero_telefone)
        if not mensagens:
            return Response(status=200)
        with closing(conectar(configuracao.caminho_banco)) as conexao:
            tratadas = [
                atender_mensagem(
                    conexao, mensagem, configuracao, cliente, relogio, fonte_catalogo
                )
                for mensagem in mensagens
            ]
        if not all(tratadas):
            return Response("Falha ao processar o evento.", status=500, mimetype="text/plain")
        return Response(status=200)

    return app


def _textos_iguais(recebido: str, esperado: str) -> bool:
    """Compara dois textos em tempo constante, para não vazar o token por medição de tempo.

    Parâmetros:
        recebido: texto enviado na requisição.
        esperado: texto configurado.

    Retorna:
        ``True`` se os textos forem idênticos.
    """
    return hmac.compare_digest(recebido.encode("utf-8"), esperado.encode("utf-8"))
