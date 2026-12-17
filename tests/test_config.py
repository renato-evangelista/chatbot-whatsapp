"""Testes da leitura das configurações por variáveis de ambiente."""

import re
from pathlib import Path

import pytest
from dotenv import dotenv_values

from chatbot.config import (
    CAMINHO_BANCO_PADRAO,
    MENSAGEM_BOAS_VINDAS_PADRAO,
    VARIAVEIS_OBRIGATORIAS,
    VERSAO_API_PADRAO,
    ErroConfiguracao,
    carregar_configuracao,
)
from tests.apoio import (
    CHAVE_SECRETA_TESTE,
    ID_NUMERO_TESTE,
    TOKEN_ACESSO_TESTE,
    TOKEN_VERIFICACAO_TESTE,
)

AMBIENTE_MINIMO = {
    "WHATSAPP_TOKEN_ACESSO": TOKEN_ACESSO_TESTE,
    "WHATSAPP_ID_NUMERO_TELEFONE": ID_NUMERO_TESTE,
    "WHATSAPP_CHAVE_SECRETA_APP": CHAVE_SECRETA_TESTE,
    "WHATSAPP_TOKEN_VERIFICACAO": TOKEN_VERIFICACAO_TESTE,
}
ARQUIVO_ENV_EXEMPLO = Path(__file__).resolve().parent.parent / ".env.example"


def test_configuracao_minima_usa_os_valores_padrao() -> None:
    """Com só as variáveis obrigatórias, as demais assumem os valores padrão."""
    configuracao = carregar_configuracao(AMBIENTE_MINIMO)
    assert configuracao.token_acesso == TOKEN_ACESSO_TESTE
    assert configuracao.versao_api == VERSAO_API_PADRAO
    assert configuracao.caminho_banco == Path(CAMINHO_BANCO_PADRAO)
    assert configuracao.fuso_horario.key == "America/Sao_Paulo"
    assert (configuracao.host, configuracao.porta, configuracao.nivel_log) == ("127.0.0.1", 8000, "INFO")
    assert configuracao.mensagem_boas_vindas == MENSAGEM_BOAS_VINDAS_PADRAO


def test_variaveis_obrigatorias_ausentes_sao_listadas_sem_valores() -> None:
    """O erro cita as variáveis vazias ou ausentes, mas nunca os valores das presentes."""
    with pytest.raises(ErroConfiguracao) as erro:
        carregar_configuracao(
            {"WHATSAPP_TOKEN_ACESSO": TOKEN_ACESSO_TESTE, "WHATSAPP_CHAVE_SECRETA_APP": "   "}
        )
    mensagem = str(erro.value)
    for nome in VARIAVEIS_OBRIGATORIAS[1:]:
        assert nome in mensagem
    assert "WHATSAPP_TOKEN_ACESSO" not in mensagem
    assert TOKEN_ACESSO_TESTE not in mensagem


@pytest.mark.parametrize(
    ("nome", "valor"),
    [
        ("PORTA", "abc"),
        ("PORTA", "0"),
        ("PORTA", "70000"),
        ("FUSO_HORARIO", "Lugar/Inexistente"),
        ("WHATSAPP_VERSAO_API", "27"),
        ("NIVEL_LOG", "DETALHADO"),
    ],
)
def test_valor_invalido_e_recusado(nome: str, valor: str) -> None:
    """Valores fora do formato esperado impedem a inicialização, citando a variável.

    Parâmetros:
        nome: variável com valor inválido.
        valor: valor inválido.
    """
    with pytest.raises(ErroConfiguracao) as erro:
        carregar_configuracao({**AMBIENTE_MINIMO, nome: valor})
    assert nome in str(erro.value)


def test_representacao_nao_expoe_segredos() -> None:
    """Token de acesso, chave secreta e token de verificação ficam fora do ``repr``."""
    texto = repr(carregar_configuracao(AMBIENTE_MINIMO))
    for segredo in (TOKEN_ACESSO_TESTE, CHAVE_SECRETA_TESTE, TOKEN_VERIFICACAO_TESTE):
        assert segredo not in texto
    assert ID_NUMERO_TESTE in texto


def test_quebra_de_linha_na_mensagem_de_boas_vindas() -> None:
    """A sequência ``\\n`` na variável vira quebra de linha na mensagem."""
    configuracao = carregar_configuracao(
        {**AMBIENTE_MINIMO, "MENSAGEM_BOAS_VINDAS": "Linha 1\\nLinha 2"}
    )
    assert configuracao.mensagem_boas_vindas == "Linha 1\nLinha 2"


def test_env_example_traz_todas_as_variaveis_com_valores_validos() -> None:
    """O ``.env.example`` lista todas as variáveis lidas e gera uma configuração válida."""
    valores = dotenv_values(ARQUIVO_ENV_EXEMPLO)
    esperadas = {
        *VARIAVEIS_OBRIGATORIAS,
        "WHATSAPP_VERSAO_API",
        "MENSAGEM_BOAS_VINDAS",
        "FUSO_HORARIO",
        "CAMINHO_BANCO_DADOS",
        "HOST",
        "PORTA",
        "NIVEL_LOG",
    }
    assert esperadas <= set(valores)
    configuracao = carregar_configuracao({nome: valor or "" for nome, valor in valores.items()})
    assert configuracao.mensagem_boas_vindas.count("\n") == 2


def test_env_example_nao_traz_credenciais_com_formato_real() -> None:
    """O modelo versionado só tem textos de exemplo, nunca credenciais no formato da Meta."""
    valores = dotenv_values(ARQUIVO_ENV_EXEMPLO)
    assert not (valores["WHATSAPP_TOKEN_ACESSO"] or "").startswith("EAA")
    assert not re.fullmatch(r"[0-9a-fA-F]{32}", valores["WHATSAPP_CHAVE_SECRETA_APP"] or "")
    assert set(valores["WHATSAPP_ID_NUMERO_TELEFONE"] or "") <= {"0"}
