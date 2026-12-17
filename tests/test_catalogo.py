"""Testes do catálogo de motos: normalização, famílias, busca por texto livre e agrupamentos."""

import pytest

from chatbot.catalogo import (
    MARCAS_PRIORITARIAS,
    Catalogo,
    ModeloMoto,
    agrupar_familias,
    agrupar_marcas,
    familia_do_modelo,
    mais_recentes,
    normalizar,
    ordem_da_marca,
    termos,
    termos_da_busca,
)
from tests.apoio import MODELOS_FICTICIOS

CATALOGO = Catalogo(MODELOS_FICTICIOS)
TITANS_160 = ["CG 160 TITAN", "CG 160 TITAN 25TH ANNIVERSARY", "CG 160 TITAN S Flex"]


def nomes(modelos: list[ModeloMoto]) -> list[str]:
    """Nomes dos modelos em ordem alfabética, para comparar resultados de busca.

    Parâmetros:
        modelos: modelos encontrados.

    Retorna:
        Os nomes ordenados.
    """
    return sorted(modelo.modelo for modelo in modelos)


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [
        ("CG160 Titã!", "cg 160 tita"),
        ("  XRE-300  ", "xre 300"),
        ("１６０", "160"),
        ("Biz125+", "biz 125"),
        ("", ""),
    ],
)
def test_normalizacao_tira_acentos_e_separa_letras_de_numeros(entrada: str, esperado: str) -> None:
    """Minúsculas, sem acentos e sem pontuação, com letras e números separados.

    Parâmetros:
        entrada: texto livre.
        esperado: texto normalizado.
    """
    assert normalizar(entrada) == esperado


def test_termos_numericos_perdem_zeros_a_esquerda() -> None:
    """"MT-03" e "mt 3" geram os mesmos termos."""
    assert termos("MT-03") == termos("mt 3") == ["mt", "3"]


@pytest.mark.parametrize(
    ("nome", "familia"),
    [
        ("CG 160 TITAN S Flex", "CG 160"),
        ("XRE 300/ 300 ABS/ FLEX", "XRE 300"),
        ("BIZ 125+", "BIZ 125"),
        ("CB 1000R/ABS", "CB 1000R"),
        ("MT-03 321/ABS", "MT-03"),
        ("BREAKOUT FXBR", "BREAKOUT"),
    ],
)
def test_familia_vai_ate_o_primeiro_termo_com_numero(nome: str, familia: str) -> None:
    """A família corresponde ao "modelo" do formulário do banco, sem a versão.

    Parâmetros:
        nome: nome do modelo na FIPE.
        familia: família esperada.
    """
    assert familia_do_modelo(nome) == familia


def test_busca_ignora_palavras_comuns_ano_e_zero_km() -> None:
    """Só sobram os termos que podem identificar o modelo."""
    assert termos_da_busca("Quero uma moto CG 160 Titan 2024 0km, seminova") == ["cg", "160", "titan"]


def test_numero_sozinho_traz_todos_os_modelos_com_ele() -> None:
    """"160" corresponde a modelos de várias marcas e famílias."""
    assert len(CATALOGO.buscar("160")) == 12


def test_busca_exige_todos_os_termos_e_numeros_so_valem_iguais() -> None:
    """"150" não encontra os modelos 160, e cada termo restringe o resultado."""
    assert nomes(CATALOGO.buscar("cg 160 titan")) == TITANS_160
    assert nomes(CATALOGO.buscar("titan 150")) == ["CG 150 TITAN-ES"]
    assert nomes(CATALOGO.buscar("cg160 start")) == ["CG 160 START"]


@pytest.mark.parametrize("texto", ["titam 160", "tita 160", "CG 160 TITÃ"])
def test_erros_de_digitacao_e_inicio_de_palavra(texto: str) -> None:
    """Grafias parecidas e palavras incompletas encontram "titan".

    Parâmetros:
        texto: descrição com erro de digitação ou abreviada.
    """
    assert nomes(CATALOGO.buscar(texto)) == TITANS_160


def test_apelido_encontra_o_nome_do_catalogo() -> None:
    """"bis" é um apelido de "biz", que a busca por semelhança não alcançaria."""
    assert nomes(CATALOGO.buscar("bis")) == ["BIZ 125 EX/ 125 EX FLEX", "BIZ 125 KS/ 125 KS FLEX"]


def test_combustivel_nao_e_exigido_mas_ordena() -> None:
    """A FIPE nem sempre escreve "flex"; o modelo sem a palavra continua candidato."""
    encontrados = CATALOGO.buscar("cg 160 titan flex")
    assert nomes(encontrados) == TITANS_160
    assert encontrados[0].modelo == "CG 160 TITAN S Flex"


def test_termo_de_versao_restringe_quando_algum_modelo_o_tem() -> None:
    """"ex" separa a Biz EX; "es" não existe nas Titan 160, que continuam todas."""
    assert nomes(CATALOGO.buscar("biz 125 ex")) == ["BIZ 125 EX/ 125 EX FLEX"]
    assert nomes(CATALOGO.buscar("cg 160 titan es")) == TITANS_160


def test_letra_solta_restringe_quando_possivel() -> None:
    """"titan s" é a Titan S; uma letra que nenhum modelo tem não atrapalha."""
    assert nomes(CATALOGO.buscar("titan s")) == ["CG 160 TITAN S Flex"]
    assert nomes(CATALOGO.buscar("cg 160 titan z")) == TITANS_160


@pytest.mark.parametrize("texto", ["não sei", "vermelha", "0 km", "2024", "", "moto"])
def test_texto_sem_termo_do_catalogo_nao_traz_candidatos(texto: str) -> None:
    """Sem nenhum termo reconhecido não há candidatos.

    Parâmetros:
        texto: texto que não identifica modelo nenhum.
    """
    assert CATALOGO.buscar(texto) == []
    assert not CATALOGO.reconhece(texto)


def test_modelos_mais_novos_vem_primeiro() -> None:
    """Sem outra diferença, códigos FIPE maiores (modelos mais novos) vêm antes."""
    assert [modelo.modelo for modelo in CATALOGO.buscar("cg 160 titan")] == [
        "CG 160 TITAN",
        "CG 160 TITAN S Flex",
        "CG 160 TITAN 25TH ANNIVERSARY",
    ]


def test_obter_modelo_pela_chave() -> None:
    """A chave é formada pelos códigos FIPE da marca e do modelo."""
    modelo = CATALOGO.obter("80:11667")
    assert modelo is not None
    assert (modelo.modelo, modelo.chave, modelo.familia, modelo.chave_familia) == (
        "CG 160 TITAN",
        "80:11667",
        "CG 160",
        "80:cg 160",
    )
    assert CATALOGO.obter("1:1") is None


def test_catalogo_vazio_nao_encontra_nada() -> None:
    """Antes da primeira atualização pela FIPE, o catálogo fica vazio."""
    vazio = Catalogo(())
    assert vazio.vazio and len(vazio) == 0
    assert vazio.buscar("cg 160") == []


def test_agrupamento_por_familia_e_por_marca() -> None:
    """Famílias e marcas seguem a ordem das listas: marcas mais vendidas primeiro."""
    candidatos = CATALOGO.buscar("160")
    assert [(f.marca, f.nome, len(f.modelos)) for f in agrupar_familias(candidatos)] == [
        ("HONDA", "CG 160", 6),
        ("HONDA", "NXR 160", 1),
        ("HONDA", "PCX 160", 1),
        ("YAMAHA", "NMAX 160", 1),
        ("HAOJUE", "DK 160", 1),
        ("HAOJUE", "NK 160", 1),
        ("BAJAJ", "DOMINAR NS160", 1),
    ]
    assert [(m.nome, m.quantidade) for m in agrupar_marcas(candidatos)] == [
        ("HONDA", 8),
        ("YAMAHA", 1),
        ("HAOJUE", 2),
        ("BAJAJ", 1),
    ]


def test_ordem_das_marcas() -> None:
    """Marcas prioritárias têm sua posição; as demais vêm depois de todas elas."""
    assert ordem_da_marca("HONDA") == 0
    assert ordem_da_marca("Royal Enfield") == MARCAS_PRIORITARIAS.index("royal enfield")
    assert ordem_da_marca("HARLEY-DAVIDSON") == MARCAS_PRIORITARIAS.index("harley davidson")
    assert ordem_da_marca("MARCA DESCONHECIDA") == len(MARCAS_PRIORITARIAS)


def test_mais_recentes_escolhe_pelo_codigo_e_ordena_pelo_nome() -> None:
    """Quando não cabem todos, ficam os mais novos, exibidos em ordem alfabética."""
    versoes = CATALOGO.buscar("cg 160")
    assert [modelo.modelo for modelo in mais_recentes(versoes, 3)] == [
        "CG 160 CARGO Flex",
        "CG 160 TITAN",
        "CG 160 TITAN S Flex",
    ]
