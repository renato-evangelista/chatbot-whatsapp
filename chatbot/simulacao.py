"""Simulação automática no PAN: versão do catálogo do banco, resultado e mensagem ao cliente.

As funções deste módulo não acessam banco de dados: recebem a coleta e um
cliente da API do PAN (``chatbot.pan.ClientePan`` ou um substituto nos
testes) e devolvem o resultado a gravar. O processo que percorre as coletas
pendentes fica em ``chatbot.simular_pan``.

Passos para cada coleta:

1. pré-análise do CPF: cliente não elegível encerra ali;
2. conferência dos campos que a pré-análise exige (ocupação e renda não são
   coletadas pelo chatbot; se forem exigidas, um atendente completa);
3. tradução da moto escolhida no catálogo da FIPE para o catálogo do PAN
   (marca, modelo e versão Molicar); sem correspondência segura, a coleta vai
   para revisão em vez de simular uma moto errada;
4. simulação com o valor informado pelo cliente (ou o valor de referência da
   versão, se ele não souber) e a entrada.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Protocol

from chatbot import mensagens
from chatbot.catalogo import normalizar, termos
from chatbot.pan import (
    CODIGO_NAO_ELEGIVEL,
    ErroPan,
    OpcaoFinanciamento,
    PedidoSimulacao,
    PreAnalise,
    ResultadoSimulacaoPan,
    VersaoPan,
)
from chatbot.validacao import formatar_reais

JANELA_DE_ATENDIMENTO = timedelta(hours=23, minutes=50)
"""Prazo para responder com mensagem livre depois da última mensagem do
cliente; a Meta permite 24 horas, com uma folga de 10 minutos."""


class Situacao(StrEnum):
    """Situação da simulação de uma coleta; o valor é gravado no banco."""

    SIMULADA = "simulada"
    NAO_ELEGIVEL = "nao_elegivel"
    SEM_OPCOES = "sem_opcoes"
    DADOS_PENDENTES = "dados_pendentes"
    REVISAO_VEICULO = "revisao_veiculo"
    ERRO = "erro"


@dataclass(frozen=True)
class ColetaParaSimular:
    """Dados de uma coleta concluída, prontos para a simulação.

    Atributos:
        id: identificador da coleta.
        remetente: chave do remetente (BSUID ou telefone).
        telefone: telefone do WhatsApp, quando a Meta o informou.
        celular: celular digitado pelo cliente (11 dígitos), quando a Meta não
            informou o telefone.
        cpf: CPF com 11 dígitos.
        data_nascimento: data de nascimento.
        cep: CEP com 8 dígitos.
        marca: marca escolhida (catálogo da FIPE).
        modelo: modelo com a versão, como na FIPE.
        ano_modelo: ano do modelo.
        zero_km: ``True`` para moto 0 km.
        valor_centavos: valor informado pelo cliente; ``None`` se ele não sabia.
        entrada_centavos: entrada informada (0 sem entrada).
        concluida_em: momento em que o cliente concluiu a coleta.
        tentativas_anteriores: simulações já tentadas para esta coleta.
    """

    id: int
    remetente: str
    telefone: str | None
    celular: str | None
    cpf: str
    data_nascimento: date
    cep: str
    marca: str
    modelo: str
    ano_modelo: int
    zero_km: bool
    valor_centavos: int | None
    entrada_centavos: int
    concluida_em: datetime
    tentativas_anteriores: int = 0


@dataclass(frozen=True)
class ResultadoSimulacaoColeta:
    """Resultado do processamento de uma coleta, a gravar na tabela ``simulacoes``.

    Atributos:
        situacao: situação final.
        detalhe: explicação para o atendente, sem dados pessoais.
        codigo_farol: código da pré-análise.
        descricao_farol: descrição da pré-análise.
        descricao_pre_aprovacao: texto do PAN com limites ou orientação.
        codigo_veiculo: código Molicar da versão usada.
        descricao_veiculo: marca, modelo e versão no catálogo do PAN.
        valor_venda_centavos: valor usado na simulação.
        identificador_simulacao: identificador devolvido pelo PAN.
        opcoes: condições aprovadas, por prazo.
    """

    situacao: Situacao
    detalhe: str | None = None
    codigo_farol: int | None = None
    descricao_farol: str | None = None
    descricao_pre_aprovacao: str | None = None
    codigo_veiculo: str | None = None
    descricao_veiculo: str | None = None
    valor_venda_centavos: int | None = None
    identificador_simulacao: str | None = None
    opcoes: tuple[OpcaoFinanciamento, ...] = ()


class ApiPan(Protocol):
    """Serviços do PAN usados na simulação (``chatbot.pan.ClientePan``)."""

    def preanalise(self, cpf: str) -> PreAnalise:
        """Consulta o farol de crédito do CPF."""
        ...

    def marcas(self) -> list[str]:
        """Lista as marcas do catálogo do PAN."""
        ...

    def modelos(self, marca: str) -> list[str]:
        """Lista os modelos de uma marca."""
        ...

    def versoes(self, marca: str, modelo: str, ano_modelo: int) -> list[VersaoPan]:
        """Lista as versões de um modelo no ano."""
        ...

    def simular(self, pedido: PedidoSimulacao) -> ResultadoSimulacaoPan:
        """Simula o financiamento."""
        ...


class CatalogoPan:
    """Guarda as consultas ao catálogo do PAN durante uma rodada de simulações."""

    def __init__(self, api: ApiPan) -> None:
        """Começa sem nada consultado.

        Parâmetros:
            api: cliente da API do PAN.
        """
        self._api = api
        self._marcas: list[str] | None = None
        self._modelos: dict[str, list[str]] = {}
        self._versoes: dict[tuple[str, str, int], list[VersaoPan]] = {}

    def marcas(self) -> list[str]:
        """Lista as marcas, consultando o PAN só na primeira vez.

        Retorna:
            As marcas.
        """
        if self._marcas is None:
            self._marcas = self._api.marcas()
        return self._marcas

    def modelos(self, marca: str) -> list[str]:
        """Lista os modelos de uma marca, consultando o PAN só na primeira vez.

        Parâmetros:
            marca: marca no catálogo do PAN.

        Retorna:
            Os modelos.
        """
        if marca not in self._modelos:
            self._modelos[marca] = self._api.modelos(marca)
        return self._modelos[marca]

    def versoes(self, marca: str, modelo: str, ano_modelo: int) -> list[VersaoPan]:
        """Lista as versões, consultando o PAN só na primeira vez para cada ano.

        Parâmetros:
            marca: marca no catálogo do PAN.
            modelo: modelo no catálogo do PAN.
            ano_modelo: ano do modelo.

        Retorna:
            As versões.
        """
        chave = (marca, modelo, ano_modelo)
        if chave not in self._versoes:
            self._versoes[chave] = self._api.versoes(marca, modelo, ano_modelo)
        return self._versoes[chave]


def processar_coleta(coleta: ColetaParaSimular, api: ApiPan, catalogo: CatalogoPan) -> ResultadoSimulacaoColeta:
    """Faz a pré-análise e a simulação de uma coleta e decide a situação.

    Parâmetros:
        coleta: dados da coleta.
        api: cliente da API do PAN.
        catalogo: consultas ao catálogo do PAN já feitas nesta rodada.

    Retorna:
        O resultado a gravar. Falhas de comunicação viram ``Situacao.ERRO``,
        para nova tentativa mais tarde.

    Efeitos colaterais:
        Consulta o crédito do cliente no PAN (pré-análise e simulação), com a
        autorização registrada na coleta.
    """
    celular = separar_celular(coleta)
    if celular is None:
        return ResultadoSimulacaoColeta(Situacao.DADOS_PENDENTES, "celular ausente ou inválido")
    try:
        return _simular(coleta, celular, api, catalogo)
    except ErroPan as erro:
        return ResultadoSimulacaoColeta(Situacao.ERRO, str(erro))


def _simular(
    coleta: ColetaParaSimular, celular: tuple[str, str], api: ApiPan, catalogo: CatalogoPan
) -> ResultadoSimulacaoColeta:
    """Executa os passos da simulação de uma coleta.

    Parâmetros:
        coleta: dados da coleta.
        celular: DDD e número do celular.
        api: cliente da API do PAN.
        catalogo: consultas ao catálogo do PAN já feitas nesta rodada.

    Retorna:
        O resultado a gravar.

    Exceções:
        ErroPan: se alguma chamada ao PAN falhar.
    """
    farol = api.preanalise(coleta.cpf)
    dados_farol = {
        "codigo_farol": farol.codigo,
        "descricao_farol": farol.descricao,
        "descricao_pre_aprovacao": farol.descricao_pre_aprovacao,
    }
    if not farol.elegivel:
        if farol.codigo == CODIGO_NAO_ELEGIVEL:
            return ResultadoSimulacaoColeta(Situacao.NAO_ELEGIVEL, **dados_farol)
        return ResultadoSimulacaoColeta(
            Situacao.ERRO, f"pré-análise sem decisão: {farol.descricao}", **dados_farol
        )
    faltando = campos_nao_coletados(farol.campos_requeridos)
    if faltando:
        return ResultadoSimulacaoColeta(
            Situacao.DADOS_PENDENTES, "o PAN exige: " + ", ".join(faltando), **dados_farol
        )
    marca = escolher_marca(catalogo.marcas(), coleta.marca)
    if marca is None:
        return ResultadoSimulacaoColeta(
            Situacao.REVISAO_VEICULO, f"marca {coleta.marca} não encontrada no PAN", **dados_farol
        )
    modelo = escolher_modelo(catalogo.modelos(marca), coleta.modelo)
    if modelo is None:
        return ResultadoSimulacaoColeta(
            Situacao.REVISAO_VEICULO, f"modelo {coleta.modelo} não encontrado no PAN", **dados_farol
        )
    versao = escolher_versao(catalogo.versoes(marca, modelo, coleta.ano_modelo), coleta.modelo, modelo)
    if versao is None:
        return ResultadoSimulacaoColeta(
            Situacao.REVISAO_VEICULO,
            f"versão de {marca} {modelo} {coleta.ano_modelo} sem correspondência segura no PAN",
            **dados_farol,
        )
    dados_veiculo = {
        "codigo_veiculo": versao.codigo,
        "descricao_veiculo": f"{marca} {modelo} {versao.descricao}",
    }
    valor = coleta.valor_centavos if coleta.valor_centavos is not None else versao.valor_centavos
    if valor is None:
        return ResultadoSimulacaoColeta(
            Situacao.DADOS_PENDENTES, "valor da moto desconhecido", **dados_farol, **dados_veiculo
        )
    if coleta.entrada_centavos >= valor:
        return ResultadoSimulacaoColeta(
            Situacao.DADOS_PENDENTES,
            "entrada igual ou maior que o valor da moto",
            valor_venda_centavos=valor,
            **dados_farol,
            **dados_veiculo,
        )
    resultado = api.simular(
        PedidoSimulacao(
            cpf=coleta.cpf,
            data_nascimento=coleta.data_nascimento,
            ddd=celular[0],
            celular=celular[1],
            cep=coleta.cep,
            codigo_veiculo=versao.codigo,
            ano_modelo=coleta.ano_modelo,
            zero_km=coleta.zero_km,
            valor_venda_centavos=valor,
            entrada_centavos=coleta.entrada_centavos,
        )
    )
    situacao = Situacao.SIMULADA if resultado.opcoes else Situacao.SEM_OPCOES
    return ResultadoSimulacaoColeta(
        situacao,
        "; ".join(resultado.mensagens) or None,
        valor_venda_centavos=valor,
        identificador_simulacao=resultado.identificador,
        opcoes=resultado.opcoes,
        **dados_farol,
        **dados_veiculo,
    )


def separar_celular(coleta: ColetaParaSimular) -> tuple[str, str] | None:
    """Obtém o DDD e o número do celular para a simulação.

    Usa o celular digitado pelo cliente ou, na falta dele, o telefone do
    WhatsApp (que vem com o código do país, 55). Números antigos com 8
    dígitos ganham o 9 na frente, como todos os celulares brasileiros hoje.

    Parâmetros:
        coleta: dados da coleta.

    Retorna:
        DDD e número com 9 dígitos, ou ``None`` se não houver celular
        brasileiro válido.
    """
    digitos = coleta.celular or coleta.telefone or ""
    if not digitos.isdigit():
        return None
    if len(digitos) in (12, 13) and digitos.startswith("55"):
        digitos = digitos[2:]
    ddd, numero = digitos[:2], digitos[2:]
    if len(numero) == 8 and numero[0] in "6789":
        numero = "9" + numero
    if len(ddd) != 2 or "0" in ddd or len(numero) != 9 or numero[0] != "9":
        return None
    return ddd, numero


def campos_nao_coletados(campos_requeridos: dict[str, bool]) -> list[str]:
    """Lista os campos que o PAN exige e que o chatbot não coleta.

    O chatbot envia CPF, data de nascimento e celular; ocupação, renda ou
    qualquer campo desconhecido exigido pela pré-análise ficam pendentes.

    Parâmetros:
        campos_requeridos: campos da pré-análise e se são exigidos.

    Retorna:
        Os nomes dos campos exigidos que faltam.
    """
    enviados = ("cpf", "data de nascimento", "ddd celular")
    return [
        campo
        for campo, requerido in campos_requeridos.items()
        if requerido and not normalizar(campo).startswith(enviados)
    ]


def escolher_marca(marcas_pan: Iterable[str], marca: str) -> str | None:
    """Encontra no catálogo do PAN a marca escolhida pelo cliente.

    Parâmetros:
        marcas_pan: marcas do catálogo do PAN.
        marca: marca no catálogo da FIPE, como ``"HONDA"``.

    Retorna:
        A marca como o PAN a escreve, ou ``None`` se não houver uma igual
        (desconsiderando maiúsculas, acentos e pontuação).
    """
    procurada = normalizar(marca)
    iguais = [nome for nome in marcas_pan if normalizar(nome) == procurada]
    return iguais[0] if len(iguais) == 1 else None


def escolher_modelo(modelos_pan: Iterable[str], modelo_fipe: str) -> str | None:
    """Encontra no catálogo do PAN o modelo correspondente ao nome da FIPE.

    Um modelo do PAN corresponde quando todos os termos dele aparecem no
    nome da FIPE (``"CG 160"`` corresponde a ``"CG 160 TITAN S Flex"``).
    Entre vários, vale o mais específico (com mais termos).

    Parâmetros:
        modelos_pan: modelos de uma marca no catálogo do PAN.
        modelo_fipe: nome do modelo com a versão, como na FIPE.

    Retorna:
        O modelo como o PAN o escreve, ou ``None`` se nenhum corresponder ou
        se houver empate entre os mais específicos.
    """
    termos_fipe = set(termos(modelo_fipe))
    candidatos = [
        (len(set(termos(nome))), nome)
        for nome in modelos_pan
        if termos(nome) and set(termos(nome)) <= termos_fipe
    ]
    if not candidatos:
        return None
    candidatos.sort(reverse=True)
    if len(candidatos) > 1 and candidatos[0][0] == candidatos[1][0]:
        return None
    return candidatos[0][1]


def escolher_versao(versoes: list[VersaoPan], modelo_fipe: str, modelo_pan: str) -> VersaoPan | None:
    """Escolhe a versão Molicar que corresponde à versão escolhida na FIPE.

    Compara os termos que a FIPE usa para a versão (o nome sem o modelo do
    PAN, como "TITAN S") com a descrição de cada versão Molicar. Só aceita
    uma versão claramente melhor que as outras.

    Parâmetros:
        versoes: versões do modelo no ano, no catálogo do PAN.
        modelo_fipe: nome do modelo com a versão, como na FIPE.
        modelo_pan: nome do modelo no catálogo do PAN.

    Retorna:
        A versão, ou ``None`` se não houver versões ou se a melhor empatar
        com outra.
    """
    if len(versoes) == 1:
        return versoes[0]
    if not versoes:
        return None
    da_versao = set(termos(modelo_fipe)) - set(termos(modelo_pan))
    pontuadas = sorted(
        ((len(da_versao & set(termos(versao.descricao))), versao) for versao in versoes),
        key=lambda par: -par[0],
    )
    melhor, segunda = pontuadas[0][0], pontuadas[1][0]
    if melhor == 0 or melhor == segunda:
        return None
    return pontuadas[0][1]


def dentro_da_janela(coleta: ColetaParaSimular, agora: datetime) -> bool:
    """Indica se ainda dá para responder ao cliente com mensagem livre.

    Parâmetros:
        coleta: coleta, com o momento da última mensagem do cliente.
        agora: data e hora atuais, com fuso horário.

    Retorna:
        ``True`` se a conclusão da coleta foi há menos de
        ``JANELA_DE_ATENDIMENTO``.
    """
    return agora - coleta.concluida_em < JANELA_DE_ATENDIMENTO


def mensagem_ao_cliente(coleta: ColetaParaSimular, resultado: ResultadoSimulacaoColeta) -> str | None:
    """Redige a mensagem com o resultado da simulação para o cliente.

    Parâmetros:
        coleta: coleta simulada.
        resultado: resultado da simulação.

    Retorna:
        O texto para simulações feitas, clientes não elegíveis e simulações
        sem condições; ``None`` nas demais situações, que ficam com um
        atendente.
    """
    if resultado.situacao is Situacao.NAO_ELEGIVEL:
        return mensagens.SIMULACAO_NAO_ELEGIVEL
    if resultado.situacao is Situacao.SEM_OPCOES:
        return mensagens.SIMULACAO_SEM_OPCOES
    if resultado.situacao is not Situacao.SIMULADA or resultado.valor_venda_centavos is None:
        return None
    entrada = (
        formatar_reais(coleta.entrada_centavos) if coleta.entrada_centavos else mensagens.SEM_ENTRADA
    )
    linhas = [
        mensagens.SIMULACAO_FEITA.format(moto=f"{coleta.marca} {coleta.modelo} {coleta.ano_modelo}"),
        "",
        mensagens.SIMULACAO_VALOR.format(valor=formatar_reais(resultado.valor_venda_centavos)),
        mensagens.SIMULACAO_ENTRADA.format(entrada=entrada),
        "",
    ]
    for opcao in resultado.opcoes:
        parcela = formatar_reais(opcao.parcela_centavos)
        if opcao.cet_mes is None:
            linhas.append(mensagens.SIMULACAO_PARCELA_SEM_CET.format(prazo=opcao.prazo, parcela=parcela))
        else:
            linhas.append(
                mensagens.SIMULACAO_PARCELA.format(
                    prazo=opcao.prazo, parcela=parcela, cet=_porcentagem(opcao.cet_mes)
                )
            )
    juros = [opcao.juros_mes for opcao in resultado.opcoes if opcao.juros_mes is not None]
    if juros:
        linhas += [
            "",
            mensagens.SIMULACAO_JUROS.format(
                minimo=_porcentagem(min(juros)), maximo=_porcentagem(max(juros))
            ),
        ]
    linhas += ["", mensagens.SIMULACAO_AVISO]
    return "\n".join(linhas)


def _porcentagem(valor: float) -> str:
    """Formata uma taxa percentual com vírgula decimal.

    Parâmetros:
        valor: taxa, como ``1.64``.

    Retorna:
        Texto como ``"1,64%"``.
    """
    return f"{valor:.2f}".replace(".", ",") + "%"
