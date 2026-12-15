"""Textos enviados pelo chatbot, em português do Brasil.

Os textos ficam reunidos aqui para facilitar a revisão. A mensagem de
boas-vindas não está neste módulo porque é configurável pela variável de
ambiente ``MENSAGEM_BOAS_VINDAS`` (veja ``chatbot.config``).
"""

PERGUNTA_CPF = "Qual é o seu CPF?"
PERGUNTA_DATA_NASCIMENTO = "Qual é a sua data de nascimento? Use o formato DD/MM/AAAA."
PERGUNTA_MODELO = "Qual é o modelo da sua motocicleta?"

CONFIRMACAO = "Pronto, recebemos seus dados. Obrigado!"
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
