"""Processo de simulação no PAN: ``python -m chatbot.simular_pan``.

Percorre as coletas prontas para simular (com autorização da consulta de
crédito, modelo identificado e dados completos), faz a pré-análise e a
simulação na API oficial do PAN (``chatbot.pan``), grava o resultado na tabela
``simulacoes`` e envia o resultado ao cliente pelo WhatsApp, se ainda estiver
dentro da janela de 24 horas da Meta. Fora dela, ou quando a coleta precisa de
um atendente (dados pendentes, revisão da moto, erro), nada é enviado: o
resultado fica no banco para a equipe.

Rode um único processo por banco, de uma vez (``--repetir-a-cada 0``, o
padrão, para agendar no Agendador de Tarefas ou no ``cron``) ou em ciclo
(``--repetir-a-cada 60``). As chamadas ao PAN acontecem fora das transações do
banco, então o chatbot continua atendendo durante a simulação.
"""

import argparse
import logging
import os
import sys
import time
from collections import Counter
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

from chatbot.armazenamento import (
    conectar,
    inicializar_banco,
    listar_coletas_para_simular,
    marcar_mensagem_enviada,
    salvar_simulacao,
    transacao,
)
from chatbot.config import ErroConfiguracao, carregar_configuracao
from chatbot.logs import configurar_logs
from chatbot.pan import ClientePan, ErroConfiguracaoPan, carregar_configuracao_pan
from chatbot.resposta import Resposta
from chatbot.simulacao import (
    ApiPan,
    CatalogoPan,
    ColetaParaSimular,
    dentro_da_janela,
    mensagem_ao_cliente,
    processar_coleta,
)
from chatbot.whatsapp import ClienteWhatsApp, EnviadorMensagens, ErroEnvioWhatsApp, Usuario

logger = logging.getLogger(__name__)

MAXIMO_TENTATIVAS = 3
"""Quantas vezes uma coleta com erro temporário é tentada antes de ficar para
um atendente."""


@dataclass
class Relatorio:
    """Resumo de uma rodada de simulações.

    Atributos:
        por_situacao: quantas coletas terminaram em cada situação.
        mensagens_enviadas: quantos resultados foram enviados aos clientes.
        fora_da_janela: resultados não enviados por estarem fora das 24 horas.
    """

    por_situacao: Counter[str] = field(default_factory=Counter)
    mensagens_enviadas: int = 0
    fora_da_janela: int = 0


def processar_pendentes(
    caminho_banco: Path,
    api: ApiPan,
    enviador: EnviadorMensagens,
    relogio: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    maximo_tentativas: int = MAXIMO_TENTATIVAS,
) -> Relatorio:
    """Simula todas as coletas pendentes e avisa os clientes.

    Parâmetros:
        caminho_banco: arquivo SQLite do chatbot.
        api: cliente da API do PAN.
        enviador: cliente da Cloud API, para avisar os clientes.
        relogio: função que devolve a data e a hora atuais, com fuso horário.
        maximo_tentativas: tentativas para coletas com erro temporário.

    Retorna:
        O resumo da rodada.

    Efeitos colaterais:
        Consulta o PAN, grava na tabela ``simulacoes``, envia mensagens pelo
        WhatsApp e registra no log apenas o número e a situação de cada
        coleta.
    """
    relatorio = Relatorio()
    with closing(conectar(caminho_banco)) as conexao:
        coletas = listar_coletas_para_simular(conexao, maximo_tentativas)
        catalogo = CatalogoPan(api)
        for coleta in coletas:
            resultado = processar_coleta(coleta, api, catalogo)
            with transacao(conexao):
                salvar_simulacao(conexao, coleta.id, resultado, relogio())
            relatorio.por_situacao[resultado.situacao.value] += 1
            logger.info("Coleta %d: %s.", coleta.id, resultado.situacao.value)
            texto = mensagem_ao_cliente(coleta, resultado)
            if texto is None:
                continue
            if not dentro_da_janela(coleta, relogio()):
                relatorio.fora_da_janela += 1
                logger.warning(
                    "Coleta %d: resultado não enviado, fora da janela de 24 horas; "
                    "um atendente precisa responder.",
                    coleta.id,
                )
                continue
            try:
                enviador.enviar(usuario_da_coleta(coleta), Resposta(texto))
            except ErroEnvioWhatsApp as erro:
                logger.error("Coleta %d: resultado gravado, mas não enviado: %s", coleta.id, erro)
                continue
            with transacao(conexao):
                marcar_mensagem_enviada(conexao, coleta.id, relogio())
            relatorio.mensagens_enviadas += 1
    return relatorio


def usuario_da_coleta(coleta: ColetaParaSimular) -> Usuario:
    """Monta o destinatário do WhatsApp a partir da coleta.

    Parâmetros:
        coleta: coleta com o remetente e o telefone informados pela Meta.

    Retorna:
        O usuário, endereçado pelo telefone quando houver ou pelo BSUID.
    """
    id_usuario = coleta.remetente if coleta.remetente != coleta.telefone else None
    return Usuario(id_usuario, coleta.telefone)


def main(
    argumentos: list[str] | None = None,
    api: ApiPan | None = None,
    enviador: EnviadorMensagens | None = None,
    esperar: Callable[[float], None] = time.sleep,
) -> int:
    """Executa o processo de simulação pela linha de comando.

    Parâmetros:
        argumentos: argumentos da linha de comando; se omitidos, usa os do
            processo.
        api: cliente da API do PAN; os testes passam um substituto.
        enviador: cliente da Cloud API; os testes passam um substituto.
        esperar: função que pausa entre as rodadas.

    Retorna:
        0 em execução normal e 1 se a configuração for inválida.

    Efeitos colaterais:
        Lê o ``.env``, cria ou migra o banco, consulta o PAN, grava os
        resultados e envia mensagens.
    """
    leitor = argparse.ArgumentParser(
        prog="python -m chatbot.simular_pan",
        description="Simula no Banco PAN as coletas concluídas e avisa os clientes.",
    )
    leitor.add_argument(
        "--repetir-a-cada",
        type=int,
        default=0,
        metavar="SEGUNDOS",
        help="intervalo entre rodadas; 0 (padrão) roda uma vez e termina",
    )
    leitor.add_argument(
        "--maximo-tentativas",
        type=int,
        default=MAXIMO_TENTATIVAS,
        help="tentativas para coletas com erro temporário (padrão: 3)",
    )
    opcoes = leitor.parse_args(argumentos)
    load_dotenv(Path.cwd() / ".env")
    try:
        configuracao = carregar_configuracao()
        configuracao_pan = carregar_configuracao_pan(os.environ)
    except (ErroConfiguracao, ErroConfiguracaoPan) as erro:
        print(f"Erro de configuração: {erro}", file=sys.stderr)
        return 1
    configurar_logs(configuracao.nivel_log)
    inicializar_banco(configuracao.caminho_banco)
    api = api or ClientePan(configuracao_pan)
    enviador = enviador or ClienteWhatsApp(
        configuracao.token_acesso, configuracao.id_numero_telefone, configuracao.versao_api
    )
    while True:
        relatorio = processar_pendentes(
            configuracao.caminho_banco, api, enviador, maximo_tentativas=opcoes.maximo_tentativas
        )
        if relatorio.por_situacao:
            resumo = ", ".join(f"{situacao}: {total}" for situacao, total in sorted(relatorio.por_situacao.items()))
            logger.info(
                "Rodada concluída (%s); mensagens enviadas: %d; fora da janela: %d.",
                resumo,
                relatorio.mensagens_enviadas,
                relatorio.fora_da_janela,
            )
        if opcoes.repetir_a_cada <= 0:
            return 0
        esperar(opcoes.repetir_a_cada)


if __name__ == "__main__":
    sys.exit(main())
