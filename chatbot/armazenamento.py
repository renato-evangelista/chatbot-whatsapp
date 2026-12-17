"""Persistência em SQLite: conversas, mensagens processadas, coletas, simulações e catálogo.

As funções de leitura e gravação recebem uma conexão aberta com
``conectar``. As de gravação não confirmam nada por conta própria: quem chama
as agrupa com ``transacao``, para que o registro da mensagem, o novo estado da
conversa e a coleta concluída sejam gravados juntos ou não sejam gravados.

A versão do esquema fica em ``PRAGMA user_version``. Bancos de versões
anteriores são migrados automaticamente por ``inicializar_banco``: coletas e
conversas encerradas são preservadas; conversas em andamento recomeçam pelo
pedido de autorização da consulta de crédito, que não existia antes.
"""

import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from chatbot.catalogo import ANO_MINIMO, ModeloMoto
from chatbot.conversa import ETAPAS_DA_MOTO, DadosColetados, Etapa, EscolhaMoto, Sessao
from chatbot.simulacao import ColetaParaSimular, ResultadoSimulacaoColeta, Situacao

TEMPO_ESPERA_BLOQUEIO_SEGUNDOS = 15.0
"""Quanto tempo uma escrita espera outra terminar antes de desistir."""

VERSAO_ESQUEMA = 3
"""Versão atual do esquema, gravada em ``PRAGMA user_version``."""

_DADOS_PARCIAIS = ("autorizado_em", "cpf", "data_nascimento", "cep", "celular", "moto")
"""Colunas da sessão que só existem durante a coleta."""

_PRESENTES_POR_ETAPA: dict[str, tuple[str, ...]] = {
    Etapa.AUTORIZACAO.value: (),
    Etapa.CPF.value: ("autorizado_em",),
    Etapa.DATA_NASCIMENTO.value: ("autorizado_em", "cpf"),
    Etapa.CEP.value: ("autorizado_em", "cpf", "data_nascimento"),
    Etapa.CELULAR.value: ("autorizado_em", "cpf", "data_nascimento", "cep"),
    Etapa.CONCLUIDA.value: (),
    Etapa.CANCELADA.value: (),
}
"""Dados parciais obrigatórios em cada etapa sem moto; os demais precisam estar vazios."""


def _regras_das_etapas() -> str:
    """Monta a restrição ``CHECK`` que liga cada etapa aos dados parciais permitidos.

    Retorna:
        A expressão SQL: antes do modelo, cada etapa tem exatamente os dados
        já coletados; na etapa do modelo, o celular e a moto são opcionais; nas
        etapas da moto, a moto é obrigatória; nas etapas finais, não há dados
        parciais.
    """
    regras = []
    for etapa, presentes in _PRESENTES_POR_ETAPA.items():
        condicoes = [f"{coluna} IS NOT NULL" for coluna in presentes]
        condicoes += [f"{coluna} IS NULL" for coluna in _DADOS_PARCIAIS if coluna not in presentes]
        regras.append(f"(etapa = '{etapa}' AND " + " AND ".join(condicoes) + ")")
    basicos = "autorizado_em IS NOT NULL AND cpf IS NOT NULL AND data_nascimento IS NOT NULL AND cep IS NOT NULL"
    regras.append(f"(etapa = '{Etapa.MODELO.value}' AND {basicos})")
    com_moto = ", ".join(f"'{etapa.value}'" for etapa in sorted(ETAPAS_DA_MOTO))
    regras.append(f"(etapa IN ({com_moto}) AND {basicos} AND moto IS NOT NULL)")
    return "\n        OR ".join(regras)


def _sql_tabela_sessoes(nome: str) -> str:
    """Monta o ``CREATE TABLE`` da tabela de sessões com o nome informado.

    O mesmo texto cria a tabela num banco novo e a tabela temporária da
    migração, para que as duas tenham exatamente as mesmas regras.

    Parâmetros:
        nome: nome da tabela.

    Retorna:
        O comando SQL.
    """
    etapas = ", ".join(f"'{etapa.value}'" for etapa in Etapa)
    return f"""
CREATE TABLE IF NOT EXISTS {nome} (
    remetente       TEXT PRIMARY KEY,
    etapa           TEXT NOT NULL CHECK (etapa IN ({etapas})),
    autorizado_em   TEXT,
    cpf             TEXT CHECK (cpf IS NULL OR (length(cpf) = 11 AND cpf NOT GLOB '*[^0-9]*')),
    data_nascimento TEXT CHECK (data_nascimento IS NULL OR date(data_nascimento) = data_nascimento),
    cep             TEXT CHECK (cep IS NULL OR (length(cep) = 8 AND cep NOT GLOB '*[^0-9]*')),
    celular         TEXT CHECK (celular IS NULL OR (length(celular) = 11 AND celular NOT GLOB '*[^0-9]*')),
    moto            TEXT CHECK (moto IS NULL OR json_valid(moto)),
    criada_em       TEXT NOT NULL,
    atualizada_em   TEXT NOT NULL,
    -- Dados parciais só existem durante a coleta; concluir ou cancelar os descarta.
    CHECK (
        {_regras_das_etapas()}
    )
)"""


COLUNAS_NOVAS_COLETAS = (
    ("telefone", "TEXT"),
    ("marca", "TEXT"),
    ("codigo_marca_fipe", "TEXT"),
    ("modelo_fipe", "TEXT"),
    ("codigo_modelo_fipe", "TEXT"),
    (
        "ano_modelo",
        f"INTEGER CHECK (ano_modelo IS NULL OR ano_modelo BETWEEN {ANO_MINIMO} AND 2100)",
    ),
    ("zero_km", "INTEGER CHECK (zero_km IS NULL OR zero_km IN (0, 1))"),
    ("precisa_revisao", "INTEGER NOT NULL DEFAULT 0 CHECK (precisa_revisao IN (0, 1))"),
    ("autorizado_em", "TEXT"),
    ("cep", "TEXT CHECK (cep IS NULL OR (length(cep) = 8 AND cep NOT GLOB '*[^0-9]*'))"),
    (
        "celular",
        "TEXT CHECK (celular IS NULL OR (length(celular) = 11 AND celular NOT GLOB '*[^0-9]*'))",
    ),
    (
        "valor_moto_centavos",
        "INTEGER CHECK (valor_moto_centavos IS NULL OR valor_moto_centavos > 0)",
    ),
    (
        "valor_entrada_centavos",
        "INTEGER CHECK (valor_entrada_centavos IS NULL OR valor_entrada_centavos >= 0)",
    ),
)
"""Colunas acrescentadas à tabela ``coletas`` depois da primeira versão, na
ordem em que ficam no banco."""

_SITUACOES = ", ".join(f"'{situacao.value}'" for situacao in Situacao)

ESQUEMA = (
    _sql_tabela_sessoes("sessoes"),
    """
CREATE TABLE IF NOT EXISTS mensagens_processadas (
    id_mensagem   TEXT PRIMARY KEY,
    processada_em TEXT NOT NULL
)""",
    """
CREATE TABLE IF NOT EXISTS coletas (
    id                 INTEGER PRIMARY KEY,
    remetente          TEXT NOT NULL,
    cpf                TEXT NOT NULL CHECK (length(cpf) = 11 AND cpf NOT GLOB '*[^0-9]*'),
    data_nascimento    TEXT NOT NULL CHECK (date(data_nascimento) = data_nascimento),
    modelo_motocicleta TEXT NOT NULL CHECK (length(trim(modelo_motocicleta)) > 0),
    id_mensagem        TEXT NOT NULL UNIQUE,
    concluida_em       TEXT NOT NULL,
"""
    + ",\n".join(f"    {nome} {definicao}" for nome, definicao in COLUNAS_NOVAS_COLETAS)
    + "\n)",
    """
CREATE TABLE IF NOT EXISTS catalogo_motos (
    codigo_marca  TEXT NOT NULL,
    marca         TEXT NOT NULL CHECK (length(trim(marca)) > 0),
    codigo_modelo TEXT NOT NULL,
    modelo        TEXT NOT NULL CHECK (length(trim(modelo)) > 0),
    atualizado_em TEXT NOT NULL,
    PRIMARY KEY (codigo_marca, codigo_modelo)
)""",
    f"""
CREATE TABLE IF NOT EXISTS simulacoes (
    id_coleta               INTEGER PRIMARY KEY REFERENCES coletas (id),
    situacao                TEXT NOT NULL CHECK (situacao IN ({_SITUACOES})),
    detalhe                 TEXT,
    codigo_farol            INTEGER,
    descricao_farol         TEXT,
    descricao_pre_aprovacao TEXT,
    codigo_veiculo          TEXT,
    descricao_veiculo       TEXT,
    valor_venda_centavos    INTEGER,
    identificador_simulacao TEXT,
    opcoes                  TEXT CHECK (opcoes IS NULL OR json_valid(opcoes)),
    tentativas              INTEGER NOT NULL DEFAULT 1 CHECK (tentativas >= 1),
    mensagem_enviada_em     TEXT,
    atualizada_em           TEXT NOT NULL
)""",
)
"""Comandos que criam as tabelas da versão atual. As restrições ``CHECK``
reforçam no próprio SQLite as regras de validação e o descarte dos dados
parciais."""


class ErroVersaoBanco(Exception):
    """O banco foi criado por uma versão mais nova do chatbot."""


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
    """Cria o arquivo do banco e as tabelas e migra bancos de versões anteriores.

    Pode ser chamada a cada inicialização do chatbot: tabelas existentes e
    seus dados são preservados. Um banco já na versão atual não é alterado.
    Nos demais casos, a verificação da versão e a migração rodam numa única
    transação, então dois processos iniciando ao mesmo tempo não migram o
    banco duas vezes.

    Parâmetros:
        caminho: caminho do arquivo do banco de dados.

    Exceções:
        OSError: se a pasta do banco não puder ser criada.
        ErroVersaoBanco: se o banco for de uma versão mais nova do chatbot.
        sqlite3.Error: se o banco não puder ser aberto ou alterado.

    Efeitos colaterais:
        Cria a pasta e o arquivo do banco, se necessário, as tabelas
        ``sessoes``, ``mensagens_processadas``, ``coletas``,
        ``catalogo_motos`` e ``simulacoes`` e, em bancos de versões
        anteriores, migra as sessões e acrescenta as novas colunas às coletas.
    """
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with closing(conectar(caminho)) as conexao:
        if _versao(conexao) == VERSAO_ESQUEMA:
            return
        with transacao(conexao):
            versao = _versao(conexao)
            if versao > VERSAO_ESQUEMA:
                raise ErroVersaoBanco(
                    f"O banco está na versão {versao} do esquema, mais nova que a "
                    f"versão {VERSAO_ESQUEMA} deste chatbot. Atualize o chatbot."
                )
            if versao < VERSAO_ESQUEMA and _tabela_existe(conexao, "sessoes"):
                _migrar_versao_anterior(conexao)
            for comando in ESQUEMA:
                conexao.execute(comando)
            conexao.execute(f"PRAGMA user_version = {VERSAO_ESQUEMA}")


def _versao(conexao: sqlite3.Connection) -> int:
    """Lê a versão do esquema gravada no banco.

    Parâmetros:
        conexao: conexão aberta.

    Retorna:
        O valor de ``PRAGMA user_version`` (0 em bancos novos ou da primeira
        versão do chatbot).
    """
    return int(conexao.execute("PRAGMA user_version").fetchone()[0])


def _migrar_versao_anterior(conexao: sqlite3.Connection) -> None:
    """Migra um banco de uma versão anterior do esquema (0, 1 ou 2).

    O SQLite não altera restrições ``CHECK`` de uma tabela existente; por isso
    a tabela de sessões é recriada com as regras atuais. Conversas encerradas
    (concluídas ou canceladas) são mantidas; conversas em andamento recomeçam
    pelo pedido de autorização, sem os dados parciais, porque a autorização
    da consulta de crédito não existia nas versões anteriores.

    As coletas ganham as colunas novas. As que não têm o modelo identificado
    ficam com ``precisa_revisao = 1``, e nenhuma coleta antiga tem a data da
    autorização: por isso nenhuma delas vai para a simulação automática.

    Parâmetros:
        conexao: conexão com uma transação aberta.

    Efeitos colaterais:
        Recria a tabela ``sessoes`` e altera a tabela ``coletas``.
    """
    conexao.execute(_sql_tabela_sessoes("sessoes_migracao"))
    conexao.execute(
        "INSERT INTO sessoes_migracao (remetente, etapa, criada_em, atualizada_em) "
        "SELECT remetente, "
        "CASE WHEN etapa IN ('concluida', 'cancelada') THEN etapa ELSE 'autorizacao' END, "
        "criada_em, atualizada_em FROM sessoes"
    )
    conexao.execute("DROP TABLE sessoes")
    conexao.execute("ALTER TABLE sessoes_migracao RENAME TO sessoes")
    if _tabela_existe(conexao, "coletas"):
        existentes = {linha["name"] for linha in conexao.execute("PRAGMA table_info(coletas)")}
        for nome, definicao in COLUNAS_NOVAS_COLETAS:
            if nome not in existentes:
                conexao.execute(f"ALTER TABLE coletas ADD COLUMN {nome} {definicao}")
        conexao.execute("UPDATE coletas SET precisa_revisao = 1 WHERE marca IS NULL")


def _tabela_existe(conexao: sqlite3.Connection, nome: str) -> bool:
    """Indica se uma tabela existe no banco.

    Parâmetros:
        conexao: conexão aberta.
        nome: nome da tabela.

    Retorna:
        ``True`` se a tabela existir.
    """
    linha = conexao.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (nome,)
    ).fetchone()
    return linha is not None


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
        "SELECT etapa, autorizado_em, cpf, data_nascimento, cep, celular, moto "
        "FROM sessoes WHERE remetente = ?",
        (remetente,),
    ).fetchone()
    if linha is None:
        return None
    data_nascimento = linha["data_nascimento"]
    autorizado_em = linha["autorizado_em"]
    return Sessao(
        etapa=Etapa(linha["etapa"]),
        cpf=linha["cpf"],
        data_nascimento=date.fromisoformat(data_nascimento) if data_nascimento else None,
        moto=_moto_de_json(linha["moto"]),
        autorizado_em=datetime.fromisoformat(autorizado_em) if autorizado_em else None,
        cep=linha["cep"],
        celular=linha["celular"],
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
        INSERT INTO sessoes (
            remetente, etapa, autorizado_em, cpf, data_nascimento, cep, celular, moto,
            criada_em, atualizada_em
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (remetente) DO UPDATE SET
            etapa = excluded.etapa,
            autorizado_em = excluded.autorizado_em,
            cpf = excluded.cpf,
            data_nascimento = excluded.data_nascimento,
            cep = excluded.cep,
            celular = excluded.celular,
            moto = excluded.moto,
            atualizada_em = excluded.atualizada_em
        """,
        (
            remetente,
            sessao.etapa.value,
            _formatar_momento(sessao.autorizado_em) if sessao.autorizado_em else None,
            sessao.cpf,
            sessao.data_nascimento.isoformat() if sessao.data_nascimento else None,
            sessao.cep,
            sessao.celular,
            _moto_para_json(sessao.moto),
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
    telefone: str | None = None,
) -> None:
    """Grava uma coleta concluída.

    Parâmetros:
        conexao: conexão com uma transação aberta, a mesma que marca a sessão
            como concluída.
        remetente: chave do remetente (BSUID ou, na falta dele, telefone).
        dados: CPF, data de nascimento, CEP, autorização e dados da moto já
            validados.
        id_mensagem: ID da mensagem que concluiu a coleta; é único na tabela,
            o que impede gravar a mesma coleta duas vezes.
        momento: data e hora da conclusão, com fuso horário.
        telefone: telefone do WhatsApp da pessoa, quando a Meta o informou.

    Exceções:
        sqlite3.IntegrityError: se já houver coleta para ``id_mensagem`` ou se
            os dados violarem as regras do esquema.

    Efeitos colaterais:
        Insere uma linha na tabela ``coletas``.
    """
    conexao.execute(
        """
        INSERT INTO coletas (
            remetente, cpf, data_nascimento, modelo_motocicleta, id_mensagem, concluida_em,
            telefone, marca, codigo_marca_fipe, modelo_fipe, codigo_modelo_fipe,
            ano_modelo, zero_km, precisa_revisao, autorizado_em, cep, celular,
            valor_moto_centavos, valor_entrada_centavos
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            remetente,
            dados.cpf,
            dados.data_nascimento.isoformat(),
            dados.modelo_motocicleta,
            id_mensagem,
            _formatar_momento(momento),
            telefone,
            dados.marca,
            dados.codigo_marca,
            dados.modelo,
            dados.codigo_modelo,
            dados.ano_modelo,
            None if dados.zero_km is None else int(dados.zero_km),
            int(dados.revisao),
            _formatar_momento(dados.autorizado_em) if dados.autorizado_em else None,
            dados.cep,
            dados.celular,
            dados.valor_centavos,
            dados.entrada_centavos,
        ),
    )


def listar_coletas_para_simular(
    conexao: sqlite3.Connection, maximo_tentativas: int
) -> list[ColetaParaSimular]:
    """Lista as coletas prontas para a simulação automática.

    Entram as coletas com autorização da consulta de crédito, com o modelo
    identificado (``precisa_revisao = 0``) e com todos os dados da moto, que
    ainda não foram simuladas ou cuja simulação falhou por erro temporário
    menos de ``maximo_tentativas`` vezes.

    Parâmetros:
        conexao: conexão aberta.
        maximo_tentativas: quantas vezes, no máximo, uma coleta com erro é
            tentada de novo.

    Retorna:
        As coletas, da mais antiga para a mais nova.
    """
    linhas = conexao.execute(
        """
        SELECT c.*, coalesce(s.tentativas, 0) AS tentativas_anteriores
        FROM coletas AS c
        LEFT JOIN simulacoes AS s ON s.id_coleta = c.id
        WHERE c.autorizado_em IS NOT NULL
            AND c.precisa_revisao = 0
            AND c.marca IS NOT NULL AND c.modelo_fipe IS NOT NULL
            AND c.ano_modelo IS NOT NULL AND c.zero_km IS NOT NULL AND c.cep IS NOT NULL
            AND c.valor_entrada_centavos IS NOT NULL
            AND (s.id_coleta IS NULL OR (s.situacao = 'erro' AND s.tentativas < ?))
        ORDER BY c.id
        """,
        (maximo_tentativas,),
    ).fetchall()
    return [
        ColetaParaSimular(
            id=linha["id"],
            remetente=linha["remetente"],
            telefone=linha["telefone"],
            celular=linha["celular"],
            cpf=linha["cpf"],
            data_nascimento=date.fromisoformat(linha["data_nascimento"]),
            cep=linha["cep"],
            marca=linha["marca"],
            modelo=linha["modelo_fipe"],
            ano_modelo=linha["ano_modelo"],
            zero_km=bool(linha["zero_km"]),
            valor_centavos=linha["valor_moto_centavos"],
            entrada_centavos=linha["valor_entrada_centavos"],
            concluida_em=datetime.fromisoformat(linha["concluida_em"]),
            tentativas_anteriores=linha["tentativas_anteriores"],
        )
        for linha in linhas
    ]


def salvar_simulacao(
    conexao: sqlite3.Connection,
    id_coleta: int,
    resultado: ResultadoSimulacaoColeta,
    momento: datetime,
) -> None:
    """Grava o resultado da simulação de uma coleta, criando ou substituindo o anterior.

    Parâmetros:
        conexao: conexão com uma transação aberta.
        id_coleta: coleta simulada.
        resultado: situação e dados devolvidos pelo banco.
        momento: data e hora do processamento, com fuso horário.

    Efeitos colaterais:
        Insere ou atualiza a linha da coleta na tabela ``simulacoes`` e soma
        uma tentativa.
    """
    opcoes = None
    if resultado.opcoes:
        opcoes = json.dumps(
            [
                {
                    "prazo": opcao.prazo,
                    "parcela_centavos": opcao.parcela_centavos,
                    "entrada_centavos": opcao.entrada_centavos,
                    "juros_mes": opcao.juros_mes,
                    "cet_mes": opcao.cet_mes,
                }
                for opcao in resultado.opcoes
            ],
            separators=(",", ":"),
        )
    conexao.execute(
        """
        INSERT INTO simulacoes (
            id_coleta, situacao, detalhe, codigo_farol, descricao_farol,
            descricao_pre_aprovacao, codigo_veiculo, descricao_veiculo, valor_venda_centavos,
            identificador_simulacao, opcoes, tentativas, atualizada_em
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
        ON CONFLICT (id_coleta) DO UPDATE SET
            situacao = excluded.situacao,
            detalhe = excluded.detalhe,
            codigo_farol = excluded.codigo_farol,
            descricao_farol = excluded.descricao_farol,
            descricao_pre_aprovacao = excluded.descricao_pre_aprovacao,
            codigo_veiculo = excluded.codigo_veiculo,
            descricao_veiculo = excluded.descricao_veiculo,
            valor_venda_centavos = excluded.valor_venda_centavos,
            identificador_simulacao = excluded.identificador_simulacao,
            opcoes = excluded.opcoes,
            tentativas = simulacoes.tentativas + 1,
            atualizada_em = excluded.atualizada_em
        """,
        (
            id_coleta,
            resultado.situacao.value,
            resultado.detalhe,
            resultado.codigo_farol,
            resultado.descricao_farol,
            resultado.descricao_pre_aprovacao,
            resultado.codigo_veiculo,
            resultado.descricao_veiculo,
            resultado.valor_venda_centavos,
            resultado.identificador_simulacao,
            opcoes,
            _formatar_momento(momento),
        ),
    )


def marcar_mensagem_enviada(conexao: sqlite3.Connection, id_coleta: int, momento: datetime) -> None:
    """Registra que o resultado da simulação foi enviado ao cliente.

    Parâmetros:
        conexao: conexão com uma transação aberta.
        id_coleta: coleta cuja simulação foi comunicada.
        momento: data e hora do envio, com fuso horário.

    Efeitos colaterais:
        Atualiza a coluna ``mensagem_enviada_em`` da simulação.
    """
    conexao.execute(
        "UPDATE simulacoes SET mensagem_enviada_em = ? WHERE id_coleta = ?",
        (_formatar_momento(momento), id_coleta),
    )


def salvar_catalogo(
    conexao: sqlite3.Connection, modelos: Iterable[ModeloMoto], momento: datetime
) -> int:
    """Substitui, marca por marca, os modelos do catálogo.

    Cada marca presente em ``modelos`` tem seus modelos antigos apagados e os
    novos gravados; marcas ausentes (por exemplo, por falha ao consultá-las)
    continuam como estavam.

    Parâmetros:
        conexao: conexão com uma transação aberta, para que o chatbot nunca
            veja o catálogo pela metade.
        modelos: modelos a gravar.
        momento: data e hora da atualização, com fuso horário.

    Retorna:
        Quantos modelos foram gravados.

    Efeitos colaterais:
        Apaga e insere linhas na tabela ``catalogo_motos``.
    """
    agora = _formatar_momento(momento)
    por_marca: dict[str, list[ModeloMoto]] = {}
    for modelo in modelos:
        por_marca.setdefault(modelo.codigo_marca, []).append(modelo)
    for codigo_marca, lista in por_marca.items():
        conexao.execute("DELETE FROM catalogo_motos WHERE codigo_marca = ?", (codigo_marca,))
        conexao.executemany(
            """
            INSERT INTO catalogo_motos (codigo_marca, marca, codigo_modelo, modelo, atualizado_em)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (codigo_marca, codigo_modelo) DO UPDATE SET
                marca = excluded.marca,
                modelo = excluded.modelo,
                atualizado_em = excluded.atualizado_em
            """,
            [(m.codigo_marca, m.marca, m.codigo_modelo, m.modelo, agora) for m in lista],
        )
    return sum(len(lista) for lista in por_marca.values())


def carregar_catalogo(conexao: sqlite3.Connection) -> list[ModeloMoto]:
    """Lê todos os modelos do catálogo.

    Parâmetros:
        conexao: conexão aberta.

    Retorna:
        Os modelos gravados, em ordem dos códigos (como texto) de marca e
        modelo.
    """
    linhas = conexao.execute(
        "SELECT codigo_marca, marca, codigo_modelo, modelo FROM catalogo_motos "
        "ORDER BY codigo_marca, codigo_modelo"
    )
    return [
        ModeloMoto(linha["codigo_marca"], linha["marca"], linha["codigo_modelo"], linha["modelo"])
        for linha in linhas
    ]


def assinatura_catalogo(conexao: sqlite3.Connection) -> tuple[int, str | None]:
    """Resume o estado do catálogo para saber se ele mudou desde a última leitura.

    Parâmetros:
        conexao: conexão aberta.

    Retorna:
        A quantidade de modelos e a data da última atualização.
    """
    linha = conexao.execute("SELECT count(*), max(atualizado_em) FROM catalogo_motos").fetchone()
    return int(linha[0]), linha[1]


def _moto_para_json(moto: EscolhaMoto | None) -> str | None:
    """Converte a escolha da moto em andamento para o texto JSON gravado na sessão.

    Parâmetros:
        moto: escolha em andamento, ou ``None``.

    Retorna:
        O JSON, ou ``None`` se não houver escolha em andamento.
    """
    if moto is None:
        return None
    modelo = None
    if moto.modelo is not None:
        modelo = {
            "codigo_marca": moto.modelo.codigo_marca,
            "marca": moto.modelo.marca,
            "codigo_modelo": moto.modelo.codigo_modelo,
            "modelo": moto.modelo.modelo,
        }
    dados = {
        "texto": moto.texto,
        "tentativas": moto.tentativas,
        "codigo_marca": moto.codigo_marca,
        "familia": moto.familia,
        "modelo": modelo,
        "revisao": moto.revisao,
        "zero_km": moto.zero_km,
        "ano": moto.ano,
        "valor_centavos": moto.valor_centavos,
        "valor_desconhecido": moto.valor_desconhecido,
        "entrada_centavos": moto.entrada_centavos,
    }
    return json.dumps(dados, ensure_ascii=False, separators=(",", ":"))


def _moto_de_json(texto: str | None) -> EscolhaMoto | None:
    """Reconstrói a escolha da moto a partir do JSON gravado na sessão.

    Parâmetros:
        texto: JSON gravado, ou ``None``.

    Retorna:
        A escolha em andamento, ou ``None``.
    """
    if texto is None:
        return None
    dados: dict[str, Any] = json.loads(texto)
    modelo = dados.get("modelo")
    return EscolhaMoto(
        texto=dados.get("texto") or "",
        tentativas=int(dados.get("tentativas") or 0),
        codigo_marca=dados.get("codigo_marca"),
        familia=dados.get("familia"),
        modelo=ModeloMoto(**modelo) if isinstance(modelo, dict) else None,
        revisao=bool(dados.get("revisao")),
        zero_km=dados.get("zero_km"),
        ano=dados.get("ano"),
        valor_centavos=dados.get("valor_centavos"),
        valor_desconhecido=bool(dados.get("valor_desconhecido")),
        entrada_centavos=dados.get("entrada_centavos"),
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
