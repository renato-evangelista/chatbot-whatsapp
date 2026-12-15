# Chatbot de cadastro de motocicletas para WhatsApp

Chatbot em Python que conversa pelo WhatsApp e coleta, uma pergunta por vez, o
CPF, a data de nascimento e o modelo da motocicleta de cada pessoa. Usa a API
oficial do WhatsApp Business (Cloud API) da Meta, recebe as mensagens por
webhook e guarda o estado das conversas e as coletas concluídas em SQLite.

## Como a conversa funciona

Cada remetente tem a sua sessão. Na primeira mensagem, o chatbot envia a
apresentação definida em `MENSAGEM_BOAS_VINDAS`, que deve informar a
finalidade da coleta, e faz a primeira pergunta. As perguntas seguem esta
ordem:

| Etapa | Pergunta | Validação |
| --- | --- | --- |
| 1 | Qual é o seu CPF? | Aceita com ou sem máscara (`000.000.000-00` ou `00000000000`). Guarda como texto com 11 dígitos, preservando zeros à esquerda. Confere os dois dígitos verificadores e recusa sequências com todos os dígitos iguais. |
| 2 | Qual é a sua data de nascimento? Use o formato DD/MM/AAAA. | Exige `DD/MM/AAAA` e aceita apenas datas que existem (inclusive 29/02 em anos bissextos), até o dia de hoje no fuso `FUSO_HORARIO`. |
| 3 | Qual é o modelo da sua motocicleta? | Texto livre, sem os espaços das extremidades. Não pode ficar em branco. |

- **Resposta inválida:** o chatbot explica como corrigir e repete a pergunta da etapa atual.
- **Mídia** (imagem, áudio, vídeo, documento, figurinha, localização etc.): o chatbot pede uma resposta em texto e continua na mesma etapa.
- **`CANCELAR`** (em maiúsculas ou minúsculas): durante a coleta, descarta os dados já informados.
- **`INICIAR`**: depois de concluir ou cancelar, começa uma nova coleta.
- **Conclusão:** os três campos são gravados e o chatbot responde "Pronto, recebemos seus dados. Obrigado!".

Reações, edições e exclusões de mensagens, avisos do sistema e atualizações de
status (enviada, entregue, lida) não geram resposta.

## Estrutura do projeto

```text
chatbot/
  __main__.py       ponto de entrada (python -m chatbot), com o servidor waitress
  app.py            rotas do webhook (verificação e eventos) e rota /saude
  atendimento.py    tratamento de cada mensagem: deduplicação, transação e resposta
  conversa.py       regras do fluxo (etapas, comandos e respostas), sem banco nem rede
  validacao.py      validação de CPF, data de nascimento e modelo
  mensagens.py      textos enviados pelo chatbot
  armazenamento.py  SQLite: criação das tabelas, sessões, mensagens processadas e coletas
  whatsapp.py       Cloud API: assinatura, leitura dos eventos e envio de mensagens
  config.py         leitura e validação das variáveis de ambiente
  logs.py           configuração dos logs e mascaramento de identificadores
tests/              testes automatizados (pytest), somente com dados fictícios
.env.example        modelo das variáveis de ambiente, com valores ilustrativos
requirements.txt    dependências de execução
requirements-dev.txt  dependências de execução e de testes
```

## Requisitos

- Python 3.11 ou superior (testado com Python 3.14).
- Conta de desenvolvedor da Meta e um portfólio empresarial (Business Manager).
- Para testes no seu computador: uma ferramenta de túnel HTTPS, como
  [ngrok](https://ngrok.com) ou
  [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/),
  porque a Meta só envia eventos para URLs HTTPS com certificado válido.

## 1. Instalar as dependências

No Windows (PowerShell), dentro da pasta do projeto:

```powershell
py -m venv .venv
```

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

Os comandos deste guia chamam o Python do ambiente virtual pelo caminho
completo (`.\.venv\Scripts\python.exe`), o que dispensa ativá-lo. Se o comando
`py` não existir, use `python`; se `python` abrir a Microsoft Store, use `py`.

No Linux ou no macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
```

Com o ambiente ativado, troque `.\.venv\Scripts\python.exe` por `python` nos
comandos a seguir. Em produção, instale só `requirements.txt`, que não inclui
as ferramentas de teste.

## 2. Configurar o aplicativo na Meta

Os nomes abaixo seguem o painel em português; entre parênteses está o nome em
inglês, caso o painel apareça nesse idioma.

1. Em <https://developers.facebook.com/apps>, clique em **Criar app** e escolha
   o caso de uso **Conectar-se com clientes pelo WhatsApp** (*Connect with
   customers through WhatsApp*). Vincule o app ao seu portfólio empresarial.
2. No painel do app, abra **WhatsApp > Configuração da API** (*API Setup*).
   Nessa tela estão:
   - o número de teste oferecido pela Meta;
   - a **Identificação do número de telefone** (*Phone number ID*), que vai em
     `WHATSAPP_ID_NUMERO_TELEFONE`;
   - o botão que gera um **token de acesso temporário**, válido por cerca de 24
     horas, que vai em `WHATSAPP_TOKEN_ACESSO`.
3. Na mesma tela, no campo **Para** (*To*), adicione o seu número de WhatsApp e
   confirme o código recebido. Enquanto o app estiver em desenvolvimento, o
   número de teste só envia mensagens para os números dessa lista.
4. Em **Configurações do app > Básico** (*App settings > Basic*), clique em
   **Mostrar** ao lado de **Chave Secreta do Aplicativo** (*App Secret*). Esse
   valor vai em `WHATSAPP_CHAVE_SECRETA_APP` e serve para validar a assinatura
   dos eventos.
5. Invente um texto longo e aleatório para `WHATSAPP_TOKEN_VERIFICACAO`. Ele
   será informado à Meta ao registrar o webhook (passo 6).
6. Para uso contínuo, troque o token temporário por um permanente: no
   Gerenciador de Negócios (<https://business.facebook.com>), em
   **Configurações do negócio > Usuários do sistema**, crie um usuário do
   sistema, atribua a ele o app e a conta do WhatsApp e gere um token com as
   permissões `whatsapp_business_messaging` e `whatsapp_business_management`.

## 3. Configurar as variáveis de ambiente

Copie o modelo e preencha o `.env` com os valores obtidos no passo anterior:

```powershell
Copy-Item .env.example .env
```

No Linux ou no macOS: `cp .env.example .env`.

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `WHATSAPP_TOKEN_ACESSO` | obrigatória | Token de acesso da Graph API. |
| `WHATSAPP_ID_NUMERO_TELEFONE` | obrigatória | ID do número que envia e recebe as mensagens (*Phone number ID*). |
| `WHATSAPP_CHAVE_SECRETA_APP` | obrigatória | Chave secreta do app (*App Secret*), usada na validação da assinatura. |
| `WHATSAPP_TOKEN_VERIFICACAO` | obrigatória | Texto combinado com a Meta para a verificação do webhook. |
| `WHATSAPP_VERSAO_API` | `v27.0` | Versão da Graph API. Cada versão é mantida pela Meta por cerca de dois anos. |
| `MENSAGEM_BOAS_VINDAS` | texto genérico | Apresentação enviada no primeiro contato. Diga quem coleta os dados e para quê. Use `\n` para quebrar linhas. |
| `FUSO_HORARIO` | `America/Sao_Paulo` | Fuso usado para saber qual é o dia de hoje. |
| `CAMINHO_BANCO_DADOS` | `dados/chatbot.sqlite3` | Arquivo SQLite, relativo à pasta em que o chatbot roda. |
| `HOST` | `127.0.0.1` | Endereço do servidor HTTP. Use `0.0.0.0` em contêineres. |
| `PORTA` | `8000` | Porta do servidor HTTP. |
| `NIVEL_LOG` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` ou `CRITICAL`. |

O `.env` é lido da pasta em que o chatbot é executado. Variáveis já definidas
no sistema têm prioridade sobre ele. O `.env` e o banco de dados estão no
`.gitignore` e não devem ir para o controle de versão.

## 4. Executar o chatbot

Na pasta do projeto:

```powershell
.\.venv\Scripts\python.exe -m chatbot
```

O log mostra `Chatbot iniciado em http://127.0.0.1:8000; o webhook fica na rota
/webhook.` O arquivo do banco e as tabelas são criados automaticamente na
primeira execução. Abra <http://127.0.0.1:8000/saude> para conferir: a página
deve mostrar `ok`. Para encerrar, pressione Ctrl+C.

## 5. Expor o webhook com HTTPS

A Meta precisa alcançar o chatbot por uma URL pública com HTTPS. Para testes
locais, deixe o chatbot rodando e, em outro terminal, abra um túnel para a
porta 8000 com uma destas ferramentas:

```powershell
ngrok http 8000
```

```powershell
cloudflared tunnel --url http://localhost:8000
```

Copie a URL HTTPS exibida (algo como `https://abcd-1234.ngrok-free.app`) e
confira se `https://<sua-url>/saude` mostra `ok`. Nos planos gratuitos, a URL
muda a cada execução do túnel; quando isso acontecer, atualize o webhook na
Meta.

Em produção, rode o chatbot num servidor com domínio e certificado próprios,
por exemplo atrás de um proxy reverso (Nginx, Caddy) que encaminhe as
requisições para a porta configurada.

## 6. Registrar o webhook na Meta

1. No painel do app, abra **WhatsApp > Configuração** (*Configuration*). Em apps
   criados pelo caso de uso, o caminho é **Casos de uso > Personalizar >
   Configuração**.
2. Na seção **Webhook**, clique em **Editar** e preencha:
   - **URL de retorno** (*Callback URL*): `https://<sua-url>/webhook`
   - **Token de verificação** (*Verify token*): o mesmo valor de
     `WHATSAPP_TOKEN_VERIFICACAO`
3. Clique em **Verificar e salvar** (*Verify and save*). A Meta faz uma
   requisição GET ao chatbot, que precisa estar no ar; o log mostra `Webhook
   verificado pela Meta.`
4. Em **Campos do webhook** (*Webhook fields*), assine o campo **messages**.
5. Do seu WhatsApp (o número cadastrado no passo 2), envie uma mensagem ao
   número de teste. O chatbot responde com a apresentação e a pergunta do CPF.

## 7. Rodar os testes

```powershell
.\.venv\Scripts\python.exe -m pytest
```

No Linux ou no macOS, com o ambiente ativado: `python -m pytest`.

Os testes usam um banco temporário e um substituto do cliente da Cloud API, por
isso não precisam de credenciais nem fazem chamadas à Meta. Eles cobrem o fluxo
completo, CPF e data inválidos, modelo em branco, mídia, cancelamento, novo
início com `INICIAR`, reenvio do mesmo evento, falhas de gravação e de envio,
verificação do webhook, assinatura dos eventos, persistência após reiniciar o
aplicativo, usuários identificados só pelo BSUID e a ausência de dados pessoais
nos logs.

## Banco de dados

O arquivo SQLite definido em `CAMINHO_BANCO_DADOS` tem três tabelas:

| Tabela | Conteúdo |
| --- | --- |
| `sessoes` | Uma linha por remetente, com a etapa atual e os dados parciais (CPF e data) enquanto a coleta não termina. |
| `mensagens_processadas` | IDs das mensagens já tratadas (`wamid...`), usados para ignorar reenvios. |
| `coletas` | Coletas concluídas: remetente, CPF (texto com 11 dígitos), data de nascimento (`AAAA-MM-DD`), modelo, ID da mensagem que concluiu a coleta e data e hora em UTC. |

O remetente é o BSUID do usuário quando a Meta o envia e, na falta dele, o
número de telefone. As restrições do esquema reforçam as validações e impedem
que uma sessão concluída ou cancelada guarde dados parciais.

Para ver as coletas, abra o arquivo num programa como o
[DB Browser for SQLite](https://sqlitebrowser.org) ou rode:

```powershell
.\.venv\Scripts\python.exe -c "import sqlite3; c = sqlite3.connect('dados/chatbot.sqlite3'); [print(tuple(l)) for l in c.execute('SELECT id, cpf, data_nascimento, modelo_motocicleta, concluida_em FROM coletas')]"
```

## Situações especiais

- **Evento reenviado pela Meta:** a Meta reenvia eventos que não receberam
  resposta 200 e pode entregar duplicados. O ID de cada mensagem é gravado na
  mesma transação que avança a conversa; um ID repetido é ignorado, sem nova
  resposta, sem avançar a etapa e sem duplicar a coleta. A coluna
  `id_mensagem` da tabela `coletas` também é única.
- **Gravação da conclusão:** a sessão concluída e o registro em `coletas` são
  gravados na mesma transação. Se a gravação falhar, nada é salvo e o webhook
  responde 500, para que a Meta reenvie o evento.
- **Falha ao enviar a resposta** (token expirado, rede fora do ar): o novo
  estado já está gravado. O erro vai para o log, e a pessoa pode mandar
  qualquer mensagem para receber de novo a pergunta da etapa atual.
- **Usuários com nome de usuário no WhatsApp:** desde 2026 a Meta envia o
  identificador `from_user_id` (BSUID) e pode omitir o telefone (`from`). A
  sessão usa o BSUID como chave, e a resposta é endereçada a ele pelo campo
  `recipient` quando o telefone não vem no evento.
- **Mensagens para outro número:** se o app estiver ligado a mais de um número,
  eventos com outro `phone_number_id` são ignorados.
- **Mensagens simultâneas:** cada mensagem é tratada numa transação
  `BEGIN IMMEDIATE`, o que serializa as gravações.

## Segurança e privacidade

- Todo evento recebido precisa do cabeçalho `X-Hub-Signature-256`
  (HMAC-SHA256 do corpo, calculado com a chave secreta do app). A assinatura é
  conferida em tempo constante; sem ela, o webhook responde 403 e nada é
  processado.
- Credenciais e configurações vêm de variáveis de ambiente. O `.env`, o banco
  (`dados/`, `*.sqlite3`) e os arquivos de log estão no `.gitignore`.
- Os logs registram apenas IDs de mensagens, tipos, códigos de erro e
  identificadores mascarados (como `***0001`). CPF, data de nascimento e
  conteúdo das mensagens nunca são registrados, e há testes que verificam isso.
- O banco guarda dados pessoais. Restrinja o acesso ao arquivo, proteja as
  cópias de segurança e defina por quanto tempo os dados serão mantidos,
  conforme a LGPD.
- Os exemplos e os testes usam somente dados fictícios.

## Solução de problemas

| Sintoma | Causa provável |
| --- | --- |
| "Verificar e salvar" falha | O chatbot não está rodando, a URL não termina em `/webhook`, o túnel mudou de URL ou o token informado é diferente de `WHATSAPP_TOKEN_VERIFICACAO`. |
| Log `Evento recusado: assinatura X-Hub-Signature-256 ausente ou inválida.` | `WHATSAPP_CHAVE_SECRETA_APP` não é a chave secreta do mesmo app em que o webhook foi registrado. |
| Log com `code=131030` | O número de destino não está na lista de destinatários do número de teste (passo 2). |
| Log com `code=190` | Token de acesso expirado ou inválido. O temporário dura cerca de 24 horas. |
| Log `Mensagens destinadas a outro número` | `WHATSAPP_ID_NUMERO_TELEFONE` não corresponde ao número que recebeu a mensagem. |
| Nenhum evento chega | Confira se o campo `messages` está assinado e se a URL do túnel continua a mesma. A Meta avisa que alguns webhooks não são enviados com o app em modo de desenvolvimento; se for o caso, publique o app. |

## Referências

- [Visão geral dos webhooks da WhatsApp Cloud API](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/overview) (Meta)
- [Criar o endpoint do webhook: verificação e assinatura](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/create-webhook-endpoint) (Meta)
- [Envio de mensagens de texto](https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/text-messages) (Meta)
- [Business-scoped user IDs (BSUID)](https://developers.facebook.com/documentation/business-messaging/whatsapp/business-scoped-user-ids) (Meta)
- [Primeiros passos com a Cloud API](https://developers.facebook.com/documentation/business-messaging/whatsapp/get-started) (Meta)
