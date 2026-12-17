# Chatbot de cadastro de motocicletas para WhatsApp

Chatbot em Python que conversa pelo WhatsApp e coleta, uma pergunta por vez, a
autorização da consulta de crédito, o CPF, a data de nascimento, o CEP e os
dados da moto que a pessoa quer financiar: marca, modelo e versão conforme a
tabela FIPE, ano do modelo, se é 0 km ou usada, valor e entrada. Um processo
separado simula o financiamento na API oficial do Banco PAN e envia o
resultado ao cliente pelo WhatsApp. Usa a API oficial do WhatsApp Business
(Cloud API) da Meta, recebe as mensagens por webhook e guarda conversas,
coletas, simulações e o catálogo de motos em SQLite.

## Como a conversa funciona

Cada remetente tem a sua sessão. Na primeira mensagem, o chatbot envia a
apresentação definida em `MENSAGEM_BOAS_VINDAS`, que deve informar a
finalidade da coleta, e faz a primeira pergunta. As perguntas seguem esta
ordem:

| Etapa | Pergunta | Validação |
| --- | --- | --- |
| 0 | Você autoriza a consulta dos seus dados de crédito (SCR e birôs) pelo Banco PAN? | Botões "Autorizo" e "Não autorizo". Sem autorização, a conversa termina e nada é guardado. A data e a hora do aceite vão para a coleta. |
| 1 | Qual é o seu CPF? | Aceita com ou sem máscara (`000.000.000-00` ou `00000000000`). Guarda como texto com 11 dígitos, preservando zeros à esquerda. Confere os dois dígitos verificadores e recusa sequências com todos os dígitos iguais. |
| 2 | Qual é a sua data de nascimento? Use o formato DD/MM/AAAA. | Exige `DD/MM/AAAA` e aceita apenas datas que existem (inclusive 29/02 em anos bissextos), até o dia de hoje no fuso `FUSO_HORARIO`. |
| 2a | Qual é o CEP da sua casa? | 8 dígitos, com ou sem hífen. O PAN exige o CEP na simulação de motos. |
| 2b | Qual é o seu celular com DDD? | Só quando a Meta não envia o telefone (usuários identificados apenas pelo BSUID). DDD e 9 dígitos. |
| 3 | Qual é o modelo da moto que você quer financiar? | Texto livre ("160", "cg titan", "bis 125"). O chatbot procura o modelo no catálogo da FIPE e, se houver mais de um candidato, mostra listas até a pessoa escolher a versão (veja abaixo). |
| 4 | A moto é 0 km ou usada? | Botões "0 km" e "Usada", ou a resposta escrita ("zero", "nova", "seminova" etc.). |
| 5 | Qual é o ano do modelo? | Quatro dígitos, de 1950 até o ano seguinte ao atual. Para 0 km, há botões com o ano atual e o seguinte. |
| 5a | Qual é o valor da moto? | Valor em reais ("18.500", "R$ 18.500,00", "18,5 mil"), entre R$ 500 e R$ 1.000.000. O botão "Não sei" deixa a simulação usar o valor de referência do banco. |
| 5b | Quanto você pretende dar de entrada? | Valor em reais, menor que o valor da moto. O botão "Sem entrada" vale zero. |
| 6 | Confira os dados da moto (resumo). Está tudo certo? | Botões "Sim, está certo" e "Corrigir" (ou "sim"/"não" escritos). Corrigir volta à etapa 3, mantendo os dados pessoais. |

Ano e condição escritos junto com o modelo ("titan 2024 0km") são
aproveitados, e essas perguntas não se repetem.

### Escolha guiada do modelo

O cliente raramente escreve o nome completo da versão, e um palpite errado
gera uma simulação errada que parece certa. Por isso o chatbot não adivinha:
quem escolhe é o próprio cliente.

1. A busca normaliza o texto (`CG160` vira `cg 160`), ignora palavras como
   "quero" e "moto", tolera erros de digitação (`titam`) e apelidos (`bis`) e
   exige números exatos (150 não é 160).
2. Conforme a quantidade de candidatos, o chatbot pergunta com uma lista do
   WhatsApp (até 10 linhas):
   - **um candidato:** segue direto para a pergunta da condição;
   - **até 9 versões:** lista das versões ("Qual é a versão da CG 160?");
   - **muitas versões de poucos modelos:** lista dos modelos ("CG 160",
     "NXR 160"...), depois a das versões;
   - **muitas marcas:** lista das marcas, depois a dos modelos e a das versões.

   Por exemplo, "160" leva à lista de marcas, "Honda" à lista com "CG 160",
   "NXR 160", "PCX 160" e "ADV 160", e "CG 160" às versões Start, Fan,
   Titan, Cargo etc.
3. A pessoa pode tocar na opção ou escrevê-la. Um texto que corresponda a
   várias opções refina a lista; um texto sem relação com elas vira nova
   busca; "0 km" ou um ano escritos na lista ficam anotados para depois.
4. **"Nenhum destes"** pede o modelo de novo, com mais detalhes. Depois de duas
   tentativas sem sucesso, o texto do cliente é aceito, a conversa continua e
   a coleta fica marcada com `precisa_revisao = 1`, para um atendente
   conferir. Coletas marcadas não devem ir para a simulação.

Os títulos das listas têm no máximo 24 caracteres (limite da Meta); nomes
maiores aparecem completos na descrição da linha.

### Outras regras

- **Resposta inválida:** o chatbot explica como corrigir e repete a pergunta da etapa atual, com as mesmas opções.
- **Mídia** (imagem, áudio, vídeo, documento, figurinha, localização etc.): o chatbot pede uma resposta em texto e continua na mesma etapa.
- **Toque numa lista antiga:** o chatbot avisa que a opção não vale mais e repete a pergunta atual.
- **`CANCELAR`** (em maiúsculas ou minúsculas): durante a coleta, descarta os dados já informados.
- **`INICIAR`**: depois de concluir ou cancelar, começa uma nova coleta.
- **Conclusão:** os dados são gravados e o chatbot responde "Pronto, recebemos seus dados. Obrigado!".

Reações, edições e exclusões de mensagens, avisos do sistema e atualizações de
status (enviada, entregue, lida) não geram resposta.

## Estrutura do projeto

```text
chatbot/
  __main__.py       ponto de entrada (python -m chatbot), com o servidor waitress
  app.py            rotas do webhook (verificação e eventos) e rota /saude
  atendimento.py    tratamento de cada mensagem: deduplicação, transação, catálogo em memória e resposta
  conversa.py       regras do fluxo (etapas, escolha guiada da moto e respostas), sem banco nem rede
  catalogo.py       catálogo de motos: normalização, busca por texto livre, famílias e marcas
  validacao.py      validação de CPF, data de nascimento, modelo, ano, condição e confirmação
  mensagens.py      textos enviados pelo chatbot
  resposta.py       formato das respostas (texto, botões ou lista) e limites da Meta
  armazenamento.py  SQLite: tabelas, migração do esquema, sessões, coletas e catálogo
  whatsapp.py       Cloud API: assinatura, leitura dos eventos (inclusive toques) e envio
  fipe.py           cliente da API FIPE (Parallelum), usado para montar o catálogo
  atualizar_catalogo.py  comando que copia o catálogo de motos da FIPE para o banco
  pan.py            cliente da OpenAPI de Financiamento de Veículos do Banco PAN
  simulacao.py      regras da simulação: catálogo do PAN, situações e mensagem ao cliente
  simular_pan.py    processo que simula as coletas no PAN e avisa os clientes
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
   será informado à Meta ao registrar o webhook (passo 8).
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

## 4. Carregar o catálogo de motos (tabela FIPE)

A escolha guiada do modelo usa um catálogo de motos copiado da tabela FIPE
para o banco local. Na pasta do projeto, rode:

```powershell
.\.venv\Scripts\python.exe -m chatbot.atualizar_catalogo
```

O comando baixa as marcas e os modelos de motos da
[API FIPE da Parallelum](https://deividfortuna.github.io/fipe/v2) e os grava
na tabela `catalogo_motos` do banco definido em `CAMINHO_BANCO_DADOS` (o
mesmo do chatbot). Leva cerca de 3 minutos: são umas 105 requisições, com uma
pausa entre elas para respeitar o limite da API (500 a 1.000 requisições por
dia sem token).

- A FIPE publica a tabela uma vez por mês. Rode o comando mensalmente, por
  exemplo pelo Agendador de Tarefas do Windows ou pelo `cron`.
- O chatbot pode continuar rodando: o catálogo é gravado numa única
  transação, e o chatbot passa a usar a nova versão na mensagem seguinte.
- Se uma marca falhar, ela continua como estava e o comando termina com
  código 2. Para atualizar só algumas marcas: `--marcas HONDA,YAMAHA`. Para
  outro banco: `--banco caminho\do\arquivo.sqlite3`.
- A API não é oficial da FIPE. Por isso o chatbot nunca a consulta durante a
  conversa: se ela sair do ar, a conversa continua com o catálogo local.
- Sem catálogo (comando nunca executado), o chatbot aceita o modelo como texto
  livre, marca a coleta para revisão e registra um alerta no log.

## 5. Executar o chatbot

Na pasta do projeto:

```powershell
.\.venv\Scripts\python.exe -m chatbot
```

O log mostra `Chatbot iniciado em http://127.0.0.1:8000; o webhook fica na rota
/webhook.` O arquivo do banco e as tabelas são criados automaticamente na
primeira execução. Abra <http://127.0.0.1:8000/saude> para conferir: a página
deve mostrar `ok`. Para encerrar, pressione Ctrl+C.

## 6. Simular no Banco PAN (opcional)

As coletas concluídas podem ser simuladas automaticamente na
[OpenAPI de Financiamento de Veículos do PAN](https://developers.bancopan.com.br/documentacao/financiamento-veiculos).
O PAN só libera o acesso a lojas parceiras: peça ao gerente comercial do PAN a
aprovação, preencha o termo de aceite e o formulário de cadastro do portal de
desenvolvedores e envie tudo para `bancopanprd@service-now.com` com o assunto
`[OPENAPI-ACESSO] – ConcessaoDeAcesso`. Primeiro vêm as credenciais de
sandbox; depois da homologação, as de produção.

Com as credenciais, preencha no `.env`:

| Variável | Descrição |
| --- | --- |
| `PAN_AMBIENTE` | `sandbox` (padrão) ou `producao`. |
| `PAN_API_KEY`, `PAN_SECRET_KEY` | APIKEY e SECRET_KEY fornecidas pelo time de OpenAPI. |
| `PAN_USUARIO`, `PAN_SENHA` | Usuário e senha de integração (NPV). |
| `PAN_ID_LOJA`, `PAN_CODIGO_PRODUTO` | Código da loja e do produto de motos no PAN (serviço "Consultar Lojas"). |
| `PAN_UF_LICENCIAMENTO` | UF de licenciamento das motos, como `SP`. |
| `PAN_URL_BASE`, `PAN_CATEGORIA`, `PAN_CATEGORIA_CATALOGO` | Opcionais: outro endereço, a categoria da simulação (padrão `MOTOS`) e a do catálogo (padrão `Motocicletas`). |

E rode, em outro terminal, um único processo de simulação:

```powershell
.\.venv\Scripts\python.exe -m chatbot.simular_pan --repetir-a-cada 60
```

A cada rodada, o processo pega as coletas com autorização, modelo identificado
e dados completos que ainda não foram simuladas e:

1. faz a pré-análise do CPF ("farol"): cliente não elegível encerra ali;
2. traduz a moto escolhida (catálogo da FIPE) para o catálogo do PAN: marca,
   modelo e versão da tabela Molicar, com o valor de referência; sem uma
   correspondência segura, a coleta vai para revisão em vez de simular outra
   moto;
3. simula com o valor informado (ou o de referência, se o cliente não sabia) e
   a entrada, e grava as condições por prazo;
4. envia ao cliente as parcelas, com CET e taxa de juros, ou o aviso de que o
   financiamento não foi aprovado, desde que dentro da janela de 24 horas da
   Meta para mensagens livres. Fora dela, o resultado fica no banco para um
   atendente.

Situações gravadas na tabela `simulacoes`:

| Situação | Significado | Mensagem ao cliente |
| --- | --- | --- |
| `simulada` | Condições aprovadas. | Parcelas por prazo. |
| `nao_elegivel` | Farol vermelho na pré-análise. | Aviso de que o financiamento não foi aprovado. |
| `sem_opcoes` | Simulação sem condições aprovadas. | Aviso de que um atendente vai ajustar a proposta. |
| `dados_pendentes` | O PAN exige ocupação ou renda (que o chatbot não coleta), falta celular válido ou a entrada passa do valor. | Nenhuma: um atendente completa. |
| `revisao_veiculo` | A moto não tem correspondência segura no catálogo do PAN. | Nenhuma: um atendente escolhe a versão. |
| `erro` | Falha de comunicação ou farol sem decisão. Tentada de novo até 3 vezes. | Nenhuma. |

Coletas sem autorização (inclusive as anteriores a esta versão) e coletas com
`precisa_revisao = 1` nunca são simuladas. Se o envio da mensagem falhar, o
resultado continua gravado com `mensagem_enviada_em` vazio.

## 7. Expor o webhook com HTTPS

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

## 8. Registrar o webhook na Meta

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

## 9. Rodar os testes

```powershell
.\.venv\Scripts\python.exe -m pytest
```

No Linux ou no macOS, com o ambiente ativado: `python -m pytest`.

Os testes usam um banco temporário, um catálogo de motos fictício e
substitutos dos clientes da Cloud API, da API FIPE e da API do PAN (com
respostas no formato dos exemplos da documentação do PAN), por isso não
precisam de credenciais nem fazem chamadas à internet. Eles cobrem o fluxo
completo, a autorização da consulta, CPF, data, CEP e celular inválidos,
modelo em branco, a escolha guiada por listas e botões (marcas, modelos,
versões, "Nenhum destes", revisão humana, catálogo vazio), ano, condição,
valor e entrada, confirmação e correção, mídia, cancelamento, novo início com
`INICIAR`, reenvio do mesmo evento, falhas de gravação e de envio, verificação
do webhook, assinatura dos eventos, persistência após reiniciar o aplicativo,
migração das versões anteriores do banco, atualização do catálogo, o cliente
da API do PAN (token, pré-análise, catálogo, simulação e erros), as situações
da simulação e a mensagem ao cliente, a janela de 24 horas, usuários
identificados só pelo BSUID e a ausência de dados pessoais nos logs.

## Banco de dados

O arquivo SQLite definido em `CAMINHO_BANCO_DADOS` tem cinco tabelas:

| Tabela | Conteúdo |
| --- | --- |
| `sessoes` | Uma linha por remetente, com a etapa atual e os dados parciais enquanto a coleta não termina: autorização, CPF, data, CEP, celular e, na coluna `moto` (JSON), a escolha da moto, o valor e a entrada. |
| `mensagens_processadas` | IDs das mensagens já tratadas (`wamid...`), usados para ignorar reenvios. |
| `coletas` | Coletas concluídas (detalhes abaixo). |
| `catalogo_motos` | Marcas e modelos de motos da tabela FIPE, com os códigos da FIPE e a data da última atualização. |
| `simulacoes` | Resultado da simulação no PAN de cada coleta: situação, farol, versão e valor usados, condições por prazo (JSON), tentativas e envio da mensagem. |

Colunas da tabela `coletas`:

| Coluna | Conteúdo |
| --- | --- |
| `remetente` | BSUID do usuário ou, na falta dele, o telefone. |
| `cpf`, `data_nascimento` | CPF (texto com 11 dígitos) e data de nascimento (`AAAA-MM-DD`). |
| `modelo_motocicleta` | Descrição da moto escrita pelo cliente, como "160". |
| `marca`, `modelo_fipe` | Marca e modelo com versão escolhidos, como `HONDA` e `CG 160 TITAN`. |
| `codigo_marca_fipe`, `codigo_modelo_fipe` | Códigos da FIPE da marca e do modelo. |
| `ano_modelo`, `zero_km` | Ano do modelo e condição (1 para 0 km, 0 para usada). |
| `precisa_revisao` | 1 quando o modelo não foi identificado no catálogo e precisa ser conferido por um atendente. |
| `telefone` | Telefone do WhatsApp, quando a Meta o informou. |
| `celular` | Celular digitado pelo cliente, quando a Meta não informou o telefone. |
| `autorizado_em` | Data e hora (UTC) da autorização da consulta de crédito. |
| `cep` | CEP da residência, com 8 dígitos. |
| `valor_moto_centavos`, `valor_entrada_centavos` | Valor da moto (vazio quando o cliente não sabia) e entrada, em centavos. |
| `id_mensagem`, `concluida_em` | ID da mensagem que concluiu a coleta e data e hora em UTC. |

As restrições do esquema reforçam as validações e impedem que uma sessão
concluída ou cancelada guarde dados parciais.

A versão do esquema fica em `PRAGMA user_version`. Ao iniciar, o chatbot (ou os
comandos do catálogo e da simulação) migra automaticamente um banco de versão
anterior: conversas encerradas são mantidas, conversas em andamento recomeçam
pelo pedido de autorização e as coletas antigas ganham as novas colunas. As
coletas antigas não têm a data da autorização e, por isso, nunca vão para a
simulação automática; as que não têm o modelo identificado ficam com
`precisa_revisao = 1`.

Para ver as coletas, abra o arquivo num programa como o
[DB Browser for SQLite](https://sqlitebrowser.org) ou rode:

```powershell
.\.venv\Scripts\python.exe -c "import sqlite3; c = sqlite3.connect('dados/chatbot.sqlite3'); [print(tuple(l)) for l in c.execute('SELECT id, cpf, marca, modelo_fipe, ano_modelo, zero_km, precisa_revisao, concluida_em FROM coletas')]"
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
- **Finalidade e autorização:** enviar CPF e dados da moto a um banco para
  simular um financiamento é uma finalidade própria, e a pré-análise e a
  simulação consultam o SCR do Banco Central e birôs de crédito. Por isso a
  conversa começa pela autorização expressa da consulta, com o link da
  política de privacidade do PAN, e a data e a hora do aceite ficam gravadas
  na coleta. A `MENSAGEM_BOAS_VINDAS` também deve citar a simulação e o banco
  (veja o exemplo no `.env.example`).
- O processo de simulação registra no log só o número e a situação de cada
  coleta; mensagens de erro do PAN têm sequências longas de dígitos ocultadas.
- Os exemplos e os testes usam somente dados fictícios. O `.env.example` traz
  apenas textos de exemplo: nunca coloque nele valores reais.

## Solução de problemas

| Sintoma | Causa provável |
| --- | --- |
| "Verificar e salvar" falha | O chatbot não está rodando, a URL não termina em `/webhook`, o túnel mudou de URL ou o token informado é diferente de `WHATSAPP_TOKEN_VERIFICACAO`. |
| Log `Evento recusado: assinatura X-Hub-Signature-256 ausente ou inválida.` | `WHATSAPP_CHAVE_SECRETA_APP` não é a chave secreta do mesmo app em que o webhook foi registrado. |
| Log com `code=131030` | O número de destino não está na lista de destinatários do número de teste (passo 2). |
| Log com `code=190` | Token de acesso expirado ou inválido. O temporário dura cerca de 24 horas. |
| Log `Mensagens destinadas a outro número` | `WHATSAPP_ID_NUMERO_TELEFONE` não corresponde ao número que recebeu a mensagem. |
| Nenhum evento chega | Confira se o campo `messages` está assinado e se a URL do túnel continua a mesma. A Meta avisa que alguns webhooks não são enviados com o app em modo de desenvolvimento; se for o caso, publique o app. |
| Log `Catálogo de motos vazio` | O comando `python -m chatbot.atualizar_catalogo` ainda não rodou nesse banco (passo 4). Enquanto isso, os modelos são aceitos como texto e marcados para revisão. |
| O comando do catálogo termina com código 2 | Algumas marcas falharam (rede ou limite diário da API) e ficaram como estavam. Rode de novo mais tarde. |
| `Erro de configuração: Defina as variáveis de ambiente do PAN` | O processo de simulação precisa das credenciais do PAN no `.env` (passo 6). |
| Muitas coletas em `revisao_veiculo` | Os nomes da FIPE não bateram com o catálogo do PAN. Um atendente escolhe a versão; se for frequente com o mesmo modelo, vale ajustar a correspondência em `chatbot/simulacao.py`. |
| Muitas coletas em `dados_pendentes` com "o PAN exige: Renda" | A política de crédito da loja exige ocupação e renda; o chatbot ainda não pergunta esses dados. |

## Referências

- [Mensagens interativas de lista](https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/interactive-list-messages) e [de botões de resposta](https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/interactive-reply-buttons-messages) (Meta)
- [API FIPE da Parallelum, versão 2](https://deividfortuna.github.io/fipe/v2) (não oficial)
- [Visão geral dos webhooks da WhatsApp Cloud API](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/overview) (Meta)
- [Criar o endpoint do webhook: verificação e assinatura](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/create-webhook-endpoint) (Meta)
- [Envio de mensagens de texto](https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/text-messages) (Meta)
- [Business-scoped user IDs (BSUID)](https://developers.facebook.com/documentation/business-messaging/whatsapp/business-scoped-user-ids) (Meta)
- [Primeiros passos com a Cloud API](https://developers.facebook.com/documentation/business-messaging/whatsapp/get-started) (Meta)
