"""Testes da integração com a Cloud API: assinatura, leitura do payload e envio de mensagens."""

import json
from typing import Any

import pytest
import requests

from chatbot.resposta import Opcao, Resposta, encurtar
from chatbot.whatsapp import (
    ClienteWhatsApp,
    ErroEnvioWhatsApp,
    MensagemRecebida,
    Usuario,
    assinatura_valida,
    extrair_mensagens,
)
from tests.apoio import (
    BSUID_FICTICIO,
    CHAVE_SECRETA_TESTE,
    ID_NUMERO_TESTE,
    TELEFONE_FICTICIO,
    TOKEN_ACESSO_TESTE,
    assinar,
    item_interativo,
    item_sem_texto,
    item_texto,
    montar_evento,
)

URL_ENVIO = f"https://graph.facebook.com/v27.0/{ID_NUMERO_TESTE}/messages"


class SessaoHttpFalsa:
    """Substitui ``requests.Session``: guarda as requisições e devolve um resultado pronto."""

    def __init__(self, resultado: requests.Response | requests.RequestException) -> None:
        """Define o que cada chamada a ``post`` vai produzir.

        Parâmetros:
            resultado: resposta a devolver ou exceção de rede a lançar.
        """
        self.resultado = resultado
        self.chamadas: list[tuple[str, dict[str, Any]]] = []

    def post(self, url: str, **kwargs: Any) -> requests.Response:
        """Registra a requisição e devolve o resultado configurado.

        Parâmetros:
            url: endereço chamado.
            kwargs: demais argumentos da requisição (``json``, ``headers``...).

        Retorna:
            A resposta configurada.

        Exceções:
            requests.RequestException: quando configurada para simular falha de rede.

        Efeitos colaterais:
            Acrescenta a requisição à lista ``chamadas``.
        """
        self.chamadas.append((url, kwargs))
        if isinstance(self.resultado, requests.RequestException):
            raise self.resultado
        return self.resultado


def criar_resposta(status: int, conteudo: object) -> requests.Response:
    """Monta uma resposta HTTP da Graph API com corpo JSON.

    Parâmetros:
        status: código de status HTTP.
        conteudo: objeto a serializar como JSON no corpo.

    Retorna:
        A resposta pronta.
    """
    resposta = requests.Response()
    resposta.status_code = status
    resposta._content = json.dumps(conteudo).encode("utf-8")
    resposta.headers["Content-Type"] = "application/json"
    return resposta


def criar_cliente(resultado: requests.Response | requests.RequestException) -> tuple[ClienteWhatsApp, SessaoHttpFalsa]:
    """Cria o cliente da Cloud API ligado a uma sessão HTTP falsa.

    Parâmetros:
        resultado: resposta ou exceção que a sessão falsa vai produzir.

    Retorna:
        O cliente e a sessão falsa, para inspecionar as requisições.
    """
    sessao = SessaoHttpFalsa(resultado)
    return ClienteWhatsApp(TOKEN_ACESSO_TESTE, ID_NUMERO_TESTE, "v27.0", sessao_http=sessao), sessao


def test_assinatura_correta_e_aceita() -> None:
    """A assinatura calculada com a chave secreta do app é aceita."""
    corpo = json.dumps(montar_evento(item_texto("Olá, ação"))).encode()
    assert assinatura_valida(corpo, assinar(corpo), CHAVE_SECRETA_TESTE)
    assert assinatura_valida(corpo, assinar(corpo).upper().replace("SHA256=", "sha256="), CHAVE_SECRETA_TESTE)


@pytest.mark.parametrize(
    "cabecalho", [None, "", "sha256=", "sha256=abc", "sha1=" + "0" * 40, "sha256=" + "0" * 64, "sha256=çãõ"]
)
def test_assinatura_ausente_ou_malformada_e_recusada(cabecalho: str | None) -> None:
    """Cabeçalhos ausentes, com outro algoritmo ou com valor errado não passam, sem gerar erro.

    Parâmetros:
        cabecalho: valor do cabeçalho ``X-Hub-Signature-256``.
    """
    assert not assinatura_valida(b"{}", cabecalho, CHAVE_SECRETA_TESTE)


def test_extrai_mensagem_de_texto_com_bsuid_e_telefone() -> None:
    """Lê ID, tipo, texto e as duas identificações do usuário; o BSUID é a chave."""
    evento = montar_evento(item_texto("Oi", id_mensagem="wamid.TEXTO"))
    assert extrair_mensagens(evento, ID_NUMERO_TESTE) == [
        MensagemRecebida("wamid.TEXTO", Usuario(BSUID_FICTICIO, TELEFONE_FICTICIO), "text", "Oi")
    ]
    assert Usuario(BSUID_FICTICIO, TELEFONE_FICTICIO).chave == BSUID_FICTICIO
    assert Usuario(None, TELEFONE_FICTICIO).chave == TELEFONE_FICTICIO


def test_extrai_midia_sem_texto() -> None:
    """Mensagens de mídia chegam com ``texto`` igual a ``None``."""
    [mensagem] = extrair_mensagens(montar_evento(item_sem_texto("image")), ID_NUMERO_TESTE)
    assert (mensagem.tipo, mensagem.texto) == ("image", None)


@pytest.mark.parametrize("tipo_resposta", ["list_reply", "button_reply"])
def test_extrai_toque_em_lista_ou_botao(tipo_resposta: str) -> None:
    """O título da opção vira o texto, e o identificador da opção acompanha a mensagem.

    Parâmetros:
        tipo_resposta: ``list_reply`` ou ``button_reply``.
    """
    item = item_interativo("modelo:80:11667", "CG 160 TITAN", tipo_resposta, id_mensagem="wamid.TOQUE")
    assert extrair_mensagens(montar_evento(item), ID_NUMERO_TESTE) == [
        MensagemRecebida(
            "wamid.TOQUE",
            Usuario(BSUID_FICTICIO, TELEFONE_FICTICIO),
            "interactive",
            "CG 160 TITAN",
            "modelo:80:11667",
        )
    ]


def test_interativo_de_outro_tipo_fica_sem_texto() -> None:
    """Respostas interativas que não são toques em botões ou listas são tratadas como mídia."""
    item = item_interativo("x", "y")
    item["interactive"] = {"type": "nfm_reply", "nfm_reply": {"response_json": "{}"}}
    [mensagem] = extrair_mensagens(montar_evento(item), ID_NUMERO_TESTE)
    assert (mensagem.texto, mensagem.id_opcao) == (None, None)


def test_texto_sem_corpo_vira_texto_vazio() -> None:
    """Um item de texto sem ``text.body`` é tratado como resposta vazia."""
    item = item_texto("Oi")
    del item["text"]
    [mensagem] = extrair_mensagens(montar_evento(item), ID_NUMERO_TESTE)
    assert mensagem.texto == ""


@pytest.mark.parametrize("campo_removido", ["id", "type"])
def test_item_sem_id_ou_tipo_e_ignorado(campo_removido: str) -> None:
    """Itens sem ID ou sem tipo não podem ser deduplicados nem tratados.

    Parâmetros:
        campo_removido: campo retirado do item.
    """
    item = item_texto("Oi")
    del item[campo_removido]
    assert extrair_mensagens(montar_evento(item), ID_NUMERO_TESTE) == []


def test_item_sem_bsuid_e_sem_telefone_e_ignorado() -> None:
    """Sem nenhuma identificação do remetente não há como responder."""
    item = item_texto("Oi", telefone=None, id_usuario=None)
    assert extrair_mensagens(montar_evento(item), ID_NUMERO_TESTE) == []


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        "texto",
        {},
        {"object": "page", "entry": []},
        {"object": "whatsapp_business_account", "entry": "inesperado"},
        {"object": "whatsapp_business_account", "entry": [{"changes": [{"field": "messages", "value": 1}]}]},
        {"object": "whatsapp_business_account", "entry": [{"changes": [None, 42]}]},
    ],
)
def test_payload_malformado_nao_gera_mensagens(payload: object) -> None:
    """Formatos inesperados são ignorados sem lançar exceções.

    Parâmetros:
        payload: corpo JSON fora do formato esperado.
    """
    assert extrair_mensagens(payload, ID_NUMERO_TESTE) == []


def test_usuario_sem_identificacao_e_invalido() -> None:
    """Um usuário precisa de BSUID ou telefone."""
    with pytest.raises(ValueError):
        Usuario(None, None)


def test_envio_por_telefone_usa_o_campo_to() -> None:
    """Com telefone disponível, a requisição segue o formato de mensagem de texto da Cloud API."""
    cliente, sessao = criar_cliente(criar_resposta(200, {"messages": [{"id": "wamid.ENVIADA"}]}))
    cliente.enviar_texto(Usuario(BSUID_FICTICIO, TELEFONE_FICTICIO), "Qual é o seu CPF?")

    [(url, argumentos)] = sessao.chamadas
    assert url == URL_ENVIO
    assert argumentos["headers"] == {"Authorization": f"Bearer {TOKEN_ACESSO_TESTE}"}
    assert argumentos["json"] == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": TELEFONE_FICTICIO,
        "type": "text",
        "text": {"preview_url": False, "body": "Qual é o seu CPF?"},
    }
    assert argumentos["timeout"]


def test_envio_sem_telefone_usa_o_campo_recipient() -> None:
    """Sem telefone, a mensagem é endereçada ao BSUID pelo campo ``recipient``."""
    cliente, sessao = criar_cliente(criar_resposta(200, {"messages": [{"id": "wamid.ENVIADA"}]}))
    cliente.enviar_texto(Usuario(BSUID_FICTICIO, None), "Qual é o seu CPF?")

    corpo = sessao.chamadas[0][1]["json"]
    assert corpo["recipient"] == BSUID_FICTICIO
    assert "to" not in corpo


def test_envio_de_botoes_segue_o_formato_da_cloud_api() -> None:
    """Botões de resposta vão como mensagem interativa do tipo ``button``."""
    cliente, sessao = criar_cliente(criar_resposta(200, {"messages": [{"id": "wamid.ENVIADA"}]}))
    resposta = Resposta(
        "A moto é 0 km ou usada?", botoes=(Opcao("condicao:0km", "0 km"), Opcao("condicao:usada", "Usada"))
    )
    cliente.enviar(Usuario(BSUID_FICTICIO, TELEFONE_FICTICIO), resposta)

    assert sessao.chamadas[0][1]["json"] == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": TELEFONE_FICTICIO,
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": "A moto é 0 km ou usada?"},
            "action": {
                "buttons": [
                    {"type": "reply", "reply": {"id": "condicao:0km", "title": "0 km"}},
                    {"type": "reply", "reply": {"id": "condicao:usada", "title": "Usada"}},
                ]
            },
        },
    }


def test_envio_de_lista_segue_o_formato_da_cloud_api() -> None:
    """Listas vão como mensagem interativa do tipo ``list``, com uma seção; sem telefone, usa o BSUID."""
    cliente, sessao = criar_cliente(criar_resposta(200, {"messages": [{"id": "wamid.ENVIADA"}]}))
    resposta = Resposta(
        "Qual é a versão da CG 160?",
        lista=(Opcao("modelo:80:1", "CG 160 START"), Opcao("nenhum", "Nenhum destes", "Outro modelo")),
        rotulo_lista="Ver versões",
        titulo_secao="Versões",
    )
    cliente.enviar(Usuario(BSUID_FICTICIO, None), resposta)

    corpo = sessao.chamadas[0][1]["json"]
    assert corpo["recipient"] == BSUID_FICTICIO
    assert "to" not in corpo
    assert corpo["type"] == "interactive"
    assert corpo["interactive"] == {
        "type": "list",
        "body": {"text": "Qual é a versão da CG 160?"},
        "action": {
            "button": "Ver versões",
            "sections": [
                {
                    "title": "Versões",
                    "rows": [
                        {"id": "modelo:80:1", "title": "CG 160 START"},
                        {"id": "nenhum", "title": "Nenhum destes", "description": "Outro modelo"},
                    ],
                }
            ],
        },
    }


def test_textos_acima_dos_limites_da_meta_sao_encurtados() -> None:
    """Títulos, descrições e corpo longos são cortados com reticências, em vez de recusados."""
    cliente, sessao = criar_cliente(criar_resposta(200, {"messages": [{"id": "wamid.ENVIADA"}]}))
    cliente.enviar(
        Usuario(BSUID_FICTICIO, TELEFONE_FICTICIO),
        Resposta("x" * 2000, botoes=(Opcao("a", "Um título de botão comprido demais"),)),
    )
    cliente.enviar(
        Usuario(BSUID_FICTICIO, TELEFONE_FICTICIO),
        Resposta("Escolha", lista=(Opcao("b", "T" * 30, "D" * 80),), rotulo_lista="R" * 25),
    )
    botoes = sessao.chamadas[0][1]["json"]["interactive"]
    assert len(botoes["body"]["text"]) == 1024
    assert botoes["action"]["buttons"][0]["reply"]["title"] == "Um título de botão…"
    lista = sessao.chamadas[1][1]["json"]["interactive"]
    linha = lista["action"]["sections"][0]["rows"][0]
    assert (len(linha["title"]), len(linha["description"]), len(lista["action"]["button"])) == (
        24,
        72,
        20,
    )


def test_texto_antes_vai_numa_mensagem_propria() -> None:
    """As boas-vindas vão primeiro, como texto, sem ocupar o limite do corpo dos botões."""
    cliente, sessao = criar_cliente(criar_resposta(200, {"messages": [{"id": "wamid.ENVIADA"}]}))
    cliente.enviar(
        Usuario(BSUID_FICTICIO, TELEFONE_FICTICIO),
        Resposta("Você autoriza?", botoes=(Opcao("autorizacao:sim", "Autorizo"),), antes="Olá!"),
    )
    primeira, segunda = (chamada[1]["json"] for chamada in sessao.chamadas)
    assert (primeira["type"], primeira["text"]["body"]) == ("text", "Olá!")
    assert (segunda["type"], segunda["interactive"]["body"]["text"]) == ("interactive", "Você autoriza?")


def test_resposta_recusa_opcoes_alem_do_limite() -> None:
    """Mais de três botões, mais de dez linhas ou botões e lista juntos são erros de programação."""
    opcao = Opcao("a", "A")
    with pytest.raises(ValueError):
        Resposta("x", botoes=(opcao,) * 4)
    with pytest.raises(ValueError):
        Resposta("x", lista=(opcao,) * 11)
    with pytest.raises(ValueError):
        Resposta("x", botoes=(opcao,), lista=(opcao,))


def test_encurtar_respeita_o_limite_contando_as_reticencias() -> None:
    """O texto cortado tem no máximo o limite, já com as reticências."""
    assert encurtar("abcdef", 6) == "abcdef"
    assert encurtar("abcdefg", 6) == "abcde…"
    assert encurtar("abc  defg", 6) == "abc…"


def test_erro_da_api_vira_excecao_sem_o_texto_enviado() -> None:
    """O erro traz status e código da Meta, mas não o conteúdo da mensagem."""
    erro_meta = {
        "error": {
            "message": "(#131030) Recipient phone number not in allowed list",
            "type": "OAuthException",
            "code": 131030,
            "error_subcode": 2655007,
            "fbtrace_id": "ATRACEFICTICIO",
        }
    }
    cliente, _ = criar_cliente(criar_resposta(400, erro_meta))
    with pytest.raises(ErroEnvioWhatsApp) as erro:
        cliente.enviar_texto(Usuario(BSUID_FICTICIO, TELEFONE_FICTICIO), "conteúdo reservado")
    descricao = str(erro.value)
    assert "HTTP 400" in descricao
    assert "code=131030" in descricao
    assert "fbtrace_id=ATRACEFICTICIO" in descricao
    assert "conteúdo reservado" not in descricao


def test_erro_sem_corpo_json_informa_o_status() -> None:
    """Respostas de erro sem JSON (como páginas de erro de proxy) ainda geram exceção."""
    resposta = requests.Response()
    resposta.status_code = 502
    resposta._content = b"<html>Bad Gateway</html>"
    cliente, _ = criar_cliente(resposta)
    with pytest.raises(ErroEnvioWhatsApp, match="HTTP 502"):
        cliente.enviar_texto(Usuario(BSUID_FICTICIO, TELEFONE_FICTICIO), "Olá")


def test_falha_de_rede_vira_excecao() -> None:
    """Erros de conexão são convertidos em ``ErroEnvioWhatsApp``."""
    cliente, _ = criar_cliente(requests.ConnectionError("sem rede"))
    with pytest.raises(ErroEnvioWhatsApp, match="ConnectionError"):
        cliente.enviar_texto(Usuario(BSUID_FICTICIO, TELEFONE_FICTICIO), "Olá")
