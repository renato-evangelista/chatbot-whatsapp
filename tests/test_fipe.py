"""Testes do cliente da API FIPE e da atualização do catálogo, sem acessar a internet."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
import requests

from chatbot.armazenamento import carregar_catalogo, conectar, salvar_catalogo, transacao
from chatbot.atualizar_catalogo import baixar_catalogo, caminho_do_banco, main
from chatbot.catalogo import ModeloMoto
from chatbot.config import CAMINHO_BANCO_PADRAO
from chatbot.fipe import AGENTE, URL_API_FIPE, ClienteFipe, ErroFipe
from tests.apoio import MOMENTO_FIXO, preparar_catalogo


def criar_resposta(status: int, conteudo: object = None, cabecalhos: dict[str, str] | None = None) -> requests.Response:
    """Monta uma resposta HTTP com corpo JSON.

    Parâmetros:
        status: código de status HTTP.
        conteudo: objeto a serializar como JSON; ``None`` deixa o corpo vazio.
        cabecalhos: cabeçalhos da resposta.

    Retorna:
        A resposta pronta.
    """
    resposta = requests.Response()
    resposta.status_code = status
    resposta._content = b"" if conteudo is None else json.dumps(conteudo).encode("utf-8")
    resposta.headers.update(cabecalhos or {})
    return resposta


class SessaoHttpFalsa:
    """Substitui ``requests.Session``: devolve respostas prontas, em ordem, e guarda as chamadas."""

    def __init__(self, *resultados: requests.Response | requests.RequestException) -> None:
        """Define o que cada chamada a ``get`` vai produzir.

        Parâmetros:
            resultados: respostas a devolver ou exceções de rede a lançar, na ordem.
        """
        self.resultados = list(resultados)
        self.chamadas: list[tuple[str, dict[str, Any]]] = []

    def get(self, url: str, **kwargs: Any) -> requests.Response:
        """Registra a requisição e devolve o próximo resultado.

        Parâmetros:
            url: endereço chamado.
            kwargs: demais argumentos da requisição.

        Retorna:
            A próxima resposta configurada.

        Exceções:
            requests.RequestException: quando configurada para simular falha de rede.
        """
        self.chamadas.append((url, kwargs))
        resultado = self.resultados.pop(0)
        if isinstance(resultado, requests.RequestException):
            raise resultado
        return resultado


class Relogio:
    """Relógio e pausa falsos: ``esperar`` só avança o tempo e guarda as esperas."""

    def __init__(self) -> None:
        """Começa no instante zero, sem esperas."""
        self.agora = 0.0
        self.esperas: list[float] = []

    def __call__(self) -> float:
        """Devolve o instante atual.

        Retorna:
            Segundos desde o início do teste.
        """
        return self.agora

    def esperar(self, segundos: float) -> None:
        """Simula uma pausa.

        Parâmetros:
            segundos: duração da pausa.
        """
        self.esperas.append(segundos)
        self.agora += segundos


def criar_cliente(*resultados: requests.Response | requests.RequestException) -> tuple[ClienteFipe, SessaoHttpFalsa, Relogio]:
    """Cria o cliente da FIPE com sessão HTTP, relógio e pausa falsos.

    Parâmetros:
        resultados: respostas ou exceções que a sessão falsa vai produzir.

    Retorna:
        O cliente, a sessão falsa e o relógio, para inspeção.
    """
    sessao = SessaoHttpFalsa(*resultados)
    relogio = Relogio()
    cliente = ClienteFipe(sessao, pausa_segundos=1.5, esperar=relogio.esperar, relogio=relogio)
    return cliente, sessao, relogio


class ClienteFipeFalso:
    """Substitui o cliente da FIPE com marcas e modelos fixos."""

    def __init__(self, marcas: list[tuple[str, str]], modelos: dict[str, list[tuple[str, str]] | ErroFipe]) -> None:
        """Define as respostas.

        Parâmetros:
            marcas: pares ``(código, nome)`` das marcas.
            modelos: modelos de cada código de marca, ou o erro a lançar.
        """
        self.marcas = marcas
        self.modelos = modelos

    def listar_marcas(self) -> list[tuple[str, str]]:
        """Devolve as marcas configuradas.

        Retorna:
            As marcas.
        """
        return self.marcas

    def listar_modelos(self, codigo_marca: str) -> list[tuple[str, str]]:
        """Devolve os modelos da marca ou lança o erro configurado.

        Parâmetros:
            codigo_marca: código da marca.

        Retorna:
            Os modelos da marca.

        Exceções:
            ErroFipe: se configurado para a marca.
        """
        resultado = self.modelos[codigo_marca]
        if isinstance(resultado, ErroFipe):
            raise resultado
        return resultado


def test_lista_marcas_e_modelos_de_motos() -> None:
    """Usa as rotas de motos, identifica o cliente e limpa espaços e itens inválidos."""
    cliente, sessao, _ = criar_cliente(
        criar_resposta(200, [{"code": "80", "name": "HONDA"}, {"code": "", "name": "SEM CÓDIGO"}, "lixo"]),
        criar_resposta(200, [{"code": "10149", "name": "PCX 160 "}, {"code": "7525", "name": "CG  160 START"}]),
    )
    assert cliente.listar_marcas() == [("80", "HONDA")]
    assert cliente.listar_modelos("80") == [("10149", "PCX 160"), ("7525", "CG 160 START")]
    assert [url for url, _ in sessao.chamadas] == [
        f"{URL_API_FIPE}/motorcycles/brands",
        f"{URL_API_FIPE}/motorcycles/brands/80/models",
    ]
    assert sessao.chamadas[0][1]["headers"] == {"User-Agent": AGENTE}
    assert sessao.chamadas[0][1]["timeout"]


def test_mantem_intervalo_minimo_entre_requisicoes() -> None:
    """A segunda requisição espera o intervalo configurado."""
    cliente, _, relogio = criar_cliente(criar_resposta(200, []), criar_resposta(200, []))
    cliente.listar_marcas()
    relogio.agora += 0.5
    cliente.listar_marcas()
    assert relogio.esperas == [pytest.approx(1.0)]


def test_excesso_de_requisicoes_espera_e_tenta_de_novo() -> None:
    """Um HTTP 429 com ``Retry-After`` pausa pelo tempo pedido e repete a requisição."""
    cliente, sessao, relogio = criar_cliente(
        criar_resposta(429, {"error": "throttle"}, {"Retry-After": "7"}),
        criar_resposta(200, [{"code": "80", "name": "HONDA"}]),
    )
    assert cliente.listar_marcas() == [("80", "HONDA")]
    assert 7.0 in relogio.esperas
    assert len(sessao.chamadas) == 2


def test_excesso_persistente_vira_erro() -> None:
    """Depois das novas tentativas, o limite da API interrompe a consulta."""
    cliente, _, _ = criar_cliente(*(criar_resposta(429) for _ in range(4)))
    with pytest.raises(ErroFipe, match="limite"):
        cliente.listar_marcas()


@pytest.mark.parametrize(
    "resultado",
    [
        criar_resposta(500, {"error": "falha"}),
        criar_resposta(200),
        criar_resposta(200, {"code": "80"}),
        requests.ConnectionError("sem rede"),
    ],
)
def test_falhas_viram_erro_fipe(resultado: requests.Response | requests.RequestException) -> None:
    """Status de erro, corpo que não é lista JSON e falha de rede viram ``ErroFipe``.

    Parâmetros:
        resultado: resposta ou exceção da requisição.
    """
    cliente, _, _ = criar_cliente(resultado)
    with pytest.raises(ErroFipe):
        cliente.listar_marcas()


def test_baixar_catalogo_filtra_marcas_e_registra_falhas() -> None:
    """Só as marcas pedidas são baixadas; a que falhar entra na lista de falhas."""
    cliente = ClienteFipeFalso(
        [("80", "HONDA"), ("101", "YAMAHA"), ("192", "Royal Enfield")],
        {"80": [("7525", "CG 160 START")], "192": ErroFipe("HTTP 500")},
    )
    avisos: list[str] = []
    modelos, falhas = baixar_catalogo(cliente, ["honda", "ROYAL ENFIELD"], avisos.append)  # type: ignore[arg-type]
    assert modelos == [ModeloMoto("80", "HONDA", "7525", "CG 160 START")]
    assert falhas == ["Royal Enfield"]
    assert len(avisos) == 2


def test_atualizacao_grava_o_catalogo_e_mantem_as_marcas_que_falharam(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Marcas baixadas substituem as antigas; a que falhou continua como estava.

    Parâmetros:
        tmp_path: pasta temporária exclusiva do teste.
        capsys: captura da saída do comando.
    """
    banco = tmp_path / "catalogo.sqlite3"
    antiga = ModeloMoto("101", "YAMAHA", "1", "MODELO ANTIGO 125")
    preparar_catalogo(banco, (antiga, ModeloMoto("80", "HONDA", "1", "CG 125 TITAN")))
    cliente = ClienteFipeFalso(
        [("80", "HONDA"), ("101", "YAMAHA")],
        {"80": [("7525", "CG 160 START"), ("11667", "CG 160 TITAN")], "101": ErroFipe("HTTP 500")},
    )
    assert main(["--banco", str(banco)], cliente=cliente) == 2  # type: ignore[arg-type]
    with closing(conectar(banco)) as conexao:
        assert set(carregar_catalogo(conexao)) == {
            antiga,
            ModeloMoto("80", "HONDA", "7525", "CG 160 START"),
            ModeloMoto("80", "HONDA", "11667", "CG 160 TITAN"),
        }
    saida = capsys.readouterr()
    assert "2 modelos de 1 marcas" in saida.out
    assert "YAMAHA" in saida.err


def test_atualizacao_sem_nenhum_modelo_nao_altera_o_catalogo(tmp_path: Path) -> None:
    """Se todas as marcas falharem, ou a lista de marcas falhar, nada é gravado.

    Parâmetros:
        tmp_path: pasta temporária exclusiva do teste.
    """
    banco = tmp_path / "catalogo.sqlite3"
    preparar_catalogo(banco, (ModeloMoto("80", "HONDA", "1", "CG 125 TITAN"),))
    todas_falham = ClienteFipeFalso([("80", "HONDA")], {"80": ErroFipe("HTTP 500")})
    assert main(["--banco", str(banco)], cliente=todas_falham) == 1  # type: ignore[arg-type]

    class SemMarcas(ClienteFipeFalso):
        """Cliente cuja lista de marcas falha."""

        def listar_marcas(self) -> list[tuple[str, str]]:
            """Simula a falha da lista de marcas.

            Retorna:
                Nunca retorna.

            Exceções:
                ErroFipe: sempre.
            """
            raise ErroFipe("HTTP 503")

    assert main(["--banco", str(banco)], cliente=SemMarcas([], {})) == 1  # type: ignore[arg-type]
    with closing(conectar(banco)) as conexao:
        assert carregar_catalogo(conexao) == [ModeloMoto("80", "HONDA", "1", "CG 125 TITAN")]


def test_atualizacao_cria_e_migra_o_banco(tmp_path: Path) -> None:
    """Num banco ainda inexistente, o comando cria as tabelas antes de gravar.

    Parâmetros:
        tmp_path: pasta temporária exclusiva do teste.
    """
    banco = tmp_path / "novo" / "chatbot.sqlite3"
    cliente = ClienteFipeFalso([("80", "HONDA")], {"80": [("7525", "CG 160 START")]})
    assert main(["--banco", str(banco), "--marcas", "HONDA"], cliente=cliente) == 0  # type: ignore[arg-type]
    with closing(sqlite3.connect(banco)) as conexao:
        assert conexao.execute("SELECT count(*) FROM catalogo_motos").fetchone()[0] == 1


def test_caminho_do_banco_segue_a_regra_do_chatbot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Argumento, depois variável de ambiente, depois ``.env`` da pasta atual, depois o padrão.

    Parâmetros:
        tmp_path: pasta temporária exclusiva do teste.
        monkeypatch: utilitário do pytest para alterar o ambiente.
    """
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CAMINHO_BANCO_DADOS", raising=False)
    assert caminho_do_banco(None) == Path(CAMINHO_BANCO_PADRAO)
    (tmp_path / ".env").write_text("CAMINHO_BANCO_DADOS=do_arquivo.sqlite3\n", encoding="utf-8")
    assert caminho_do_banco(None) == Path("do_arquivo.sqlite3")
    monkeypatch.setenv("CAMINHO_BANCO_DADOS", "do_ambiente.sqlite3")
    assert caminho_do_banco(None) == Path("do_ambiente.sqlite3")
    assert caminho_do_banco("do_argumento.sqlite3") == Path("do_argumento.sqlite3")


def test_catalogo_atualizado_e_usado_sem_reiniciar(tmp_path: Path) -> None:
    """A fonte do catálogo em memória percebe a atualização feita por outro processo.

    Parâmetros:
        tmp_path: pasta temporária exclusiva do teste.
    """
    from chatbot.atendimento import FonteCatalogo

    banco = tmp_path / "catalogo.sqlite3"
    preparar_catalogo(banco, (ModeloMoto("80", "HONDA", "1", "CG 125 TITAN"),))
    fonte = FonteCatalogo()
    with closing(conectar(banco)) as conexao:
        assert len(fonte.obter(conexao)) == 1
        assert fonte.obter(conexao) is fonte.obter(conexao)
        with transacao(conexao):
            salvar_catalogo(conexao, [ModeloMoto("101", "YAMAHA", "2", "NMAX 160")], MOMENTO_FIXO)
        atualizado = fonte.obter(conexao)
    assert len(atualizado) == 2
    assert atualizado.obter("101:2") is not None
