"""Testes da identificação guiada da moto nas regras da conversa (funções puras).

Cobrem a escolha por listas (marca, modelo e versão), as respostas digitadas,
as tentativas sem resultado, a revisão humana e as perguntas de condição, ano
e confirmação.
"""

from datetime import date, datetime, timezone

import pytest

from chatbot import mensagens
from chatbot.catalogo import Catalogo, ModeloMoto
from chatbot.conversa import (
    ID_CONFIRMAR,
    ID_CORRIGIR,
    ID_NENHUM,
    ID_SEM_ENTRADA,
    ID_USADA,
    ID_VALOR_NAO_SEI,
    ID_ZERO_KM,
    DadosColetados,
    EscolhaMoto,
    Etapa,
    Resultado,
    Sessao,
    avancar_conversa,
)
from chatbot.resposta import Resposta
from tests.apoio import CPF_FICTICIO_DIGITOS, MODELOS_FICTICIOS

HOJE = date(2026, 11, 19)
AGORA = datetime(2026, 11, 19, 15, 0, tzinfo=timezone.utc)
NASCIMENTO = date(1990, 3, 7)
SESSAO_MODELO = Sessao(
    Etapa.MODELO,
    cpf=CPF_FICTICIO_DIGITOS,
    data_nascimento=NASCIMENTO,
    autorizado_em=AGORA,
    cep="01310100",
)
CATALOGO = Catalogo(MODELOS_FICTICIOS)


def responder(
    sessao: Sessao,
    texto: str | None,
    id_opcao: str | None = None,
    catalogo: Catalogo = CATALOGO,
) -> Resultado:
    """Aplica uma mensagem à conversa, com a data e o catálogo dos testes.

    Parâmetros:
        sessao: estado atual.
        texto: texto digitado ou título da opção tocada; ``None`` para mídia.
        id_opcao: identificador da opção tocada, se houver.
        catalogo: catálogo de motos.

    Retorna:
        O resultado da conversa.
    """
    return avancar_conversa(
        sessao, texto, HOJE, "Boas-vindas", catalogo=catalogo, id_opcao=id_opcao, momento=AGORA
    )


def ids(resposta: Resposta) -> list[str]:
    """Identificadores das opções de uma resposta (lista ou botões).

    Parâmetros:
        resposta: resposta do chatbot.

    Retorna:
        Os identificadores, na ordem.
    """
    return [opcao.id for opcao in resposta.lista + resposta.botoes]


def percorrer(sessao: Sessao, *passos: str | tuple[str, str]) -> Resultado:
    """Aplica várias mensagens em sequência.

    Parâmetros:
        sessao: estado inicial.
        passos: textos digitados ou pares ``(título, id da opção)`` para toques.

    Retorna:
        O resultado da última mensagem.
    """
    resultado = Resultado(sessao, Resposta(""))
    for passo in passos:
        texto, id_opcao = passo if isinstance(passo, tuple) else (passo, None)
        resultado = responder(resultado.sessao, texto, id_opcao)
    return resultado


def catalogo_sintetico(*familias_por_marca: tuple[str, str, int]) -> Catalogo:
    """Monta um catálogo com uma família por modelo, para testar listas longas.

    Parâmetros:
        familias_por_marca: triplas ``(código da marca, marca, quantidade)``;
            cada modelo se chama ``"F<n> 150"``, então todos têm "150" e cada
            um forma uma família.

    Retorna:
        O catálogo.
    """
    modelos = []
    codigo = 1000
    for codigo_marca, marca, quantidade in familias_por_marca:
        for _ in range(quantidade):
            codigo += 1
            modelos.append(ModeloMoto(codigo_marca, marca, str(codigo), f"F{codigo} 150"))
    return Catalogo(modelos)


def test_um_unico_candidato_passa_direto_a_condicao() -> None:
    """Descrição precisa não gera lista: o chatbot pergunta se a moto é 0 km ou usada."""
    resultado = responder(SESSAO_MODELO, "cg 160 start")
    assert resultado.sessao.etapa is Etapa.CONDICAO
    assert resultado.sessao.moto is not None
    assert resultado.sessao.moto.modelo == CATALOGO.obter("80:7525")
    assert resultado.resposta.texto == mensagens.PERGUNTA_CONDICAO
    assert ids(resultado.resposta) == [ID_ZERO_KM, ID_USADA]


def test_poucos_candidatos_mostram_a_lista_de_versoes() -> None:
    """Até nove candidatos de uma família viram a lista de versões, com títulos de até 24 letras."""
    resultado = responder(SESSAO_MODELO, "cg 160")
    resposta = resultado.resposta
    assert resultado.sessao.etapa is Etapa.VERSAO
    assert resposta.texto == mensagens.PERGUNTA_VERSAO.format(familia="CG 160")
    assert (resposta.rotulo_lista, resposta.titulo_secao) == ("Ver versões", "Versões")
    assert [(o.titulo, o.descricao) for o in resposta.lista] == [
        ("CG 160 CARGO Flex", None),
        ("CG 160 FAN Flex", None),
        ("CG 160 START", None),
        ("CG 160 TITAN", None),
        ("TITAN 25TH ANNIVERSARY", "CG 160 TITAN 25TH ANNIVERSARY"),
        ("CG 160 TITAN S Flex", None),
        (mensagens.OPCAO_NENHUM, mensagens.DESCRICAO_ESCREVER_MODELO),
    ]
    assert ids(resposta)[-1] == ID_NENHUM


def test_varias_familias_mostram_a_lista_de_modelos() -> None:
    """"160" tem 12 candidatos de 7 famílias: a lista mostra as famílias."""
    resultado = responder(SESSAO_MODELO, "160")
    assert resultado.sessao.etapa is Etapa.FAMILIA
    assert resultado.resposta.texto == mensagens.PERGUNTA_FAMILIA
    assert [(o.id, o.titulo, o.descricao) for o in resultado.resposta.lista[:2]] == [
        ("familia:80:cg 160", "CG 160", "HONDA · 6 versões"),
        ("familia:80:nxr 160", "NXR 160", "HONDA · 1 versão"),
    ]
    assert len(resultado.resposta.lista) == 8


def test_muitas_familias_de_varias_marcas_mostram_a_lista_de_marcas() -> None:
    """Com famílias demais para uma lista, o chatbot pergunta a marca primeiro."""
    catalogo = catalogo_sintetico(("80", "HONDA", 7), ("101", "YAMAHA", 4))
    resultado = responder(SESSAO_MODELO, "150", catalogo=catalogo)
    assert resultado.sessao.etapa is Etapa.MARCA
    assert [(o.id, o.titulo, o.descricao) for o in resultado.resposta.lista] == [
        ("marca:80", "HONDA", "7 modelos encontrados"),
        ("marca:101", "YAMAHA", "4 modelos encontrados"),
        (ID_NENHUM, mensagens.OPCAO_NENHUMA_MARCA, mensagens.DESCRICAO_ESCREVER_MODELO),
    ]
    depois = responder(resultado.sessao, "YAMAHA", "marca:101", catalogo=catalogo)
    assert depois.sessao.etapa is Etapa.VERSAO
    assert depois.sessao.moto is not None and depois.sessao.moto.codigo_marca == "101"
    assert depois.resposta.texto == mensagens.PERGUNTA_MODELO_NA_LISTA
    assert len(depois.resposta.lista) == 5


def test_mais_de_nove_marcas_oferecem_outra_marca() -> None:
    """A lista mostra nove marcas e a opção "Outra marca"."""
    catalogo = catalogo_sintetico(*((str(n), f"MARCA {n:02d}", 1) for n in range(1, 11)))
    resultado = responder(SESSAO_MODELO, "150", catalogo=catalogo)
    assert resultado.sessao.etapa is Etapa.MARCA
    assert len(resultado.resposta.lista) == 10
    assert resultado.resposta.lista[-1].titulo == mensagens.OPCAO_OUTRA_MARCA


def test_familia_com_versoes_demais_mostra_as_mais_recentes() -> None:
    """Nove versões mais novas e "Outro modelo", com o aviso de que a lista não está completa."""
    modelos = [ModeloMoto("80", "HONDA", str(100 + n), f"XY 150 V{n:02d}") for n in range(12)]
    resultado = responder(SESSAO_MODELO, "xy", catalogo=Catalogo(modelos))
    resposta = resultado.resposta
    assert resultado.sessao.etapa is Etapa.VERSAO
    assert resposta.texto.endswith(mensagens.LISTA_SO_RECENTES)
    assert [o.titulo for o in resposta.lista[:-1]] == [f"XY 150 V{n:02d}" for n in range(3, 12)]
    assert resposta.lista[-1].titulo == mensagens.OPCAO_OUTRO_MODELO


def test_marca_com_familias_demais_mostra_as_mais_recentes() -> None:
    """Uma só marca com doze famílias: nove famílias mais novas e "Outro modelo"."""
    catalogo = catalogo_sintetico(("80", "HONDA", 12))
    resultado = responder(SESSAO_MODELO, "150", catalogo=catalogo)
    assert resultado.sessao.etapa is Etapa.FAMILIA
    assert [o.titulo for o in resultado.resposta.lista[:-1]] == [f"F{n}" for n in range(1004, 1013)]
    assert resultado.resposta.lista[-1].titulo == mensagens.OPCAO_OUTRO_MODELO


def test_escolha_por_toques_ate_a_versao() -> None:
    """Família e versão tocadas levam à condição, sem filtros sobrando na sessão."""
    resultado = percorrer(
        SESSAO_MODELO, "160", ("CG 160", "familia:80:cg 160"), ("CG 160 TITAN", "modelo:80:11667")
    )
    moto = resultado.sessao.moto
    assert resultado.sessao.etapa is Etapa.CONDICAO
    assert moto is not None
    assert (moto.texto, moto.codigo_marca, moto.familia) == ("160", None, None)
    assert moto.modelo is not None and moto.modelo.modelo == "CG 160 TITAN"


def test_opcao_digitada_vale_como_toque() -> None:
    """"nxr" corresponde a uma única família, que tem uma única versão."""
    resultado = percorrer(SESSAO_MODELO, "160", "nxr")
    assert resultado.sessao.etapa is Etapa.CONDICAO
    assert resultado.sessao.moto is not None and resultado.sessao.moto.modelo is not None
    assert resultado.sessao.moto.modelo.modelo == "NXR 160 BROS FLEX"


def test_texto_que_corresponde_a_varias_opcoes_refina_a_busca() -> None:
    """"titan" na lista das CG 160 deixa só as três Titan."""
    resultado = percorrer(SESSAO_MODELO, "cg 160", "titan")
    assert resultado.sessao.etapa is Etapa.VERSAO
    assert resultado.sessao.moto is not None and resultado.sessao.moto.texto == "cg 160 titan"
    assert ids(resultado.resposta) == [
        "modelo:80:11667",
        "modelo:80:8602",
        "modelo:80:8976",
        ID_NENHUM,
    ]


def test_texto_sem_relacao_com_as_opcoes_vira_nova_busca() -> None:
    """Outra moto digitada na lista é procurada do zero."""
    resultado = percorrer(SESSAO_MODELO, "cg 160", "fazer 250")
    assert resultado.sessao.etapa is Etapa.CONDICAO
    assert resultado.sessao.moto is not None and resultado.sessao.moto.modelo is not None
    assert resultado.sessao.moto.modelo.modelo == "FZ25 250 FAZER FLEX"


def test_resposta_sem_termo_do_catalogo_repete_a_lista_e_anota_ano_e_condicao() -> None:
    """"0 km" e "2024" na lista não contam como tentativa: ficam anotados para depois."""
    lista = responder(SESSAO_MODELO, "cg 160")
    resultado = percorrer(lista.sessao, "0 km", "2024")
    moto = resultado.sessao.moto
    assert resultado.sessao.etapa is Etapa.VERSAO
    assert moto is not None and (moto.zero_km, moto.ano, moto.tentativas) == (True, 2024, 0)
    assert resultado.resposta == lista.resposta.com_prefixo(mensagens.ESCOLHA_NA_LISTA)
    final = responder(resultado.sessao, "CG 160 START", "modelo:80:7525")
    assert final.sessao.etapa is Etapa.VALOR


def test_texto_que_nao_muda_a_lista_pede_para_tocar_numa_opcao() -> None:
    """"honda" está em todas as opções da lista das CG 160 e não ajuda a escolher."""
    lista = responder(SESSAO_MODELO, "cg 160")
    resultado = responder(lista.sessao, "honda")
    assert resultado.sessao == lista.sessao
    assert resultado.resposta == lista.resposta.com_prefixo(mensagens.ESCOLHA_NA_LISTA)


def test_toque_em_opcao_de_outra_lista_e_recusado() -> None:
    """Um toque numa lista antiga não muda a etapa atual."""
    lista = responder(SESSAO_MODELO, "cg 160")
    resultado = responder(lista.sessao, "NXR 160", "familia:80:nxr 160")
    assert resultado.sessao == lista.sessao
    assert resultado.resposta == lista.resposta.com_prefixo(mensagens.OPCAO_INDISPONIVEL)


@pytest.mark.parametrize("passo", [(mensagens.OPCAO_NENHUM, ID_NENHUM), "nenhum destes", "Outro"])
def test_nenhum_destes_pede_mais_detalhes(passo: str | tuple[str, str]) -> None:
    """"Nenhum destes", tocado ou digitado, volta ao pedido do modelo e conta uma tentativa.

    Parâmetros:
        passo: toque ou texto equivalente a "Nenhum destes".
    """
    resultado = percorrer(SESSAO_MODELO, "cg 160", passo)
    assert resultado.sessao.etapa is Etapa.MODELO
    assert resultado.sessao.moto is not None and resultado.sessao.moto.tentativas == 1
    assert resultado.resposta.texto == (
        f"{mensagens.MODELO_FORA_DA_LISTA}\n\n{mensagens.PERGUNTA_MODELO_DETALHES}"
    )


def test_modelo_nao_encontrado_duas_vezes_vai_para_revisao_humana() -> None:
    """Na segunda busca sem resultado, o texto é aceito e a coleta fica marcada para revisão."""
    primeira = responder(SESSAO_MODELO, "moto do meu tio")
    assert primeira.sessao.etapa is Etapa.MODELO
    assert primeira.resposta.texto == (
        f"{mensagens.MODELO_NAO_ENCONTRADO}\n\n{mensagens.PERGUNTA_MODELO_DETALHES}"
    )
    segunda = responder(primeira.sessao, "xyz 999")
    moto = segunda.sessao.moto
    assert segunda.sessao.etapa is Etapa.CONDICAO
    assert moto is not None and (moto.revisao, moto.modelo, moto.texto) == (True, None, "xyz 999")
    assert segunda.resposta.texto == (
        f"{mensagens.MODELO_SERA_CONFERIDO}\n\n{mensagens.PERGUNTA_CONDICAO}"
    )
    resumo = percorrer(segunda.sessao, "usada", "2020", "12.000", "sem entrada")
    assert "Modelo: xyz 999 (um atendente vai conferir)" in resumo.resposta.texto
    final = responder(resumo.sessao, "sim")
    assert final.coleta == DadosColetados(
        cpf=CPF_FICTICIO_DIGITOS,
        data_nascimento=NASCIMENTO,
        modelo_motocicleta="xyz 999",
        ano_modelo=2020,
        zero_km=False,
        revisao=True,
        autorizado_em=AGORA,
        cep="01310100",
        valor_centavos=1_200_000,
        entrada_centavos=0,
    )


def test_catalogo_vazio_aceita_o_texto_para_revisao() -> None:
    """Sem catálogo carregado, a conversa segue e a coleta fica para revisão."""
    resultado = responder(SESSAO_MODELO, "cg 160 titan", catalogo=Catalogo(()))
    assert resultado.sessao.etapa is Etapa.CONDICAO
    assert resultado.sessao.moto == EscolhaMoto(texto="cg 160 titan", revisao=True)


def test_ano_e_condicao_escritos_com_o_modelo_nao_sao_perguntados_de_novo() -> None:
    """"cg 160 start 2024 0km" vai direto ao valor; depois da entrada, ao resumo."""
    resultado = responder(SESSAO_MODELO, "cg 160 start 2024 0km")
    assert resultado.sessao.etapa is Etapa.VALOR
    assert ids(resultado.resposta) == [ID_VALOR_NAO_SEI]
    resumo = percorrer(resultado.sessao, "R$ 15.900,00", ("Sem entrada", ID_SEM_ENTRADA))
    assert resumo.resposta.texto == mensagens.PERGUNTA_CONFIRMACAO.format(
        resumo="Marca: HONDA\nModelo: CG 160 START\nAno do modelo: 2024\nCondição: 0 km\n"
        "Valor da moto: R$ 15.900,00\nEntrada: sem entrada"
    )
    assert ids(resumo.resposta) == [ID_CONFIRMAR, ID_CORRIGIR]


def test_ano_de_moto_0_km_oferece_o_ano_atual_e_o_seguinte() -> None:
    """Para 0 km, os botões trazem o ano atual e o próximo; para usada, a pergunta é aberta."""
    zero_km = percorrer(SESSAO_MODELO, "cg 160 start", ("0 km", ID_ZERO_KM))
    assert zero_km.sessao.etapa is Etapa.ANO
    assert [(o.id, o.titulo) for o in zero_km.resposta.botoes] == [
        ("ano:2026", "2026"),
        ("ano:2027", "2027"),
    ]
    usada = percorrer(SESSAO_MODELO, "cg 160 start", ("Usada", ID_USADA))
    assert usada.resposta == Resposta(mensagens.PERGUNTA_ANO)


@pytest.mark.parametrize(
    ("entrada", "orientacao"),
    [
        ("21", mensagens.ERRO_ANO_FORMATO),
        ("dois mil", mensagens.ERRO_ANO_FORMATO),
        ("2028", mensagens.ERRO_ANO_FORA_DO_INTERVALO.format(minimo=1950, maximo=2027)),
        ("1949", mensagens.ERRO_ANO_FORA_DO_INTERVALO.format(minimo=1950, maximo=2027)),
    ],
)
def test_ano_invalido_explica_e_repete_a_pergunta(entrada: str, orientacao: str) -> None:
    """O ano precisa ter quatro dígitos e ficar entre 1950 e o ano seguinte ao atual.

    Parâmetros:
        entrada: ano inválido.
        orientacao: orientação esperada.
    """
    pergunta = percorrer(SESSAO_MODELO, "cg 160 start", "usada")
    resultado = responder(pergunta.sessao, entrada)
    assert resultado.sessao == pergunta.sessao
    assert resultado.resposta.texto == f"{orientacao}\n\n{mensagens.PERGUNTA_ANO}"


def test_condicao_digitada() -> None:
    """"seminova" vale como usada; uma resposta que não indica a condição repete os botões."""
    pergunta = responder(SESSAO_MODELO, "cg 160 start")
    usada = responder(pergunta.sessao, "seminova")
    assert usada.sessao.moto is not None and usada.sessao.moto.zero_km is False
    duvida = responder(pergunta.sessao, "talvez")
    assert duvida.sessao == pergunta.sessao
    assert duvida.resposta == pergunta.resposta.com_prefixo(mensagens.ERRO_CONDICAO)


def test_confirmacao_conclui_com_os_dados_da_moto() -> None:
    """Confirmado o resumo, a coleta traz marca, modelo e códigos da FIPE."""
    resultado = percorrer(
        SESSAO_MODELO, "cg 160 start", "usada", "2021", "16 mil", "2.500", ("Sim", ID_CONFIRMAR)
    )
    assert resultado.sessao == Sessao(Etapa.CONCLUIDA)
    assert resultado.resposta == Resposta(mensagens.CONFIRMACAO)
    assert resultado.coleta == DadosColetados(
        cpf=CPF_FICTICIO_DIGITOS,
        data_nascimento=NASCIMENTO,
        modelo_motocicleta="cg 160 start",
        marca="HONDA",
        codigo_marca="80",
        modelo="CG 160 START",
        codigo_modelo="7525",
        ano_modelo=2021,
        zero_km=False,
        revisao=False,
        autorizado_em=AGORA,
        cep="01310100",
        valor_centavos=1_600_000,
        entrada_centavos=250_000,
    )


@pytest.mark.parametrize("passo", [("Corrigir", ID_CORRIGIR), "não"])
def test_corrigir_volta_ao_modelo_sem_dados_da_moto(passo: str | tuple[str, str]) -> None:
    """Corrigir apaga a moto em andamento e mantém CPF e data de nascimento.

    Parâmetros:
        passo: toque em "Corrigir" ou texto equivalente.
    """
    resultado = percorrer(SESSAO_MODELO, "cg 160 start", "usada", "2021", "16 mil", "0", passo)
    assert resultado.sessao == SESSAO_MODELO
    assert resultado.resposta.texto == f"{mensagens.CORRECAO}\n\n{mensagens.PERGUNTA_MODELO}"
    assert resultado.coleta is None


def test_resposta_ambigua_no_resumo_repete_a_confirmacao() -> None:
    """Uma resposta que não é sim nem não mostra o resumo de novo, com os botões."""
    resumo = percorrer(SESSAO_MODELO, "cg 160 start", "usada", "2021", "16 mil", "0")
    resultado = responder(resumo.sessao, "talvez")
    assert resultado.sessao == resumo.sessao
    assert resultado.resposta == resumo.resposta.com_prefixo(mensagens.ERRO_CONFIRMACAO)


def test_midia_e_iniciar_na_lista_repetem_a_mesma_lista() -> None:
    """Mídia e INICIAR não perdem a lista em aberto."""
    lista = responder(SESSAO_MODELO, "cg 160")
    midia = responder(lista.sessao, None)
    assert midia.resposta == lista.resposta.com_prefixo(mensagens.APENAS_TEXTO)
    iniciar = responder(lista.sessao, "INICIAR")
    assert iniciar.resposta == lista.resposta.com_prefixo(mensagens.COLETA_EM_ANDAMENTO)
    assert midia.sessao == iniciar.sessao == lista.sessao


def test_cancelar_durante_a_escolha_descarta_tudo() -> None:
    """CANCELAR numa etapa da moto descarta CPF, data e moto."""
    lista = responder(SESSAO_MODELO, "cg 160")
    resultado = responder(lista.sessao, "cancelar")
    assert resultado.sessao == Sessao(Etapa.CANCELADA)
    assert resultado.resposta == Resposta(mensagens.CANCELAMENTO)


def test_toques_fora_de_lugar_sao_recusados() -> None:
    """Um toque na etapa do modelo, ou num botão de outra pergunta, repete a pergunta atual."""
    no_modelo = responder(SESSAO_MODELO, "Sim, está certo", ID_CONFIRMAR)
    assert no_modelo.sessao == SESSAO_MODELO
    assert no_modelo.resposta.texto == f"{mensagens.OPCAO_INDISPONIVEL}\n\n{mensagens.PERGUNTA_MODELO}"
    condicao = responder(SESSAO_MODELO, "cg 160 start")
    fora = responder(condicao.sessao, "Sim, está certo", ID_CONFIRMAR)
    assert fora.sessao == condicao.sessao
    assert fora.resposta == condicao.resposta.com_prefixo(mensagens.OPCAO_INDISPONIVEL)
    ano = percorrer(SESSAO_MODELO, "cg 160 start", "usada")
    assert responder(ano.sessao, "0 km", ID_ZERO_KM).sessao == ano.sessao


def test_catalogo_alterado_durante_a_escolha_refaz_a_busca() -> None:
    """Se a lista em aberto não existe mais no catálogo, a resposta vira uma nova busca."""
    lista = responder(SESSAO_MODELO, "cg 160")
    novo = Catalogo([ModeloMoto("80", "HONDA", "7525", "CG 160 START")])
    assert responder(lista.sessao, None, catalogo=novo).resposta.texto.endswith(
        mensagens.PERGUNTA_MODELO_DETALHES
    )
    resultado = responder(lista.sessao, "start", catalogo=novo)
    assert resultado.sessao.etapa is Etapa.CONDICAO
    assert resultado.sessao.moto is not None and resultado.sessao.moto.modelo == novo.obter("80:7525")


def test_valor_desconhecido_e_entrada_validada() -> None:
    """"Não sei" no valor usa o valor de referência; entrada maior que o valor é recusada."""
    valor = percorrer(SESSAO_MODELO, "cg 160 start", "usada", "2021")
    assert valor.sessao.etapa is Etapa.VALOR
    desconhecido = responder(valor.sessao, "não sei")
    assert desconhecido.sessao.moto is not None
    assert (desconhecido.sessao.moto.valor_centavos, desconhecido.sessao.moto.valor_desconhecido) == (
        None,
        True,
    )
    assert desconhecido.sessao.etapa is Etapa.ENTRADA
    informado = responder(valor.sessao, "10.000")
    recusada = responder(informado.sessao, "12 mil")
    assert recusada.sessao == informado.sessao
    assert recusada.resposta.texto.startswith(
        mensagens.ERRO_ENTRADA_MAIOR_QUE_VALOR.format(valor="R$ 10.000,00")
    )


def test_corrigir_apaga_valor_e_entrada() -> None:
    """Corrigir recomeça pela moto e também pede valor e entrada de novo."""
    resultado = percorrer(
        SESSAO_MODELO, "cg 160 start", "usada", "2021", "16 mil", "0", ("Corrigir", ID_CORRIGIR)
    )
    assert resultado.sessao.moto is None
    nova = percorrer(resultado.sessao, "cg 160 fan", "usada", "2022")
    assert nova.sessao.etapa is Etapa.VALOR
