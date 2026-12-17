"""Atualiza o catálogo de motos a partir da tabela FIPE: ``python -m chatbot.atualizar_catalogo``.

Baixa as marcas e os modelos de motos da API FIPE da Parallelum (veja
``chatbot.fipe``) e os grava na tabela ``catalogo_motos`` do banco do chatbot.
Cada marca baixada substitui a anterior; marcas que falharem continuam como
estavam. A gravação acontece numa única transação, depois de todos os
downloads, então o chatbot nunca vê o catálogo pela metade e pode continuar
rodando durante a atualização.

A FIPE publica a tabela uma vez por mês; rodar este comando mensalmente basta.
Sem filtro de marcas, são cerca de 105 requisições (uma por marca, mais a
lista de marcas), dentro do limite diário da API sem token.
"""

import argparse
import logging
import os
import sys
from collections.abc import Callable, Iterable
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from dotenv import dotenv_values

from chatbot.armazenamento import conectar, inicializar_banco, salvar_catalogo, transacao
from chatbot.catalogo import ModeloMoto, normalizar
from chatbot.config import CAMINHO_BANCO_PADRAO
from chatbot.fipe import ClienteFipe, ErroFipe

logger = logging.getLogger(__name__)


def baixar_catalogo(
    cliente: ClienteFipe,
    marcas_desejadas: Iterable[str] | None = None,
    avisar: Callable[[str], None] = print,
) -> tuple[list[ModeloMoto], list[str]]:
    """Baixa da API FIPE os modelos de motos das marcas pedidas.

    Parâmetros:
        cliente: cliente da API FIPE.
        marcas_desejadas: nomes das marcas a baixar, em qualquer grafia; se
            omitido, baixa todas.
        avisar: função que recebe as mensagens de progresso.

    Retorna:
        Os modelos baixados e os nomes das marcas cuja consulta falhou.

    Exceções:
        ErroFipe: se não for possível obter a lista de marcas.

    Efeitos colaterais:
        Faz requisições HTTPS à API FIPE e chama ``avisar`` a cada marca.
    """
    marcas = cliente.listar_marcas()
    if marcas_desejadas is not None:
        desejadas = {normalizar(nome) for nome in marcas_desejadas}
        marcas = [(codigo, nome) for codigo, nome in marcas if normalizar(nome) in desejadas]
    modelos: list[ModeloMoto] = []
    falhas: list[str] = []
    for posicao, (codigo, nome) in enumerate(marcas, start=1):
        try:
            itens = cliente.listar_modelos(codigo)
        except ErroFipe as erro:
            falhas.append(nome)
            avisar(f"[{posicao}/{len(marcas)}] {nome}: falha ({erro}); mantida como estava.")
            continue
        modelos.extend(ModeloMoto(codigo, nome, codigo_modelo, modelo) for codigo_modelo, modelo in itens)
        avisar(f"[{posicao}/{len(marcas)}] {nome}: {len(itens)} modelos.")
    return modelos, falhas


def caminho_do_banco(argumento: str | None) -> Path:
    """Descobre o arquivo do banco, com a mesma regra do chatbot.

    Parâmetros:
        argumento: caminho informado na linha de comando, se houver.

    Retorna:
        O caminho informado; senão, ``CAMINHO_BANCO_DADOS`` do ambiente ou do
        ``.env`` da pasta atual; senão, o caminho padrão.
    """
    if argumento:
        return Path(argumento)
    do_ambiente = os.environ.get("CAMINHO_BANCO_DADOS", "").strip()
    do_arquivo = (dotenv_values(Path.cwd() / ".env").get("CAMINHO_BANCO_DADOS") or "").strip()
    return Path(do_ambiente or do_arquivo or CAMINHO_BANCO_PADRAO)


def main(argumentos: list[str] | None = None, cliente: ClienteFipe | None = None) -> int:
    """Executa a atualização do catálogo pela linha de comando.

    Parâmetros:
        argumentos: argumentos da linha de comando; se omitidos, usa os do
            processo.
        cliente: cliente da API FIPE; os testes passam um substituto.

    Retorna:
        0 se todas as marcas foram atualizadas; 2 se algumas falharam (as
        demais foram gravadas); 1 se nada pôde ser gravado.

    Efeitos colaterais:
        Cria ou migra o banco, consulta a API FIPE, grava o catálogo e
        escreve o progresso na saída padrão.
    """
    leitor = argparse.ArgumentParser(
        prog="python -m chatbot.atualizar_catalogo",
        description="Atualiza o catálogo de motos do chatbot com a tabela FIPE.",
    )
    leitor.add_argument(
        "--marcas",
        help="marcas a atualizar, separadas por vírgula (ex.: HONDA,YAMAHA); padrão: todas",
    )
    leitor.add_argument(
        "--banco",
        help="arquivo SQLite; padrão: CAMINHO_BANCO_DADOS do ambiente ou do .env",
    )
    opcoes = leitor.parse_args(argumentos)
    marcas = [nome.strip() for nome in opcoes.marcas.split(",") if nome.strip()] if opcoes.marcas else None

    caminho = caminho_do_banco(opcoes.banco)
    inicializar_banco(caminho)
    try:
        modelos, falhas = baixar_catalogo(cliente or ClienteFipe(), marcas)
    except ErroFipe as erro:
        print(f"Não foi possível obter a lista de marcas da FIPE: {erro}", file=sys.stderr)
        return 1
    if not modelos:
        print("Nenhum modelo foi baixado; o catálogo continua como estava.", file=sys.stderr)
        return 1
    with closing(conectar(caminho)) as conexao, transacao(conexao):
        gravados = salvar_catalogo(conexao, modelos, datetime.now(timezone.utc))
    quantidade_marcas = len({modelo.codigo_marca for modelo in modelos})
    print(f"Catálogo atualizado em {caminho}: {gravados} modelos de {quantidade_marcas} marcas.")
    if falhas:
        print("Marcas não atualizadas (mantidas como estavam): " + ", ".join(falhas), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    sys.exit(main())
