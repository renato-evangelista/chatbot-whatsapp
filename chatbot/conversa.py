"""Regras do fluxo de conversa: etapas, comandos e respostas do chatbot.

As funções deste módulo são puras: recebem o estado atual e a mensagem e
devolvem o novo estado e a resposta, sem acessar banco de dados nem rede. A
gravação fica concentrada em ``chatbot.atendimento``.
"""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from chatbot import mensagens
from chatbot.validacao import (
    ErroValidacao,
    validar_cpf,
    validar_data_nascimento,
    validar_modelo,
)

COMANDO_CANCELAR = "CANCELAR"
COMANDO_INICIAR = "INICIAR"


class Etapa(StrEnum):
    """Etapas de uma sessão; o valor de cada uma é o texto gravado no banco."""

    CPF = "cpf"
    DATA_NASCIMENTO = "data_nascimento"
    MODELO = "modelo"
    CONCLUIDA = "concluida"
    CANCELADA = "cancelada"


PERGUNTAS: dict[Etapa, str] = {
    Etapa.CPF: mensagens.PERGUNTA_CPF,
    Etapa.DATA_NASCIMENTO: mensagens.PERGUNTA_DATA_NASCIMENTO,
    Etapa.MODELO: mensagens.PERGUNTA_MODELO,
}
"""Pergunta de cada etapa de coleta; as etapas finais não fazem perguntas."""


@dataclass(frozen=True)
class Sessao:
    """Estado da conversa de um remetente.

    Atributos:
        etapa: etapa em que a conversa está.
        cpf: CPF já validado, guardado até a coleta terminar.
        data_nascimento: data de nascimento já validada, guardada até a
            coleta terminar.
    """

    etapa: Etapa
    cpf: str | None = None
    data_nascimento: date | None = None


@dataclass(frozen=True)
class DadosColetados:
    """Os três campos de uma coleta concluída, prontos para gravação.

    Atributos:
        cpf: CPF com 11 dígitos, em texto.
        data_nascimento: data de nascimento.
        modelo_motocicleta: modelo informado, sem espaços nas extremidades.
    """

    cpf: str
    data_nascimento: date
    modelo_motocicleta: str


@dataclass(frozen=True)
class Resultado:
    """Resultado do processamento de uma mensagem.

    Atributos:
        sessao: novo estado da conversa, que deve ser gravado.
        resposta: texto a enviar ao usuário.
        coleta: dados completos quando a mensagem concluiu a coleta; ``None``
            nos demais casos.
    """

    sessao: Sessao
    resposta: str
    coleta: DadosColetados | None = None


def avancar_conversa(
    sessao: Sessao | None,
    texto: str | None,
    hoje: date,
    mensagem_boas_vindas: str,
) -> Resultado:
    """Decide a resposta e o próximo estado da conversa para uma mensagem recebida.

    Regras, na ordem em que são aplicadas:

    1. Primeiro contato (sem sessão): envia as boas-vindas, com a finalidade
       da coleta, e a pergunta do CPF.
    2. Sem coleta em andamento (concluída ou cancelada): ``INICIAR`` começa
       uma nova coleta; qualquer outra mensagem recebe a orientação de enviar
       ``INICIAR``.
    3. Durante a coleta: mídia recebe o pedido de resposta em texto;
       ``CANCELAR`` descarta os dados parciais; ``INICIAR`` avisa que já há
       uma coleta em andamento; as demais mensagens são validadas como
       resposta da etapa atual. Respostas inválidas recebem a orientação de
       correção seguida da mesma pergunta.

    Parâmetros:
        sessao: estado atual do remetente, ou ``None`` no primeiro contato.
        texto: conteúdo da mensagem de texto, ou ``None`` quando a mensagem
            for mídia ou outro tipo sem texto.
        hoje: data atual no fuso configurado, limite da data de nascimento.
        mensagem_boas_vindas: apresentação do atendimento e da finalidade da
            coleta, enviada no primeiro contato.

    Retorna:
        O novo estado da sessão, a resposta ao usuário e, se a coleta tiver
        sido concluída, os dados coletados.
    """
    if sessao is None:
        return Resultado(
            Sessao(Etapa.CPF), _juntar(mensagem_boas_vindas, mensagens.PERGUNTA_CPF)
        )

    comando = _identificar_comando(texto)
    if sessao.etapa not in PERGUNTAS:
        return _responder_sem_coleta(sessao, texto, comando)

    pergunta_atual = PERGUNTAS[sessao.etapa]
    if texto is None:
        return Resultado(sessao, _juntar(mensagens.APENAS_TEXTO, pergunta_atual))
    if comando == COMANDO_CANCELAR:
        return Resultado(Sessao(Etapa.CANCELADA), mensagens.CANCELAMENTO)
    if comando == COMANDO_INICIAR:
        return Resultado(sessao, _juntar(mensagens.COLETA_EM_ANDAMENTO, pergunta_atual))
    try:
        return _registrar_resposta(sessao, texto, hoje)
    except ErroValidacao as erro:
        return Resultado(sessao, _juntar(erro.orientacao, pergunta_atual))


def _registrar_resposta(sessao: Sessao, texto: str, hoje: date) -> Resultado:
    """Valida a resposta da etapa atual e avança para a etapa seguinte.

    Parâmetros:
        sessao: estado atual, em uma etapa de coleta.
        texto: resposta digitada pelo usuário.
        hoje: data atual, usada na validação da data de nascimento.

    Retorna:
        A próxima etapa com a próxima pergunta ou, na última etapa, a sessão
        concluída, a confirmação e os dados coletados.

    Exceções:
        ErroValidacao: se a resposta não passar na validação da etapa atual.
        RuntimeError: se a sessão estiver inconsistente (por exemplo, na etapa
            do modelo sem CPF gravado), o que o esquema do banco impede.
    """
    if sessao.etapa is Etapa.CPF:
        cpf = validar_cpf(texto)
        return Resultado(
            Sessao(Etapa.DATA_NASCIMENTO, cpf=cpf), mensagens.PERGUNTA_DATA_NASCIMENTO
        )
    if sessao.etapa is Etapa.DATA_NASCIMENTO:
        data_nascimento = validar_data_nascimento(texto, hoje)
        return Resultado(
            Sessao(Etapa.MODELO, cpf=sessao.cpf, data_nascimento=data_nascimento),
            mensagens.PERGUNTA_MODELO,
        )
    if sessao.etapa is Etapa.MODELO:
        modelo = validar_modelo(texto)
        if sessao.cpf is None or sessao.data_nascimento is None:
            raise RuntimeError("Sessão inconsistente: faltam dados das etapas anteriores.")
        dados = DadosColetados(
            cpf=sessao.cpf,
            data_nascimento=sessao.data_nascimento,
            modelo_motocicleta=modelo,
        )
        return Resultado(Sessao(Etapa.CONCLUIDA), mensagens.CONFIRMACAO, coleta=dados)
    raise RuntimeError(f"A etapa {sessao.etapa.value} não recebe respostas de coleta.")


def _responder_sem_coleta(
    sessao: Sessao, texto: str | None, comando: str | None
) -> Resultado:
    """Responde a quem não tem coleta em andamento (concluída ou cancelada).

    Parâmetros:
        sessao: estado atual, em uma etapa final.
        texto: conteúdo da mensagem, ou ``None`` se ela não for de texto.
        comando: comando reconhecido na mensagem, se houver.

    Retorna:
        Uma nova coleta, na etapa do CPF, quando o comando for ``INICIAR``;
        caso contrário, o mesmo estado e a orientação para enviar ``INICIAR``.
    """
    if comando == COMANDO_INICIAR:
        return Resultado(
            Sessao(Etapa.CPF), _juntar(mensagens.NOVA_COLETA, mensagens.PERGUNTA_CPF)
        )
    if texto is None:
        return Resultado(
            sessao, _juntar(mensagens.APENAS_TEXTO, mensagens.SEM_COLETA_EM_ANDAMENTO)
        )
    return Resultado(sessao, mensagens.SEM_COLETA_EM_ANDAMENTO)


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
