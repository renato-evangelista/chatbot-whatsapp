"""Testes do processo de simulação: coletas pendentes, gravação, aviso ao cliente e linha de comando."""

import logging
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from chatbot.armazenamento import inicializar_banco, salvar_coleta, transacao, conectar
from chatbot.conversa import DadosColetados
from chatbot.simular_pan import main, processar_pendentes
from tests.apoio import (
    BSUID_FICTICIO,
    CPF_FICTICIO_DIGITOS,
    MOMENTO_FIXO,
    ApiPanFalsa,
    EnviadorFalso,
    ambiente_de_teste,
)

TELEFONE_VALIDO = "5511900000001"
"""Telefone fictício com DDD válido, como a Meta enviaria."""


def preparar_banco(caminho: Path, quantidade: int = 1) -> None:
    """Cria o banco com coletas prontas para simular.

    Parâmetros:
        caminho: arquivo SQLite do teste.
        quantidade: quantas coletas gravar.
    """
    inicializar_banco(caminho)
    dados = DadosColetados(
        cpf=CPF_FICTICIO_DIGITOS,
        data_nascimento=date(1990, 3, 7),
        modelo_motocicleta="cg 160 titan s",
        marca="HONDA",
        codigo_marca="80",
        modelo="CG 160 TITAN S Flex",
        codigo_modelo="8976",
        ano_modelo=2024,
        zero_km=True,
        autorizado_em=MOMENTO_FIXO,
        cep="01310100",
        valor_centavos=1_650_000,
        entrada_centavos=300_000,
    )
    with closing(conectar(caminho)) as conexao, transacao(conexao):
        for numero in range(quantidade):
            salvar_coleta(conexao, BSUID_FICTICIO, dados, f"wamid.COLETA{numero}", MOMENTO_FIXO, TELEFONE_VALIDO)


def ler_simulacoes(caminho: Path) -> list[dict[str, Any]]:
    """Lê a tabela de simulações.

    Parâmetros:
        caminho: arquivo SQLite do teste.

    Retorna:
        As linhas, em ordem de coleta.
    """
    with closing(sqlite3.connect(caminho)) as conexao:
        conexao.row_factory = sqlite3.Row
        return [dict(linha) for linha in conexao.execute("SELECT * FROM simulacoes ORDER BY id_coleta")]


def relogio(horas: float = 1) -> Any:
    """Cria um relógio fixo algumas horas depois da conclusão das coletas.

    Parâmetros:
        horas: horas depois de ``MOMENTO_FIXO``.

    Retorna:
        A função de relógio.
    """
    return lambda: MOMENTO_FIXO + timedelta(hours=horas)


def test_simula_grava_e_avisa_o_cliente(tmp_path: Path) -> None:
    """Uma coleta pendente é simulada, gravada e comunicada; a rodada seguinte não repete nada.

    Parâmetros:
        tmp_path: pasta temporária exclusiva do teste.
    """
    banco = tmp_path / "chatbot.sqlite3"
    preparar_banco(banco)
    api, enviador = ApiPanFalsa(), EnviadorFalso()
    relatorio = processar_pendentes(banco, api, enviador, relogio())
    assert (dict(relatorio.por_situacao), relatorio.mensagens_enviadas) == ({"simulada": 1}, 1)
    [(usuario, resposta)] = enviador.enviadas
    assert (usuario.id_usuario, usuario.telefone) == (BSUID_FICTICIO, TELEFONE_VALIDO)
    assert "24x de R$ 891,58" in resposta.texto
    [simulacao] = ler_simulacoes(banco)
    assert (simulacao["situacao"], simulacao["codigo_veiculo"]) == ("simulada", "053081018")
    assert simulacao["mensagem_enviada_em"] == "2026-11-19T16:00:00+00:00"

    assert processar_pendentes(banco, api, enviador, relogio()).por_situacao == {}
    assert len(enviador.enviadas) == 1


def test_resultado_fora_da_janela_nao_e_enviado(tmp_path: Path) -> None:
    """Depois de 24 horas, o resultado fica gravado para um atendente responder.

    Parâmetros:
        tmp_path: pasta temporária exclusiva do teste.
    """
    banco = tmp_path / "chatbot.sqlite3"
    preparar_banco(banco)
    enviador = EnviadorFalso()
    relatorio = processar_pendentes(banco, ApiPanFalsa(), enviador, relogio(25))
    assert (relatorio.fora_da_janela, relatorio.mensagens_enviadas) == (1, 0)
    assert enviador.enviadas == []
    assert ler_simulacoes(banco)[0]["mensagem_enviada_em"] is None


def test_erro_temporario_e_tentado_de_novo_ate_o_limite(tmp_path: Path) -> None:
    """Com o PAN fora do ar, a coleta volta nas rodadas seguintes até o máximo de tentativas.

    Parâmetros:
        tmp_path: pasta temporária exclusiva do teste.
    """
    from chatbot.pan import ErroPan

    banco = tmp_path / "chatbot.sqlite3"
    preparar_banco(banco)
    api = ApiPanFalsa()
    api.erro = ErroPan("HTTP 503 em /veiculos/v0/lojas/000129/preanalise", status=503)
    for _ in range(3):
        assert processar_pendentes(banco, api, EnviadorFalso(), relogio(), maximo_tentativas=2).por_situacao in (
            {"erro": 1},
            {},
        )
    assert ler_simulacoes(banco)[0]["tentativas"] == 2


def test_falha_no_envio_mantem_o_resultado(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Se a Meta recusar a mensagem, o resultado continua gravado, sem dados pessoais no log.

    Parâmetros:
        tmp_path: pasta temporária exclusiva do teste.
        caplog: captura dos logs feita pelo pytest.
    """
    caplog.set_level(logging.DEBUG)
    banco = tmp_path / "chatbot.sqlite3"
    preparar_banco(banco)
    enviador = EnviadorFalso()
    enviador.falhar = True
    assert processar_pendentes(banco, ApiPanFalsa(), enviador, relogio()).mensagens_enviadas == 0
    assert ler_simulacoes(banco)[0]["situacao"] == "simulada"
    assert "não enviado" in caplog.text
    for dado in (CPF_FICTICIO_DIGITOS, TELEFONE_VALIDO, BSUID_FICTICIO, "01310100"):
        assert dado not in caplog.text


def test_linha_de_comando_sem_configuracao_do_pan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Sem as variáveis do PAN, o processo avisa quais faltam e termina com código 1.

    Parâmetros:
        tmp_path: pasta temporária exclusiva do teste.
        monkeypatch: utilitário do pytest para alterar o ambiente.
        capsys: captura da saída do processo.
    """
    monkeypatch.chdir(tmp_path)
    for nome, valor in ambiente_de_teste(tmp_path / "chatbot.sqlite3").items():
        monkeypatch.setenv(nome, valor)
    for nome in ("PAN_API_KEY", "PAN_SECRET_KEY", "PAN_USUARIO", "PAN_SENHA", "PAN_ID_LOJA"):
        monkeypatch.delenv(nome, raising=False)
    assert main([], api=ApiPanFalsa(), enviador=EnviadorFalso()) == 1
    assert "PAN_API_KEY" in capsys.readouterr().err


def test_linha_de_comando_roda_uma_vez_ou_em_ciclo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Uma rodada simula as pendentes; com intervalo, repete até ser interrompido.

    Parâmetros:
        tmp_path: pasta temporária exclusiva do teste.
        monkeypatch: utilitário do pytest para alterar o ambiente.
    """
    banco = tmp_path / "chatbot.sqlite3"
    preparar_banco(banco)
    monkeypatch.chdir(tmp_path)
    for nome, valor in ambiente_de_teste(banco).items():
        monkeypatch.setenv(nome, valor)
    for nome, valor in {
        "PAN_API_KEY": "chave",
        "PAN_SECRET_KEY": "segredo",
        "PAN_USUARIO": "usuario",
        "PAN_SENHA": "senha",
        "PAN_ID_LOJA": "000129",
        "PAN_CODIGO_PRODUTO": "200001",
        "PAN_UF_LICENCIAMENTO": "SP",
    }.items():
        monkeypatch.setenv(nome, valor)
    monkeypatch.setattr("chatbot.simular_pan.datetime", _RelogioFixo)
    api = ApiPanFalsa()
    assert main([], api=api, enviador=EnviadorFalso()) == 0
    assert ler_simulacoes(banco)[0]["situacao"] == "simulada"

    class Interromper(Exception):
        """Simula o Ctrl+C depois da primeira pausa."""

    def esperar(segundos: float) -> None:
        assert segundos == 30
        raise Interromper

    with pytest.raises(Interromper):
        main(["--repetir-a-cada", "30"], api=api, enviador=EnviadorFalso(), esperar=esperar)


class _RelogioFixo(datetime):
    """``datetime`` cujo ``now`` devolve uma hora depois da conclusão das coletas."""

    @classmethod
    def now(cls, tz: Any = None) -> "_RelogioFixo":
        """Devolve o instante fixo do teste.

        Parâmetros:
            tz: fuso pedido (ignorado: o instante já tem fuso UTC).

        Retorna:
            O instante fixo.
        """
        momento = MOMENTO_FIXO + timedelta(hours=1)
        return cls(momento.year, momento.month, momento.day, momento.hour, tzinfo=momento.tzinfo)
