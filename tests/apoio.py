"""Dados fictícios e utilitários dos testes: eventos do webhook, assinatura e leitura do banco.

Nenhum dado desta suíte pertence a pessoas reais: o telefone usa o DDD 00, que
não existe, e os CPFs são números de exemplo com dígitos verificadores válidos.
O catálogo de teste usa nomes de modelos no formato da tabela FIPE, que não
são dados pessoais.
"""

import hashlib
import hmac
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NoReturn
from uuid import uuid4

from flask.testing import FlaskClient
from werkzeug.test import TestResponse

from chatbot import mensagens
from chatbot.armazenamento import conectar, inicializar_banco, salvar_catalogo, transacao
from chatbot.catalogo import ModeloMoto
from chatbot.conversa import ID_AUTORIZO
from chatbot.resposta import Resposta
from chatbot.whatsapp import ErroEnvioWhatsApp, Usuario

CHAVE_SECRETA_TESTE = "chave-secreta-ficticia"
TOKEN_VERIFICACAO_TESTE = "token-de-verificacao-ficticio"
TOKEN_ACESSO_TESTE = "token-de-acesso-ficticio"
ID_NUMERO_TESTE = "100000000000001"
TELEFONE_FICTICIO = "5500900000001"
BSUID_FICTICIO = "BR.0000000000000000001"
MENSAGEM_BOAS_VINDAS_TESTE = "Olá! Este é um atendimento de teste, que coleta dados fictícios."
PRIMEIRA_PERGUNTA = mensagens.PERGUNTA_AUTORIZACAO
"""Texto da primeira resposta: o pedido de autorização da consulta de crédito
(as boas-vindas vão antes, numa mensagem própria)."""

CPF_FICTICIO = "123.456.789-09"
CPF_FICTICIO_DIGITOS = "12345678909"
CPF_COM_ZEROS = "000.000.001-91"
CPF_COM_ZEROS_DIGITOS = "00000000191"
DATA_FICTICIA = "07/03/1990"
DATA_FICTICIA_ISO = "1990-03-07"
MODELO_FICTICIO = "Yamaha Fazer 250"
"""Descrição que corresponde a um único modelo do catálogo de teste."""
MODELO_FICTICIO_FIPE = "FZ25 250 FAZER FLEX"
CONDICAO_FICTICIA = "usada"
ANO_FICTICIO = "2021"
CEP_FICTICIO = "01310-100"
CEP_FICTICIO_DIGITOS = "01310100"
CELULAR_FICTICIO = "(11) 90000-0001"
CELULAR_FICTICIO_DIGITOS = "11900000001"
VALOR_FICTICIO = "18.500"
VALOR_FICTICIO_CENTAVOS = 1_850_000
ENTRADA_FICTICIA = "3.000"
ENTRADA_FICTICIA_CENTAVOS = 300_000

MODELOS_FICTICIOS = (
    ModeloMoto("80", "HONDA", "7525", "CG 160 START"),
    ModeloMoto("80", "HONDA", "8071", "CG 160 FAN Flex"),
    ModeloMoto("80", "HONDA", "11667", "CG 160 TITAN"),
    ModeloMoto("80", "HONDA", "8976", "CG 160 TITAN S Flex"),
    ModeloMoto("80", "HONDA", "10840", "CG 160 CARGO Flex"),
    ModeloMoto("80", "HONDA", "8602", "CG 160 TITAN 25TH ANNIVERSARY"),
    ModeloMoto("80", "HONDA", "11203", "NXR 160 BROS FLEX"),
    ModeloMoto("80", "HONDA", "10149", "PCX 160"),
    ModeloMoto("80", "HONDA", "5515", "BIZ 125 EX/ 125 EX FLEX"),
    ModeloMoto("80", "HONDA", "11201", "BIZ 125 KS/ 125 KS FLEX"),
    ModeloMoto("80", "HONDA", "11090", "POP 110i ES"),
    ModeloMoto("80", "HONDA", "2794", "CG 150 TITAN-ES"),
    ModeloMoto("80", "HONDA", "2788", "CG 125 TITAN"),
    ModeloMoto("101", "YAMAHA", "9011", "FZ25 250 FAZER FLEX"),
    ModeloMoto("101", "YAMAHA", "9300", "NMAX 160"),
    ModeloMoto("203", "HAOJUE", "9500", "DK 160"),
    ModeloMoto("203", "HAOJUE", "9501", "NK 160"),
    ModeloMoto("64", "BAJAJ", "10950", "DOMINAR NS160"),
)
"""Catálogo de teste. Com ele, "160" tem 12 candidatos de 7 famílias, "cg 160"
tem 6 versões e ``MODELO_FICTICIO`` tem um único candidato."""

MOMENTO_FIXO = datetime(2026, 11, 19, 15, 0, tzinfo=timezone.utc)
"""Instante fixo dos testes: 19/11/2026, ao meio-dia em São Paulo."""


def ambiente_de_teste(caminho_banco: Path) -> dict[str, str]:
    """Monta variáveis de ambiente fictícias para a configuração dos testes.

    Parâmetros:
        caminho_banco: arquivo SQLite temporário do teste.

    Retorna:
        Dicionário no formato de ``os.environ``.
    """
    return {
        "WHATSAPP_TOKEN_ACESSO": TOKEN_ACESSO_TESTE,
        "WHATSAPP_ID_NUMERO_TELEFONE": ID_NUMERO_TESTE,
        "WHATSAPP_CHAVE_SECRETA_APP": CHAVE_SECRETA_TESTE,
        "WHATSAPP_TOKEN_VERIFICACAO": TOKEN_VERIFICACAO_TESTE,
        "CAMINHO_BANCO_DADOS": str(caminho_banco),
        "MENSAGEM_BOAS_VINDAS": MENSAGEM_BOAS_VINDAS_TESTE,
    }


def relogio_fixo() -> datetime:
    """Relógio dos testes, que sempre devolve ``MOMENTO_FIXO``.

    Retorna:
        A data e a hora fixas dos testes.
    """
    return MOMENTO_FIXO


def preparar_catalogo(
    caminho_banco: Path, modelos: tuple[ModeloMoto, ...] = MODELOS_FICTICIOS
) -> None:
    """Cria o banco de teste e grava nele o catálogo de motos.

    Parâmetros:
        caminho_banco: arquivo SQLite do teste.
        modelos: modelos a gravar.

    Efeitos colaterais:
        Cria o banco, se necessário, e grava a tabela ``catalogo_motos``.
    """
    inicializar_banco(caminho_banco)
    with closing(conectar(caminho_banco)) as conexao, transacao(conexao):
        salvar_catalogo(conexao, modelos, MOMENTO_FIXO)


def novo_id_mensagem() -> str:
    """Gera um ID de mensagem único, no estilo dos IDs do WhatsApp.

    Retorna:
        Texto como ``"wamid.TESTE3f2a..."``.
    """
    return f"wamid.TESTE{uuid4().hex}"


def item_texto(
    texto: str,
    id_mensagem: str | None = None,
    telefone: str | None = TELEFONE_FICTICIO,
    id_usuario: str | None = BSUID_FICTICIO,
) -> dict[str, Any]:
    """Monta um item de ``messages[]`` do tipo texto, como a Meta envia.

    Parâmetros:
        texto: conteúdo da mensagem.
        id_mensagem: ID da mensagem; se omitido, um ID novo é gerado.
        telefone: valor do campo ``from``; ``None`` omite o campo.
        id_usuario: valor do campo ``from_user_id`` (BSUID); ``None`` omite o campo.

    Retorna:
        O item da lista ``messages``.
    """
    item = _item_base("text", id_mensagem, telefone, id_usuario)
    item["text"] = {"body": texto}
    return item


def item_interativo(
    id_opcao: str,
    titulo: str,
    tipo_resposta: str = "list_reply",
    id_mensagem: str | None = None,
    telefone: str | None = TELEFONE_FICTICIO,
    id_usuario: str | None = BSUID_FICTICIO,
) -> dict[str, Any]:
    """Monta um item de ``messages[]`` de toque num botão ou numa linha de lista.

    Parâmetros:
        id_opcao: identificador da opção tocada.
        titulo: título da opção tocada.
        tipo_resposta: ``list_reply`` (lista) ou ``button_reply`` (botão).
        id_mensagem: ID da mensagem; se omitido, um ID novo é gerado.
        telefone: valor do campo ``from``; ``None`` omite o campo.
        id_usuario: valor do campo ``from_user_id`` (BSUID); ``None`` omite o campo.

    Retorna:
        O item da lista ``messages``, no formato enviado pela Meta.
    """
    item = _item_base("interactive", id_mensagem, telefone, id_usuario)
    item["context"] = {"from": "15550000000", "id": "wamid.PERGUNTA"}
    item["interactive"] = {"type": tipo_resposta, tipo_resposta: {"id": id_opcao, "title": titulo}}
    return item


def item_sem_texto(
    tipo: str,
    id_mensagem: str | None = None,
    telefone: str | None = TELEFONE_FICTICIO,
    id_usuario: str | None = BSUID_FICTICIO,
) -> dict[str, Any]:
    """Monta um item de ``messages[]`` de mídia ou de outro tipo sem texto.

    Parâmetros:
        tipo: tipo da mensagem, como ``image``, ``audio`` ou ``reaction``.
        id_mensagem: ID da mensagem; se omitido, um ID novo é gerado.
        telefone: valor do campo ``from``; ``None`` omite o campo.
        id_usuario: valor do campo ``from_user_id`` (BSUID); ``None`` omite o campo.

    Retorna:
        O item da lista ``messages``.
    """
    item = _item_base(tipo, id_mensagem, telefone, id_usuario)
    item[tipo] = {"id": "300000000000001"}
    return item


def _item_base(
    tipo: str, id_mensagem: str | None, telefone: str | None, id_usuario: str | None
) -> dict[str, Any]:
    """Monta os campos comuns a todo item de ``messages[]``.

    Parâmetros:
        tipo: tipo da mensagem.
        id_mensagem: ID da mensagem; se ``None``, um ID novo é gerado.
        telefone: valor do campo ``from``; ``None`` omite o campo.
        id_usuario: valor do campo ``from_user_id``; ``None`` omite o campo.

    Retorna:
        O item com ID, data, tipo e remetente.
    """
    item: dict[str, Any] = {
        "id": id_mensagem or novo_id_mensagem(),
        "timestamp": "1795100000",
        "type": tipo,
    }
    if telefone is not None:
        item["from"] = telefone
    if id_usuario is not None:
        item["from_user_id"] = id_usuario
    return item


def montar_evento(*itens: dict[str, Any], id_numero: str = ID_NUMERO_TESTE) -> dict[str, Any]:
    """Monta um payload do webhook com os itens de mensagem informados.

    Parâmetros:
        itens: itens da lista ``messages``.
        id_numero: ``phone_number_id`` do número que recebeu as mensagens.

    Retorna:
        O payload no formato enviado pela Meta.
    """
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "200000000000001",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "15550000000",
                                "phone_number_id": id_numero,
                            },
                            "messages": list(itens),
                        },
                    }
                ],
            }
        ],
    }


def assinar(corpo: bytes, chave: str = CHAVE_SECRETA_TESTE) -> str:
    """Calcula o cabeçalho ``X-Hub-Signature-256`` da mesma forma que a Meta.

    Parâmetros:
        corpo: corpo da requisição.
        chave: chave secreta do app usada na assinatura.

    Retorna:
        O valor do cabeçalho, no formato ``sha256=<hex>``.
    """
    return "sha256=" + hmac.new(chave.encode("utf-8"), corpo, hashlib.sha256).hexdigest()


def postar_evento(
    cliente: FlaskClient, evento: dict[str, Any], chave: str = CHAVE_SECRETA_TESTE
) -> TestResponse:
    """Envia um evento ao webhook com a assinatura calculada.

    Parâmetros:
        cliente: cliente de testes do Flask.
        evento: payload do webhook.
        chave: chave usada para assinar o corpo.

    Retorna:
        A resposta HTTP do webhook.

    Efeitos colaterais:
        O aplicativo de teste processa o evento, o que pode gravar no banco
        temporário e guardar respostas no enviador falso.
    """
    corpo = json.dumps(evento).encode("utf-8")
    return cliente.post(
        "/webhook",
        data=corpo,
        headers={"X-Hub-Signature-256": assinar(corpo, chave), "Content-Type": "application/json"},
    )


class EnviadorFalso:
    """Substitui o cliente da Cloud API e guarda as respostas que seriam enviadas."""

    def __init__(self) -> None:
        """Começa sem respostas guardadas e com o envio funcionando."""
        self.enviadas: list[tuple[Usuario, Resposta]] = []
        self.falhar = False

    def enviar(self, usuario: Usuario, resposta: Resposta) -> None:
        """Guarda a resposta em vez de enviá-la.

        Parâmetros:
            usuario: destinatário da resposta.
            resposta: conteúdo da resposta, com as opções, se houver.

        Exceções:
            ErroEnvioWhatsApp: quando ``falhar`` é verdadeiro, para simular uma
                falha da Graph API.

        Efeitos colaterais:
            Acrescenta a resposta à lista ``enviadas``.
        """
        if self.falhar:
            raise ErroEnvioWhatsApp("HTTP 503 (falha simulada)")
        self.enviadas.append((usuario, resposta))

    @property
    def textos(self) -> list[str]:
        """Textos das respostas guardadas, na ordem em que foram enviadas.

        Retorna:
            Lista com o texto de cada resposta.
        """
        return [resposta.texto for _, resposta in self.enviadas]


class ConversaDeTeste:
    """Simula um usuário fictício conversando com o chatbot pelo webhook.

    Cada envio posta um evento assinado no aplicativo de teste, que grava no
    banco temporário e guarda a resposta no enviador falso.
    """

    def __init__(
        self,
        cliente: FlaskClient,
        enviador: EnviadorFalso,
        telefone: str | None = TELEFONE_FICTICIO,
        id_usuario: str | None = BSUID_FICTICIO,
    ) -> None:
        """Prepara a conversa de um usuário.

        Parâmetros:
            cliente: cliente de testes do Flask.
            enviador: substituto do cliente da Cloud API, que guarda as respostas.
            telefone: telefone enviado nos eventos; ``None`` o omite.
            id_usuario: BSUID enviado nos eventos; ``None`` o omite.
        """
        self.cliente = cliente
        self.enviador = enviador
        self.telefone = telefone
        self.id_usuario = id_usuario
        self.ultima_resposta: Resposta | None = None

    def enviar_texto(self, texto: str) -> str:
        """Envia uma mensagem de texto e devolve a resposta do chatbot.

        Parâmetros:
            texto: conteúdo da mensagem.

        Retorna:
            O texto da resposta enviada pelo chatbot; a resposta completa, com
            as opções, fica em ``ultima_resposta``.
        """
        return self._enviar(item_texto(texto, telefone=self.telefone, id_usuario=self.id_usuario))

    def tocar(self, id_opcao: str, titulo: str | None = None) -> str:
        """Toca numa opção (botão ou linha de lista) e devolve a resposta do chatbot.

        O tipo do toque segue a última resposta: botão, se ela tinha botões;
        lista, nos demais casos.

        Parâmetros:
            id_opcao: identificador da opção.
            titulo: título enviado no toque; se omitido, usa o título da opção
                na última resposta (ou o próprio identificador).

        Retorna:
            O texto da resposta enviada pelo chatbot.
        """
        anterior = self.ultima_resposta
        opcoes = (anterior.botoes + anterior.lista) if anterior is not None else ()
        if titulo is None:
            titulo = next((opcao.titulo for opcao in opcoes if opcao.id == id_opcao), id_opcao)
        tipo = "button_reply" if anterior is not None and anterior.botoes else "list_reply"
        return self._enviar(
            item_interativo(
                id_opcao, titulo, tipo, telefone=self.telefone, id_usuario=self.id_usuario
            )
        )

    def enviar_sem_texto(self, tipo: str = "image") -> str:
        """Envia uma mensagem de mídia (ou outro tipo sem texto) e devolve a resposta.

        Parâmetros:
            tipo: tipo da mensagem, como ``image`` ou ``audio``.

        Retorna:
            O texto da resposta enviada pelo chatbot.
        """
        return self._enviar(item_sem_texto(tipo, telefone=self.telefone, id_usuario=self.id_usuario))

    def iniciar(self, primeira_mensagem: str = "Oi") -> str:
        """Abre a coleta e autoriza a consulta de crédito tocando em "Autorizo".

        Parâmetros:
            primeira_mensagem: mensagem que abre a coleta, como ``Oi`` ou ``INICIAR``.

        Retorna:
            O texto da resposta ao toque, que deve ser a pergunta do CPF.
        """
        self.enviar_texto(primeira_mensagem)
        return self.tocar(ID_AUTORIZO)

    def ate_o_modelo(
        self,
        cpf: str = CPF_FICTICIO,
        data_nascimento: str = DATA_FICTICIA,
        cep: str = CEP_FICTICIO,
        primeira_mensagem: str = "Oi",
    ) -> str:
        """Responde da abertura até a pergunta do modelo da moto.

        Quando o usuário não tem telefone no evento (só BSUID), responde também
        a pergunta do celular.

        Parâmetros:
            cpf: resposta da etapa do CPF.
            data_nascimento: resposta da etapa da data de nascimento.
            cep: resposta da etapa do CEP.
            primeira_mensagem: mensagem que abre a coleta.

        Retorna:
            O texto da última resposta, que deve ser a pergunta do modelo.
        """
        self.iniciar(primeira_mensagem)
        self.enviar_texto(cpf)
        self.enviar_texto(data_nascimento)
        resposta = self.enviar_texto(cep)
        if self.telefone is None:
            resposta = self.enviar_texto(CELULAR_FICTICIO)
        return resposta

    def percorrer_coleta(
        self,
        primeira_mensagem: str = "Oi",
        cpf: str = CPF_FICTICIO,
        data_nascimento: str = DATA_FICTICIA,
        modelo: str = MODELO_FICTICIO,
        condicao: str = CONDICAO_FICTICIA,
        ano: str = ANO_FICTICIO,
        confirmacao: str = "sim",
        valor: str = VALOR_FICTICIO,
        entrada: str = ENTRADA_FICTICIA,
        cep: str = CEP_FICTICIO,
    ) -> list[str]:
        """Envia, em sequência, a mensagem inicial e todas as respostas da coleta.

        O modelo informado deve ter um único candidato no catálogo, para que
        o chatbot passe direto à pergunta da condição. A autorização é dada
        por escrito ("autorizo").

        Parâmetros:
            primeira_mensagem: mensagem que abre a coleta, como ``Oi`` ou ``INICIAR``.
            cpf: resposta da etapa do CPF.
            data_nascimento: resposta da etapa da data de nascimento.
            modelo: resposta da etapa do modelo.
            condicao: resposta da pergunta "0 km ou usada".
            ano: resposta da etapa do ano do modelo.
            confirmacao: resposta ao resumo dos dados da moto.
            valor: resposta da etapa do valor da moto.
            entrada: resposta da etapa da entrada.
            cep: resposta da etapa do CEP.

        Retorna:
            As respostas do chatbot, na ordem (11 quando há telefone no evento).
        """
        textos = [primeira_mensagem, "autorizo", cpf, data_nascimento, cep]
        if self.telefone is None:
            textos.append(CELULAR_FICTICIO)
        textos += [modelo, condicao, ano, valor, entrada, confirmacao]
        return [self.enviar_texto(texto) for texto in textos]

    def _enviar(self, item: dict[str, Any]) -> str:
        """Posta o evento e confere que o chatbot enviou exatamente uma resposta.

        Parâmetros:
            item: item da lista ``messages`` a enviar.

        Retorna:
            O texto da resposta enviada.

        Exceções:
            AssertionError: se o webhook não responder 200 ou se o número de
                respostas for diferente de um.

        Efeitos colaterais:
            Posta o evento no webhook (veja ``postar_evento``) e guarda a
            resposta em ``ultima_resposta``.
        """
        antes = len(self.enviador.enviadas)
        resposta = postar_evento(self.cliente, montar_evento(item))
        assert resposta.status_code == 200, resposta.get_data(as_text=True)
        novas = self.enviador.enviadas[antes:]
        assert len(novas) == 1, f"esperada 1 resposta, foram enviadas {len(novas)}"
        self.ultima_resposta = novas[0][1]
        return self.ultima_resposta.texto


def ler_sessao(caminho_banco: Path, remetente: str) -> dict[str, Any] | None:
    """Lê diretamente do SQLite a sessão de um remetente.

    Parâmetros:
        caminho_banco: arquivo do banco do teste.
        remetente: chave do remetente (BSUID ou telefone).

    Retorna:
        As colunas da sessão, ou ``None`` se ela não existir.
    """
    with closing(sqlite3.connect(caminho_banco)) as conexao:
        conexao.row_factory = sqlite3.Row
        linha = conexao.execute(
            "SELECT * FROM sessoes WHERE remetente = ?", (remetente,)
        ).fetchone()
    return dict(linha) if linha is not None else None


def etapa_atual(caminho_banco: Path, remetente: str = BSUID_FICTICIO) -> str | None:
    """Lê a etapa gravada para um remetente.

    Parâmetros:
        caminho_banco: arquivo do banco do teste.
        remetente: chave do remetente (BSUID ou telefone).

    Retorna:
        O nome da etapa, ou ``None`` se não houver sessão.
    """
    sessao = ler_sessao(caminho_banco, remetente)
    return sessao["etapa"] if sessao is not None else None


def ler_coletas(caminho_banco: Path) -> list[dict[str, Any]]:
    """Lê diretamente do SQLite todas as coletas, na ordem de gravação.

    Parâmetros:
        caminho_banco: arquivo do banco do teste.

    Retorna:
        As colunas de cada coleta, mais ``tipo_cpf`` com o tipo SQLite do CPF.
    """
    with closing(sqlite3.connect(caminho_banco)) as conexao:
        conexao.row_factory = sqlite3.Row
        linhas = conexao.execute(
            "SELECT *, typeof(cpf) AS tipo_cpf FROM coletas ORDER BY id"
        ).fetchall()
    return [dict(linha) for linha in linhas]


def falhar_ao_gravar(*args: object, **kwargs: object) -> NoReturn:
    """Substituto de ``salvar_coleta`` que simula uma falha do SQLite.

    Parâmetros:
        args: argumentos posicionais recebidos, ignorados.
        kwargs: argumentos nomeados recebidos, ignorados.

    Exceções:
        sqlite3.OperationalError: sempre.
    """
    raise sqlite3.OperationalError("falha simulada")


class ApiPanFalsa:
    """Substitui o cliente da API do PAN com respostas prontas e guarda as chamadas.

    Por padrão, o cliente é pré-aprovado sem exigir dados extras, o catálogo
    tem a Honda CG 160 com duas versões e a simulação devolve duas condições.
    """

    def __init__(self) -> None:
        """Prepara as respostas padrão."""
        from chatbot.pan import OpcaoFinanciamento, PreAnalise, ResultadoSimulacaoPan, VersaoPan

        self.farol = PreAnalise(
            2,
            "Pré-Aprovado",
            "Até R$ 12.373,00. Parcela até R$ 1.050,00. Prazo até 48x e zero de entrada.",
            {"CPF": True, "Data de Nascimento": False, "DDD/Celular": True, "Renda (mês)": False},
        )
        self.lista_marcas = ["HONDA", "YAMAHA"]
        self.lista_modelos = {"HONDA": ["CG 160", "NXR 160 BROS"], "YAMAHA": ["FAZER 250"]}
        self.lista_versoes = [
            VersaoPan("053081018", "TITAN S FLEXONE", 1_590_000),
            VersaoPan("053081020", "FAN FLEXONE", 1_450_000),
        ]
        self.resultado = ResultadoSimulacaoPan(
            "639cb668e782e60008484e6e",
            (
                OpcaoFinanciamento(24, 89_158, 300_000, 1.63, 3.83),
                OpcaoFinanciamento(48, 52_299, 300_000, 1.61, 2.81),
            ),
        )
        self.erro: Exception | None = None
        self.chamadas: list[tuple[str, object]] = []

    def _registrar(self, nome: str, argumento: object) -> None:
        """Guarda a chamada e lança o erro configurado, se houver.

        Parâmetros:
            nome: serviço chamado.
            argumento: principal argumento da chamada.
        """
        self.chamadas.append((nome, argumento))
        if self.erro is not None:
            raise self.erro

    def preanalise(self, cpf: str) -> Any:
        """Devolve o farol configurado.

        Parâmetros:
            cpf: CPF consultado.

        Retorna:
            O farol.
        """
        self._registrar("preanalise", cpf)
        return self.farol

    def marcas(self) -> list[str]:
        """Devolve as marcas configuradas.

        Retorna:
            As marcas.
        """
        self._registrar("marcas", None)
        return self.lista_marcas

    def modelos(self, marca: str) -> list[str]:
        """Devolve os modelos da marca.

        Parâmetros:
            marca: marca consultada.

        Retorna:
            Os modelos.
        """
        self._registrar("modelos", marca)
        return self.lista_modelos.get(marca, [])

    def versoes(self, marca: str, modelo: str, ano_modelo: int) -> list[Any]:
        """Devolve as versões configuradas.

        Parâmetros:
            marca: marca consultada.
            modelo: modelo consultado.
            ano_modelo: ano consultado.

        Retorna:
            As versões.
        """
        self._registrar("versoes", (marca, modelo, ano_modelo))
        return self.lista_versoes

    def simular(self, pedido: Any) -> Any:
        """Devolve o resultado configurado.

        Parâmetros:
            pedido: pedido de simulação.

        Retorna:
            O resultado.
        """
        self._registrar("simular", pedido)
        return self.resultado
