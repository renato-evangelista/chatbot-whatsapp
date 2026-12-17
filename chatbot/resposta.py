"""Respostas do chatbot: texto simples, botões de resposta ou lista de opções.

As regras da conversa (``chatbot.conversa``) montam uma ``Resposta`` sem saber
como ela será entregue; o cliente da Cloud API (``chatbot.whatsapp``) a
converte em mensagem de texto, de botões ou de lista. Os limites abaixo são os
da Meta para mensagens interativas.
"""

from dataclasses import dataclass

MAXIMO_BOTOES = 3
"""Uma mensagem de botões aceita até três botões de resposta."""
LIMITE_TITULO_BOTAO = 20
LIMITE_CORPO_BOTOES = 1024

MAXIMO_LINHAS_LISTA = 10
"""Uma lista aceita até dez linhas, somando todas as seções."""
LIMITE_TITULO_LINHA = 24
LIMITE_DESCRICAO_LINHA = 72
LIMITE_ROTULO_LISTA = 20
LIMITE_TITULO_SECAO = 24
LIMITE_CORPO_LISTA = 4096

LIMITE_TEXTO = 4096
"""Tamanho máximo de uma mensagem de texto."""

RETICENCIAS = "…"


@dataclass(frozen=True)
class Opcao:
    """Uma opção tocável: botão de resposta ou linha de lista.

    Atributos:
        id: identificador devolvido pela Meta quando a pessoa toca na opção.
        titulo: texto da opção (até 20 caracteres em botões e 24 em listas).
        descricao: texto complementar, exibido só nas linhas de lista (até 72
            caracteres).
    """

    id: str
    titulo: str
    descricao: str | None = None


@dataclass(frozen=True)
class Resposta:
    """Mensagem a enviar ao usuário.

    Sem opções, é uma mensagem de texto. Com ``botoes``, vira uma mensagem com
    até três botões de resposta; com ``lista``, uma mensagem com um botão que
    abre uma lista de até dez linhas. As duas formas não se combinam.

    Atributos:
        texto: texto da mensagem (corpo, nas mensagens interativas).
        botoes: botões de resposta.
        lista: linhas da lista de opções.
        rotulo_lista: texto do botão que abre a lista.
        titulo_secao: título da seção única da lista.
        antes: texto enviado numa mensagem própria, antes desta, como a
            apresentação do primeiro contato. Fica separado para não ocupar o
            limite de 1.024 caracteres do corpo das mensagens de botões.
    """

    texto: str
    botoes: tuple[Opcao, ...] = ()
    lista: tuple[Opcao, ...] = ()
    rotulo_lista: str = "Ver opções"
    titulo_secao: str = "Opções"
    antes: str | None = None

    def __post_init__(self) -> None:
        """Confere a quantidade de opções, que a Meta recusaria.

        Exceções:
            ValueError: se houver botões e lista ao mesmo tempo, mais de três
                botões ou mais de dez linhas.
        """
        if self.botoes and self.lista:
            raise ValueError("Use botões ou lista, não os dois na mesma resposta.")
        if len(self.botoes) > MAXIMO_BOTOES:
            raise ValueError(f"Uma resposta aceita no máximo {MAXIMO_BOTOES} botões.")
        if len(self.lista) > MAXIMO_LINHAS_LISTA:
            raise ValueError(f"Uma lista aceita no máximo {MAXIMO_LINHAS_LISTA} linhas.")

    def com_prefixo(self, prefixo: str) -> "Resposta":
        """Devolve a mesma resposta com um trecho antes do texto.

        Usado para explicar um erro e repetir a pergunta atual com as mesmas
        opções.

        Parâmetros:
            prefixo: trecho a colocar antes do texto, separado por uma linha
                em branco.

        Retorna:
            Uma nova resposta com o texto ampliado.
        """
        return Resposta(
            f"{prefixo}\n\n{self.texto}",
            self.botoes,
            self.lista,
            self.rotulo_lista,
            self.titulo_secao,
            self.antes,
        )


def encurtar(texto: str, limite: int) -> str:
    """Corta um texto que passe do limite, terminando com reticências.

    Parâmetros:
        texto: texto a ajustar.
        limite: quantidade máxima de caracteres, contando as reticências.

    Retorna:
        O próprio texto, se couber; caso contrário, o início dele seguido de
        ``…``, com exatamente ``limite`` caracteres ou menos.
    """
    if len(texto) <= limite:
        return texto
    return texto[: limite - len(RETICENCIAS)].rstrip() + RETICENCIAS
