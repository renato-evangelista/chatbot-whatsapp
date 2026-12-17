"""Integração com a WhatsApp Cloud API (Meta).

Reúne a validação da assinatura ``X-Hub-Signature-256``, a leitura das
mensagens recebidas pelo webhook (inclusive os toques em botões e listas) e o
envio de respostas de texto, de botões e de lista pela rota
``POST /<ID do número>/messages`` da Graph API.

Desde 2026 a Meta identifica cada usuário também por um BSUID (*business-scoped
user ID*), enviado em ``from_user_id``. O telefone (``from``) pode ser omitido
para quem adotou nome de usuário no WhatsApp; por isso o BSUID é a chave
preferida da sessão, e a resposta usa o campo ``recipient`` quando o telefone
não vem no evento.
"""

import hashlib
import hmac
import logging
from dataclasses import dataclass
from typing import Any, Protocol

import requests

from chatbot.resposta import (
    LIMITE_CORPO_BOTOES,
    LIMITE_CORPO_LISTA,
    LIMITE_DESCRICAO_LINHA,
    LIMITE_ROTULO_LISTA,
    LIMITE_TEXTO,
    LIMITE_TITULO_BOTAO,
    LIMITE_TITULO_LINHA,
    LIMITE_TITULO_SECAO,
    Resposta,
    encurtar,
)

logger = logging.getLogger(__name__)

URL_GRAPH_API = "https://graph.facebook.com"
PREFIXO_ASSINATURA = "sha256="
TEMPO_LIMITE_SEGUNDOS = (5.0, 15.0)
"""Tempo máximo para conectar à Graph API e para receber a resposta."""

TIPOS_IGNORADOS = frozenset({"reaction", "edit", "revoke", "system"})
"""Itens de ``messages[]`` que não são uma nova mensagem do usuário: reações,
edições, mensagens apagadas e avisos do sistema."""

RESPOSTAS_INTERATIVAS = frozenset({"button_reply", "list_reply"})
"""Valores de ``interactive.type`` para toques em botões e em linhas de lista."""


@dataclass(frozen=True)
class Usuario:
    """Identificação de um usuário do WhatsApp nos eventos da Cloud API.

    Atributos:
        id_usuario: BSUID do usuário (campo ``from_user_id``), quando informado.
        telefone: telefone do usuário (campo ``from``), quando informado.
    """

    id_usuario: str | None
    telefone: str | None

    def __post_init__(self) -> None:
        """Garante que exista ao menos uma forma de identificar o usuário.

        Exceções:
            ValueError: se o BSUID e o telefone estiverem ambos ausentes.
        """
        if not self.id_usuario and not self.telefone:
            raise ValueError("Informe o BSUID ou o telefone do usuário.")

    @property
    def chave(self) -> str:
        """Identificador estável usado como chave da sessão do usuário.

        Retorna:
            O BSUID, se houver; caso contrário, o telefone. A criação do objeto
            já garante que pelo menos um dos dois exista.
        """
        return self.id_usuario or self.telefone or ""


@dataclass(frozen=True)
class MensagemRecebida:
    """Mensagem recebida pelo webhook, já extraída do payload da Meta.

    Atributos:
        id_mensagem: ID único da mensagem no WhatsApp (``wamid...``), usado
            para descartar eventos reenviados.
        usuario: quem enviou a mensagem; é também o destinatário da resposta.
        tipo: tipo da mensagem, como ``text``, ``interactive`` ou ``image``.
        texto: conteúdo de uma mensagem de texto ou título da opção tocada;
            ``None`` para mídia e outros tipos sem texto.
        id_opcao: identificador da opção tocada (botão ou linha de lista);
            ``None`` nas demais mensagens.
    """

    id_mensagem: str
    usuario: Usuario
    tipo: str
    texto: str | None
    id_opcao: str | None = None


class ErroEnvioWhatsApp(Exception):
    """Falha ao enviar uma mensagem pela WhatsApp Cloud API.

    A mensagem da exceção traz apenas o status HTTP e os dados de erro
    devolvidos pela Meta, nunca o texto que seria enviado ao usuário.
    """


class EnviadorMensagens(Protocol):
    """Interface de quem envia as respostas; permite usar um substituto nos testes."""

    def enviar(self, usuario: Usuario, resposta: Resposta) -> None:
        """Envia uma resposta ao usuário: texto, botões ou lista.

        Parâmetros:
            usuario: destinatário da mensagem.
            resposta: conteúdo da mensagem e opções tocáveis, se houver.

        Exceções:
            ErroEnvioWhatsApp: se a mensagem não puder ser enviada.

        Efeitos colaterais:
            Envia uma mensagem pelo WhatsApp.
        """
        ...


class SessaoHttp(Protocol):
    """Parte da interface de ``requests.Session`` usada pelo cliente da Cloud API."""

    def post(self, url: str, **kwargs: Any) -> requests.Response:
        """Envia uma requisição HTTP POST.

        Parâmetros:
            url: endereço da requisição.
            kwargs: demais argumentos aceitos por ``requests.Session.post``.

        Retorna:
            A resposta HTTP.
        """
        ...


class ClienteWhatsApp:
    """Cliente da WhatsApp Cloud API para enviar mensagens de texto, de botões e de lista."""

    def __init__(
        self,
        token_acesso: str,
        id_numero_telefone: str,
        versao_api: str,
        sessao_http: SessaoHttp | None = None,
    ) -> None:
        """Prepara o cliente com as credenciais do número do WhatsApp Business.

        Parâmetros:
            token_acesso: token da Graph API com a permissão
                ``whatsapp_business_messaging``.
            id_numero_telefone: ID do número que envia as mensagens.
            versao_api: versão da Graph API, como ``v27.0``.
            sessao_http: sessão HTTP a usar; se omitida, é criada uma
                ``requests.Session``, que reaproveita as conexões.
        """
        self._url = f"{URL_GRAPH_API}/{versao_api}/{id_numero_telefone}/messages"
        self._cabecalhos = {"Authorization": f"Bearer {token_acesso}"}
        self._sessao_http: SessaoHttp = sessao_http or requests.Session()

    def enviar_texto(self, usuario: Usuario, texto: str) -> None:
        """Envia uma mensagem de texto ao usuário.

        Parâmetros:
            usuario: destinatário da mensagem.
            texto: conteúdo da mensagem (até 4.096 caracteres).

        Exceções:
            ErroEnvioWhatsApp: se a Graph API recusar a mensagem ou não puder
                ser alcançada.

        Efeitos colaterais:
            Faz uma requisição HTTPS à Graph API, que entrega a mensagem ao
            usuário pelo WhatsApp.
        """
        self.enviar(usuario, Resposta(texto))

    def enviar(self, usuario: Usuario, resposta: Resposta) -> None:
        """Envia uma resposta como mensagem de texto, de botões ou de lista.

        Usa o campo ``to`` com o telefone, quando a Meta o informou, ou o
        campo ``recipient`` com o BSUID, quando o telefone foi omitido. Textos
        acima dos limites da Meta são encurtados, para que a mensagem não
        seja recusada. O texto ``antes`` da resposta, se houver, vai numa
        mensagem de texto própria, enviada primeiro.

        Parâmetros:
            usuario: destinatário da mensagem.
            resposta: conteúdo da mensagem e opções tocáveis, se houver.

        Exceções:
            ErroEnvioWhatsApp: se a Graph API recusar a mensagem ou não puder
                ser alcançada.

        Efeitos colaterais:
            Faz uma ou duas requisições HTTPS à Graph API, que entrega as
            mensagens ao usuário pelo WhatsApp.
        """
        if resposta.antes:
            self._postar(usuario, montar_conteudo(Resposta(resposta.antes)))
        self._postar(usuario, montar_conteudo(resposta))

    def _postar(self, usuario: Usuario, conteudo: dict[str, Any]) -> None:
        """Envia uma mensagem já convertida para o formato da Cloud API.

        Parâmetros:
            usuario: destinatário da mensagem.
            conteudo: campos ``type`` e de conteúdo (veja ``montar_conteudo``).

        Exceções:
            ErroEnvioWhatsApp: se a Graph API recusar a mensagem ou não puder
                ser alcançada.
        """
        corpo: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            **conteudo,
        }
        if usuario.telefone:
            corpo["to"] = usuario.telefone
        else:
            corpo["recipient"] = usuario.id_usuario
        try:
            resposta = self._sessao_http.post(
                self._url,
                json=corpo,
                headers=self._cabecalhos,
                timeout=TEMPO_LIMITE_SEGUNDOS,
            )
        except requests.RequestException as erro:
            raise ErroEnvioWhatsApp(
                f"falha de comunicação com a Graph API ({type(erro).__name__})"
            ) from erro
        if not resposta.ok:
            raise ErroEnvioWhatsApp(_descrever_erro_da_api(resposta))


def montar_conteudo(resposta: Resposta) -> dict[str, Any]:
    """Converte uma resposta nos campos ``type`` e de conteúdo da Cloud API.

    Parâmetros:
        resposta: texto e, se houver, botões ou linhas de lista.

    Retorna:
        ``{"type": "text", "text": ...}`` para respostas sem opções, ou
        ``{"type": "interactive", "interactive": ...}`` com ``type`` igual a
        ``button`` ou ``list``. Todos os textos respeitam os limites da Meta.
    """
    if resposta.botoes:
        return {
            "type": "interactive",
            "interactive": {
                "type": "button",
                "body": {"text": encurtar(resposta.texto, LIMITE_CORPO_BOTOES)},
                "action": {
                    "buttons": [
                        {
                            "type": "reply",
                            "reply": {
                                "id": opcao.id,
                                "title": encurtar(opcao.titulo, LIMITE_TITULO_BOTAO),
                            },
                        }
                        for opcao in resposta.botoes
                    ]
                },
            },
        }
    if resposta.lista:
        linhas = []
        for opcao in resposta.lista:
            linha = {"id": opcao.id, "title": encurtar(opcao.titulo, LIMITE_TITULO_LINHA)}
            if opcao.descricao:
                linha["description"] = encurtar(opcao.descricao, LIMITE_DESCRICAO_LINHA)
            linhas.append(linha)
        return {
            "type": "interactive",
            "interactive": {
                "type": "list",
                "body": {"text": encurtar(resposta.texto, LIMITE_CORPO_LISTA)},
                "action": {
                    "button": encurtar(resposta.rotulo_lista, LIMITE_ROTULO_LISTA),
                    "sections": [
                        {
                            "title": encurtar(resposta.titulo_secao, LIMITE_TITULO_SECAO),
                            "rows": linhas,
                        }
                    ],
                },
            },
        }
    return {
        "type": "text",
        "text": {"preview_url": False, "body": encurtar(resposta.texto, LIMITE_TEXTO)},
    }


def assinatura_valida(corpo: bytes, cabecalho: str | None, chave_secreta_app: str) -> bool:
    """Confere a assinatura ``X-Hub-Signature-256`` de um evento do webhook.

    A Meta calcula um HMAC-SHA256 do corpo da requisição usando a chave
    secreta do app e envia o resultado em hexadecimal no cabeçalho, no formato
    ``sha256=<assinatura>``. O cálculo usa os bytes do corpo exatamente como
    chegaram, e a comparação é feita em tempo constante.

    Parâmetros:
        corpo: corpo bruto da requisição.
        cabecalho: valor do cabeçalho ``X-Hub-Signature-256``, se presente.
        chave_secreta_app: chave secreta do app (App Secret) no painel da Meta.

    Retorna:
        ``True`` se a assinatura conferir; ``False`` se estiver ausente,
        malformada ou diferente da esperada.
    """
    if not cabecalho or not cabecalho.startswith(PREFIXO_ASSINATURA):
        return False
    recebida = cabecalho[len(PREFIXO_ASSINATURA) :].strip().lower()
    esperada = hmac.new(chave_secreta_app.encode("utf-8"), corpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperada.encode("ascii"), recebida.encode("utf-8", "replace"))


def extrair_mensagens(payload: object, id_numero_telefone: str) -> list[MensagemRecebida]:
    """Extrai do payload do webhook as mensagens que o chatbot deve tratar.

    Considera apenas notificações do objeto ``whatsapp_business_account`` no
    campo ``messages`` destinadas ao número configurado. Ignora atualizações de
    status das mensagens enviadas (``statuses``), erros, reações, edições,
    mensagens apagadas e avisos do sistema.

    Parâmetros:
        payload: corpo JSON do webhook já convertido para objetos Python.
        id_numero_telefone: ID do número do WhatsApp Business configurado;
            eventos destinados a outros números são ignorados.

    Retorna:
        As mensagens na ordem do payload; lista vazia se não houver mensagens a
        tratar ou se o payload tiver formato inesperado.
    """
    dados = _como_dict(payload)
    if dados.get("object") != "whatsapp_business_account":
        return []
    mensagens: list[MensagemRecebida] = []
    for entrada in _como_lista(dados.get("entry")):
        for item_alteracao in _como_lista(_como_dict(entrada).get("changes")):
            alteracao = _como_dict(item_alteracao)
            if alteracao.get("field") != "messages":
                continue
            valor = _como_dict(alteracao.get("value"))
            itens = _como_lista(valor.get("messages"))
            numero = _como_dict(valor.get("metadata")).get("phone_number_id")
            if itens and numero != id_numero_telefone:
                logger.warning(
                    "Mensagens destinadas a outro número (phone_number_id=%s) ignoradas.",
                    numero,
                )
                continue
            for item in itens:
                mensagem = _converter_mensagem(item)
                if mensagem is not None:
                    mensagens.append(mensagem)
    return mensagens


def _converter_mensagem(item: object) -> MensagemRecebida | None:
    """Converte um item de ``messages[]`` do payload em ``MensagemRecebida``.

    Toques em botões (``button_reply``) e em linhas de lista (``list_reply``)
    chegam com ``type`` igual a ``interactive``; deles vêm o título da opção,
    usado como texto, e o identificador da opção. Os demais tipos sem texto
    (mídia, localização etc.) chegam com ``texto`` igual a ``None``.

    Parâmetros:
        item: elemento da lista ``messages`` do webhook.

    Retorna:
        A mensagem convertida, ou ``None`` se o item for de um tipo ignorado ou
        não tiver ID, tipo e remetente (BSUID ou telefone).
    """
    dados = _como_dict(item)
    id_mensagem = _texto_ou_nada(dados.get("id"))
    tipo = _texto_ou_nada(dados.get("type"))
    id_usuario = _texto_ou_nada(dados.get("from_user_id"))
    telefone = _texto_ou_nada(dados.get("from"))
    if id_mensagem is None or tipo is None or (id_usuario is None and telefone is None):
        logger.warning("Item de mensagem sem ID, tipo ou remetente ignorado.")
        return None
    if tipo in TIPOS_IGNORADOS:
        logger.debug("Mensagem %s do tipo %s ignorada.", id_mensagem, tipo)
        return None
    texto = None
    id_opcao = None
    if tipo == "text":
        corpo = _como_dict(dados.get("text")).get("body")
        texto = corpo if isinstance(corpo, str) else ""
    elif tipo == "interactive":
        interativo = _como_dict(dados.get("interactive"))
        subtipo = interativo.get("type")
        if subtipo in RESPOSTAS_INTERATIVAS:
            escolha = _como_dict(interativo.get(subtipo))
            id_opcao = _texto_ou_nada(escolha.get("id"))
            titulo = escolha.get("title")
            texto = titulo if isinstance(titulo, str) else ""
    return MensagemRecebida(id_mensagem, Usuario(id_usuario, telefone), tipo, texto, id_opcao)


def _descrever_erro_da_api(resposta: requests.Response) -> str:
    """Resume uma resposta de erro da Graph API para registro em log.

    Parâmetros:
        resposta: resposta HTTP com status de erro.

    Retorna:
        Texto com o status HTTP e, quando presentes, o código, o subcódigo, a
        descrição e o ``fbtrace_id`` informados pela Meta.
    """
    partes = [f"HTTP {resposta.status_code}"]
    try:
        conteudo = resposta.json()
    except ValueError:
        conteudo = None
    erro = _como_dict(_como_dict(conteudo).get("error"))
    for campo in ("code", "error_subcode", "message", "fbtrace_id"):
        if campo in erro:
            partes.append(f"{campo}={erro[campo]}")
    return ", ".join(partes)


def _como_dict(valor: object) -> dict[str, Any]:
    """Devolve ``valor`` se for um dicionário; caso contrário, um dicionário vazio.

    Parâmetros:
        valor: qualquer valor lido do payload.

    Retorna:
        O próprio dicionário, ou ``{}`` para outros tipos.
    """
    return valor if isinstance(valor, dict) else {}


def _como_lista(valor: object) -> list[Any]:
    """Devolve ``valor`` se for uma lista; caso contrário, uma lista vazia.

    Parâmetros:
        valor: qualquer valor lido do payload.

    Retorna:
        A própria lista, ou ``[]`` para outros tipos.
    """
    return valor if isinstance(valor, list) else []


def _texto_ou_nada(valor: object) -> str | None:
    """Devolve ``valor`` se for um texto não vazio; caso contrário, ``None``.

    Parâmetros:
        valor: qualquer valor lido do payload.

    Retorna:
        O texto, ou ``None`` para textos vazios e outros tipos.
    """
    return valor if isinstance(valor, str) and valor else None
