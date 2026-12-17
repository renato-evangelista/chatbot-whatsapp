"""Testes da persistência em SQLite."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from chatbot.armazenamento import (
    VERSAO_ESQUEMA,
    ErroVersaoBanco,
    assinatura_catalogo,
    carregar_catalogo,
    conectar,
    inicializar_banco,
    listar_coletas_para_simular,
    marcar_mensagem_enviada,
    obter_sessao,
    registrar_mensagem_processada,
    salvar_catalogo,
    salvar_coleta,
    salvar_sessao,
    salvar_simulacao,
    transacao,
)
from chatbot.catalogo import ModeloMoto
from chatbot.conversa import DadosColetados, EscolhaMoto, Etapa, Sessao
from chatbot.pan import OpcaoFinanciamento
from chatbot.simulacao import ResultadoSimulacaoColeta, Situacao
from tests.apoio import (
    BSUID_FICTICIO,
    CPF_COM_ZEROS_DIGITOS,
    MODELO_FICTICIO,
    MOMENTO_FIXO,
    TELEFONE_FICTICIO,
    falhar_ao_gravar,
)

DADOS_FICTICIOS = DadosColetados(CPF_COM_ZEROS_DIGITOS, date(1990, 3, 7), MODELO_FICTICIO)
DADOS_BASICOS = {
    "cpf": CPF_COM_ZEROS_DIGITOS,
    "data_nascimento": date(1990, 3, 7),
    "autorizado_em": MOMENTO_FIXO,
    "cep": "01310100",
}
"""Dados parciais que toda sessão tem a partir da etapa do modelo."""
TITAN = ModeloMoto("80", "HONDA", "11667", "CG 160 TITAN")
MOTO_EM_ANDAMENTO = EscolhaMoto(
    texto="cg 160",
    tentativas=1,
    codigo_marca="80",
    familia="80:cg 160",
    modelo=TITAN,
    revisao=False,
    zero_km=True,
    ano=2027,
)

ESQUEMA_VERSAO_1 = """
CREATE TABLE sessoes (
    remetente       TEXT PRIMARY KEY,
    etapa           TEXT NOT NULL
                    CHECK (etapa IN ('cpf', 'data_nascimento', 'modelo', 'concluida', 'cancelada')),
    cpf             TEXT CHECK (cpf IS NULL OR (length(cpf) = 11 AND cpf NOT GLOB '*[^0-9]*')),
    data_nascimento TEXT CHECK (data_nascimento IS NULL OR date(data_nascimento) = data_nascimento),
    criada_em       TEXT NOT NULL,
    atualizada_em   TEXT NOT NULL,
    CHECK (
        (etapa = 'cpf' AND cpf IS NULL AND data_nascimento IS NULL)
        OR (etapa = 'data_nascimento' AND cpf IS NOT NULL AND data_nascimento IS NULL)
        OR (etapa = 'modelo' AND cpf IS NOT NULL AND data_nascimento IS NOT NULL)
        OR (etapa IN ('concluida', 'cancelada') AND cpf IS NULL AND data_nascimento IS NULL)
    )
);
CREATE TABLE mensagens_processadas (
    id_mensagem   TEXT PRIMARY KEY,
    processada_em TEXT NOT NULL
);
CREATE TABLE coletas (
    id                 INTEGER PRIMARY KEY,
    remetente          TEXT NOT NULL,
    cpf                TEXT NOT NULL CHECK (length(cpf) = 11 AND cpf NOT GLOB '*[^0-9]*'),
    data_nascimento    TEXT NOT NULL CHECK (date(data_nascimento) = data_nascimento),
    modelo_motocicleta TEXT NOT NULL CHECK (length(trim(modelo_motocicleta)) > 0),
    id_mensagem        TEXT NOT NULL UNIQUE,
    concluida_em       TEXT NOT NULL
);
"""
"""Esquema criado pela primeira versão do chatbot, sem ``PRAGMA user_version``."""


@pytest.fixture
def conexao(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    """Banco novo, com as tabelas criadas, em uma pasta temporária.

    Parâmetros:
        tmp_path: pasta temporária exclusiva do teste.

    Retorna:
        Gerador que entrega a conexão aberta e a fecha ao fim do teste.

    Efeitos colaterais:
        Cria o arquivo do banco na pasta temporária.
    """
    caminho = tmp_path / "banco.sqlite3"
    inicializar_banco(caminho)
    with closing(conectar(caminho)) as aberta:
        yield aberta


def test_inicializacao_cria_pasta_e_tabelas_e_preserva_dados(tmp_path: Path) -> None:
    """A inicialização cria o que falta e pode ser repetida sem perder dados.

    Parâmetros:
        tmp_path: pasta temporária exclusiva do teste.
    """
    caminho = tmp_path / "nova" / "pasta" / "banco.sqlite3"
    inicializar_banco(caminho)
    with closing(conectar(caminho)) as conexao, transacao(conexao):
        salvar_sessao(conexao, BSUID_FICTICIO, Sessao(Etapa.AUTORIZACAO), MOMENTO_FIXO)

    inicializar_banco(caminho)
    with closing(conectar(caminho)) as conexao:
        tabelas = {
            linha["name"]
            for linha in conexao.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert {"sessoes", "mensagens_processadas", "coletas", "catalogo_motos", "simulacoes"} <= tabelas
        assert obter_sessao(conexao, BSUID_FICTICIO) == Sessao(Etapa.AUTORIZACAO)
        assert conexao.execute("PRAGMA user_version").fetchone()[0] == VERSAO_ESQUEMA


def test_migracao_da_primeira_versao_preserva_os_dados(tmp_path: Path) -> None:
    """Um banco da primeira versão ganha as novas etapas e colunas sem perder coletas.

    A conversa em andamento recomeça pelo pedido de autorização, que não existia.

    Parâmetros:
        tmp_path: pasta temporária exclusiva do teste.
    """
    caminho = tmp_path / "antigo.sqlite3"
    with closing(sqlite3.connect(caminho)) as antigo:
        antigo.executescript(ESQUEMA_VERSAO_1)
        antigo.execute(
            "INSERT INTO sessoes VALUES (?, 'modelo', ?, '1990-03-07', ?, ?)",
            (BSUID_FICTICIO, CPF_COM_ZEROS_DIGITOS, "2026-11-19T15:00:00+00:00", "2026-11-19T15:00:00+00:00"),
        )
        antigo.execute(
            "INSERT INTO coletas (remetente, cpf, data_nascimento, modelo_motocicleta, id_mensagem,"
            " concluida_em) VALUES (?, ?, '1990-03-07', ?, 'wamid.ANTIGA', ?)",
            ("BR.0000000000000000099", CPF_COM_ZEROS_DIGITOS, MODELO_FICTICIO, "2026-11-19T15:00:00+00:00"),
        )
        antigo.execute("INSERT INTO mensagens_processadas VALUES ('wamid.ANTIGA', '2026-11-19T15:00:00+00:00')")
        antigo.commit()

    inicializar_banco(caminho)
    inicializar_banco(caminho)

    with closing(conectar(caminho)) as conexao:
        assert conexao.execute("PRAGMA user_version").fetchone()[0] == VERSAO_ESQUEMA
        assert obter_sessao(conexao, BSUID_FICTICIO) == Sessao(Etapa.AUTORIZACAO)
        coleta = dict(conexao.execute("SELECT * FROM coletas").fetchone())
        assert (coleta["modelo_motocicleta"], coleta["precisa_revisao"]) == (MODELO_FICTICIO, 1)
        assert (coleta["marca"], coleta["modelo_fipe"], coleta["ano_modelo"], coleta["telefone"]) == (
            None,
            None,
            None,
            None,
        )
        with transacao(conexao):
            assert not registrar_mensagem_processada(conexao, "wamid.ANTIGA", MOMENTO_FIXO)
            sessao = Sessao(Etapa.VERSAO, moto=MOTO_EM_ANDAMENTO, **DADOS_BASICOS)
            salvar_sessao(conexao, BSUID_FICTICIO, sessao, MOMENTO_FIXO)
        assert obter_sessao(conexao, BSUID_FICTICIO) == sessao
        assert listar_coletas_para_simular(conexao, 3) == []


def test_banco_de_versao_mais_nova_e_recusado(tmp_path: Path) -> None:
    """O chatbot não mexe em um banco criado por uma versão mais nova dele mesmo.

    Parâmetros:
        tmp_path: pasta temporária exclusiva do teste.
    """
    caminho = tmp_path / "futuro.sqlite3"
    with closing(sqlite3.connect(caminho)) as futuro:
        futuro.execute(f"PRAGMA user_version = {VERSAO_ESQUEMA + 1}")
    with pytest.raises(ErroVersaoBanco):
        inicializar_banco(caminho)


def test_mensagem_ja_processada_e_detectada(conexao: sqlite3.Connection) -> None:
    """O segundo registro do mesmo ID indica reenvio.

    Parâmetros:
        conexao: conexão com um banco novo.
    """
    with transacao(conexao):
        assert registrar_mensagem_processada(conexao, "wamid.UM", MOMENTO_FIXO) is True
    with transacao(conexao):
        assert registrar_mensagem_processada(conexao, "wamid.UM", MOMENTO_FIXO) is False
        assert registrar_mensagem_processada(conexao, "wamid.DOIS", MOMENTO_FIXO) is True


def test_sessao_e_gravada_e_lida_de_volta(conexao: sqlite3.Connection) -> None:
    """Etapa e dados parciais voltam iguais do banco.

    Parâmetros:
        conexao: conexão com um banco novo.
    """
    sessao = Sessao(Etapa.MODELO, celular="11900000001", **DADOS_BASICOS)
    with transacao(conexao):
        salvar_sessao(conexao, BSUID_FICTICIO, sessao, MOMENTO_FIXO)
    assert obter_sessao(conexao, BSUID_FICTICIO) == sessao
    assert obter_sessao(conexao, "BR.0000000000000000099") is None


def test_moto_em_andamento_e_gravada_e_lida_de_volta(conexao: sqlite3.Connection) -> None:
    """Texto, tentativas, filtros, modelo escolhido, condição e ano sobrevivem ao JSON da sessão.

    Parâmetros:
        conexao: conexão com um banco novo.
    """
    sessao = Sessao(Etapa.CONFIRMACAO, moto=MOTO_EM_ANDAMENTO, **DADOS_BASICOS)
    revisao = Sessao(
        Etapa.ENTRADA,
        moto=EscolhaMoto(
            texto="moto do meu tio", tentativas=2, revisao=True, zero_km=False, valor_desconhecido=True
        ),
        **DADOS_BASICOS,
    )
    with transacao(conexao):
        salvar_sessao(conexao, BSUID_FICTICIO, sessao, MOMENTO_FIXO)
        salvar_sessao(conexao, "BR.0000000000000000002", revisao, MOMENTO_FIXO)
    assert obter_sessao(conexao, BSUID_FICTICIO) == sessao
    assert obter_sessao(conexao, "BR.0000000000000000002") == revisao


def test_coleta_guarda_os_dados_da_moto_e_o_telefone(conexao: sqlite3.Connection) -> None:
    """Marca, modelo e códigos da FIPE, ano, condição, revisão e telefone vão para colunas próprias.

    Parâmetros:
        conexao: conexão com um banco novo.
    """
    dados = DadosColetados(
        CPF_COM_ZEROS_DIGITOS,
        date(1990, 3, 7),
        "160",
        marca="HONDA",
        codigo_marca="80",
        modelo="CG 160 TITAN",
        codigo_modelo="11667",
        ano_modelo=2027,
        zero_km=True,
    )
    with transacao(conexao):
        salvar_coleta(conexao, BSUID_FICTICIO, dados, "wamid.MOTO", MOMENTO_FIXO, telefone=TELEFONE_FICTICIO)
        salvar_coleta(conexao, BSUID_FICTICIO, DADOS_FICTICIOS, "wamid.SEMMOTO", MOMENTO_FIXO)
    linhas = [dict(linha) for linha in conexao.execute("SELECT * FROM coletas ORDER BY id")]
    colunas = ("telefone", "marca", "codigo_marca_fipe", "modelo_fipe", "codigo_modelo_fipe",
               "ano_modelo", "zero_km", "precisa_revisao")
    assert [tuple(linha[coluna] for coluna in colunas) for linha in linhas] == [
        (TELEFONE_FICTICIO, "HONDA", "80", "CG 160 TITAN", "11667", 2027, 1, 0),
        (None, None, None, None, None, None, None, 0),
    ]


def test_catalogo_e_substituido_marca_por_marca(conexao: sqlite3.Connection) -> None:
    """Cada marca gravada troca seus modelos; as outras marcas continuam como estavam.

    Parâmetros:
        conexao: conexão com um banco novo.
    """
    assert assinatura_catalogo(conexao) == (0, None)
    honda_antiga = [TITAN, ModeloMoto("80", "HONDA", "7525", "CG 160 START")]
    yamaha = [ModeloMoto("101", "YAMAHA", "9011", "FZ25 250 FAZER FLEX")]
    with transacao(conexao):
        assert salvar_catalogo(conexao, honda_antiga + yamaha, MOMENTO_FIXO) == 3
    primeira = assinatura_catalogo(conexao)

    honda_nova = [ModeloMoto("80", "HONDA", "11667", "CG 160 TITAN (nome novo)")]
    with transacao(conexao):
        assert salvar_catalogo(conexao, honda_nova, MOMENTO_FIXO + timedelta(days=30)) == 1
    assert set(carregar_catalogo(conexao)) == set(honda_nova + yamaha)
    assert assinatura_catalogo(conexao) != primeira


def test_cpf_e_gravado_como_texto_com_zeros_a_esquerda(conexao: sqlite3.Connection) -> None:
    """O CPF fica com 11 caracteres e tipo TEXT, sem perder os zeros iniciais.

    Parâmetros:
        conexao: conexão com um banco novo.
    """
    with transacao(conexao):
        salvar_coleta(conexao, BSUID_FICTICIO, DADOS_FICTICIOS, "wamid.COLETA", MOMENTO_FIXO)
    linha = conexao.execute("SELECT cpf, typeof(cpf) AS tipo, data_nascimento FROM coletas").fetchone()
    assert (linha["cpf"], linha["tipo"], linha["data_nascimento"]) == (
        "00000000191",
        "text",
        "1990-03-07",
    )


def test_mesma_mensagem_nao_gera_duas_coletas(conexao: sqlite3.Connection) -> None:
    """O ID da mensagem é único na tabela de coletas, uma segunda barreira contra duplicidade.

    Parâmetros:
        conexao: conexão com um banco novo.
    """
    with transacao(conexao):
        salvar_coleta(conexao, BSUID_FICTICIO, DADOS_FICTICIOS, "wamid.UNICA", MOMENTO_FIXO)
    with pytest.raises(sqlite3.IntegrityError), transacao(conexao):
        salvar_coleta(conexao, BSUID_FICTICIO, DADOS_FICTICIOS, "wamid.UNICA", MOMENTO_FIXO)
    assert conexao.execute("SELECT count(*) FROM coletas").fetchone()[0] == 1


def test_transacao_desfaz_tudo_quando_ocorre_erro(conexao: sqlite3.Connection) -> None:
    """Uma exceção no meio do bloco desfaz todas as gravações feitas nele.

    Parâmetros:
        conexao: conexão com um banco novo.
    """
    with pytest.raises(sqlite3.OperationalError), transacao(conexao):
        registrar_mensagem_processada(conexao, "wamid.DESFEITA", MOMENTO_FIXO)
        salvar_sessao(conexao, BSUID_FICTICIO, Sessao(Etapa.AUTORIZACAO), MOMENTO_FIXO)
        falhar_ao_gravar()
    assert not conexao.in_transaction
    assert obter_sessao(conexao, BSUID_FICTICIO) is None
    with transacao(conexao):
        assert registrar_mensagem_processada(conexao, "wamid.DESFEITA", MOMENTO_FIXO) is True


@pytest.mark.parametrize(
    "sessao",
    [
        Sessao(Etapa.CONCLUIDA, cpf=CPF_COM_ZEROS_DIGITOS),
        Sessao(Etapa.CANCELADA, data_nascimento=date(1990, 3, 7)),
        Sessao(Etapa.CPF, cpf=CPF_COM_ZEROS_DIGITOS),
        Sessao(Etapa.MODELO, cpf=CPF_COM_ZEROS_DIGITOS),
        Sessao(Etapa.DATA_NASCIMENTO, cpf="123"),
        Sessao(Etapa.CONCLUIDA, moto=MOTO_EM_ANDAMENTO),
        Sessao(Etapa.CPF, moto=MOTO_EM_ANDAMENTO),
        Sessao(Etapa.VERSAO, cpf=CPF_COM_ZEROS_DIGITOS, data_nascimento=date(1990, 3, 7)),
        Sessao(Etapa.CONFIRMACAO, cpf=CPF_COM_ZEROS_DIGITOS, moto=MOTO_EM_ANDAMENTO),
        Sessao(Etapa.CPF),
        Sessao(Etapa.AUTORIZACAO, autorizado_em=MOMENTO_FIXO),
        Sessao(Etapa.CEP, **DADOS_BASICOS),
        Sessao(Etapa.MODELO, cpf=CPF_COM_ZEROS_DIGITOS, data_nascimento=date(1990, 3, 7), autorizado_em=MOMENTO_FIXO),
        Sessao(Etapa.VERSAO, **DADOS_BASICOS),
        Sessao(Etapa.CANCELADA, cep="01310100"),
    ],
)
def test_esquema_recusa_sessoes_inconsistentes(conexao: sqlite3.Connection, sessao: Sessao) -> None:
    """O banco impede dados parciais fora da coleta e CPFs fora do padrão.

    Parâmetros:
        conexao: conexão com um banco novo.
        sessao: estado que viola as regras do esquema.
    """
    with pytest.raises(sqlite3.IntegrityError), transacao(conexao):
        salvar_sessao(conexao, BSUID_FICTICIO, sessao, MOMENTO_FIXO)


def test_momento_sem_fuso_horario_e_recusado(conexao: sqlite3.Connection) -> None:
    """Datas e horas sem fuso são recusadas para não gravar horários ambíguos.

    Parâmetros:
        conexao: conexão com um banco novo.
    """
    with pytest.raises(ValueError), transacao(conexao):
        registrar_mensagem_processada(conexao, "wamid.SEMFUSO", datetime(2026, 11, 19, 12, 0))


ESQUEMA_VERSAO_2_SESSOES = """
CREATE TABLE sessoes (
    remetente       TEXT PRIMARY KEY,
    etapa           TEXT NOT NULL,
    cpf             TEXT,
    data_nascimento TEXT,
    moto            TEXT,
    criada_em       TEXT NOT NULL,
    atualizada_em   TEXT NOT NULL
);
"""
"""Tabela de sessões da segunda versão (sem as restrições, que não importam aqui)."""


def test_migracao_da_segunda_versao_mantem_coletas_e_recomeca_conversas(tmp_path: Path) -> None:
    """Coletas da versão 2 ficam sem autorização (não vão para a simulação) e mantêm a moto.

    Parâmetros:
        tmp_path: pasta temporária exclusiva do teste.
    """
    caminho = tmp_path / "v2.sqlite3"
    with closing(sqlite3.connect(caminho)) as antigo:
        antigo.executescript(ESQUEMA_VERSAO_2_SESSOES)
        antigo.executescript(
            "CREATE TABLE mensagens_processadas (id_mensagem TEXT PRIMARY KEY, processada_em TEXT NOT NULL);"
            "CREATE TABLE coletas (id INTEGER PRIMARY KEY, remetente TEXT NOT NULL, cpf TEXT NOT NULL,"
            " data_nascimento TEXT NOT NULL, modelo_motocicleta TEXT NOT NULL,"
            " id_mensagem TEXT NOT NULL UNIQUE, concluida_em TEXT NOT NULL, telefone TEXT, marca TEXT,"
            " codigo_marca_fipe TEXT, modelo_fipe TEXT, codigo_modelo_fipe TEXT, ano_modelo INTEGER,"
            " zero_km INTEGER, precisa_revisao INTEGER NOT NULL DEFAULT 0);"
            "PRAGMA user_version = 2;"
        )
        agora = "2026-11-19T15:00:00+00:00"
        antigo.execute(
            "INSERT INTO sessoes VALUES (?, 'versao', ?, '1990-03-07', '{}', ?, ?)",
            (BSUID_FICTICIO, CPF_COM_ZEROS_DIGITOS, agora, agora),
        )
        antigo.execute("INSERT INTO sessoes VALUES ('BR.2', 'concluida', NULL, NULL, NULL, ?, ?)", (agora, agora))
        antigo.execute(
            "INSERT INTO coletas (remetente, cpf, data_nascimento, modelo_motocicleta, id_mensagem,"
            " concluida_em, marca, modelo_fipe, ano_modelo, zero_km) VALUES"
            " ('BR.2', ?, '1990-03-07', '160', 'wamid.V2', ?, 'HONDA', 'CG 160 TITAN', 2024, 0)",
            (CPF_COM_ZEROS_DIGITOS, agora),
        )
        antigo.commit()

    inicializar_banco(caminho)

    with closing(conectar(caminho)) as conexao:
        assert obter_sessao(conexao, BSUID_FICTICIO) == Sessao(Etapa.AUTORIZACAO)
        assert obter_sessao(conexao, "BR.2") == Sessao(Etapa.CONCLUIDA)
        coleta = dict(conexao.execute("SELECT * FROM coletas").fetchone())
        assert (coleta["modelo_fipe"], coleta["precisa_revisao"], coleta["autorizado_em"]) == (
            "CG 160 TITAN",
            0,
            None,
        )
        assert listar_coletas_para_simular(conexao, 3) == []


def gravar_coleta_pronta(conexao: sqlite3.Connection, id_mensagem: str, **mudancas: object) -> None:
    """Grava uma coleta completa, com autorização, pronta para a simulação.

    Parâmetros:
        conexao: conexão com um banco novo.
        id_mensagem: ID único da mensagem que concluiu a coleta.
        mudancas: campos de ``DadosColetados`` a trocar.
    """
    dados = {
        "cpf": CPF_COM_ZEROS_DIGITOS,
        "data_nascimento": date(1990, 3, 7),
        "modelo_motocicleta": "cg 160 start",
        "marca": "HONDA",
        "codigo_marca": "80",
        "modelo": "CG 160 START",
        "codigo_modelo": "7525",
        "ano_modelo": 2024,
        "zero_km": True,
        "autorizado_em": MOMENTO_FIXO,
        "cep": "01310100",
        "valor_centavos": 1_590_000,
        "entrada_centavos": 0,
        **mudancas,
    }
    with transacao(conexao):
        salvar_coleta(conexao, BSUID_FICTICIO, DadosColetados(**dados), id_mensagem, MOMENTO_FIXO, TELEFONE_FICTICIO)  # type: ignore[arg-type]


def test_coletas_para_simular_e_resultado_gravado(conexao: sqlite3.Connection) -> None:
    """Só coletas autorizadas, identificadas e completas entram; erros voltam até o limite.

    Parâmetros:
        conexao: conexão com um banco novo.
    """
    gravar_coleta_pronta(conexao, "wamid.PRONTA")
    gravar_coleta_pronta(conexao, "wamid.REVISAO", revisao=True, marca=None, modelo=None)
    gravar_coleta_pronta(conexao, "wamid.SEMAUTORIZACAO", autorizado_em=None)
    [pronta] = listar_coletas_para_simular(conexao, 3)
    assert (pronta.id, pronta.marca, pronta.modelo, pronta.valor_centavos, pronta.zero_km) == (
        1,
        "HONDA",
        "CG 160 START",
        1_590_000,
        True,
    )
    assert (pronta.telefone, pronta.cep, pronta.tentativas_anteriores) == (TELEFONE_FICTICIO, "01310100", 0)

    erro = ResultadoSimulacaoColeta(Situacao.ERRO, "HTTP 503")
    for tentativa in range(1, 3):
        with transacao(conexao):
            salvar_simulacao(conexao, pronta.id, erro, MOMENTO_FIXO)
        assert [coleta.tentativas_anteriores for coleta in listar_coletas_para_simular(conexao, 3)] == [tentativa]
    with transacao(conexao):
        salvar_simulacao(conexao, pronta.id, erro, MOMENTO_FIXO)
    assert listar_coletas_para_simular(conexao, 3) == []

    simulada = ResultadoSimulacaoColeta(
        Situacao.SIMULADA,
        codigo_farol=2,
        codigo_veiculo="053081018",
        valor_venda_centavos=1_590_000,
        identificador_simulacao="abc",
        opcoes=(OpcaoFinanciamento(24, 89_158, 0, 1.63, 3.83),),
    )
    with transacao(conexao):
        salvar_simulacao(conexao, pronta.id, simulada, MOMENTO_FIXO)
        marcar_mensagem_enviada(conexao, pronta.id, MOMENTO_FIXO)
    linha = dict(conexao.execute("SELECT * FROM simulacoes").fetchone())
    assert (linha["situacao"], linha["tentativas"], linha["codigo_veiculo"]) == ("simulada", 4, "053081018")
    assert linha["opcoes"] == (
        '[{"prazo":24,"parcela_centavos":89158,"entrada_centavos":0,"juros_mes":1.63,"cet_mes":3.83}]'
    )
    assert linha["mensagem_enviada_em"] == "2026-11-19T15:00:00+00:00"
    assert listar_coletas_para_simular(conexao, 3) == []
