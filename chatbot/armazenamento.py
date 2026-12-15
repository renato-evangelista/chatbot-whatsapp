"""Persistência em SQLite: estado das conversas, mensagens já processadas e coletas.

As funções de leitura e gravação recebem uma conexão aberta com
``conectar``. As de gravação não confirmam nada por conta própria: quem chama
as agrupa com ``transacao``, para que o registro da mensagem, o novo estado da
conversa e a coleta concluída sejam gravados juntos ou não sejam gravados.
"""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import date, datetime, timezone
from pathlib import Path

from chatbot.conversa import DadosColetados, Etapa, Sessao

TEMPO_ESPERA_BLOQUEIO_SEGUNDOS = 15.0
"""Quanto tempo uma escrita espera outra terminar antes de desistir."""

ESQUEMA = """
CREATE TABLE IF NOT EXISTS sessoes (
    remetente       TEXT PRIMARY KEY,
    etapa           TEXT NOT NULL
                    CHECK (etapa IN ('cpf', 'data_nascimento', 'modelo', 'concluida', 'cancelada')),
    cpf             TEXT CHECK (cpf IS NULL OR (length(cpf) = 11 AND cpf NOT GLOB '*[^0-9]*')),
    data_nascimento TEXT CHECK (data_nascimento IS NULL OR date(data_nascimento) = data_nascimento),
    criada_em       TEXT NOT NULL,
    atualizada_em   TEXT NOT NULL,
    -- Dados parciais só existem durante a coleta; concluir ou cancelar os descarta.
    CHECK (
        (etapa = 'cpf' AND cpf IS NULL AND data_nascimento IS NULL)
        OR (etapa = 'data_nascimento' AND cpf IS NOT NULL AND data_nascimento IS NULL)
        OR (etapa = 'modelo' AND cpf IS NOT NULL AND data_nascimento IS NOT NULL)
        OR (etapa IN ('concluida', 'cancelada') AND cpf IS NULL AND data_nascimento IS NULL)
    )
);

CREATE TABLE IF NOT EXISTS mensagens_processadas (
    id_mensagem   TEXT PRIMARY KEY,
    processada_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS coletas (
    id                 INTEGER PRIMARY KEY,
    remetente          TEXT NOT NULL,
    cpf                TEXT NOT NULL CHECK (length(cpf) = 11 AND cpf NOT GLOB '*[^0-9]*'),
    data_nascimento    TEXT NOT NULL CHECK (date(data_nascimento) = data_nascimento),
    modelo_motocicleta TEXT NOT NULL CHECK (length(trim(modelo_motocicleta)) > 0),
    id_mensagem        TEXT NOT NULL UNIQUE,
    concluida_em       TEXT NOT NULL
);
"""
"""Tabelas do banco. As restrições ``CHECK`` reforçam no próprio SQLite as
regras de validação e o descarte dos dados parciais."""


def conectar(caminho: Path) -> sqlite3.Connection:
    """Abre uma conexão com o banco SQLite no modo de transações explícitas.

    Com ``isolation_level=None`` o módulo ``sqlite3`` não abre transações
    sozinho; o início e o fim de cada uma ficam a cargo de ``transacao``. As
    linhas lidas podem ser acessadas pelo nome da coluna.

    Parâmetros:
        caminho: caminho do arquivo do banco de dados.

    Retorna:
        A conexão aberta; quem chama é responsável por fechá-la.

    Exceções:
        sqlite3.Error: se não for possível abrir o arquivo.

    Efeitos colaterais:
        Cria um arquivo de banco vazio se ele ainda não existir.
    """
    conexao = sqlite3.connect(
        caminho, timeout=TEMPO_ESPERA_BLOQUEIO_SEGUNDOS, isolation_level=None
    )
    conexao.row_factory = sqlite3.Row
    return conexao


def inicializar_banco(caminho: Path) -> None:
    """Cria o arquivo do banco e as tabelas, caso ainda não existam.

    Pode ser chamada a cada inicialização do chatbot: tabelas existentes e
    seus dados são preservados.

    Parâmetros:
        caminho: caminho do arquivo do banco de dados.

    Exceções:
        OSError: se a pasta do banco não puder ser criada.
        sqlite3.Error: se o banco não puder ser aberto ou alterado.

    Efeitos colaterais:
        Cria a pasta e o arquivo do banco, se necessário, e as tabelas
        ``sessoes``, ``mensagens_processadas`` e ``coletas``.
    """
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with closing(conectar(caminho)) as conexao:
        conexao.executescript(f"BEGIN;\n{ESQUEMA}\nCOMMIT;")


@contextmanager
def transacao(conexao: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Executa um bloco de operações como uma única transação de escrita.

    Usa ``BEGIN IMMEDIATE`` para reservar a escrita logo no início, o que
    serializa o processamento de mensagens que chegam ao mesmo tempo. Se o
    bloco terminar sem erros, tudo é confirmado com ``COMMIT``; se ocorrer
    qualquer exceção, tudo é desfeito com ``ROLLBACK`` e a exceção é repassada.

    Parâmetros:
        conexao: conexão aberta com ``conectar``.

    Retorna:
        Gerenciador de contexto que entrega a própria conexão ao bloco ``with``.

    Exceções:
        sqlite3.OperationalError: se o banco continuar bloqueado por outra
            escrita além do tempo de espera.

    Efeitos colaterais:
        Confirma ou desfaz no banco todas as alterações feitas dentro do bloco.
    """
    conexao.execute("BEGIN IMMEDIATE")
    try:
        yield conexao
        conexao.execute("COMMIT")
    except BaseException:
        if conexao.in_transaction:
            conexao.execute("ROLLBACK")
        raise


def registrar_mensagem_processada(
    conexao: sqlite3.Connection, id_mensagem: str, momento: datetime
) -> bool:
    """Registra o ID de uma mensagem para que ela não seja processada duas vezes.

    Deve rodar na mesma transação que aplica os efeitos da mensagem: se a
    transação for desfeita, o registro também é, e um reenvio do evento pela
    Meta poderá ser processado normalmente.

    Parâmetros:
        conexao: conexão com uma transação aberta.
        id_mensagem: ID da mensagem no WhatsApp (``wamid...``).
        momento: data e hora do processamento, com fuso horário.

    Retorna:
        ``True`` se o ID era novo; ``False`` se a mensagem já tinha sido
        processada (evento reenviado).

    Efeitos colaterais:
        Insere uma linha em ``mensagens_processadas`` quando o ID é novo.
    """
    cursor = conexao.execute(
        "INSERT INTO mensagens_processadas (id_mensagem, processada_em) VALUES (?, ?) "
        "ON CONFLICT (id_mensagem) DO NOTHING",
        (id_mensagem, _formatar_momento(momento)),
    )
    return cursor.rowcount == 1


def obter_sessao(conexao: sqlite3.Connection, remetente: str) -> Sessao | None:
    """Lê o estado da conversa de um remetente.

    Parâmetros:
        conexao: conexão aberta.
        remetente: chave do remetente (BSUID ou, na falta dele, telefone).

    Retorna:
        A sessão gravada, ou ``None`` se o remetente ainda não conversou com
        o chatbot.
    """
    linha = conexao.execute(
        "SELECT etapa, cpf, data_nascimento FROM sessoes WHERE remetente = ?",
        (remetente,),
    ).fetchone()
    if linha is None:
        return None
    data_nascimento = linha["data_nascimento"]
    return Sessao(
        etapa=Etapa(linha["etapa"]),
        cpf=linha["cpf"],
        data_nascimento=date.fromisoformat(data_nascimento) if data_nascimento else None,
    )


def salvar_sessao(
    conexao: sqlite3.Connection, remetente: str, sessao: Sessao, momento: datetime
) -> None:
    """Grava o estado da conversa de um remetente, criando-o ou substituindo-o.

    Parâmetros:
        conexao: conexão com uma transação aberta.
        remetente: chave do remetente (BSUID ou, na falta dele, telefone).
        sessao: novo estado da conversa.
        momento: data e hora da alteração, com fuso horário.

    Exceções:
        sqlite3.IntegrityError: se o estado violar as regras do esquema, como
            manter dados parciais em uma sessão concluída.

    Efeitos colaterais:
        Insere ou atualiza a linha do remetente na tabela ``sessoes``.
    """
    agora = _formatar_momento(momento)
    conexao.execute(
        """
        INSERT INTO sessoes (remetente, etapa, cpf, data_nascimento, criada_em, atualizada_em)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT (remetente) DO UPDATE SET
            etapa = excluded.etapa,
            cpf = excluded.cpf,
            data_nascimento = excluded.data_nascimento,
            atualizada_em = excluded.atualizada_em
        """,
        (
            remetente,
            sessao.etapa.value,
            sessao.cpf,
            sessao.data_nascimento.isoformat() if sessao.data_nascimento else None,
            agora,
            agora,
        ),
    )


def salvar_coleta(
    conexao: sqlite3.Connection,
    remetente: str,
    dados: DadosColetados,
    id_mensagem: str,
    momento: datetime,
) -> None:
    """Grava uma coleta concluída.

    Parâmetros:
        conexao: conexão com uma transação aberta, a mesma que marca a sessão
            como concluída.
        remetente: chave do remetente (BSUID ou, na falta dele, telefone).
        dados: CPF, data de nascimento e modelo já validados.
        id_mensagem: ID da mensagem que concluiu a coleta; é único na tabela,
            o que impede gravar a mesma coleta duas vezes.
        momento: data e hora da conclusão, com fuso horário.

    Exceções:
        sqlite3.IntegrityError: se já houver coleta para ``id_mensagem`` ou se
            os dados violarem as regras do esquema.

    Efeitos colaterais:
        Insere uma linha na tabela ``coletas``.
    """
    conexao.execute(
        """
        INSERT INTO coletas
            (remetente, cpf, data_nascimento, modelo_motocicleta, id_mensagem, concluida_em)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            remetente,
            dados.cpf,
            dados.data_nascimento.isoformat(),
            dados.modelo_motocicleta,
            id_mensagem,
            _formatar_momento(momento),
        ),
    )


def _formatar_momento(momento: datetime) -> str:
    """Converte data e hora para o texto ISO 8601 em UTC gravado no banco.

    Parâmetros:
        momento: data e hora com fuso horário.

    Retorna:
        Texto como ``"2026-11-19T15:00:00+00:00"``.

    Exceções:
        ValueError: se ``momento`` não tiver fuso horário.
    """
    if momento.tzinfo is None:
        raise ValueError("Informe a data e a hora com fuso horário.")
    return momento.astimezone(timezone.utc).isoformat(timespec="seconds")
