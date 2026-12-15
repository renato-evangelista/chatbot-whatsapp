"""Testes da persistência em SQLite."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

import pytest

from chatbot.armazenamento import (
    conectar,
    inicializar_banco,
    obter_sessao,
    registrar_mensagem_processada,
    salvar_coleta,
    salvar_sessao,
    transacao,
)
from chatbot.conversa import DadosColetados, Etapa, Sessao
from tests.apoio import (
    BSUID_FICTICIO,
    CPF_COM_ZEROS_DIGITOS,
    MODELO_FICTICIO,
    MOMENTO_FIXO,
    falhar_ao_gravar,
)

DADOS_FICTICIOS = DadosColetados(CPF_COM_ZEROS_DIGITOS, date(1990, 3, 7), MODELO_FICTICIO)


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
        salvar_sessao(conexao, BSUID_FICTICIO, Sessao(Etapa.CPF), MOMENTO_FIXO)

    inicializar_banco(caminho)
    with closing(conectar(caminho)) as conexao:
        tabelas = {
            linha["name"]
            for linha in conexao.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert {"sessoes", "mensagens_processadas", "coletas"} <= tabelas
        assert obter_sessao(conexao, BSUID_FICTICIO) == Sessao(Etapa.CPF)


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
    sessao = Sessao(Etapa.MODELO, cpf=CPF_COM_ZEROS_DIGITOS, data_nascimento=date(1990, 3, 7))
    with transacao(conexao):
        salvar_sessao(conexao, BSUID_FICTICIO, sessao, MOMENTO_FIXO)
    assert obter_sessao(conexao, BSUID_FICTICIO) == sessao
    assert obter_sessao(conexao, "BR.0000000000000000099") is None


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
        salvar_sessao(conexao, BSUID_FICTICIO, Sessao(Etapa.CPF), MOMENTO_FIXO)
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
