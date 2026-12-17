"""Catálogo de motocicletas (tabela FIPE) e busca do modelo descrito pelo cliente.

O cliente escreve o modelo do jeito dele ("160", "cg titan", "bis 125"). A
busca transforma esse texto em candidatos do catálogo, sem adivinhar a versão:
quem escolhe é o próprio cliente, numa lista (veja ``chatbot.conversa``).

Como a busca funciona:

1. O texto é normalizado: minúsculas, sem acentos e com letras e números
   separados (``"CG160"`` vira ``"cg 160"``). Anos (``2024``), "0 km" e
   palavras sem relação com o modelo ("quero", "moto", "minha") são ignorados.
2. Cada termo restante é procurado no vocabulário do catálogo: igual, como
   início de palavra (``"tit"`` → ``"titan"``), por apelido (``"bis"`` →
   ``"biz"``) ou por semelhança, para erros de digitação (``"titam"`` →
   ``"titan"``). Números só valem iguais: 150 não é 160. Termos que não
   aparecem em nenhum modelo são descartados.
3. Um modelo é candidato quando contém todos os termos reconhecidos. O
   combustível ("flex", "mix") não é exigido, porque a FIPE nem sempre o põe
   no nome; serve apenas para ordenar o resultado. Termos de versão ("ex",
   "abs", "ks", "edição especial") e letras soltas ("z" em ``"z400"``, "s" em
   ``"titan s"``) ficam com os candidatos que têm o maior número deles; se
   nenhum modelo tiver nenhum, todos continuam candidatos.

O catálogo vem da tabela FIPE (veja ``chatbot.atualizar_catalogo``). Na FIPE,
o nome do modelo de uma moto já inclui a versão (``"CG 160 TITAN S Flex"``).
A "família" (``"CG 160"``) é derivada do nome: vai até o primeiro termo com
número, que costuma ser a cilindrada.
"""

import difflib
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass

MARCAS_PRIORITARIAS = (
    "honda",
    "yamaha",
    "shineray",
    "haojue",
    "bajaj",
    "royal enfield",
    "suzuki",
    "kawasaki",
    "bmw",
    "triumph",
    "dafra",
    "harley davidson",
    "ktm",
    "ducati",
)
"""Marcas mais vendidas no Brasil, na ordem em que aparecem nas listas. As
demais vêm depois, em ordem alfabética."""

APELIDOS = {
    "bis": "biz",
    "bizinha": "biz",
    "popzinha": "pop",
    "hd": "harley",
    "harlei": "harley",
}
"""Apelidos e grafias comuns que não se parecem o bastante com o nome no
catálogo para a busca por semelhança encontrar."""

TERMOS_GENERICOS = frozenset(
    {"flex", "flexone", "blueflex", "mix", "fi", "injection", "injecao"}
)
"""Combustível e injeção: muitas versões são flex sem que a FIPE escreva isso
no nome. Não são exigidos na busca; só ordenam o resultado."""

TERMOS_DE_VERSAO = frozenset(
    {
        "es", "esd", "esdi", "esdd", "esi", "ks", "kse", "ex", "abs", "cbs", "dlx",
        "std", "special", "edition", "ed", "especial", "edicao", "limitada",
    }
)
"""Termos que distinguem versões. Ficam os candidatos que têm o maior número
deles (todos, se nenhum candidato tiver nenhum)."""

PALAVRAS_IGNORADAS = frozenset(
    {
        "a", "o", "as", "os", "um", "uma", "uns", "umas", "de", "da", "do", "das",
        "dos", "e", "em", "no", "na", "nos", "nas", "pra", "para", "pro", "com",
        "sem", "por", "que", "eu", "meu", "minha", "seu", "sua", "essa", "esse",
        "isso", "esta", "este", "aqui", "tem", "ter", "tenho", "sou", "estou",
        "quero", "queria", "gostaria", "preciso", "procuro", "procurando",
        "interesse", "financiar", "financiamento", "comprar", "compra", "moto",
        "motos", "motocicleta", "motocicletas", "motoca", "modelo", "versao",
        "marca", "ano", "cor", "tipo", "oi", "ola", "bom", "boa", "dia", "tarde",
        "noite", "obrigado", "obrigada", "favor", "nova", "novo", "novinha",
        "zero", "zerada", "zerinho", "okm", "km", "usada", "usado", "seminova",
        "seminovo", "semi", "nao", "sei", "sabe", "sabia", "lembro", "la", "ideia",
        "acho", "talvez", "qualquer", "algum", "alguma", "ver", "vou", "pode", "ser",
        "so", "ja", "mais",
    }
)
"""Palavras comuns nas mensagens que não identificam um modelo."""

ANO_MINIMO = 1950
"""Menor ano-modelo aceito."""

_PADRAO_ANO = re.compile(r"\b(19[5-9][0-9]|20[0-9]{2})\b")
_PADRAO_ZERO_KM = re.compile(r"\b(0|zero) km\b")
_PADRAO_LETRA_NUMERO = re.compile(r"(?<=[a-z])(?=[0-9])|(?<=[0-9])(?=[a-z])")
_PADRAO_NAO_ALFANUMERICO = re.compile(r"[^a-z0-9]+")
_SEPARADORES_FAMILIA = re.compile(r"[\s/]+")
_PONTUACAO_DAS_PONTAS = ".,;:-+()*"

SEMELHANCA_MINIMA = 0.8
"""Semelhança mínima (de 0 a 1) para aceitar um erro de digitação."""
TAMANHO_MINIMO_APROXIMADO = 4
"""Termos mais curtos só valem iguais ao catálogo (ou por apelido), sem busca
por início de palavra nem por semelhança."""


@dataclass(frozen=True)
class ModeloMoto:
    """Um modelo de motocicleta do catálogo, com a versão incluída no nome.

    Atributos:
        codigo_marca: código da marca na tabela FIPE.
        marca: nome da marca, como a FIPE o escreve (ex.: ``"HONDA"``).
        codigo_modelo: código do modelo na tabela FIPE.
        modelo: nome do modelo com a versão (ex.: ``"CG 160 TITAN S Flex"``).
    """

    codigo_marca: str
    marca: str
    codigo_modelo: str
    modelo: str

    @property
    def chave(self) -> str:
        """Identificador estável do modelo, formado pelos códigos da FIPE.

        Retorna:
            Texto como ``"80:8976"``.
        """
        return f"{self.codigo_marca}:{self.codigo_modelo}"

    @property
    def familia(self) -> str:
        """Nome da família do modelo, derivado do nome (ex.: ``"CG 160"``).

        Retorna:
            O nome até o primeiro termo com número ou, se não houver número,
            a primeira palavra.
        """
        return familia_do_modelo(self.modelo)

    @property
    def chave_familia(self) -> str:
        """Identificador da família, único entre as marcas.

        Retorna:
            Texto como ``"80:cg 160"``.
        """
        return f"{self.codigo_marca}:{normalizar(self.familia)}"

    @property
    def recencia(self) -> int:
        """Número que cresce com a idade do modelo na FIPE.

        A FIPE numera os modelos em ordem de cadastro, então códigos maiores
        indicam modelos mais novos. Serve para mostrar primeiro os atuais
        quando há opções demais para uma lista.

        Retorna:
            O código do modelo como número, ou 0 se não for numérico.
        """
        return int(self.codigo_modelo) if self.codigo_modelo.isdigit() else 0


@dataclass(frozen=True)
class Familia:
    """Grupo de versões de um mesmo modelo, como todas as "CG 160" da Honda.

    Atributos:
        chave: identificador da família (veja ``ModeloMoto.chave_familia``).
        codigo_marca: código da marca na FIPE.
        marca: nome da marca.
        nome: nome da família, como ``"CG 160"``.
        modelos: versões da família, das mais novas para as mais antigas.
    """

    chave: str
    codigo_marca: str
    marca: str
    nome: str
    modelos: tuple[ModeloMoto, ...]

    @property
    def recencia(self) -> int:
        """Recência da versão mais nova da família.

        Retorna:
            O maior ``recencia`` entre as versões.
        """
        return max(modelo.recencia for modelo in self.modelos)


@dataclass(frozen=True)
class Marca:
    """Marca presente entre os candidatos de uma busca.

    Atributos:
        codigo: código da marca na FIPE.
        nome: nome da marca.
        quantidade: quantos candidatos são dessa marca.
    """

    codigo: str
    nome: str
    quantidade: int


def normalizar(texto: str) -> str:
    """Normaliza um texto para comparação.

    Remove acentos, passa para minúsculas, troca pontuação por espaço e separa
    letras de números.

    Parâmetros:
        texto: texto livre, como ``"CG160 Titã!"``.

    Retorna:
        Texto como ``"cg 160 tita"``.
    """
    decomposto = unicodedata.normalize("NFKD", texto)
    sem_acentos = "".join(letra for letra in decomposto if not unicodedata.combining(letra))
    alfanumerico = _PADRAO_NAO_ALFANUMERICO.sub(" ", sem_acentos.lower())
    return " ".join(_PADRAO_LETRA_NUMERO.sub(" ", alfanumerico).split())


def termos(texto: str) -> list[str]:
    """Divide um texto normalizado em termos, sem zeros à esquerda nos números.

    Parâmetros:
        texto: texto livre.

    Retorna:
        Os termos, como ``["mt", "3"]`` para ``"MT-03"``.
    """
    return [_sem_zeros_a_esquerda(termo) for termo in normalizar(texto).split()]


def familia_do_modelo(nome: str) -> str:
    """Deriva o nome da família a partir do nome do modelo na FIPE.

    Parâmetros:
        nome: nome do modelo, como ``"CG 160 TITAN S Flex"`` ou
            ``"XRE 300/ 300 ABS/ FLEX"``.

    Retorna:
        O nome até o primeiro termo com número (``"CG 160"``, ``"XRE 300"``)
        ou, se não houver número, a primeira palavra.
    """
    partes = [parte.strip(_PONTUACAO_DAS_PONTAS) for parte in _SEPARADORES_FAMILIA.split(nome)]
    partes = [parte for parte in partes if parte]
    for indice, parte in enumerate(partes):
        if any(caractere.isdigit() for caractere in parte):
            return " ".join(partes[: indice + 1])
    return partes[0] if partes else nome.strip()


def ordem_da_marca(nome: str) -> int:
    """Posição da marca nas listas: as mais vendidas primeiro.

    Parâmetros:
        nome: nome da marca, em qualquer grafia.

    Retorna:
        A posição em ``MARCAS_PRIORITARIAS``, ou um número maior que todas
        elas para as demais marcas.
    """
    normalizada = normalizar(nome)
    if normalizada in MARCAS_PRIORITARIAS:
        return MARCAS_PRIORITARIAS.index(normalizada)
    return len(MARCAS_PRIORITARIAS)


def agrupar_familias(modelos: Iterable[ModeloMoto]) -> list[Familia]:
    """Agrupa modelos por família.

    Parâmetros:
        modelos: modelos a agrupar.

    Retorna:
        As famílias na ordem das listas: marcas mais vendidas primeiro e,
        dentro de cada marca, ordem alfabética. As versões de cada família
        ficam das mais novas para as mais antigas.
    """
    grupos: dict[str, list[ModeloMoto]] = {}
    for modelo in modelos:
        grupos.setdefault(modelo.chave_familia, []).append(modelo)
    familias = []
    for chave, versoes in grupos.items():
        versoes.sort(key=lambda modelo: -modelo.recencia)
        primeira = versoes[0]
        familias.append(
            Familia(chave, primeira.codigo_marca, primeira.marca, primeira.familia, tuple(versoes))
        )
    familias.sort(key=lambda familia: (ordem_da_marca(familia.marca), familia.marca, familia.nome))
    return familias


def agrupar_marcas(modelos: Iterable[ModeloMoto]) -> list[Marca]:
    """Lista as marcas presentes entre os modelos.

    Parâmetros:
        modelos: modelos a agrupar.

    Retorna:
        As marcas mais vendidas primeiro; as demais, das que têm mais
        candidatos para as que têm menos e, no empate, em ordem alfabética.
    """
    nomes: dict[str, str] = {}
    quantidades: dict[str, int] = {}
    for modelo in modelos:
        nomes.setdefault(modelo.codigo_marca, modelo.marca)
        quantidades[modelo.codigo_marca] = quantidades.get(modelo.codigo_marca, 0) + 1
    marcas = [Marca(codigo, nomes[codigo], quantidade) for codigo, quantidade in quantidades.items()]
    marcas.sort(key=lambda marca: (ordem_da_marca(marca.nome), -marca.quantidade, marca.nome))
    return marcas


def ordenar_para_exibicao(modelos: Iterable[ModeloMoto]) -> list[ModeloMoto]:
    """Ordena modelos como eles aparecem nas listas.

    Parâmetros:
        modelos: modelos a ordenar.

    Retorna:
        Os modelos por marca (mais vendidas primeiro), família e nome.
    """
    return sorted(modelos, key=_ordem_de_exibicao)


def mais_recentes(modelos: Iterable[ModeloMoto], quantidade: int) -> list[ModeloMoto]:
    """Escolhe os modelos mais novos e os devolve em ordem de exibição.

    Parâmetros:
        modelos: modelos candidatos.
        quantidade: quantos manter.

    Retorna:
        Até ``quantidade`` modelos, os de maior recência, ordenados por marca
        (mais vendidas primeiro), família e nome.
    """
    escolhidos = sorted(modelos, key=lambda modelo: -modelo.recencia)[:quantidade]
    return ordenar_para_exibicao(escolhidos)


def termos_da_busca(texto: str) -> list[str]:
    """Extrai de um texto livre os termos que podem identificar um modelo.

    Parâmetros:
        texto: descrição da moto escrita pelo cliente.

    Retorna:
        Os termos normalizados, sem anos, sem "0 km" e sem palavras comuns.
    """
    normalizado = _PADRAO_ZERO_KM.sub(" ", normalizar(texto))
    normalizado = _PADRAO_ANO.sub(" ", normalizado)
    return [
        _sem_zeros_a_esquerda(termo)
        for termo in normalizado.split()
        if termo not in PALAVRAS_IGNORADAS
    ]


class Catalogo:
    """Catálogo de modelos em memória, com busca por texto livre."""

    def __init__(self, modelos: Iterable[ModeloMoto]) -> None:
        """Prepara os índices de busca.

        Parâmetros:
            modelos: modelos do catálogo, em qualquer ordem.
        """
        self._modelos = tuple(modelos)
        self._por_chave = {modelo.chave: modelo for modelo in self._modelos}
        self._termos_por_chave = {
            modelo.chave: frozenset(termos(f"{modelo.marca} {modelo.modelo}"))
            for modelo in self._modelos
        }
        vocabulario: set[str] = set()
        for conjunto in self._termos_por_chave.values():
            vocabulario |= conjunto
        self._vocabulario = frozenset(vocabulario)
        self._palavras = sorted(termo for termo in vocabulario if termo.isalpha() and len(termo) >= 3)

    def __len__(self) -> int:
        """Quantidade de modelos no catálogo.

        Retorna:
            O número de modelos.
        """
        return len(self._modelos)

    @property
    def vazio(self) -> bool:
        """Indica se o catálogo ainda não foi carregado da FIPE.

        Retorna:
            ``True`` se não houver nenhum modelo.
        """
        return not self._modelos

    def obter(self, chave: str) -> ModeloMoto | None:
        """Procura um modelo pela chave (códigos da marca e do modelo).

        Parâmetros:
            chave: chave como ``"80:8976"``.

        Retorna:
            O modelo, ou ``None`` se a chave não existir no catálogo.
        """
        return self._por_chave.get(chave)

    def buscar(self, texto: str) -> list[ModeloMoto]:
        """Encontra os modelos que correspondem à descrição do cliente.

        Parâmetros:
            texto: descrição livre, como ``"160"`` ou ``"quero uma titan 2024"``.

        Retorna:
            Os candidatos, primeiro os que contêm mais termos genéricos da
            busca e depois os mais novos. Lista vazia se nenhum termo for
            reconhecido ou se nenhum modelo tiver todos os termos exigidos.
        """
        exigidos: list[frozenset[str]] = []
        flexiveis: list[frozenset[str]] = []
        genericos: list[frozenset[str]] = []
        for termo in termos_da_busca(texto):
            alternativas = self._reconhecer(termo)
            if not alternativas:
                continue
            if termo in TERMOS_GENERICOS:
                genericos.append(alternativas)
            elif termo in TERMOS_DE_VERSAO or (len(termo) == 1 and termo.isalpha()):
                flexiveis.append(alternativas)
            else:
                exigidos.append(alternativas)
        if not exigidos:
            return []
        candidatos = []
        for modelo in self._modelos:
            termos_do_modelo = self._termos_por_chave[modelo.chave]
            if all(alternativas & termos_do_modelo for alternativas in exigidos):
                de_versao = sum(1 for grupo in flexiveis if grupo & termos_do_modelo)
                de_combustivel = sum(1 for grupo in genericos if grupo & termos_do_modelo)
                candidatos.append((de_versao, de_combustivel, modelo))
        melhor = max((de_versao for de_versao, _, _ in candidatos), default=0)
        escolhidos = [(pontos, modelo) for de_versao, pontos, modelo in candidatos if de_versao == melhor]
        escolhidos.sort(key=lambda par: (-par[0], -par[1].recencia, _ordem_de_exibicao(par[1])))
        return [modelo for _, modelo in escolhidos]

    def reconhece(self, texto: str) -> bool:
        """Indica se o texto tem algum termo que aparece no catálogo.

        Serve para distinguir uma descrição de moto de respostas como "0 km",
        "2020" ou "ok", que não identificam modelo nenhum.

        Parâmetros:
            texto: texto livre.

        Retorna:
            ``True`` se algum termo do texto for reconhecido no vocabulário.
        """
        return any(self._reconhecer(termo) for termo in termos_da_busca(texto))

    def _reconhecer(self, termo: str) -> frozenset[str]:
        """Liga um termo da busca às palavras do catálogo que ele pode indicar.

        Parâmetros:
            termo: termo normalizado da busca.

        Retorna:
            As palavras do vocabulário aceitas para o termo (igual, apelido,
            início de palavra ou parecida); vazio se não houver nenhuma.
        """
        if termo in self._vocabulario:
            return frozenset({termo})
        apelido = APELIDOS.get(termo)
        if apelido in self._vocabulario:
            return frozenset({apelido})
        if termo.isdigit() or len(termo) < TAMANHO_MINIMO_APROXIMADO:
            return frozenset()
        com_o_prefixo = {palavra for palavra in self._palavras if palavra.startswith(termo)}
        if com_o_prefixo:
            return frozenset(com_o_prefixo)
        return frozenset(difflib.get_close_matches(termo, self._palavras, n=3, cutoff=SEMELHANCA_MINIMA))


def _ordem_de_exibicao(modelo: ModeloMoto) -> tuple[int, str, str, str]:
    """Chave de ordenação dos modelos nas listas.

    Parâmetros:
        modelo: modelo a ordenar.

    Retorna:
        Posição da marca, nome da marca, família e nome do modelo.
    """
    return (ordem_da_marca(modelo.marca), modelo.marca, normalizar(modelo.familia), normalizar(modelo.modelo))


def _sem_zeros_a_esquerda(termo: str) -> str:
    """Remove zeros à esquerda de um termo numérico (``"03"`` vira ``"3"``).

    Parâmetros:
        termo: termo normalizado.

    Retorna:
        O termo sem zeros à esquerda, ou o próprio termo se não for numérico.
    """
    if termo.isdigit():
        return termo.lstrip("0") or "0"
    return termo
