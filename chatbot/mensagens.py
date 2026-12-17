"""Textos enviados pelo chatbot, em português do Brasil.

Os textos ficam reunidos aqui para facilitar a revisão. A mensagem de
boas-vindas não está neste módulo porque é configurável pela variável de
ambiente ``MENSAGEM_BOAS_VINDAS`` (veja ``chatbot.config``).
"""

LINK_POLITICA_PRIVACIDADE_PAN = "https://www.bancopan.com.br/politica-de-privacidade/"
PERGUNTA_AUTORIZACAO = (
    "Para simular o financiamento, o Banco PAN precisa consultar seus dados de crédito, "
    "inclusive no Sistema de Informações de Crédito (SCR) do Banco Central e em birôs de "
    "crédito, conforme a política de privacidade do PAN: "
    f"{LINK_POLITICA_PRIVACIDADE_PAN}\n\nVocê autoriza essa consulta?"
)
BOTAO_AUTORIZO = "Autorizo"
BOTAO_NAO_AUTORIZO = "Não autorizo"
ERRO_AUTORIZACAO = 'Toque em "Autorizo" ou em "Não autorizo".'
SEM_AUTORIZACAO = (
    "Tudo bem. Sem a autorização não é possível simular o financiamento, e nenhum dado seu "
    "foi guardado. Se mudar de ideia, envie INICIAR."
)

PERGUNTA_CPF = "Qual é o seu CPF?"
PERGUNTA_DATA_NASCIMENTO = "Qual é a sua data de nascimento? Use o formato DD/MM/AAAA."
PERGUNTA_CEP = "Qual é o CEP da sua casa? Exemplo: 01310-100."
ERRO_CEP = (
    "Não consegui reconhecer o CEP. Envie os 8 dígitos, com ou sem hífen, por exemplo: "
    "01310-100."
)
PERGUNTA_CELULAR = "Qual é o seu celular com DDD? Exemplo: (11) 98765-4321."
ERRO_CELULAR = (
    "Não consegui reconhecer o celular. Envie o DDD e os 9 dígitos do número, por exemplo: "
    "(11) 98765-4321."
)
PERGUNTA_MODELO = (
    "Qual é o modelo da moto que você quer financiar? Pode escrever do seu jeito, "
    "por exemplo: CG 160 Titan, Biz 125 ou Fazer 250."
)
PERGUNTA_MODELO_DETALHES = (
    "Escreva a marca, o modelo e a versão da moto, por exemplo: Honda CG 160 Titan."
)
MODELO_NAO_ENCONTRADO = "Não encontrei esse modelo na tabela FIPE."
MODELO_FORA_DA_LISTA = "Certo, a moto não está na lista."
MODELO_SERA_CONFERIDO = (
    "Tudo bem, vou anotar o modelo como você escreveu, e um atendente vai conferir."
)

PERGUNTA_MARCA = "Encontrei modelos de várias marcas. Qual é a marca da moto?"
PERGUNTA_FAMILIA = "Qual destes é o modelo da moto?"
PERGUNTA_VERSAO = "Qual é a versão da {familia}?"
PERGUNTA_MODELO_NA_LISTA = "Qual destes é o modelo da moto?"
LISTA_SO_RECENTES = (
    'A lista mostra os mais recentes. Se a moto não estiver nela, toque em "Outro modelo".'
)
ESCOLHA_NA_LISTA = "Toque em uma das opções da lista para escolher."
OPCAO_INDISPONIVEL = "Essa opção não vale mais para esta pergunta."

ROTULO_MARCAS = "Ver marcas"
ROTULO_MODELOS = "Ver modelos"
ROTULO_VERSOES = "Ver versões"
SECAO_MARCAS = "Marcas"
SECAO_MODELOS = "Modelos"
SECAO_VERSOES = "Versões"
OPCAO_NENHUM = "Nenhum destes"
OPCAO_NENHUMA_MARCA = "Nenhuma destas"
OPCAO_OUTRO_MODELO = "Outro modelo"
OPCAO_OUTRA_MARCA = "Outra marca"
DESCRICAO_ESCREVER_MODELO = "Vou escrever o modelo de outro jeito"

PERGUNTA_CONDICAO = "A moto é 0 km ou usada?"
BOTAO_ZERO_KM = "0 km"
BOTAO_USADA = "Usada"
ERRO_CONDICAO = 'Não entendi. Toque em "0 km" ou em "Usada", ou escreva 0 km ou usada.'

PERGUNTA_ANO_ZERO_KM = (
    "Qual é o ano do modelo? Toque numa das opções ou escreva o ano com 4 dígitos."
)
PERGUNTA_ANO = "Qual é o ano do modelo da moto? Escreva com 4 dígitos, por exemplo: 2021."
ERRO_ANO_FORMATO = "Não consegui entender o ano. Escreva com 4 dígitos, por exemplo: 2021."
ERRO_ANO_FORA_DO_INTERVALO = (
    "O ano do modelo precisa estar entre {minimo} e {maximo}. Confira e envie novamente."
)

PERGUNTA_VALOR = (
    'Qual é o valor da moto? Escreva em reais, por exemplo: 18.500. Se ainda não souber, '
    'toque em "Não sei".'
)
BOTAO_NAO_SEI = "Não sei"
ERRO_VALOR_FORMATO = (
    "Não consegui entender o valor. Escreva só os números, por exemplo: 18.500 ou 18500."
)
ERRO_VALOR_FORA_DO_INTERVALO = (
    "O valor da moto precisa estar entre {minimo} e {maximo}. Confira e envie novamente."
)
PERGUNTA_ENTRADA = (
    "Quanto você pretende dar de entrada? Escreva em reais, por exemplo: 3.000. Se não for "
    'dar entrada, toque em "Sem entrada".'
)
BOTAO_SEM_ENTRADA = "Sem entrada"
ERRO_ENTRADA_FORMATO = (
    "Não consegui entender o valor da entrada. Escreva só os números, por exemplo: 3.000 "
    "ou 3000."
)
ERRO_ENTRADA_MAIOR_QUE_VALOR = (
    "A entrada precisa ser menor que o valor da moto ({valor}). Confira e envie novamente."
)

PERGUNTA_CONFIRMACAO = "Confira os dados da moto:\n{resumo}\n\nEstá tudo certo?"
RESUMO_MARCA = "Marca: {marca}"
RESUMO_MODELO = "Modelo: {modelo}"
RESUMO_MODELO_A_CONFERIR = "Modelo: {modelo} (um atendente vai conferir)"
RESUMO_ANO = "Ano do modelo: {ano}"
RESUMO_CONDICAO = "Condição: {condicao}"
RESUMO_VALOR = "Valor da moto: {valor}"
RESUMO_ENTRADA = "Entrada: {entrada}"
VALOR_DE_REFERENCIA = "valor de referência da tabela do banco"
SEM_ENTRADA = "sem entrada"
CONDICAO_ZERO_KM = "0 km"
CONDICAO_USADA = "usada"
BOTAO_CONFIRMAR = "Sim, está certo"
BOTAO_CORRIGIR = "Corrigir"
ERRO_CONFIRMACAO = (
    'Toque em "Sim, está certo" para confirmar ou em "Corrigir" para mudar os dados da moto.'
)
CORRECAO = "Certo, vamos corrigir os dados da moto."

CONFIRMACAO = "Pronto, recebemos seus dados. Obrigado!"

SIMULACAO_FEITA = "Simulamos o financiamento da sua {moto} com o Banco PAN:"
SIMULACAO_VALOR = "Valor da moto: {valor}"
SIMULACAO_ENTRADA = "Entrada: {entrada}"
SIMULACAO_PARCELA = "• {prazo}x de {parcela} (CET de {cet} ao mês)"
SIMULACAO_PARCELA_SEM_CET = "• {prazo}x de {parcela}"
SIMULACAO_JUROS = "Taxa de juros de {minimo} a {maximo} ao mês."
SIMULACAO_AVISO = (
    "Esta é uma simulação, sujeita à análise de crédito do banco. Um atendente vai falar "
    "com você para seguir com a proposta."
)
SIMULACAO_NAO_ELEGIVEL = (
    "Obrigado por aguardar. O Banco PAN analisou o seu pedido e, neste momento, não "
    "aprovou o financiamento. Se quiser, um atendente pode conversar com você sobre outras "
    "opções."
)
SIMULACAO_SEM_OPCOES = (
    "Obrigado por aguardar. Não conseguimos simular o financiamento com esses valores. Um "
    "atendente vai falar com você para ajustar a proposta."
)
CANCELAMENTO = (
    "Coleta cancelada. Os dados que você tinha informado foram descartados. "
    "Quando quiser recomeçar, envie INICIAR."
)
NOVA_COLETA = "Certo, vamos começar uma nova coleta."
SEM_COLETA_EM_ANDAMENTO = (
    "No momento não há uma coleta em andamento. Para começar uma nova, envie INICIAR."
)
COLETA_EM_ANDAMENTO = (
    "Você já tem uma coleta em andamento. Se quiser recomeçar do início, "
    "envie CANCELAR e depois INICIAR."
)
APENAS_TEXTO = (
    "Não consigo ler imagens, áudios, vídeos, documentos, figurinhas ou outros "
    "tipos de conteúdo. Por favor, responda com uma mensagem de texto."
)

ERRO_CPF_FORMATO = (
    "Não consegui reconhecer um CPF. Envie os 11 dígitos, com ou sem pontos e "
    "hífen, no formato 000.000.000-00 ou 00000000000."
)
ERRO_CPF_DIGITOS_IGUAIS = (
    "Esse CPF é inválido porque todos os dígitos são iguais. Confira o número "
    "e envie novamente."
)
ERRO_CPF_VERIFICADOR = (
    "Esse CPF é inválido: os dois últimos dígitos (verificadores) não conferem "
    "com os anteriores. Confira se não houve erro de digitação e envie novamente."
)

ERRO_DATA_FORMATO = (
    "Não consegui entender a data. Use o formato DD/MM/AAAA, com dois dígitos "
    "para o dia e o mês e quatro para o ano. Exemplo: 07/03/1990."
)
ERRO_DATA_INEXISTENTE = (
    "Essa data não existe no calendário. Confira o dia e o mês e envie novamente."
)
ERRO_DATA_FUTURA = (
    "A data de nascimento não pode ser posterior a hoje. Confira o ano e envie "
    "novamente."
)

ERRO_MODELO_VAZIO = (
    "O modelo da motocicleta não pode ficar em branco. Digite a marca e o "
    "modelo, por exemplo: Honda CG 160."
)
