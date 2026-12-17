"""Regras do fluxo de conversa: etapas, comandos e respostas do chatbot.

As funções deste módulo são puras: recebem o estado atual, a mensagem e o
catálogo de motos e devolvem o novo estado e a resposta, sem acessar banco de
dados nem rede. A gravação fica concentrada em ``chatbot.atendimento``.

Ordem das perguntas: autorização da consulta de crédito (sem ela, nada é
coletado), CPF, data de nascimento, CEP, celular (só quando a Meta não informa
o telefone), modelo da moto, condição (0 km ou usada), ano do modelo, valor da
moto, entrada e confirmação.

Identificação da moto: o cliente descreve o modelo em texto livre e a busca
do catálogo (``chatbot.catalogo``) devolve os candidatos. O chatbot não
adivinha a versão. Conforme a quantidade de candidatos, mostra numa lista a
marca, o modelo (família, como "CG 160") ou a versão, até restar um único
modelo. Depois pergunta se a moto é 0 km ou usada, o ano do modelo, o valor e
a entrada, e mostra um resumo para o cliente confirmar. Se o modelo não for
encontrado depois de ``TENTATIVAS_DE_BUSCA`` tentativas, o texto do cliente é
aceito e a coleta é marcada para revisão por um atendente, para não ir à
simulação com um modelo errado.
"""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timezone
from enum import StrEnum

from chatbot import mensagens
from chatbot.catalogo import (
    Catalogo,
    Familia,
    Marca,
    ModeloMoto,
    agrupar_familias,
    agrupar_marcas,
    mais_recentes,
    normalizar,
    ordenar_para_exibicao,
    termos,
    termos_da_busca,
)
from chatbot.resposta import LIMITE_DESCRICAO_LINHA, LIMITE_TITULO_LINHA, Opcao, Resposta, encurtar
from chatbot.validacao import (
    ErroValidacao,
    extrair_ano,
    extrair_condicao,
    formatar_reais,
    interpretar_autorizacao,
    interpretar_condicao,
    interpretar_confirmacao,
    interpretar_entrada,
    interpretar_valor,
    validar_ano_modelo,
    validar_celular,
    validar_cep,
    validar_cpf,
    validar_data_nascimento,
    validar_modelo,
)

COMANDO_CANCELAR = "CANCELAR"
COMANDO_INICIAR = "INICIAR"

TENTATIVAS_DE_BUSCA = 2
"""Buscas sem resultado (ou respostas "nenhum destes") antes de aceitar o
modelo como texto livre, marcado para revisão."""
MAXIMO_OPCOES = 9
"""Opções de escolha numa lista; a décima linha é "Nenhum destes"."""
LIMITE_MODELO_NO_RESUMO = 100
"""Caracteres do texto do cliente mostrados no resumo, quando o modelo não foi
identificado."""

ID_AUTORIZO = "autorizacao:sim"
ID_NAO_AUTORIZO = "autorizacao:nao"
ID_VALOR_NAO_SEI = "valor:nao_sei"
ID_SEM_ENTRADA = "entrada:zero"
ID_MARCA = "marca:"
ID_FAMILIA = "familia:"
ID_MODELO = "modelo:"
ID_NENHUM = "nenhum"
ID_ZERO_KM = "condicao:0km"
ID_USADA = "condicao:usada"
ID_ANO = "ano:"
ID_CONFIRMAR = "confirmar:sim"
ID_CORRIGIR = "confirmar:corrigir"

RESPOSTAS_NENHUM = frozenset(
    {"nenhum", "nenhuma", "nenhum destes", "nenhuma destas", "nenhum deles", "nenhuma delas",
     "outro", "outra", "outro modelo", "outra marca"}
)
"""Respostas digitadas que equivalem a tocar em "Nenhum destes"."""


class Etapa(StrEnum):
    """Etapas de uma sessão; o valor de cada uma é o texto gravado no banco."""

    AUTORIZACAO = "autorizacao"
    CPF = "cpf"
    DATA_NASCIMENTO = "data_nascimento"
    CEP = "cep"
    CELULAR = "celular"
    MODELO = "modelo"
    MARCA = "marca"
    FAMILIA = "familia"
    VERSAO = "versao"
    CONDICAO = "condicao"
    ANO = "ano"
    VALOR = "valor"
    ENTRADA = "entrada"
    CONFIRMACAO = "confirmacao"
    CONCLUIDA = "concluida"
    CANCELADA = "cancelada"


ETAPAS_DE_LISTA = frozenset({Etapa.MARCA, Etapa.FAMILIA, Etapa.VERSAO})
"""Etapas em que o cliente escolhe numa lista."""
ETAPAS_DA_MOTO = frozenset(
    {Etapa.CONDICAO, Etapa.ANO, Etapa.VALOR, Etapa.ENTRADA, Etapa.CONFIRMACAO} | ETAPAS_DE_LISTA
)
"""Etapas que só existem com a identificação da moto em andamento."""
ETAPAS_DE_COLETA = frozenset(
    {Etapa.AUTORIZACAO, Etapa.CPF, Etapa.DATA_NASCIMENTO, Etapa.CEP, Etapa.CELULAR, Etapa.MODELO}
    | ETAPAS_DA_MOTO
)
"""Etapas com uma pergunta em aberto; as demais (concluída e cancelada) não
recebem respostas."""


@dataclass(frozen=True)
class EscolhaMoto:
    """Identificação da moto em andamento.

    Atributos:
        texto: descrição da moto escrita pelo cliente na última busca.
        tentativas: buscas sem resultado ou respostas "nenhum destes".
        codigo_marca: marca escolhida numa lista, que filtra os candidatos.
        familia: família escolhida numa lista (veja
            ``ModeloMoto.chave_familia``), que filtra os candidatos.
        modelo: modelo do catálogo escolhido pelo cliente.
        revisao: ``True`` quando o modelo não foi identificado e ficou como
            texto livre, para revisão por um atendente.
        zero_km: ``True`` para 0 km, ``False`` para usada; ``None`` enquanto
            não informado.
        ano: ano do modelo; ``None`` enquanto não informado.
        valor_centavos: valor da moto informado pelo cliente, em centavos.
        valor_desconhecido: ``True`` quando o cliente disse que não sabe o
            valor; a simulação usa então o valor de referência do banco.
        entrada_centavos: valor de entrada, em centavos (0 sem entrada);
            ``None`` enquanto não informado.
    """

    texto: str = ""
    tentativas: int = 0
    codigo_marca: str | None = None
    familia: str | None = None
    modelo: ModeloMoto | None = None
    revisao: bool = False
    zero_km: bool | None = None
    ano: int | None = None
    valor_centavos: int | None = None
    valor_desconhecido: bool = False
    entrada_centavos: int | None = None


@dataclass(frozen=True)
class Sessao:
    """Estado da conversa de um remetente.

    Atributos:
        etapa: etapa em que a conversa está.
        cpf: CPF já validado, guardado até a coleta terminar.
        data_nascimento: data de nascimento já validada, guardada até a
            coleta terminar.
        moto: identificação da moto em andamento, a partir da etapa do modelo.
        autorizado_em: data e hora (UTC) em que o cliente autorizou a consulta
            de crédito; toda coleta começa por essa autorização.
        cep: CEP da residência, com 8 dígitos.
        celular: celular com DDD (11 dígitos) informado pelo cliente, quando a
            Meta não envia o telefone.
    """

    etapa: Etapa
    cpf: str | None = None
    data_nascimento: date | None = None
    moto: EscolhaMoto | None = None
    autorizado_em: datetime | None = None
    cep: str | None = None
    celular: str | None = None


@dataclass(frozen=True)
class DadosColetados:
    """Os dados de uma coleta concluída, prontos para gravação.

    Atributos:
        cpf: CPF com 11 dígitos, em texto.
        data_nascimento: data de nascimento.
        modelo_motocicleta: descrição da moto escrita pelo cliente.
        marca: marca do modelo identificado no catálogo.
        codigo_marca: código da marca na tabela FIPE.
        modelo: nome do modelo identificado, com a versão (ex.:
            ``"CG 160 TITAN S Flex"``).
        codigo_modelo: código do modelo na tabela FIPE.
        ano_modelo: ano do modelo.
        zero_km: ``True`` para 0 km, ``False`` para usada.
        revisao: ``True`` se o modelo não foi identificado no catálogo e
            precisa ser conferido por um atendente.
        autorizado_em: data e hora (UTC) da autorização da consulta de crédito.
        cep: CEP da residência, com 8 dígitos.
        celular: celular com DDD digitado pelo cliente, quando a Meta não
            informou o telefone.
        valor_centavos: valor da moto em centavos; ``None`` quando o cliente
            não sabe (a simulação usa o valor de referência do banco).
        entrada_centavos: entrada em centavos (0 sem entrada).
    """

    cpf: str
    data_nascimento: date
    modelo_motocicleta: str
    marca: str | None = None
    codigo_marca: str | None = None
    modelo: str | None = None
    codigo_modelo: str | None = None
    ano_modelo: int | None = None
    zero_km: bool | None = None
    revisao: bool = False
    autorizado_em: datetime | None = None
    cep: str | None = None
    celular: str | None = None
    valor_centavos: int | None = None
    entrada_centavos: int | None = None


@dataclass(frozen=True)
class Resultado:
    """Resultado do processamento de uma mensagem.

    Atributos:
        sessao: novo estado da conversa, que deve ser gravado.
        resposta: mensagem a enviar ao usuário.
        coleta: dados completos quando a mensagem concluiu a coleta; ``None``
            nos demais casos.
    """

    sessao: Sessao
    resposta: Resposta
    coleta: DadosColetados | None = None


@dataclass(frozen=True)
class _Pergunta:
    """Pergunta de lista montada a partir dos candidatos da busca.

    Atributos:
        etapa: etapa da conversa que a lista representa.
        resposta: mensagem com a lista.
        alvos: para cada opção de escolha (sem a "Nenhum destes"), o texto
            usado para reconhecer a opção quando o cliente a digita.
    """

    etapa: Etapa
    resposta: Resposta
    alvos: dict[str, str] = field(default_factory=dict)


def avancar_conversa(
    sessao: Sessao | None,
    texto: str | None,
    hoje: date,
    mensagem_boas_vindas: str,
    catalogo: Catalogo | None = None,
    id_opcao: str | None = None,
    momento: datetime | None = None,
    telefone_conhecido: bool = True,
) -> Resultado:
    """Decide a resposta e o próximo estado da conversa para uma mensagem recebida.

    Regras, na ordem em que são aplicadas:

    1. Primeiro contato (sem sessão): envia as boas-vindas, com a finalidade
       da coleta, e o pedido de autorização da consulta de crédito.
    2. Sem coleta em andamento (concluída ou cancelada): ``INICIAR`` começa
       uma nova coleta, de novo pela autorização; qualquer outra mensagem
       recebe a orientação de enviar ``INICIAR``.
    3. Durante a coleta: mídia recebe o pedido de resposta em texto;
       ``CANCELAR`` descarta os dados parciais; ``INICIAR`` avisa que já há
       uma coleta em andamento; as demais mensagens são tratadas como
       resposta da etapa atual. Respostas inválidas recebem a orientação de
       correção seguida da mesma pergunta, com as mesmas opções.

    Parâmetros:
        sessao: estado atual do remetente, ou ``None`` no primeiro contato.
        texto: conteúdo da mensagem de texto ou título da opção tocada, ou
            ``None`` quando a mensagem for mídia ou outro tipo sem texto.
        hoje: data atual no fuso configurado, limite da data de nascimento e
            do ano do modelo.
        mensagem_boas_vindas: apresentação do atendimento e da finalidade da
            coleta, enviada no primeiro contato.
        catalogo: catálogo de motos usado para identificar o modelo; se
            omitido ou vazio, o modelo é aceito como texto livre e marcado
            para revisão.
        id_opcao: identificador da opção tocada (botão ou linha de lista),
            quando a mensagem for uma resposta interativa.
        momento: data e hora da mensagem, com fuso horário; é registrada como
            o instante da autorização. Se omitida, usa a hora atual.
        telefone_conhecido: ``False`` quando a Meta não informou o telefone do
            remetente; nesse caso o chatbot pergunta o celular.

    Retorna:
        O novo estado da sessão, a resposta ao usuário e, se a coleta tiver
        sido concluída, os dados coletados.
    """
    if sessao is None:
        return Resultado(
            Sessao(Etapa.AUTORIZACAO),
            replace(_pergunta_autorizacao(), antes=mensagem_boas_vindas),
        )
    catalogo = catalogo if catalogo is not None else Catalogo(())
    comando = _identificar_comando(texto) if id_opcao is None else None
    if sessao.etapa not in ETAPAS_DE_COLETA:
        return _responder_sem_coleta(sessao, texto, comando)
    contexto = _Contexto(hoje, catalogo, momento or datetime.now(timezone.utc), telefone_conhecido)
    if texto is None:
        pergunta = _pergunta_atual(sessao, catalogo, hoje)
        return Resultado(sessao, pergunta.com_prefixo(mensagens.APENAS_TEXTO))
    if comando == COMANDO_CANCELAR:
        return Resultado(Sessao(Etapa.CANCELADA), Resposta(mensagens.CANCELAMENTO))
    if comando == COMANDO_INICIAR:
        pergunta = _pergunta_atual(sessao, catalogo, hoje)
        return Resultado(sessao, pergunta.com_prefixo(mensagens.COLETA_EM_ANDAMENTO))
    try:
        return _registrar_resposta(sessao, texto, id_opcao, contexto)
    except ErroValidacao as erro:
        pergunta = _pergunta_atual(sessao, catalogo, hoje)
        return Resultado(sessao, pergunta.com_prefixo(erro.orientacao))


@dataclass(frozen=True)
class _Contexto:
    """Informações da mensagem atual que algumas etapas precisam.

    Atributos:
        hoje: data atual no fuso configurado.
        catalogo: catálogo de motos.
        momento: data e hora da mensagem, com fuso horário.
        telefone_conhecido: ``False`` quando a Meta não informou o telefone.
    """

    hoje: date
    catalogo: Catalogo
    momento: datetime
    telefone_conhecido: bool


def _registrar_resposta(
    sessao: Sessao, texto: str, id_opcao: str | None, contexto: _Contexto
) -> Resultado:
    """Trata a resposta da etapa atual e avança a conversa.

    Parâmetros:
        sessao: estado atual, em uma etapa de coleta.
        texto: resposta digitada ou título da opção tocada.
        id_opcao: identificador da opção tocada, se houver.
        contexto: data, catálogo, momento e telefone da mensagem atual.

    Retorna:
        O novo estado e a próxima pergunta ou, na confirmação, a sessão
        concluída, a mensagem final e os dados coletados.

    Exceções:
        ErroValidacao: se a resposta não servir para a etapa atual.
        RuntimeError: se a sessão estiver inconsistente (por exemplo, na etapa
            do modelo sem CPF gravado), o que o esquema do banco impede.
    """
    etapa, hoje, catalogo = sessao.etapa, contexto.hoje, contexto.catalogo
    if etapa is Etapa.AUTORIZACAO:
        autorizou = _opcao_ou_texto(
            id_opcao, {ID_AUTORIZO: True, ID_NAO_AUTORIZO: False}, texto, interpretar_autorizacao
        )
        if not autorizou:
            return Resultado(Sessao(Etapa.CANCELADA), Resposta(mensagens.SEM_AUTORIZACAO))
        return Resultado(
            Sessao(Etapa.CPF, autorizado_em=contexto.momento), Resposta(mensagens.PERGUNTA_CPF)
        )
    if sessao.autorizado_em is None:
        raise RuntimeError("Sessão inconsistente: coleta sem autorização da consulta.")
    if etapa is Etapa.CPF:
        cpf = validar_cpf(texto)
        return Resultado(
            replace(sessao, etapa=Etapa.DATA_NASCIMENTO, cpf=cpf),
            Resposta(mensagens.PERGUNTA_DATA_NASCIMENTO),
        )
    if etapa is Etapa.DATA_NASCIMENTO:
        data_nascimento = validar_data_nascimento(texto, hoje)
        return Resultado(
            replace(sessao, etapa=Etapa.CEP, data_nascimento=data_nascimento),
            Resposta(mensagens.PERGUNTA_CEP),
        )
    if sessao.cpf is None or sessao.data_nascimento is None:
        raise RuntimeError("Sessão inconsistente: faltam dados das etapas anteriores.")
    if etapa is Etapa.CEP:
        cep = validar_cep(texto)
        if contexto.telefone_conhecido:
            return Resultado(
                replace(sessao, etapa=Etapa.MODELO, cep=cep), Resposta(mensagens.PERGUNTA_MODELO)
            )
        return Resultado(
            replace(sessao, etapa=Etapa.CELULAR, cep=cep), Resposta(mensagens.PERGUNTA_CELULAR)
        )
    if sessao.cep is None:
        raise RuntimeError("Sessão inconsistente: falta o CEP.")
    if etapa is Etapa.CELULAR:
        celular = validar_celular(texto)
        return Resultado(
            replace(sessao, etapa=Etapa.MODELO, celular=celular), Resposta(mensagens.PERGUNTA_MODELO)
        )
    moto = sessao.moto or EscolhaMoto()
    if etapa is Etapa.MODELO:
        if id_opcao is not None:
            raise ErroValidacao(mensagens.OPCAO_INDISPONIVEL)
        return _buscar_modelo(sessao, moto, texto, hoje, catalogo)
    if etapa in ETAPAS_DE_LISTA:
        return _tratar_escolha(sessao, moto, texto, id_opcao, hoje, catalogo)
    if etapa is Etapa.CONDICAO:
        zero_km = _opcao_ou_texto(
            id_opcao, {ID_ZERO_KM: True, ID_USADA: False}, texto, interpretar_condicao
        )
        return _seguir(sessao, replace(moto, zero_km=zero_km), hoje)
    if etapa is Etapa.ANO:
        if id_opcao is not None and not id_opcao.startswith(ID_ANO):
            raise ErroValidacao(mensagens.OPCAO_INDISPONIVEL)
        resposta = id_opcao[len(ID_ANO) :] if id_opcao is not None else texto
        return _seguir(sessao, replace(moto, ano=validar_ano_modelo(resposta, hoje)), hoje)
    if etapa is Etapa.VALOR:
        if id_opcao is not None and id_opcao != ID_VALOR_NAO_SEI:
            raise ErroValidacao(mensagens.OPCAO_INDISPONIVEL)
        valor = None if id_opcao is not None else interpretar_valor(texto)
        informado = replace(moto, valor_centavos=valor, valor_desconhecido=valor is None)
        return _seguir(sessao, informado, hoje)
    if etapa is Etapa.ENTRADA:
        if id_opcao is not None and id_opcao != ID_SEM_ENTRADA:
            raise ErroValidacao(mensagens.OPCAO_INDISPONIVEL)
        entrada = 0 if id_opcao is not None else interpretar_entrada(texto, moto.valor_centavos)
        return _seguir(sessao, replace(moto, entrada_centavos=entrada), hoje)
    if etapa is Etapa.CONFIRMACAO:
        confirmado = _opcao_ou_texto(
            id_opcao, {ID_CONFIRMAR: True, ID_CORRIGIR: False}, texto, interpretar_confirmacao
        )
        if confirmado:
            return _concluir(sessao, moto)
        return Resultado(
            _com_moto(sessao, Etapa.MODELO, None),
            Resposta(_juntar(mensagens.CORRECAO, mensagens.PERGUNTA_MODELO)),
        )
    raise RuntimeError(f"A etapa {etapa.value} não recebe respostas de coleta.")


def _buscar_modelo(
    sessao: Sessao, anterior: EscolhaMoto, texto: str, hoje: date, catalogo: Catalogo
) -> Resultado:
    """Procura no catálogo a moto descrita pelo cliente e decide a próxima pergunta.

    Ano e condição (0 km ou usada) escritos junto com o modelo, como em
    ``"titan 2024 0km"``, já ficam registrados e não são perguntados de novo.

    Parâmetros:
        sessao: estado atual.
        anterior: identificação em andamento, de onde vêm as tentativas já
            feitas e o ano e a condição já informados.
        texto: descrição da moto.
        hoje: data atual no fuso configurado.
        catalogo: catálogo de motos.

    Retorna:
        A próxima etapa: uma lista de escolha, a pergunta seguinte (se houver
        um único candidato) ou um novo pedido do modelo (se não houver).

    Exceções:
        ErroValidacao: se a descrição estiver em branco.
    """
    descricao = validar_modelo(texto)
    anotada = _anotar_ano_e_condicao(anterior, descricao, hoje)
    moto = EscolhaMoto(
        texto=descricao,
        tentativas=anterior.tentativas,
        zero_km=anotada.zero_km,
        ano=anotada.ano,
    )
    if catalogo.vazio:
        return _seguir(sessao, replace(moto, revisao=True), hoje)
    return _aplicar(sessao, moto, _decidir(moto, catalogo), hoje)


def _tratar_escolha(
    sessao: Sessao,
    moto: EscolhaMoto,
    texto: str,
    id_opcao: str | None,
    hoje: date,
    catalogo: Catalogo,
) -> Resultado:
    """Trata a resposta a uma lista de marcas, modelos ou versões.

    Uma opção tocada é aplicada diretamente. Um texto digitado que
    corresponda a uma única opção vale como escolha; se corresponder a
    várias, refina a busca; se não corresponder a nenhuma, vira uma nova
    busca. Um texto sem nenhum termo do catálogo (como "0 km" ou "2020") não
    conta como tentativa: o ano e a condição que ele trouxer ficam anotados e
    a mesma lista é mostrada de novo.

    Parâmetros:
        sessao: estado atual, numa etapa de lista.
        moto: identificação em andamento.
        texto: resposta digitada ou título da opção tocada.
        id_opcao: identificador da opção tocada, se houver.
        hoje: data atual no fuso configurado.
        catalogo: catálogo de motos.

    Retorna:
        A próxima etapa da identificação da moto.

    Exceções:
        ErroValidacao: se a opção tocada não pertencer à lista atual ou se o
            texto digitado não ajudar a escolher.
    """
    pergunta = _decidir(moto, catalogo)
    if not isinstance(pergunta, _Pergunta):
        return _buscar_modelo(sessao, _sem_filtros(moto), texto, hoje, catalogo)
    if id_opcao is not None:
        if id_opcao not in {opcao.id for opcao in pergunta.resposta.lista}:
            raise ErroValidacao(mensagens.OPCAO_INDISPONIVEL)
        return _aplicar_escolha(sessao, moto, id_opcao, hoje, catalogo)
    escolhido, refinar = _opcao_digitada(texto, pergunta)
    if escolhido is not None:
        return _aplicar_escolha(sessao, moto, escolhido, hoje, catalogo)
    if not catalogo.reconhece(texto):
        anotada = _anotar_ano_e_condicao(moto, texto, hoje)
        return Resultado(
            _com_moto(sessao, sessao.etapa, anotada),
            pergunta.resposta.com_prefixo(mensagens.ESCOLHA_NA_LISTA),
        )
    if not refinar:
        return _buscar_modelo(sessao, _sem_filtros(moto), texto, hoje, catalogo)
    refinada = replace(moto, texto=f"{moto.texto} {texto.strip()}")
    decisao = _decidir(refinada, catalogo)
    if isinstance(decisao, _Pergunta) and _mesmas_opcoes(decisao, pergunta):
        raise ErroValidacao(mensagens.ESCOLHA_NA_LISTA)
    return _aplicar(sessao, refinada, decisao, hoje)


def _aplicar_escolha(
    sessao: Sessao, moto: EscolhaMoto, escolhido: str, hoje: date, catalogo: Catalogo
) -> Resultado:
    """Aplica a opção escolhida numa lista.

    Parâmetros:
        sessao: estado atual.
        moto: identificação em andamento.
        escolhido: identificador da opção (marca, família, modelo ou
            "nenhum").
        hoje: data atual no fuso configurado.
        catalogo: catálogo de motos.

    Retorna:
        A próxima etapa: outra lista, a pergunta seguinte ou um novo pedido
        do modelo.

    Exceções:
        ErroValidacao: se o modelo escolhido não estiver mais no catálogo.
    """
    if escolhido == ID_NENHUM:
        return _nao_encontrado(sessao, moto, hoje, mensagens.MODELO_FORA_DA_LISTA)
    if escolhido.startswith(ID_MARCA):
        filtrada = replace(moto, codigo_marca=escolhido[len(ID_MARCA) :])
        return _aplicar(sessao, filtrada, _decidir(filtrada, catalogo), hoje)
    if escolhido.startswith(ID_FAMILIA):
        filtrada = replace(moto, familia=escolhido[len(ID_FAMILIA) :])
        return _aplicar(sessao, filtrada, _decidir(filtrada, catalogo), hoje)
    modelo = catalogo.obter(escolhido[len(ID_MODELO) :]) if escolhido.startswith(ID_MODELO) else None
    if modelo is None:
        raise ErroValidacao(mensagens.OPCAO_INDISPONIVEL)
    return _escolher_modelo(sessao, moto, modelo, hoje)


def _aplicar(
    sessao: Sessao, moto: EscolhaMoto, decisao: ModeloMoto | _Pergunta | None, hoje: date
) -> Resultado:
    """Transforma o resultado de ``_decidir`` na resposta ao cliente.

    Parâmetros:
        sessao: estado atual.
        moto: identificação em andamento, já com a busca e os filtros usados.
        decisao: modelo único, pergunta de lista ou ``None`` (sem candidatos).

    Retorna:
        A pergunta seguinte, a lista ou um novo pedido do modelo.
    """
    if decisao is None:
        return _nao_encontrado(sessao, moto, hoje, mensagens.MODELO_NAO_ENCONTRADO)
    if isinstance(decisao, ModeloMoto):
        return _escolher_modelo(sessao, moto, decisao, hoje)
    return Resultado(_com_moto(sessao, decisao.etapa, moto), decisao.resposta)


def _escolher_modelo(sessao: Sessao, moto: EscolhaMoto, modelo: ModeloMoto, hoje: date) -> Resultado:
    """Registra o modelo identificado e passa à próxima pergunta.

    Parâmetros:
        sessao: estado atual.
        moto: identificação em andamento.
        modelo: modelo escolhido ou único candidato.
        hoje: data atual no fuso configurado.

    Retorna:
        A pergunta da condição, do ano ou o resumo para confirmação.
    """
    return _seguir(sessao, replace(_sem_filtros(moto), modelo=modelo, revisao=False), hoje)


def _nao_encontrado(sessao: Sessao, moto: EscolhaMoto, hoje: date, motivo: str) -> Resultado:
    """Conta uma tentativa sem sucesso e pede o modelo de novo ou o aceita como texto.

    Parâmetros:
        sessao: estado atual.
        moto: identificação em andamento.
        hoje: data atual no fuso configurado.
        motivo: explicação para o cliente, como "não encontrei esse modelo".

    Retorna:
        Novo pedido do modelo, com mais detalhes; ou, ao atingir
        ``TENTATIVAS_DE_BUSCA``, o aviso de que um atendente vai conferir o
        modelo, seguido da próxima pergunta.
    """
    moto = replace(_sem_filtros(moto), tentativas=moto.tentativas + 1)
    if moto.tentativas >= TENTATIVAS_DE_BUSCA:
        resultado = _seguir(sessao, replace(moto, modelo=None, revisao=True), hoje)
        return replace(
            resultado, resposta=resultado.resposta.com_prefixo(mensagens.MODELO_SERA_CONFERIDO)
        )
    return Resultado(
        _com_moto(sessao, Etapa.MODELO, moto),
        Resposta(_juntar(motivo, mensagens.PERGUNTA_MODELO_DETALHES)),
    )


def _seguir(sessao: Sessao, moto: EscolhaMoto, hoje: date) -> Resultado:
    """Faz a próxima pergunta que falta depois de identificar o modelo.

    Parâmetros:
        sessao: estado atual.
        moto: identificação com o modelo (ou o texto, para revisão).
        hoje: data atual no fuso configurado.

    Retorna:
        A pergunta da condição, do ano, do valor, da entrada ou, com tudo
        preenchido, o resumo para confirmação.
    """
    if moto.zero_km is None:
        etapa = Etapa.CONDICAO
    elif moto.ano is None:
        etapa = Etapa.ANO
    elif moto.valor_centavos is None and not moto.valor_desconhecido:
        etapa = Etapa.VALOR
    elif moto.entrada_centavos is None:
        etapa = Etapa.ENTRADA
    else:
        etapa = Etapa.CONFIRMACAO
    return Resultado(_com_moto(sessao, etapa, moto), _pergunta_da_moto(etapa, moto, hoje))


def _concluir(sessao: Sessao, moto: EscolhaMoto) -> Resultado:
    """Conclui a coleta com os dados confirmados pelo cliente.

    Parâmetros:
        sessao: estado atual, na etapa de confirmação.
        moto: identificação completa.

    Retorna:
        A sessão concluída, sem dados parciais, a mensagem final e os dados
        a gravar.

    Exceções:
        RuntimeError: se faltarem dados, o que as etapas anteriores impedem.
    """
    if sessao.cpf is None or sessao.data_nascimento is None or sessao.cep is None:
        raise RuntimeError("Sessão inconsistente: faltam dados das etapas anteriores.")
    if not moto.texto or moto.ano is None or moto.zero_km is None or moto.entrada_centavos is None:
        raise RuntimeError("Sessão inconsistente: faltam dados da moto.")
    modelo = moto.modelo
    dados = DadosColetados(
        cpf=sessao.cpf,
        data_nascimento=sessao.data_nascimento,
        modelo_motocicleta=moto.texto,
        marca=modelo.marca if modelo else None,
        codigo_marca=modelo.codigo_marca if modelo else None,
        modelo=modelo.modelo if modelo else None,
        codigo_modelo=modelo.codigo_modelo if modelo else None,
        ano_modelo=moto.ano,
        zero_km=moto.zero_km,
        revisao=modelo is None,
        autorizado_em=sessao.autorizado_em,
        cep=sessao.cep,
        celular=sessao.celular,
        valor_centavos=moto.valor_centavos,
        entrada_centavos=moto.entrada_centavos,
    )
    return Resultado(Sessao(Etapa.CONCLUIDA), Resposta(mensagens.CONFIRMACAO), coleta=dados)


def _decidir(moto: EscolhaMoto, catalogo: Catalogo) -> ModeloMoto | _Pergunta | None:
    """Decide, pelos candidatos da busca, qual pergunta leva a um único modelo.

    A regra procura a pergunta com menos toques:

    - até ``MAXIMO_OPCOES`` candidatos: lista das versões;
    - uma só família com mais versões: lista das versões mais recentes;
    - até ``MAXIMO_OPCOES`` famílias: lista das famílias (ex.: "CG 160");
    - várias marcas: lista das marcas;
    - uma só marca com famílias demais: lista das famílias mais recentes.

    Parâmetros:
        moto: identificação em andamento, com o texto da busca e os filtros
            de marca e de família já escolhidos.
        catalogo: catálogo de motos.

    Retorna:
        O modelo, se só houver um candidato; a pergunta de lista, se houver
        vários; ``None``, se não houver nenhum.
    """
    candidatos = catalogo.buscar(moto.texto)
    if moto.codigo_marca is not None:
        candidatos = [modelo for modelo in candidatos if modelo.codigo_marca == moto.codigo_marca]
    if moto.familia is not None:
        candidatos = [modelo for modelo in candidatos if modelo.chave_familia == moto.familia]
    if not candidatos:
        return None
    if len(candidatos) == 1:
        return candidatos[0]
    familias = agrupar_familias(candidatos)
    if len(candidatos) <= MAXIMO_OPCOES:
        return _perguntar_versao(candidatos, familias, completa=True)
    if len(familias) == 1:
        return _perguntar_versao(
            mais_recentes(candidatos, MAXIMO_OPCOES), familias, completa=False
        )
    if len(familias) <= MAXIMO_OPCOES:
        return _perguntar_familia(familias, completa=True)
    marcas = agrupar_marcas(candidatos)
    if len(marcas) > 1:
        return _perguntar_marca(marcas)
    recentes = set(sorted(familias, key=lambda familia: -familia.recencia)[:MAXIMO_OPCOES])
    return _perguntar_familia([f for f in familias if f in recentes], completa=False)


def _perguntar_versao(
    modelos: list[ModeloMoto], familias: list[Familia], completa: bool
) -> _Pergunta:
    """Monta a lista de versões (ou de modelos de famílias diferentes).

    Parâmetros:
        modelos: modelos a mostrar, no máximo ``MAXIMO_OPCOES``.
        familias: famílias dos candidatos; com uma só, a pergunta cita o nome
            dela e os títulos omitem esse prefixo quando o nome não cabe.
        completa: ``False`` quando só os mais recentes couberam na lista.

    Retorna:
        A pergunta da etapa de versão.
    """
    unica = familias[0] if len(familias) == 1 else None
    varias_marcas = len({modelo.codigo_marca for modelo in modelos}) > 1
    ordenados = ordenar_para_exibicao(modelos)
    linhas = tuple(_linha_do_modelo(modelo, unica, varias_marcas) for modelo in ordenados)
    if unica is not None:
        texto = mensagens.PERGUNTA_VERSAO.format(familia=unica.nome)
        rotulo, secao = mensagens.ROTULO_VERSOES, mensagens.SECAO_VERSOES
    else:
        texto = mensagens.PERGUNTA_MODELO_NA_LISTA
        rotulo, secao = mensagens.ROTULO_MODELOS, mensagens.SECAO_MODELOS
    resposta = Resposta(
        texto if completa else _juntar(texto, mensagens.LISTA_SO_RECENTES),
        lista=linhas + (_opcao_nenhum(completa),),
        rotulo_lista=rotulo,
        titulo_secao=secao,
    )
    alvos = {f"{ID_MODELO}{modelo.chave}": f"{modelo.marca} {modelo.modelo}" for modelo in ordenados}
    return _Pergunta(Etapa.VERSAO, resposta, alvos)


def _perguntar_familia(familias: list[Familia], completa: bool) -> _Pergunta:
    """Monta a lista de famílias, como "CG 160" e "NXR 160".

    Parâmetros:
        familias: famílias a mostrar, no máximo ``MAXIMO_OPCOES``, já na
            ordem de exibição.
        completa: ``False`` quando só as mais recentes couberam na lista.

    Retorna:
        A pergunta da etapa de família.
    """
    linhas = tuple(
        Opcao(
            f"{ID_FAMILIA}{familia.chave}",
            encurtar(familia.nome, LIMITE_TITULO_LINHA),
            encurtar(
                f"{familia.marca} · {_quantidade(len(familia.modelos), 'versão', 'versões')}",
                LIMITE_DESCRICAO_LINHA,
            ),
        )
        for familia in familias
    )
    texto = mensagens.PERGUNTA_FAMILIA
    resposta = Resposta(
        texto if completa else _juntar(texto, mensagens.LISTA_SO_RECENTES),
        lista=linhas + (_opcao_nenhum(completa),),
        rotulo_lista=mensagens.ROTULO_MODELOS,
        titulo_secao=mensagens.SECAO_MODELOS,
    )
    alvos = {f"{ID_FAMILIA}{familia.chave}": f"{familia.marca} {familia.nome}" for familia in familias}
    return _Pergunta(Etapa.FAMILIA, resposta, alvos)


def _perguntar_marca(marcas: list[Marca]) -> _Pergunta:
    """Monta a lista de marcas, com as mais vendidas primeiro.

    Parâmetros:
        marcas: marcas presentes entre os candidatos, já ordenadas.

    Retorna:
        A pergunta da etapa de marca, com até ``MAXIMO_OPCOES`` marcas e a
        opção "Outra marca" (ou "Nenhuma destas", se todas couberam).
    """
    mostradas = marcas[:MAXIMO_OPCOES]
    completa = len(marcas) <= MAXIMO_OPCOES
    linhas = tuple(
        Opcao(
            f"{ID_MARCA}{marca.codigo}",
            encurtar(marca.nome, LIMITE_TITULO_LINHA),
            _quantidade(marca.quantidade, "modelo encontrado", "modelos encontrados"),
        )
        for marca in mostradas
    )
    ultima = Opcao(
        ID_NENHUM,
        mensagens.OPCAO_NENHUMA_MARCA if completa else mensagens.OPCAO_OUTRA_MARCA,
        mensagens.DESCRICAO_ESCREVER_MODELO,
    )
    resposta = Resposta(
        mensagens.PERGUNTA_MARCA,
        lista=linhas + (ultima,),
        rotulo_lista=mensagens.ROTULO_MARCAS,
        titulo_secao=mensagens.SECAO_MARCAS,
    )
    alvos = {f"{ID_MARCA}{marca.codigo}": marca.nome for marca in mostradas}
    return _Pergunta(Etapa.MARCA, resposta, alvos)


def _linha_do_modelo(
    modelo: ModeloMoto, familia_unica: Familia | None, varias_marcas: bool
) -> Opcao:
    """Monta a linha de lista de um modelo, respeitando o limite de 24 caracteres.

    Quando o nome não cabe e todos os modelos da lista são da mesma família,
    o título omite o nome da família (``"TITAN 25TH ANNIVERSARY"`` em vez de
    ``"CG 160 TITAN 25TH ANNI…"``). A descrição traz o nome completo sempre
    que o título for diferente dele.

    Parâmetros:
        modelo: modelo da linha.
        familia_unica: família comum a todos os modelos da lista, se houver.
        varias_marcas: ``True`` se a lista tiver modelos de mais de uma marca.

    Retorna:
        A opção da lista.
    """
    nome = modelo.modelo
    titulo = nome
    if len(nome) > LIMITE_TITULO_LINHA:
        resto = ""
        if familia_unica is not None and nome.upper().startswith(familia_unica.nome.upper()):
            resto = nome[len(familia_unica.nome) :].strip(" /-")
        titulo = encurtar(resto or nome, LIMITE_TITULO_LINHA)
    if titulo != nome:
        completo = f"{modelo.marca} · {nome}" if varias_marcas else nome
        descricao: str | None = encurtar(completo, LIMITE_DESCRICAO_LINHA)
    else:
        descricao = modelo.marca if varias_marcas else None
    return Opcao(f"{ID_MODELO}{modelo.chave}", titulo, descricao)


def _opcao_nenhum(completa: bool) -> Opcao:
    """Última linha das listas de modelos e versões.

    Parâmetros:
        completa: ``True`` se todos os candidatos couberam na lista.

    Retorna:
        A opção "Nenhum destes" ou, se a lista mostra só os mais recentes,
        "Outro modelo".
    """
    titulo = mensagens.OPCAO_NENHUM if completa else mensagens.OPCAO_OUTRO_MODELO
    return Opcao(ID_NENHUM, titulo, mensagens.DESCRICAO_ESCREVER_MODELO)


def _opcao_digitada(texto: str, pergunta: _Pergunta) -> tuple[str | None, bool]:
    """Reconhece uma opção de lista que o cliente digitou em vez de tocar.

    Parâmetros:
        texto: resposta digitada, como ``"honda"`` ou ``"titan"``.
        pergunta: lista que estava em aberto.

    Retorna:
        O identificador da opção reconhecida (ou ``None``) e se o texto
        corresponde a mais de uma opção, caso em que serve para refinar a
        busca.
    """
    if normalizar(texto) in RESPOSTAS_NENHUM:
        return ID_NENHUM, False
    procurados = set(termos_da_busca(texto))
    if not procurados:
        return None, False
    termos_dos_alvos = {id_opcao: set(termos(alvo)) for id_opcao, alvo in pergunta.alvos.items()}
    iguais = [id_opcao for id_opcao, conjunto in termos_dos_alvos.items() if conjunto == procurados]
    if len(iguais) == 1:
        return iguais[0], False
    contidos = [id_opcao for id_opcao, conjunto in termos_dos_alvos.items() if procurados <= conjunto]
    if len(contidos) == 1:
        return contidos[0], False
    return None, bool(contidos)


def _mesmas_opcoes(primeira: _Pergunta, segunda: _Pergunta) -> bool:
    """Indica se duas listas oferecem exatamente as mesmas opções.

    Parâmetros:
        primeira: uma lista.
        segunda: outra lista.

    Retorna:
        ``True`` se os identificadores das opções forem os mesmos, na mesma
        ordem.
    """
    return [opcao.id for opcao in primeira.resposta.lista] == [
        opcao.id for opcao in segunda.resposta.lista
    ]


def _pergunta_atual(sessao: Sessao, catalogo: Catalogo, hoje: date) -> Resposta:
    """Monta de novo a pergunta da etapa atual, com as mesmas opções.

    Parâmetros:
        sessao: estado atual, numa etapa de coleta.
        catalogo: catálogo de motos, para remontar as listas.
        hoje: data atual no fuso configurado.

    Retorna:
        A pergunta da etapa.

    Exceções:
        RuntimeError: se a sessão estiver numa etapa da moto sem a
            identificação em andamento, o que o esquema do banco impede.
    """
    perguntas_fixas = {
        Etapa.CPF: mensagens.PERGUNTA_CPF,
        Etapa.DATA_NASCIMENTO: mensagens.PERGUNTA_DATA_NASCIMENTO,
        Etapa.CEP: mensagens.PERGUNTA_CEP,
        Etapa.CELULAR: mensagens.PERGUNTA_CELULAR,
    }
    if sessao.etapa is Etapa.AUTORIZACAO:
        return _pergunta_autorizacao()
    if sessao.etapa in perguntas_fixas:
        return Resposta(perguntas_fixas[sessao.etapa])
    moto = sessao.moto
    if sessao.etapa is Etapa.MODELO:
        repetida = moto is not None and moto.tentativas > 0
        return Resposta(mensagens.PERGUNTA_MODELO_DETALHES if repetida else mensagens.PERGUNTA_MODELO)
    if moto is None:
        raise RuntimeError("Sessão inconsistente: etapa da moto sem identificação em andamento.")
    if sessao.etapa in ETAPAS_DE_LISTA:
        decisao = _decidir(moto, catalogo)
        if isinstance(decisao, _Pergunta):
            return decisao.resposta
        return Resposta(mensagens.PERGUNTA_MODELO_DETALHES)
    return _pergunta_da_moto(sessao.etapa, moto, hoje)


def _pergunta_da_moto(etapa: Etapa, moto: EscolhaMoto, hoje: date) -> Resposta:
    """Monta as perguntas que vêm depois da identificação do modelo.

    Parâmetros:
        etapa: condição, ano, valor, entrada ou confirmação.
        moto: identificação em andamento.
        hoje: data atual, que define os anos oferecidos para motos 0 km.

    Retorna:
        A pergunta da etapa, com botões quando houver opções fixas.

    Exceções:
        RuntimeError: se a etapa não for uma pergunta sobre a moto.
    """
    if etapa is Etapa.CONDICAO:
        return Resposta(
            mensagens.PERGUNTA_CONDICAO,
            botoes=(
                Opcao(ID_ZERO_KM, mensagens.BOTAO_ZERO_KM),
                Opcao(ID_USADA, mensagens.BOTAO_USADA),
            ),
        )
    if etapa is Etapa.ANO:
        if moto.zero_km:
            anos = (hoje.year, hoje.year + 1)
            return Resposta(
                mensagens.PERGUNTA_ANO_ZERO_KM,
                botoes=tuple(Opcao(f"{ID_ANO}{ano}", str(ano)) for ano in anos),
            )
        return Resposta(mensagens.PERGUNTA_ANO)
    if etapa is Etapa.VALOR:
        return Resposta(
            mensagens.PERGUNTA_VALOR, botoes=(Opcao(ID_VALOR_NAO_SEI, mensagens.BOTAO_NAO_SEI),)
        )
    if etapa is Etapa.ENTRADA:
        return Resposta(
            mensagens.PERGUNTA_ENTRADA,
            botoes=(Opcao(ID_SEM_ENTRADA, mensagens.BOTAO_SEM_ENTRADA),),
        )
    if etapa is Etapa.CONFIRMACAO:
        return Resposta(
            mensagens.PERGUNTA_CONFIRMACAO.format(resumo=_resumo(moto)),
            botoes=(
                Opcao(ID_CONFIRMAR, mensagens.BOTAO_CONFIRMAR),
                Opcao(ID_CORRIGIR, mensagens.BOTAO_CORRIGIR),
            ),
        )
    raise RuntimeError(f"A etapa {etapa.value} não é uma pergunta sobre a moto.")


def _resumo(moto: EscolhaMoto) -> str:
    """Resume os dados da moto para o cliente confirmar.

    Parâmetros:
        moto: identificação completa.

    Retorna:
        Uma linha por dado: marca e modelo (ou o texto do cliente, quando o
        modelo não foi identificado), ano do modelo, condição, valor e
        entrada.
    """
    linhas = []
    if moto.modelo is not None:
        linhas.append(mensagens.RESUMO_MARCA.format(marca=moto.modelo.marca))
        linhas.append(mensagens.RESUMO_MODELO.format(modelo=moto.modelo.modelo))
    else:
        texto = encurtar(" ".join(moto.texto.split()), LIMITE_MODELO_NO_RESUMO)
        linhas.append(mensagens.RESUMO_MODELO_A_CONFERIR.format(modelo=texto))
    linhas.append(mensagens.RESUMO_ANO.format(ano=moto.ano))
    condicao = mensagens.CONDICAO_ZERO_KM if moto.zero_km else mensagens.CONDICAO_USADA
    linhas.append(mensagens.RESUMO_CONDICAO.format(condicao=condicao))
    valor = (
        formatar_reais(moto.valor_centavos)
        if moto.valor_centavos is not None
        else mensagens.VALOR_DE_REFERENCIA
    )
    linhas.append(mensagens.RESUMO_VALOR.format(valor=valor))
    entrada = (
        formatar_reais(moto.entrada_centavos) if moto.entrada_centavos else mensagens.SEM_ENTRADA
    )
    linhas.append(mensagens.RESUMO_ENTRADA.format(entrada=entrada))
    return "\n".join(linhas)


def _pergunta_autorizacao() -> Resposta:
    """Monta o pedido de autorização da consulta de crédito, com dois botões.

    Retorna:
        A pergunta com os botões "Autorizo" e "Não autorizo".
    """
    return Resposta(
        mensagens.PERGUNTA_AUTORIZACAO,
        botoes=(
            Opcao(ID_AUTORIZO, mensagens.BOTAO_AUTORIZO),
            Opcao(ID_NAO_AUTORIZO, mensagens.BOTAO_NAO_AUTORIZO),
        ),
    )


def _opcao_ou_texto(
    id_opcao: str | None,
    valores: dict[str, bool],
    texto: str,
    interpretar: Callable[[str], bool],
) -> bool:
    """Lê a resposta de uma pergunta de botões, tocada ou digitada.

    Parâmetros:
        id_opcao: identificador do botão tocado, se houver.
        valores: valor de cada botão da pergunta.
        texto: resposta digitada (ou título do botão).
        interpretar: função que interpreta a resposta digitada.

    Retorna:
        O valor da resposta.

    Exceções:
        ErroValidacao: se o botão tocado não for desta pergunta ou se o texto
            não puder ser interpretado.
    """
    if id_opcao is None:
        return interpretar(texto)
    if id_opcao not in valores:
        raise ErroValidacao(mensagens.OPCAO_INDISPONIVEL)
    return valores[id_opcao]


def _anotar_ano_e_condicao(moto: EscolhaMoto, texto: str, hoje: date) -> EscolhaMoto:
    """Registra o ano do modelo e a condição (0 km ou usada) citados no texto.

    Parâmetros:
        moto: identificação em andamento.
        texto: mensagem do cliente, como ``"titan 2024 0km"``.
        hoje: data atual, que limita o maior ano aceito.

    Retorna:
        A identificação com o ano e a condição do texto; o que o texto não
        citar continua como estava.
    """
    condicao = extrair_condicao(texto)
    return replace(
        moto,
        zero_km=moto.zero_km if condicao is None else condicao,
        ano=extrair_ano(texto, hoje) or moto.ano,
    )


def _com_moto(sessao: Sessao, etapa: Etapa, moto: EscolhaMoto | None) -> Sessao:
    """Monta a sessão numa etapa da moto, mantendo os dados já coletados.

    Parâmetros:
        sessao: estado atual.
        etapa: nova etapa.
        moto: identificação em andamento, ou ``None`` para recomeçá-la.

    Retorna:
        A nova sessão, com autorização, CPF, data, CEP e celular mantidos.
    """
    return replace(sessao, etapa=etapa, moto=moto)


def _sem_filtros(moto: EscolhaMoto) -> EscolhaMoto:
    """Remove os filtros de marca e de família escolhidos nas listas.

    Parâmetros:
        moto: identificação em andamento.

    Retorna:
        A mesma identificação, sem os filtros.
    """
    return replace(moto, codigo_marca=None, familia=None)


def _quantidade(numero: int, singular: str, plural: str) -> str:
    """Escreve uma quantidade com a palavra no singular ou no plural.

    Parâmetros:
        numero: quantidade.
        singular: palavra para 1.
        plural: palavra para as demais quantidades.

    Retorna:
        Texto como ``"1 versão"`` ou ``"9 versões"``.
    """
    return f"{numero} {singular if numero == 1 else plural}"


def _responder_sem_coleta(
    sessao: Sessao, texto: str | None, comando: str | None
) -> Resultado:
    """Responde a quem não tem coleta em andamento (concluída ou cancelada).

    Parâmetros:
        sessao: estado atual, em uma etapa final.
        texto: conteúdo da mensagem, ou ``None`` se ela não for de texto.
        comando: comando reconhecido na mensagem, se houver.

    Retorna:
        Uma nova coleta, no pedido de autorização, quando o comando for
        ``INICIAR``; caso contrário, o mesmo estado e a orientação para enviar
        ``INICIAR``.
    """
    if comando == COMANDO_INICIAR:
        return Resultado(
            Sessao(Etapa.AUTORIZACAO), _pergunta_autorizacao().com_prefixo(mensagens.NOVA_COLETA)
        )
    if texto is None:
        return Resultado(
            sessao,
            Resposta(_juntar(mensagens.APENAS_TEXTO, mensagens.SEM_COLETA_EM_ANDAMENTO)),
        )
    return Resultado(sessao, Resposta(mensagens.SEM_COLETA_EM_ANDAMENTO))


def _identificar_comando(texto: str | None) -> str | None:
    """Reconhece os comandos CANCELAR e INICIAR, sem diferenciar maiúsculas.

    Parâmetros:
        texto: conteúdo da mensagem, ou ``None`` se ela não for de texto.

    Retorna:
        O comando em maiúsculas, ou ``None`` se a mensagem não for um comando.
    """
    if texto is None:
        return None
    candidato = texto.strip().upper()
    return candidato if candidato in (COMANDO_CANCELAR, COMANDO_INICIAR) else None


def _juntar(*partes: str) -> str:
    """Junta trechos de resposta em uma única mensagem, separados por linha em branco.

    Parâmetros:
        partes: trechos na ordem em que devem aparecer.

    Retorna:
        O texto final da mensagem.
    """
    return "\n\n".join(partes)
