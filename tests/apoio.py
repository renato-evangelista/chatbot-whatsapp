"""Dados fictícios e utilitários dos testes: eventos do webhook, assinatura e leitura do banco.

Nenhum dado desta suíte pertence a pessoas reais: o telefone usa o DDD 00, que
não existe, e os CPFs são números de exemplo com dígitos verificadores válidos.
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
from chatbot.whatsapp import ErroEnvioWhatsApp, Usuario

CHAVE_SECRETA_TESTE = "chave-secreta-ficticia"
TOKEN_VERIFICACAO_TESTE = "token-de-verificacao-ficticio"
TOKEN_ACESSO_TESTE = "token-de-acesso-ficticio"
ID_NUMERO_TESTE = "100000000000001"
TELEFONE_FICTICIO = "5500900000001"
BSUID_FICTICIO = "BR.0000000000000000001"
MENSAGEM_BOAS_VINDAS_TESTE = "Olá! Este é um atendimento de teste, que coleta dados fictícios."
BOAS_VINDAS_COM_PERGUNTA = f"{MENSAGEM_BOAS_VINDAS_TESTE}\n\n{mensagens.PERGUNTA_CPF}"
"""Primeira resposta esperada: boas-vindas configuradas seguidas da pergunta do CPF."""

CPF_FICTICIO = "123.456.789-09"
CPF_FICTICIO_DIGITOS = "12345678909"
CPF_COM_ZEROS = "000.000.001-91"
CPF_COM_ZEROS_DIGITOS = "00000000191"
DATA_FICTICIA = "07/03/1990"
DATA_FICTICIA_ISO = "1990-03-07"
MODELO_FICTICIO = "Yamaha Fazer 250"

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
        self.enviadas: list[tuple[Usuario, str]] = []
        self.falhar = False

    def enviar_texto(self, usuario: Usuario, texto: str) -> None:
        """Guarda a resposta em vez de enviá-la.

        Parâmetros:
            usuario: destinatário da resposta.
            texto: conteúdo da resposta.

        Exceções:
            ErroEnvioWhatsApp: quando ``falhar`` é verdadeiro, para simular uma
                falha da Graph API.

        Efeitos colaterais:
            Acrescenta a resposta à lista ``enviadas``.
        """
        if self.falhar:
            raise ErroEnvioWhatsApp("HTTP 503 (falha simulada)")
        self.enviadas.append((usuario, texto))

    @property
    def textos(self) -> list[str]:
        """Textos das respostas guardadas, na ordem em que foram enviadas.

        Retorna:
            Lista com o texto de cada resposta.
        """
        return [texto for _, texto in self.enviadas]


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

    def enviar_texto(self, texto: str) -> str:
        """Envia uma mensagem de texto e devolve a resposta do chatbot.

        Parâmetros:
            texto: conteúdo da mensagem.

        Retorna:
            O texto da resposta enviada pelo chatbot.
        """
        return self._enviar(item_texto(texto, telefone=self.telefone, id_usuario=self.id_usuario))

    def enviar_sem_texto(self, tipo: str = "image") -> str:
        """Envia uma mensagem de mídia (ou outro tipo sem texto) e devolve a resposta.

        Parâmetros:
            tipo: tipo da mensagem, como ``image`` ou ``audio``.

        Retorna:
            O texto da resposta enviada pelo chatbot.
        """
        return self._enviar(item_sem_texto(tipo, telefone=self.telefone, id_usuario=self.id_usuario))

    def percorrer_coleta(
        self,
        primeira_mensagem: str = "Oi",
        cpf: str = CPF_FICTICIO,
        data_nascimento: str = DATA_FICTICIA,
        modelo: str = MODELO_FICTICIO,
    ) -> list[str]:
        """Envia, em sequência, a mensagem inicial e as três respostas da coleta.

        Parâmetros:
            primeira_mensagem: mensagem que abre a coleta, como ``Oi`` ou ``INICIAR``.
            cpf: resposta da etapa do CPF.
            data_nascimento: resposta da etapa da data de nascimento.
            modelo: resposta da etapa do modelo.

        Retorna:
            As quatro respostas do chatbot, na ordem.
        """
        return [
            self.enviar_texto(texto)
            for texto in (primeira_mensagem, cpf, data_nascimento, modelo)
        ]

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
            Posta o evento no webhook (veja ``postar_evento``).
        """
        antes = len(self.enviador.enviadas)
        resposta = postar_evento(self.cliente, montar_evento(item))
        assert resposta.status_code == 200, resposta.get_data(as_text=True)
        novas = self.enviador.enviadas[antes:]
        assert len(novas) == 1, f"esperada 1 resposta, foram enviadas {len(novas)}"
        return novas[0][1]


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
