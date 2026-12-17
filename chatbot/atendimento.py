"""Atendimento de cada mensagem recebida: idempotência, regras, gravação e resposta."""

import logging
import sqlite3
import threading
from collections.abc import Callable
from datetime import datetime

from chatbot.armazenamento import (
    assinatura_catalogo,
    carregar_catalogo,
    obter_sessao,
    registrar_mensagem_processada,
    salvar_coleta,
    salvar_sessao,
    transacao,
)
from chatbot.catalogo import Catalogo
from chatbot.config import Configuracao
from chatbot.conversa import Resultado, avancar_conversa
from chatbot.logs import mascarar_identificador
from chatbot.whatsapp import EnviadorMensagens, ErroEnvioWhatsApp, MensagemRecebida

logger = logging.getLogger(__name__)


class FonteCatalogo:
    """Mantém o catálogo de motos em memória e o recarrega quando o banco muda.

    A cada mensagem, confere a quantidade de modelos e a data da última
    atualização do catálogo, uma consulta rápida; só relê os modelos quando
    esses valores mudam, por exemplo depois de ``python -m
    chatbot.atualizar_catalogo``. Pode ser usada por várias threads.
    """

    def __init__(self) -> None:
        """Começa sem catálogo carregado."""
        self._trava = threading.Lock()
        self._assinatura: tuple[int, str | None] | None = None
        self._catalogo = Catalogo(())

    def obter(self, conexao: sqlite3.Connection) -> Catalogo:
        """Devolve o catálogo atual, relendo-o do banco se ele mudou.

        Parâmetros:
            conexao: conexão aberta com o banco.

        Retorna:
            O catálogo em memória.

        Efeitos colaterais:
            Lê a tabela ``catalogo_motos`` quando ela mudou e registra no log
            a quantidade de modelos, com um alerta se o catálogo estiver vazio.
        """
        assinatura = assinatura_catalogo(conexao)
        with self._trava:
            if assinatura != self._assinatura:
                self._catalogo = Catalogo(carregar_catalogo(conexao))
                self._assinatura = assinatura
                if self._catalogo.vazio:
                    logger.warning(
                        "Catálogo de motos vazio: os modelos serão aceitos como texto e "
                        "marcados para revisão. Rode python -m chatbot.atualizar_catalogo."
                    )
                else:
                    logger.info("Catálogo de motos carregado: %d modelos.", len(self._catalogo))
            return self._catalogo


def processar_mensagem(
    conexao: sqlite3.Connection,
    mensagem: MensagemRecebida,
    momento: datetime,
    configuracao: Configuracao,
    fonte_catalogo: FonteCatalogo,
) -> Resultado | None:
    """Aplica uma mensagem recebida à conversa do remetente em uma única transação.

    Na mesma transação: registra o ID da mensagem (o que barra reenvios do
    mesmo evento), lê a sessão, decide a resposta e grava o novo estado e, se
    a coleta terminou, o registro da coleta. Se qualquer passo falhar, nada é
    gravado.

    Parâmetros:
        conexao: conexão aberta com o banco.
        mensagem: mensagem extraída do webhook.
        momento: data e hora do processamento, com fuso horário.
        configuracao: configurações do chatbot (boas-vindas e fuso horário).
        fonte_catalogo: catálogo de motos em memória.

    Retorna:
        O resultado já gravado (novo estado, resposta e, se houver, a coleta
        concluída), ou ``None`` se a mensagem já tinha sido processada (evento
        reenviado pela Meta).

    Exceções:
        sqlite3.Error: se a gravação falhar; a transação inteira é desfeita.

    Efeitos colaterais:
        Grava nas tabelas ``mensagens_processadas`` e ``sessoes`` e, quando a
        coleta é concluída, em ``coletas``.
    """
    remetente = mensagem.usuario.chave
    hoje = momento.astimezone(configuracao.fuso_horario).date()
    with transacao(conexao):
        if not registrar_mensagem_processada(conexao, mensagem.id_mensagem, momento):
            return None
        sessao = obter_sessao(conexao, remetente)
        resultado = avancar_conversa(
            sessao,
            mensagem.texto,
            hoje,
            configuracao.mensagem_boas_vindas,
            catalogo=fonte_catalogo.obter(conexao),
            id_opcao=mensagem.id_opcao,
            momento=momento,
            telefone_conhecido=mensagem.usuario.telefone is not None,
        )
        salvar_sessao(conexao, remetente, resultado.sessao, momento)
        if resultado.coleta is not None:
            salvar_coleta(
                conexao,
                remetente,
                resultado.coleta,
                mensagem.id_mensagem,
                momento,
                telefone=mensagem.usuario.telefone,
            )
        return resultado


def atender_mensagem(
    conexao: sqlite3.Connection,
    mensagem: MensagemRecebida,
    configuracao: Configuracao,
    enviador: EnviadorMensagens,
    relogio: Callable[[], datetime],
    fonte_catalogo: FonteCatalogo,
) -> bool:
    """Processa uma mensagem recebida e envia a resposta ao usuário.

    A resposta só é enviada depois que a transação foi confirmada. Se o envio
    falhar, o novo estado continua gravado: o erro vai para o log e a pessoa
    pode mandar qualquer mensagem para receber de novo a pergunta da etapa
    atual. Um reenvio do evento não ajudaria, porque o ID já está registrado.

    Parâmetros:
        conexao: conexão aberta com o banco.
        mensagem: mensagem extraída do webhook.
        configuracao: configurações do chatbot.
        enviador: cliente usado para enviar a resposta.
        relogio: função que devolve a data e a hora atuais, com fuso horário.
        fonte_catalogo: catálogo de motos em memória.

    Retorna:
        ``True`` se a mensagem foi tratada, inclusive quando era um reenvio ou
        quando só o envio da resposta falhou; ``False`` se o processamento
        falhou e nada foi gravado, caso em que a Meta deve reenviar o evento.

    Efeitos colaterais:
        Grava no banco (veja ``processar_mensagem``), envia uma mensagem pelo
        WhatsApp e registra no log o resultado, sem dados pessoais.
    """
    remetente = mascarar_identificador(mensagem.usuario.chave)
    try:
        resultado = processar_mensagem(
            conexao, mensagem, relogio(), configuracao, fonte_catalogo
        )
    except Exception:
        logger.exception(
            "Falha ao processar a mensagem %s de %s; nada foi gravado.",
            mensagem.id_mensagem,
            remetente,
        )
        return False
    if resultado is None:
        logger.info("Mensagem %s já processada; reenvio ignorado.", mensagem.id_mensagem)
        return True
    if resultado.coleta is not None:
        logger.info(
            "Coleta concluída pela mensagem %s de %s%s.",
            mensagem.id_mensagem,
            remetente,
            " (modelo a conferir)" if resultado.coleta.revisao else "",
        )
    try:
        enviador.enviar(mensagem.usuario, resultado.resposta)
    except ErroEnvioWhatsApp as erro:
        logger.error(
            "Estado gravado, mas a resposta à mensagem %s de %s não foi enviada: %s",
            mensagem.id_mensagem,
            remetente,
            erro,
        )
    else:
        logger.info(
            "Mensagem %s (tipo %s) de %s respondida; etapa atual: %s.",
            mensagem.id_mensagem,
            mensagem.tipo,
            remetente,
            resultado.sessao.etapa.value,
        )
    return True
