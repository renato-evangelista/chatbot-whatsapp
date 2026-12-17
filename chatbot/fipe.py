"""Cliente da API FIPE da Parallelum, usada para montar o catálogo de motos.

A Fundação FIPE não oferece API pública. A Parallelum mantém uma API gratuita
e não oficial, atualizada mensalmente com os dados da tabela
(<https://deividfortuna.github.io/fipe/v2>). Sem token, ela aceita 500
requisições por dia e limita rajadas; por isso o catálogo é copiado para o
banco local uma vez por mês, e o chatbot nunca consulta a API durante a
conversa.

Rotas usadas (motos):

- ``GET /motorcycles/brands``: ``[{"code": "80", "name": "HONDA"}, ...]``
- ``GET /motorcycles/brands/{código}/models``: ``[{"code": "8976", "name": "CG 160 TITAN S Flex"}, ...]``
"""

import logging
import time
from collections.abc import Callable
from typing import Any, Protocol

import requests

logger = logging.getLogger(__name__)

URL_API_FIPE = "https://fipe.parallelum.com.br/api/v2"
TIPO_VEICULO = "motorcycles"
AGENTE = "chatbot-whatsapp-catalogo/1.0"
"""Identificação genérica enviada no cabeçalho User-Agent."""
TEMPO_LIMITE_SEGUNDOS = (5.0, 30.0)
PAUSA_ENTRE_REQUISICOES_SEGUNDOS = 1.5
"""Intervalo mínimo entre requisições, abaixo do limite de rajada da API."""
TENTATIVAS_APOS_LIMITE = 3
"""Quantas vezes repetir uma requisição recusada por excesso (HTTP 429)."""
ESPERA_PADRAO_LIMITE_SEGUNDOS = 60.0
ESPERA_MAXIMA_LIMITE_SEGUNDOS = 120.0


class ErroFipe(Exception):
    """Falha ao consultar a API FIPE (rede, status HTTP ou resposta inesperada)."""


class SessaoHttp(Protocol):
    """Parte da interface de ``requests.Session`` usada pelo cliente da FIPE."""

    def get(self, url: str, **kwargs: Any) -> requests.Response:
        """Envia uma requisição HTTP GET.

        Parâmetros:
            url: endereço da requisição.
            kwargs: demais argumentos aceitos por ``requests.Session.get``.

        Retorna:
            A resposta HTTP.
        """
        ...


class ClienteFipe:
    """Consulta marcas e modelos de motos na API FIPE da Parallelum."""

    def __init__(
        self,
        sessao_http: SessaoHttp | None = None,
        pausa_segundos: float = PAUSA_ENTRE_REQUISICOES_SEGUNDOS,
        esperar: Callable[[float], None] = time.sleep,
        relogio: Callable[[], float] = time.monotonic,
        url_base: str = URL_API_FIPE,
    ) -> None:
        """Prepara o cliente.

        Parâmetros:
            sessao_http: sessão HTTP a usar; se omitida, é criada uma
                ``requests.Session``.
            pausa_segundos: intervalo mínimo entre duas requisições.
            esperar: função que pausa a execução; os testes passam uma falsa.
            relogio: relógio monotônico, em segundos, usado nas pausas.
            url_base: endereço base da API.
        """
        self._sessao_http: SessaoHttp = sessao_http or requests.Session()
        self._pausa = pausa_segundos
        self._esperar = esperar
        self._relogio = relogio
        self._url_base = url_base.rstrip("/")
        self._ultima_requisicao: float | None = None

    def listar_marcas(self) -> list[tuple[str, str]]:
        """Lista as marcas de motos da tabela FIPE.

        Retorna:
            Pares ``(código, nome)``, na ordem devolvida pela API.

        Exceções:
            ErroFipe: se a consulta falhar.

        Efeitos colaterais:
            Faz uma requisição HTTPS à API.
        """
        return self._listar(f"/{TIPO_VEICULO}/brands")

    def listar_modelos(self, codigo_marca: str) -> list[tuple[str, str]]:
        """Lista os modelos de motos de uma marca.

        Parâmetros:
            codigo_marca: código da marca, como ``"80"``.

        Retorna:
            Pares ``(código, nome)``; o nome já inclui a versão.

        Exceções:
            ErroFipe: se a consulta falhar.

        Efeitos colaterais:
            Faz uma requisição HTTPS à API.
        """
        return self._listar(f"/{TIPO_VEICULO}/brands/{codigo_marca}/models")

    def _listar(self, caminho: str) -> list[tuple[str, str]]:
        """Consulta uma rota que devolve itens com ``code`` e ``name``.

        Parâmetros:
            caminho: rota a partir do endereço base.

        Retorna:
            Pares ``(código, nome)`` dos itens válidos, sem espaços nas
            extremidades; itens sem código ou sem nome são descartados.

        Exceções:
            ErroFipe: se a requisição falhar, se o status não for de sucesso
                ou se a resposta não for uma lista JSON.
        """
        itens = []
        for item in self._obter_lista(caminho):
            codigo, nome = item.get("code"), item.get("name")
            if isinstance(codigo, str) and isinstance(nome, str) and codigo.strip() and nome.strip():
                itens.append((codigo.strip(), " ".join(nome.split())))
        return itens

    def _obter_lista(self, caminho: str) -> list[dict[str, Any]]:
        """Faz a requisição GET, respeitando o intervalo e o limite da API.

        Parâmetros:
            caminho: rota a partir do endereço base.

        Retorna:
            Os objetos da lista JSON devolvida.

        Exceções:
            ErroFipe: se a requisição falhar, se a API continuar recusando por
                excesso depois das novas tentativas ou se a resposta não for
                uma lista JSON.
        """
        url = self._url_base + caminho
        tentativa = 0
        while True:
            self._aguardar_intervalo()
            try:
                resposta = self._sessao_http.get(
                    url, headers={"User-Agent": AGENTE}, timeout=TEMPO_LIMITE_SEGUNDOS
                )
            except requests.RequestException as erro:
                raise ErroFipe(f"falha de comunicação com a API FIPE ({type(erro).__name__})") from erro
            if resposta.status_code != 429:
                break
            if tentativa == TENTATIVAS_APOS_LIMITE:
                raise ErroFipe(f"limite de requisições da API FIPE excedido em {caminho}")
            tentativa += 1
            espera = _espera_do_limite(resposta)
            logger.warning("API FIPE recusou por excesso; nova tentativa em %.0f s.", espera)
            self._esperar(espera)
        if not resposta.ok:
            raise ErroFipe(f"HTTP {resposta.status_code} em {caminho}")
        try:
            dados = resposta.json()
        except ValueError:
            raise ErroFipe(f"resposta que não é JSON em {caminho}") from None
        if not isinstance(dados, list):
            raise ErroFipe(f"resposta inesperada em {caminho}")
        return [item for item in dados if isinstance(item, dict)]

    def _aguardar_intervalo(self) -> None:
        """Espera o necessário para manter o intervalo mínimo entre requisições.

        Efeitos colaterais:
            Pode pausar a execução e registra o instante da requisição.
        """
        agora = self._relogio()
        if self._ultima_requisicao is not None:
            faltando = self._pausa - (agora - self._ultima_requisicao)
            if faltando > 0:
                self._esperar(faltando)
                agora = self._relogio()
        self._ultima_requisicao = agora


def _espera_do_limite(resposta: requests.Response) -> float:
    """Calcula quanto esperar depois de um HTTP 429.

    Usa o cabeçalho ``Retry-After``, em segundos, quando a API o envia.

    Parâmetros:
        resposta: resposta com status 429.

    Retorna:
        Segundos de espera, entre 1 e ``ESPERA_MAXIMA_LIMITE_SEGUNDOS``.
    """
    valor = resposta.headers.get("Retry-After", "")
    try:
        segundos = float(valor)
    except ValueError:
        segundos = ESPERA_PADRAO_LIMITE_SEGUNDOS
    return min(max(segundos, 1.0), ESPERA_MAXIMA_LIMITE_SEGUNDOS)
