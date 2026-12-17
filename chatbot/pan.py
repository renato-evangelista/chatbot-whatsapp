"""Cliente da OpenAPI de Financiamento de Veículos do Banco PAN.

Documentação oficial:
<https://developers.bancopan.com.br/documentacao/financiamento-veiculos> e o
pacote "Documentação v4" (``documentacao.zip``) com exemplos de requisição e
resposta. O PAN só concede credenciais a lojas parceiras: primeiro de sandbox,
depois de produção (veja o README).

Serviços usados:

- ``POST /veiculos/v0/tokens``: token de acesso (no máximo 5 pedidos por
  minuto; o cliente reaproveita o token até perto de expirar);
- ``GET /veiculos/v0/lojas/{idLoja}/preanalise``: "farol" do cliente
  (pré-aprovado, elegível ou não elegível) e campos exigidos na simulação;
- ``GET /veiculos/v0/veiculos/marcas``, ``.../modelos`` e ``.../versoes``:
  catálogo do PAN; as versões vêm da tabela Molicar, com código e valor de
  referência;
- ``POST /openapi/veiculos/v1/simulacao``: condições de financiamento por
  prazo.
"""

import base64
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Protocol

import requests

URL_SANDBOX = "https://sandbox-hml.bancopan.com.br"
URL_PRODUCAO = "https://ap-gateway-web.bancopan.com.br"
TEMPO_LIMITE_SEGUNDOS = (5.0, 60.0)
"""Tempo máximo para conectar e para receber a resposta; a simulação consulta
birôs de crédito e pode demorar."""
MARGEM_RENOVACAO_TOKEN = timedelta(minutes=2)
"""Antecedência com que o token é renovado antes de expirar."""
VALIDADE_PADRAO_TOKEN = timedelta(minutes=10)
"""Validade assumida quando a resposta não informa a expiração."""

CODIGO_PRE_APROVADO = 2
CODIGO_ELEGIVEL = 3
CODIGO_NAO_ELEGIVEL = 4

VARIAVEIS_OBRIGATORIAS_PAN = (
    "PAN_API_KEY",
    "PAN_SECRET_KEY",
    "PAN_USUARIO",
    "PAN_SENHA",
    "PAN_ID_LOJA",
    "PAN_CODIGO_PRODUTO",
    "PAN_UF_LICENCIAMENTO",
)
"""Variáveis sem valor padrão: o processo de simulação não inicia sem elas."""

_NUMEROS_LONGOS = re.compile(r"\d{8,}")


class ErroConfiguracaoPan(Exception):
    """Variável de ambiente do PAN ausente ou inválida. Cita só o nome das variáveis."""


class ErroPan(Exception):
    """Falha numa chamada à API do PAN.

    A mensagem traz o status HTTP e o código e a mensagem de erro do PAN, com
    sequências longas de dígitos (como CPFs) ocultadas.

    Atributos:
        status: status HTTP, ou ``None`` em falhas de rede.
        codigo: campo ``codigo`` do erro devolvido pelo PAN, se houver.
    """

    def __init__(self, mensagem: str, status: int | None = None, codigo: str | None = None) -> None:
        """Cria o erro.

        Parâmetros:
            mensagem: descrição do erro, sem dados pessoais.
            status: status HTTP, ou ``None`` em falhas de rede.
            codigo: código de erro informado pelo PAN.
        """
        super().__init__(_NUMEROS_LONGOS.sub("***", mensagem))
        self.status = status
        self.codigo = codigo

    @property
    def temporario(self) -> bool:
        """Indica se vale tentar de novo mais tarde.

        Retorna:
            ``True`` para falhas de rede, excesso de pedidos (429) e erros do
            servidor (5xx).
        """
        return self.status is None or self.status == 429 or self.status >= 500


@dataclass(frozen=True)
class ConfiguracaoPan:
    """Credenciais e dados da loja para a API do PAN.

    Os segredos ficam fora do ``repr``.

    Atributos:
        url_base: endereço do ambiente (sandbox ou produção).
        api_key: APIKEY fornecida pelo time de OpenAPI.
        secret_key: SECRET_KEY fornecida pelo time de OpenAPI.
        usuario: usuário de integração (NPV).
        senha: senha do usuário de integração.
        id_loja: código da loja no PAN (serviço de lojas).
        codigo_produto: código do produto de motos da loja.
        uf_licenciamento: UF em que as motos são licenciadas.
        tipo_id_loja: tipo do identificador da loja.
        categoria_simulacao: categoria na pré-análise e na simulação.
        categoria_catalogo: categoria nos serviços de marcas, modelos e versões.
    """

    url_base: str
    api_key: str = field(repr=False)
    secret_key: str = field(repr=False)
    usuario: str
    senha: str = field(repr=False)
    id_loja: str
    codigo_produto: str
    uf_licenciamento: str
    tipo_id_loja: str = "CODIGO_LOJA"
    categoria_simulacao: str = "MOTOS"
    categoria_catalogo: str = "Motocicletas"


def carregar_configuracao_pan(ambiente: Mapping[str, str]) -> ConfiguracaoPan:
    """Monta a configuração do PAN a partir das variáveis de ambiente.

    ``PAN_AMBIENTE`` escolhe ``sandbox`` (padrão) ou ``producao``;
    ``PAN_URL_BASE``, se definida, substitui o endereço do ambiente.

    Parâmetros:
        ambiente: variáveis de ambiente.

    Retorna:
        A configuração validada.

    Exceções:
        ErroConfiguracaoPan: se faltar variável obrigatória ou se algum valor
            for inválido.
    """

    def ler(nome: str, padrao: str = "") -> str:
        return ambiente.get(nome, "").strip() or padrao

    faltando = [nome for nome in VARIAVEIS_OBRIGATORIAS_PAN if not ler(nome)]
    if faltando:
        raise ErroConfiguracaoPan(
            "Defina as variáveis de ambiente do PAN: " + ", ".join(faltando) + "."
        )
    nome_ambiente = ler("PAN_AMBIENTE", "sandbox").lower()
    if nome_ambiente not in ("sandbox", "producao"):
        raise ErroConfiguracaoPan("PAN_AMBIENTE deve ser sandbox ou producao.")
    uf = ler("PAN_UF_LICENCIAMENTO").upper()
    if not re.fullmatch(r"[A-Z]{2}", uf):
        raise ErroConfiguracaoPan("PAN_UF_LICENCIAMENTO deve ser a sigla da UF, como SP.")
    url_padrao = URL_PRODUCAO if nome_ambiente == "producao" else URL_SANDBOX
    return ConfiguracaoPan(
        url_base=ler("PAN_URL_BASE", url_padrao).rstrip("/"),
        api_key=ler("PAN_API_KEY"),
        secret_key=ler("PAN_SECRET_KEY"),
        usuario=ler("PAN_USUARIO"),
        senha=ler("PAN_SENHA"),
        id_loja=ler("PAN_ID_LOJA"),
        codigo_produto=ler("PAN_CODIGO_PRODUTO"),
        uf_licenciamento=uf,
        categoria_simulacao=ler("PAN_CATEGORIA", "MOTOS"),
        categoria_catalogo=ler("PAN_CATEGORIA_CATALOGO", "Motocicletas"),
    )


@dataclass(frozen=True)
class PreAnalise:
    """Resultado da pré-análise ("farol") de um CPF.

    Atributos:
        codigo: 2 pré-aprovado, 3 elegível, 4 não elegível.
        descricao: descrição do farol, como "Pré-Aprovado".
        descricao_pre_aprovacao: texto do PAN com limites ou orientação.
        campos_requeridos: para cada campo, ``True`` se a loja precisa enviá-lo
            na simulação (``False``: o banco obtém por birôs).
    """

    codigo: int
    descricao: str
    descricao_pre_aprovacao: str
    campos_requeridos: dict[str, bool]

    @property
    def elegivel(self) -> bool:
        """Indica se o cliente pode seguir para a simulação.

        Retorna:
            ``True`` para pré-aprovado ou elegível.
        """
        return self.codigo in (CODIGO_PRE_APROVADO, CODIGO_ELEGIVEL)


@dataclass(frozen=True)
class VersaoPan:
    """Versão de um modelo no catálogo do PAN (tabela Molicar).

    Atributos:
        codigo: código Molicar, usado como ``codigoVeiculo`` na simulação.
        descricao: descrição da versão.
        valor_centavos: valor de referência Molicar, em centavos.
    """

    codigo: str
    descricao: str
    valor_centavos: int | None


@dataclass(frozen=True)
class OpcaoFinanciamento:
    """Uma condição de financiamento devolvida pela simulação.

    Atributos:
        prazo: quantidade de parcelas.
        parcela_centavos: valor de cada parcela, em centavos.
        entrada_centavos: entrada considerada pelo banco, em centavos.
        juros_mes: taxa de juros ao mês, em porcentagem.
        cet_mes: custo efetivo total ao mês, em porcentagem.
    """

    prazo: int
    parcela_centavos: int
    entrada_centavos: int | None
    juros_mes: float | None
    cet_mes: float | None


@dataclass(frozen=True)
class ResultadoSimulacaoPan:
    """Resposta da simulação.

    Atributos:
        identificador: ``identificadorSimulacao``, usado no recálculo e para
            gravar a proposta.
        opcoes: condições aprovadas, em ordem de prazo.
        mensagens: mensagens do banco sobre condições que não deram certo.
    """

    identificador: str | None
    opcoes: tuple[OpcaoFinanciamento, ...]
    mensagens: tuple[str, ...] = ()


@dataclass(frozen=True)
class PedidoSimulacao:
    """Dados do cliente e da moto para uma simulação.

    Atributos:
        cpf: CPF com 11 dígitos.
        data_nascimento: data de nascimento.
        ddd: DDD do celular.
        celular: número do celular, com 9 dígitos.
        cep: CEP com 8 dígitos.
        codigo_veiculo: código Molicar da versão.
        ano_modelo: ano do modelo.
        zero_km: ``True`` para moto 0 km.
        valor_venda_centavos: valor de venda da moto, em centavos.
        entrada_centavos: entrada, em centavos.
    """

    cpf: str
    data_nascimento: date
    ddd: str
    celular: str
    cep: str
    codigo_veiculo: str
    ano_modelo: int
    zero_km: bool
    valor_venda_centavos: int
    entrada_centavos: int


class SessaoHttp(Protocol):
    """Parte da interface de ``requests.Session`` usada pelo cliente do PAN."""

    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        """Envia uma requisição HTTP.

        Parâmetros:
            method: método HTTP.
            url: endereço.
            kwargs: demais argumentos aceitos por ``requests.Session.request``.

        Retorna:
            A resposta HTTP.
        """
        ...


class ClientePan:
    """Cliente da OpenAPI de Financiamento de Veículos do PAN."""

    def __init__(
        self,
        configuracao: ConfiguracaoPan,
        sessao_http: SessaoHttp | None = None,
        relogio: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        """Prepara o cliente.

        Parâmetros:
            configuracao: credenciais e dados da loja.
            sessao_http: sessão HTTP a usar; se omitida, cria uma
                ``requests.Session``.
            relogio: função que devolve a data e a hora atuais (UTC).
        """
        self._configuracao = configuracao
        self._sessao_http: SessaoHttp = sessao_http or requests.Session()
        self._relogio = relogio
        self._token: str | None = None
        self._expira_em: datetime | None = None

    def preanalise(self, cpf: str) -> PreAnalise:
        """Consulta o farol de crédito do cliente.

        Parâmetros:
            cpf: CPF com 11 dígitos.

        Retorna:
            O resultado da pré-análise.

        Exceções:
            ErroPan: se a consulta falhar ou o farol não for localizado.

        Efeitos colaterais:
            Faz uma consulta de crédito em nome do cliente; só chame com a
            autorização dele.
        """
        caminho = f"/veiculos/v0/lojas/{self._configuracao.id_loja}/preanalise"
        dados = _como_dict(
            self._requisitar(
                "GET",
                caminho,
                params={"cpf": cpf, "categoriaVeiculo": self._configuracao.categoria_simulacao},
            )
        )
        try:
            codigo = int(dados.get("codigo"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            raise ErroPan("pré-análise sem código de farol") from None
        campos = {}
        for item in dados.get("camposRequeridos") or []:
            if isinstance(item, dict) and isinstance(item.get("campo"), str):
                campos[item["campo"]] = bool(item.get("requerido"))
        return PreAnalise(
            codigo=codigo,
            descricao=str(dados.get("descricao") or ""),
            descricao_pre_aprovacao=str(dados.get("descricaoPA") or ""),
            campos_requeridos=campos,
        )

    def marcas(self) -> list[str]:
        """Lista as marcas de motos do catálogo do PAN.

        Retorna:
            Os nomes das marcas, sem espaços sobrando.

        Exceções:
            ErroPan: se a consulta falhar.
        """
        dados = self._requisitar(
            "GET",
            "/veiculos/v0/veiculos/marcas",
            params={"categoriaVeiculo": self._configuracao.categoria_catalogo},
        )
        return _textos(dados)

    def modelos(self, marca: str) -> list[str]:
        """Lista os modelos de uma marca no catálogo do PAN.

        Parâmetros:
            marca: nome da marca, como o PAN o escreve.

        Retorna:
            Os nomes dos modelos.

        Exceções:
            ErroPan: se a consulta falhar.
        """
        dados = self._requisitar(
            "GET",
            "/veiculos/v0/veiculos/modelos",
            params={"descricaoCategoria": self._configuracao.categoria_catalogo, "nomeMarca": marca},
        )
        return _textos(dados)

    def versoes(self, marca: str, modelo: str, ano_modelo: int) -> list[VersaoPan]:
        """Lista as versões de um modelo no ano e na UF da loja (tabela Molicar).

        Parâmetros:
            marca: nome da marca, como o PAN o escreve.
            modelo: nome do modelo, como o PAN o escreve.
            ano_modelo: ano do modelo.

        Retorna:
            As versões, com código e valor de referência.

        Exceções:
            ErroPan: se a consulta falhar.
        """
        dados = self._requisitar(
            "GET",
            "/veiculos/v0/veiculos/versoes",
            params={
                "descricaoCategoria": self._configuracao.categoria_catalogo,
                "nomeMarca": marca,
                "descricaoModelo": modelo,
                "anoModelo": str(ano_modelo),
                "ufLicenciamento": self._configuracao.uf_licenciamento,
            },
        )
        versoes = []
        for item in dados if isinstance(dados, list) else []:
            if not isinstance(item, dict) or not item.get("codigoMolicar"):
                continue
            versoes.append(
                VersaoPan(
                    codigo=str(item["codigoMolicar"]).strip(),
                    descricao=" ".join(str(item.get("descricaoVersao") or "").split()),
                    valor_centavos=_centavos(item.get("valorMolicar")),
                )
            )
        return versoes

    def simular(self, pedido: PedidoSimulacao) -> ResultadoSimulacaoPan:
        """Simula o financiamento e devolve as condições por prazo.

        Parâmetros:
            pedido: dados do cliente e da moto.

        Retorna:
            O identificador da simulação e as condições aprovadas.

        Exceções:
            ErroPan: se a simulação falhar.

        Efeitos colaterais:
            O banco consulta birôs de crédito em nome do cliente.
        """
        dados = _como_dict(
            self._requisitar("POST", "/openapi/veiculos/v1/simulacao", corpo=self.montar_corpo(pedido))
        )
        opcoes = []
        mensagens = []
        for item in dados.get("simulacoes") or []:
            if not isinstance(item, dict):
                continue
            status = _como_dict(item.get("status"))
            parcela = _centavos(item.get("valorParcela"))
            prazo = item.get("prazo")
            if status.get("sucesso", True) and parcela and isinstance(prazo, int):
                operacao = _como_dict(item.get("dadosOperacao"))
                opcoes.append(
                    OpcaoFinanciamento(
                        prazo=prazo,
                        parcela_centavos=parcela,
                        entrada_centavos=_centavos(item.get("entradaAnalisada")),
                        juros_mes=_numero(operacao.get("taxaJurosAoMes")),
                        cet_mes=_numero(operacao.get("taxaCETAoMes")),
                    )
                )
            else:
                for texto in (status.get("mensagem"), item.get("mensagemCredito")):
                    if isinstance(texto, str) and texto:
                        mensagens.append(texto)
        identificador = dados.get("identificadorSimulacao")
        return ResultadoSimulacaoPan(
            identificador=identificador if isinstance(identificador, str) else None,
            opcoes=tuple(sorted(opcoes, key=lambda opcao: opcao.prazo)),
            mensagens=tuple(_NUMEROS_LONGOS.sub("***", mensagem) for mensagem in mensagens),
        )

    def montar_corpo(self, pedido: PedidoSimulacao) -> dict[str, Any]:
        """Monta o corpo JSON da simulação no formato da documentação (motos).

        Ocupação e renda não são enviadas: o chatbot não as coleta, e a
        pré-análise indica quando são exigidas.

        Parâmetros:
            pedido: dados do cliente e da moto.

        Retorna:
            O corpo da requisição.
        """
        configuracao = self._configuracao
        return {
            "dadosBasicos": {
                "tipoIdLoja": configuracao.tipo_id_loja,
                "idLoja": configuracao.id_loja,
                "codigoProduto": configuracao.codigo_produto,
            },
            "dadosCliente": {
                "cpf": pedido.cpf,
                "dataNascimento": pedido.data_nascimento.isoformat(),
                "ddd": pedido.ddd,
                "celular": pedido.celular,
                "cep": f"{pedido.cep[:5]}-{pedido.cep[5:]}",
                "taxistaPne": False,
            },
            "dadosVeiculos": [
                {
                    "categoria": configuracao.categoria_simulacao,
                    "codigoVeiculo": pedido.codigo_veiculo,
                    "zeroKm": pedido.zero_km,
                    "anoModelo": pedido.ano_modelo,
                    "ufLicenciamento": configuracao.uf_licenciamento,
                    "valorVenda": _reais(pedido.valor_venda_centavos),
                }
            ],
            "condicoesPreferenciais": {
                "condicaoRetornoPreferencial": "",
                "plusPreferencial": "",
                "carenciaPreferencial": None,
                "pacoteSegurosPreferencial": None,
                "tabelaPrecoPreferencial": "",
                "prazoSelecionadoPreferencial": None,
            },
            "simulacao": {
                "tipoCalculo": "Multiplos",
                "valorEntrada": _reais(pedido.entrada_centavos),
                "prazos": [{}],
            },
        }

    def _obter_token(self) -> str:
        """Devolve um token válido, pedindo um novo só quando o atual está perto de expirar.

        Retorna:
            O token de acesso.

        Exceções:
            ErroPan: se a autenticação falhar.
        """
        agora = self._relogio()
        if self._token and self._expira_em and agora < self._expira_em - MARGEM_RENOVACAO_TOKEN:
            return self._token
        configuracao = self._configuracao
        credencial = base64.b64encode(
            f"{configuracao.api_key}:{configuracao.secret_key}".encode()
        ).decode("ascii")
        dados = _como_dict(
            self._enviar(
                "POST",
                "/veiculos/v0/tokens",
                {"ApiKey": configuracao.api_key, "Authorization": f"Basic {credencial}"},
                corpo={
                    "username": configuracao.usuario,
                    "password": configuracao.senha,
                    "grant_type": "client_credentials+password",
                },
            )
        )
        token = dados.get("token")
        if not isinstance(token, str) or not token:
            raise ErroPan("resposta de autenticação sem token")
        self._token = token
        self._expira_em = _ler_expiracao(dados.get("expires_in")) or agora + VALIDADE_PADRAO_TOKEN
        return token

    def _requisitar(
        self,
        metodo: str,
        caminho: str,
        params: dict[str, str] | None = None,
        corpo: dict[str, Any] | None = None,
    ) -> Any:
        """Faz uma chamada autenticada e renova o token uma vez se ele for recusado.

        Parâmetros:
            metodo: método HTTP.
            caminho: rota a partir do endereço base.
            params: parâmetros da URL.
            corpo: corpo JSON.

        Retorna:
            O JSON da resposta.

        Exceções:
            ErroPan: se a chamada falhar.
        """
        try:
            return self._enviar(metodo, caminho, self._cabecalhos(), params=params, corpo=corpo)
        except ErroPan as erro:
            if erro.status != 401:
                raise
        self._token = None
        return self._enviar(metodo, caminho, self._cabecalhos(), params=params, corpo=corpo)

    def _cabecalhos(self) -> dict[str, str]:
        """Monta os cabeçalhos de uma chamada autenticada.

        Retorna:
            ``ApiKey`` e ``Authorization`` com o token atual.

        Exceções:
            ErroPan: se não for possível obter o token.
        """
        return {"ApiKey": self._configuracao.api_key, "Authorization": f"Bearer {self._obter_token()}"}

    def _enviar(
        self,
        metodo: str,
        caminho: str,
        cabecalhos: dict[str, str],
        params: dict[str, str] | None = None,
        corpo: dict[str, Any] | None = None,
    ) -> Any:
        """Envia a requisição e converte erros HTTP e de rede em ``ErroPan``.

        Parâmetros:
            metodo: método HTTP.
            caminho: rota a partir do endereço base.
            cabecalhos: cabeçalhos de autenticação.
            params: parâmetros da URL.
            corpo: corpo JSON.

        Retorna:
            O JSON da resposta.

        Exceções:
            ErroPan: em falha de rede, status de erro ou resposta que não é JSON.
        """
        try:
            resposta = self._sessao_http.request(
                metodo,
                self._configuracao.url_base + caminho,
                headers={**cabecalhos, "Content-Type": "application/json", "Accept": "application/json"},
                params=params,
                json=corpo,
                timeout=TEMPO_LIMITE_SEGUNDOS,
            )
        except requests.RequestException as erro:
            raise ErroPan(f"falha de comunicação com o PAN ({type(erro).__name__})") from erro
        try:
            dados = resposta.json()
        except ValueError:
            dados = None
        if not resposta.ok:
            erro = _como_dict(dados[0] if isinstance(dados, list) and dados else dados)
            codigo = str(erro.get("codigo")) if erro.get("codigo") is not None else None
            mensagem = erro.get("mensagem") if isinstance(erro.get("mensagem"), str) else ""
            raise ErroPan(
                f"HTTP {resposta.status_code} em {caminho}" + (f": {mensagem}" if mensagem else ""),
                status=resposta.status_code,
                codigo=codigo,
            )
        if dados is None:
            raise ErroPan(f"resposta que não é JSON em {caminho}", status=resposta.status_code)
        return dados


def _ler_expiracao(valor: object) -> datetime | None:
    """Converte o ``expires_in`` (data e hora em UTC, ISO 8601) em ``datetime``.

    Parâmetros:
        valor: valor recebido, como ``"2022-09-05T22:03:41.000Z"``.

    Retorna:
        A data e a hora com fuso horário, ou ``None`` se o valor for inválido.
    """
    if not isinstance(valor, str):
        return None
    try:
        momento = datetime.fromisoformat(valor.replace("Z", "+00:00"))
    except ValueError:
        return None
    return momento if momento.tzinfo else momento.replace(tzinfo=timezone.utc)


def _centavos(valor: object) -> int | None:
    """Converte um valor em reais (número do JSON) para centavos.

    Parâmetros:
        valor: número em reais.

    Retorna:
        O valor em centavos, arredondado, ou ``None`` se não for número.
    """
    if isinstance(valor, bool) or not isinstance(valor, (int, float, str)):
        return None
    try:
        return int((Decimal(str(valor)) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    except InvalidOperation:
        return None


def _reais(centavos: int) -> float:
    """Converte centavos para reais, no formato numérico do JSON.

    Parâmetros:
        centavos: valor em centavos.

    Retorna:
        O valor em reais.
    """
    return float(Decimal(centavos) / 100)


def _numero(valor: object) -> float | None:
    """Devolve o valor como ``float`` quando for número.

    Parâmetros:
        valor: valor lido do JSON.

    Retorna:
        O número, ou ``None``.
    """
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    return float(valor)


def _textos(dados: object) -> list[str]:
    """Extrai uma lista de textos, sem espaços sobrando e sem itens vazios.

    Parâmetros:
        dados: JSON da resposta.

    Retorna:
        Os textos.
    """
    if not isinstance(dados, list):
        return []
    return [" ".join(item.split()) for item in dados if isinstance(item, str) and item.strip()]


def _como_dict(valor: object) -> dict[str, Any]:
    """Devolve ``valor`` se for um dicionário; caso contrário, um dicionário vazio.

    Parâmetros:
        valor: qualquer valor lido do JSON.

    Retorna:
        O dicionário, ou ``{}``.
    """
    return valor if isinstance(valor, dict) else {}
