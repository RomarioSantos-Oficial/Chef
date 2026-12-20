# PitWall LMU — engenheiro de corrida com IA para Le Mans Ultimate

> **Vozes pré-gravadas (opcional, pacote separado):** este repositório contém
> só o programa e a documentação — sem áudios. As vozes Noelle e Masculina
> (303 alertas `.wav` cada) vão no pacote separado `pitwall-lmu-vozes.zip`:
> extraia-o dentro da pasta `engenheiro-ia/` (resultando em
> `audios/noelle/` e `audios/masculina/`) e escolha a voz no painel.
> Sem o pacote, o PitWall usa a voz/TTS configurada no painel.
> Ver também `docs/banco-vozes-drive.md` para banco externo de vozes.

**PitWall LMU** é um pacote pequeno, em Python (só biblioteca padrão no núcleo), que transforma
os dados da sua corrida no Le Mans Ultimate num arquivo que **qualquer IA**
consegue ler e usar como engenheiro de corrida profissional:

- gaps para o carro da frente, o de trás e um **jogador marcado** que você
  escolhe, com tendência por volta (fechando/abrindo, em quantas voltas alcança);
- **eventos da sessão**: bandeiras (inclusive amarela com o número do
  setor falado), volta de formação, largada, última volta, boxes
  abertos/fechados, entrada e saída de pit sua e do marcado,
  penalidades/incidentes, safety car/FCY, mudança de clima (inclusive
  chuva forte), posição ganha/perdida, tempo de volta, setor lento,
  travamento de pneu, pneu frio/quente e desgaste — quando a fonte não
  expõe algum item, ele aparece em `nao_disponivel`, nunca é inventado;
- **estado do carro**: dano por parte, pneus por roda (temperatura, desgaste,
  pressão, composto), freios, temperaturas do motor, combustível, energia
  virtual e bateria — o que a fonte não expõe fica `null` com o motivo;
- **alertas configuráveis com severidade** (`info`/`aviso`/`critico`): dano,
  pneu quente/frio, desgaste alto, freio/motor quente, combustível/VE para
  poucas voltas, além dos alertas do jogador marcado;
- **estratégia calculada**: voltas da corrida pela volta final do líder,
  planejamento pelo pior caso, combustível e energia virtual recomendados,
  janela de pit;
- **alertas de voz estilo engenheiro/spotter** com prioridade e cooldown
  (ver seção abaixo): a saída traz `alertas_ativos` ordenados e
  `proxima_fala`, a frase curta em português que a IA/voz deve falar agora;
- **painel visual PitWall LMU** (`painel.pyw`, tkinter): status com
  bolinhas, botões Ligar/Desligar, gaps, combustível/VE, estado do carro,
  alertas, eventos e jogador marcado configurável;
- instruções prontas para a IA ouvir você e **responder falando**, de forma
  curta e profissional (ver seção Voz).

## Como funciona

```
Le Mans Ultimate
   │  (REST local 127.0.0.1:6397 e/ou memória compartilhada, só leitura)
   ▼
coletor principal (pasta acima) ──► ../dados/resumo.json   (a cada ~2 s)
   │
   ▼
engenheiro-ia/coletor_engenheiro.py ──► engenheiro.json    (para a IA ler)
                                   ──► historico.json      (gaps por volta)
                                   ──► eventos.jsonl       (eventos com horário)
                                   ──► alertas_estado.json (cooldown das falas)
engenheiro-ia/painel.pyw ──► janela PitWall LMU (abre no iniciar.pyw)
```

A IA lê o `engenheiro.json`, confere a idade dos dados e responde. O arquivo
JSON é a forma universal de consumo: funciona com qualquer IA que leia
arquivos, sem servidor, sem conta e sem internet.

## Passo a passo do jogador

1. **No jogo**: `Settings > Gameplay > Enable Plugins` em **ON**
   (necessário para a telemetria por memória compartilhada).
2. **Um clique liga tudo**: dois cliques em `iniciar.pyw` na pasta acima
   (noelle-lmu), **antes** da sessão. Ele liga de uma vez o coletor
   principal (que grava `../dados/resumo.json`), o engenheiro e a
   ligação por voz — todos em segundo plano, sem janela e sem roubar o
   foco — e abre o painel visual. Ao ligar, a ligação fala uma vez
   **"Seja bem-vindo ao PitWall, seu melhor engenheiro do
   automobilismo virtual"** — chamando você pelo nome quando ele é
   conhecido (apelido das Configurações ou nome capturado do player
   no jogo; sem nome, a frase vai sem nome) (pré-gravada na voz configurada, como os
   alertas; desliga em Configurações → **Falar boas-vindas ao ligar**,
   ou `ligacao.boas_vindas: false` no `config.json`). Abrir só o
   painel, sem ligar, não fala nada. Clicar de novo não duplica nada
   nem repete as boas-vindas (heartbeat fresco = já está ligado).
   **Não clique em iniciar durante a corrida**: o painel abriria na
   frente do jogo. Para ligar tudo sem abrir o painel, ponha
   `"iniciar": {"abrir_painel": false}` no `config.json` (ou desmarque
   em Configurações no painel).
3. **Configure** (uma vez): copie `config_exemplo.json` para `config.json` e
   ajuste o `jogador_marcado`, os alertas e os números de
   estratégia da pista/carro (pace, consumo, VE por volta, fuel ratio).
   Seu nome **não precisa configurar**: ele é capturado automaticamente
   do player na sessão (standings/memória compartilhada, via
   `resumo.json`) e aparece no painel e nas falas (boas-vindas, largada,
   última volta, melhor volta e pit urgente — sem exagerar). Se quiser
   ser chamado de outro jeito, ponha um apelido em **Configurações →
   Piloto → Como quer ser chamado** (ou `piloto.apelido` no
   `config.json`): o apelido tem prioridade sobre o nome do jogo nas
   falas/painel, mas nunca é usado para procurar seu carro nos
   standings. Sem nome capturado e sem apelido, as falas vão sem nome.
   Na voz pré-gravada, frase com nome só toca com os trechos dessa
   mesma voz; faltando o trecho do nome, toca a frase genérica sem
   nome na mesma voz (nunca mistura vozes).
4. Nada inicia sozinho com o Windows e tudo desliga sozinho depois de
   6 horas. Os `iniciar_engenheiro.pyw`/`iniciar_ligacao.pyw` desta pasta
   continuam existindo para ligar uma parte só, se quiser.
5. **Um clique desliga tudo**: dois cliques em `parar.pyw` na pasta acima
   (ou **Desligar tudo** no painel) desliga ligação (contexto da sessão
   salvo), engenheiro e coletor, sem abrir janela — e **confirma**: o
   botão espera cada parte encerrar de verdade (bolinha apaga, mensagem
   mostra "desligado ✓" por parte; quem ignorar o pedido por alguns
   segundos é encerrado pelo PID que ele mesmo registrou). O resultado
   fica em `status_tudo.txt`. O painel não é fechado à força; fechar o
   painel não desliga nada. Ligar/Desligar de uma parte mexe só nela.
6. **Painel**: abre junto com o `iniciar.pyw` (ou dois cliques em
   `painel.pyw`), **antes** da sessão, de preferência no **segundo
   monitor**. Ele mostra status (jogo/coletor/engenheiro/ligação), gaps,
   combustível/VE, estado do carro, alertas, eventos e o registro da
   última ligação (`status_tudo.txt`: o que o iniciar/parar fez). Nunca
   fica por cima do jogo, e **fechar o painel não desliga** nada.
7. **Compartilhe com a sua IA** (ver abaixo) e corra. Durante a corrida,
   aperte o botão escolhido para falar com a IA (ver "Ligação por voz");
   fora isso, só os alertas automáticos falam, sem passar por cima da
   conversa.

Sem o coletor principal ligado, ou com o jogo fechado, o engenheiro não
quebra: ele gera o `engenheiro.json` com `jogo_acessivel: false` e o motivo.

## Como compartilhar com outra IA

Mande para a IA, nesta ordem:

1. o **zip desta pasta** (ou a pasta descompactada);
2. o arquivo **`INSTRUCOES_PARA_IA.md`** — é o manual dela;
3. o **`engenheiro.json`** atual (e, se ela tiver acesso ao seu PC, diga a ela
   para reler esse arquivo a cada pergunta, conferindo `coletado_em`/`idade_s`).

Se a IA tiver acesso aos arquivos do seu PC (agente local), ela lê
`engenheiro.json` direto e também pode ler `../dados/resumo.json` para os
dados brutos e `eventos.jsonl` para o histórico de eventos da sessão.

## Privacidade e segurança

- **Só leitura.** Nada aqui escreve no jogo: as fontes são GET na API REST
  local e leitura de memória compartilhada. Nenhum comando é enviado ao jogo.
- **Dados locais.** Tudo fica em arquivos na sua máquina. Nada sai do PC,
  nada é enviado para servidor nenhum por este pacote.
- **Sem janela, sem foco.** Os atalhos `.pyw` rodam em segundo plano; nada
  aparece na frente do jogo nem rouba o foco (importante para o controle
  não desconectar).
- **Sem autostart.** Só liga quando você mandar; teto de 6 horas por execução.
- O pacote não contém dados pessoais, senhas ou chaves de acesso. O `config.json` é
  seu e fica só no seu PC — não inclua ele no zip ao compartilhar.

## Fontes de dados (e seus limites honestos)

1. **`../dados/resumo.json`** — fonte principal, gerada pelo coletor da pasta
   acima a partir da API REST local do jogo (`http://127.0.0.1:6397`, 12 GET
   conhecidos; é uma API **não-oficial** e pode mudar entre versões do jogo —
   com o jogo rodando, a documentação dela fica em `/swagger/index.html`
   nesse mesmo endereço).
2. **Memória compartilhada via `pyLMUSharedMemory`** — uma **cópia local**
   da biblioteca já vem neste pacote, em `vendor/pyLMUSharedMemory/`
   (licença MIT, com `License.txt`; crédito ao projeto TinyPedal e aos
   autores Tony Whitley e Xiang — ver a licença na pasta). **Não depende
   da pasta do SectorFlow** nem de instalar nada: o coletor principal
   (`../noelle_lmu.py`) importa essa cópia local primeiro e, se ela
   faltar, segue só com a API REST e registra o motivo. Exige o
   *Enable Plugins* ligado no jogo. É dela que costumam vir dano,
   temperaturas e desgaste detalhados. No `config.json`,
   `fontes.caminho_vendor: null` usa a cópia local; só preencha se quiser
   apontar para outra cópia. O coletor do engenheiro apenas valida o
   import da cópia local — quem abre e lê a memória é o coletor
   principal, e a telemetria chega pelo `resumo.json`.
3. O que nenhuma fonte expuser (ex.: penalidades, bandeira por setor, dano)
   aparece em `nao_disponivel` no `engenheiro.json` e como `null` com motivo
   no estado do carro. **A IA não deve inventar esses dados.**

## Alertas de voz: prioridade, cooldown e próxima fala

Inspirado nas **ideias** do Crew Chief (engenheiro + spotter por voz),
com código e frases próprios, curtos e em português — nenhum código,
frase ou áudio de lá foi copiado (crédito e licença na seção final).

O `engenheiro.json` traz:

- `alertas_ativos`: alertas ordenados por prioridade
  (`critico` > `importante` > `info`), cada um com `id`, `grupo`,
  `prioridade`, `frase` pronta para voz, `dados` que sustentam o alerta,
  `cooldown_s`, `falar_agora` e `motivo_supressao`;
- `proxima_fala`: a frase que a IA/voz deve falar **agora** (ou `null`),
  com `interromper` — por padrão só crítico interrompe; importante/info
  esperam uma brecha;
- `spotter`: carro à esquerda/direita/dos dois lados/livre, calculado da
  **posição relativa real** dos outros carros (lateral/longitudinal);
  sem esse dado na fonte, fica `nao_disponivel` com o motivo — o lado
  nunca é chutado.

O que é falado, por grupo:

- `spotter`: carro ao lado (esquerda/direita/dois lados/livre);
- `bandeiras`: amarela (com o número do setor, quando a fonte expõe),
  vermelha, azul, verde, safety car e FCY;
- `pit`: janela de pit, pit agora/na próxima volta, entrada/saída dos
  boxes e boxes abertos/fechados;
- `combustivel_energia`: combustível/energia virtual baixos ou críticos;
- `danos_condicao`: dano, freio/motor quente, bateria;
- `pneus`: travamento de pneu (com a roda, quando a fonte expõe),
  pneu frio, pneu quente demais e pneu desgastado;
- `tempos_ritmo`: tempo da volta, melhor volta, diferença para a
  melhor e setor lento;
- `gap_posicao`: gap perto/aproximando, carro colado e posição
  ganha/perdida;
- `penalidades`: penalidade/incidente novo;
- `clima`: mudança de clima, chuva chegando e chuva forte;
- `marcado`: jogador marcado entrando/saindo dos boxes e gap dele;
- `multiclasse`: classe rápida chegando atrás (falada pelo nome da
  classe: Hypercar, LMP2, LMGT3/GT3), carro lento à frente e carro
  saindo dos boxes;
- `sessao`: volta de formação, largada e última volta da corrida.

Alerta que depende de dado que a fonte não expõe (posição relativa,
setor da amarela, roda travada, temperatura/desgaste do pneu...) não é
inventado: fica fora ou aparece em `nao_disponivel` com o motivo.

Frase com **nome de jogador** (ex.: em quem você colou, quem está
colado atrás) é dinâmica e traz `dados.frase_sem_nome`: a versão
genérica, sem o nome. Na voz gravada, se a frase completa não tiver
áudio, toca a genérica nessa voz; a frase fixa de um alerta nunca é
tocada no lugar omitindo nome/número que ela não diz.

Grupos desligáveis: os 13 acima. Repetição do mesmo alerta só depois do
cooldown dele (padrão: crítico 15 s, importante 45 s, info 120 s;
spotter 4 s) ou antes, se a severidade **piorar**. Alerta `info` é
suprimido logo depois de um crítico/importante. O estado das falas fica
em `alertas_estado.json` (arquivo local, fora do zip).

Para desligar um grupo ou mudar cooldowns, edite `alertas_voz` no
`config.json` (exemplo em `config_exemplo.json`): `"grupos": {"clima":
false}` desliga o grupo inteiro; `cooldowns_s` muda por prioridade e
`cooldowns_s.por_grupo` sobrescreve um grupo. Config antigo, sem a
seção `alertas_voz` ou sem os grupos novos (`pneus`, `sessao`),
funciona com os padrões (grupo ausente = ligado); no painel, todos os
grupos aparecem sempre, com nome amigável, e salvar preserva os novos.
Limiares novos em `alertas_voz.limiares`: `setor_lento_acima_s` e os
`travamento_*` (velocidade, freio e escorregamento mínimos).

## Painel PitWall LMU

`painel.pyw` (tkinter, só biblioteca padrão, tema escuro de pit wall) é a
janela para usar o PitWall LMU sem terminal, em duas abas:

- **Status**: bolinhas do jogo, do coletor, do engenheiro e da ligação
  (verde só com heartbeat fresco e dentro da validade; "desligado às
  HH:MM:SS" quando parou; "MICROFONE ABERTO" quando o botão
  push-to-talk está apertado), botões Ligar/Desligar (tudo, coletor,
  engenheiro ou ligação — mesmo caminho do `iniciar.pyw`/`parar.pyw`,
  sem duplicar processo e com confirmação ao desligar), posição, volta, gap frente/trás,
  combustível/VE e voltas restantes, estado do carro, alertas ativos,
  `proxima_fala`, registro de eventos e jogador marcado. Atualiza
  sozinho a cada segundo.
- **Configurações**: tudo configurável sem editar arquivo — apelido
  do piloto (como quer ser chamado; vazio = nome capturado do jogo),
  modo de IA,
  modelo e URL do Ollama, botão push-to-talk (segurar/alternar; tecla
  ou controle/volante e número do botão), bip e "OK" falado de
  confirmação, alertas automáticos, boas-vindas ao ligar,
  motor e nome da voz (com
  botão para listar as vozes do Windows), velocidade (padrão 2, um
  pouco mais rápida), voz dos alertas pré-gravados (Noelle (feminina) / Masculina /
  Voz do PC (local)), botão **Escolher botão da ligação** (aperte a
  tecla ou o botão do volante/controle e ele salva sozinho),
  pasta e prioridade do banco externo de vozes, volume, jogador
  marcado, cooldowns e grupos de alerta ligados/desligados. Salva no
  `config.json` preservando o resto; botão/voz valem na próxima ligação.

Regras do painel: abre quando você clica em `../iniciar.pyw` (que liga
tudo) ou com dois cliques nele, idealmente antes da sessão e no segundo
monitor; nunca fica por cima do jogo e **fechar o painel não desliga**
coletor, engenheiro nem ligação. Não clique em iniciar durante a
corrida: o painel abriria na frente do jogo (para ligar tudo sem
painel: `iniciar.abrir_painel: false` no config ou a caixa em
Configurações).


## Ligação por voz: apertar o botão e falar com a IA

É assim que funciona, passo a passo para o piloto:

1. **Configure uma vez** (painel, aba **Configurações**, ou `config.json`):
   o botão push-to-talk — o jeito fácil é clicar em **Escolher botão da
   ligação** e apertar a tecla **ou** o botão do volante/controle de
   PS5/qualquer controle desejado: em até 15 s ele reconhece, salva
   sozinho no `config.json` e mostra o que salvou (ex.: "Tecla F9" ou
   "Controle 0, botão 5"); Esc ou **Cancelar captura** desiste sem
   salvar nada, e a captura só escuta com o painel aberto, depois do
   clique. Os campos manuais continuam valendo (tecla ex.: `F9`, ou
   número do controle 0-15 e do botão 1-32, como o Windows enxerga o
   joystick). Configure também o modo do botão
   (`segurar`/`alternar`), a IA que você usa como modelo (modo de IA;
   no Ollama, o nome do modelo que você baixou/escolheu e a URL) e a
   voz da resposta.
2. **Ligue tudo** antes da sessão (dois cliques em `../iniciar.pyw`, que
   liga coletor, engenheiro e ligação e abre o painel). Roda em
   segundo plano, sem janela e sem roubar o foco do jogo.
3. **O botão abre a ligação: o microfone abre** e grava a sua pergunta.
   Ao abrir, ele confirma com um **"OK" falado curto** (padrão;
   `ligacao.confirmacao_ok`), com ou sem o bip curto
   (`ligacao.som_confirmacao`) — os dois são configuráveis no painel,
   independentes. O indicador "MICROFONE ABERTO" aparece só no
   painel/log, nenhuma janela nova.
4. **O mesmo botão resolve/encerra a ligação daquela pergunta**: no
   modo `segurar`, solte o botão; no modo `alternar`, aperte de novo.
   O microfone fecha, ele confirma **"OK" antes de processar** (sem
   falar por cima da resposta e sem repetir), a pergunta é transcrita,
   junta com os dados atuais do `engenheiro.json` e com o contexto da
   sessão, a IA faz os cálculos e **responde em voz** (curto, número
   primeiro).
5. **Aquela conversa encerra depois da resposta** e tudo fica salvo em
   `sessoes/<data-hora>/` (conversa, alertas falados, estratégia e
   eventos). Na próxima pergunta/ligação, o contexto é retomado de onde
   parou; o programa continua ligado esperando o próximo aperto.
6. **Alertas automáticos** (bandeira, pit, combustível, dano, gap...) são
   falados sozinhos pela mesma voz, respeitando prioridade e cooldown —
   mas **nunca por cima da ligação**: esperam a conversa acabar.

### Qual IA responde (`ligacao.modo_ia`)

É a IA que você usa como modelo, escolhida no painel
(**Configurações → Modo de IA**, **Modelo Ollama** e **URL Ollama**):

- **`ponte`** — a sua IA/agente externo de sempre: a pergunta vai para
  `ponte/pergunta.txt` (com os dados do engenheiro junto) e o agente
  com acesso à pasta responde em `ponte/resposta.txt`; a resposta é
  falada para você. O modelo é o desse agente (o campo Modelo Ollama
  não se aplica aqui).
- **`ollama`** — modelo local no seu PC via Ollama, sem internet. Usa o
  modelo que você escolher/baixar: escreva o nome dele em
  **Modelo Ollama** (`ligacao.ollama.modelo`, padrão `qwen3:8b`) e a
  URL em **URL Ollama** (`ligacao.ollama.url`, padrão
  `http://127.0.0.1:11434`).
- **`alertas`** — sem conversa: só os alertas automáticos falados.

O modo/modelo ativo aparece no status da ligação no painel e fica em
`ligacao_status.json` (`modo_ia`/`modelo_ia`) e no registro da sessão,
sem nenhum segredo.

### Microfone e voz

- **Ouvir**: transcrição local opcional com faster-whisper. Para ativar,
  instale uma vez: `pip install faster-whisper sounddevice` (este pacote
  não baixa nem instala nada sozinho). Sem isso, a pergunta entra por
  texto em `ponte/pergunta.txt` e a resposta continua falada.
- **Falar / mudar a voz**: por padrão usa a voz **SAPI já instalada no
  Windows**. Para trocar: painel → Configurações → **Listar vozes do
  Windows**, escolha o nome, ajuste velocidade (-10 a 10) e volume
  (0-100). Também dá pelo terminal: `python ligacao.py --listar-vozes`.
  Vozes novas se instalam nas configurações de voz do Windows. Piper
  (voz local gratuita) é opção: informe `voz.piper_executavel` e
  `voz.piper_modelo` no `config.json`.
- **Controle de PS5/volante**: o Windows trata como joystick; se o
  DualSense por Bluetooth não aparecer, use com fio, Steam Input ou
  DS4Windows. Alternativa opcional de leitura de controle: `pygame`
  (`pip install pygame`), não exigida pelo caminho padrão (winmm).

## IA com MCP/HTTP local

A forma universal é o arquivo `engenheiro.json`. Se a sua IA consome
ferramentas via **MCP** ou **HTTP local**, as opções são:

- **MCP de arquivos**: aponte o servidor MCP de filesystem que você já usa
  para esta pasta, em modo somente leitura. A IA lê `engenheiro.json`,
  `eventos.jsonl` e `INSTRUCOES_PARA_IA.md` como recursos/ferramentas.
- **Servidor HTTP local (opcional, não incluído)**: se quiser, um servidinho
  somente leitura em `127.0.0.1` (nunca `0.0.0.0`, nunca exposto à rede)
  servindo o conteúdo de `engenheiro.json` — por exemplo
  `python -m http.server 8765 --bind 127.0.0.1` dentro desta pasta, e a IA
  busca `http://127.0.0.1:8765/engenheiro.json`. Este pacote **não** traz
  servidor próprio de propósito: arquivo local é mais simples e mais seguro.
  Se um dia criar um, mantenha: só GET, só `127.0.0.1`, sem autenticação
  inventada e sem rota que ligue/desligue qualquer coisa.

## Arquivos do pacote

| Arquivo | Para quê |
|---|---|
| `README.md` | este manual do jogador |
| `INSTRUCOES_PARA_IA.md` | manual completo para qualquer IA |
| `AGENTS.md` | resumo das instruções (para IAs que leem AGENTS.md) |
| `config_exemplo.json` | copie para `config.json` e ajuste |
| `coletor_engenheiro.py` | gera `engenheiro.json`, histórico, eventos e alertas |
| `tudo.py` | um clique liga/desliga tudo (chamado pelo `../iniciar.pyw`/`../parar.pyw`) |
| `painel.pyw` | painel visual PitWall LMU (janela que você abre) |
| `vendor/pyLMUSharedMemory/` | cópia local da biblioteca de memória compartilhada (MIT, com licença) |
| `calculos.py` | cálculos puros (gaps, tendência, consumo, estratégia, alertas, eventos, estado do carro) |
| `iniciar_engenheiro.pyw` / `parar_engenheiro.pyw` | liga/desliga sem janela |
| `ligacao.py` | ligação por voz: push-to-talk, ponte/Ollama, voz, contexto |
| `captura_botao.py` | captura do botão da ligação no painel (tecla/controle, 15 s, Esc cancela) |
| `voz_alertas.py` | alertas pré-gravados: voz Noelle/masculina/local, sem misturar bancos |
| `iniciar_ligacao.pyw` / `parar_ligacao.pyw` | liga/desliga a ligação sem janela |
| `engenheiro_exemplo.json` | saída de exemplo, com dados simulados |
| `teste_engenheiro.py` | testes com dados simulados: `python teste_engenheiro.py` |
| `teste_ligacao.py` | testes da ligação: `python teste_ligacao.py` |
| `teste_desligar_voz.py` | desligar confirmado + voz Noelle: `python teste_desligar_voz.py` |
| `teste_voz_botao.py` | escolha de voz (noelle/masculina/local) + captura de botão simulada: `python teste_voz_botao.py` |

Arquivos gerados em uso (não compartilhe no zip): `config.json`,
`engenheiro.json`, `historico.json`, `eventos.jsonl`,
`engenheiro_status.json`, `alertas_estado.json`, `parar.flag`,
`ligacao_status.json`, `ligacao_parar.flag`, `*.lock`, `audios/`
(inclusive `audios/noelle/` e `audios/masculina/`), `ponte/`, `sessoes/`
(o `.gitignore` do pacote já lista todos). O zip compartilhável deste
pacote é o **`pitwall-lmu.zip`** (substitui o antigo `engenheiro-ia.zip`).
A pasta continua se chamando `noelle-lmu`/`engenheiro-ia` por
compatibilidade com os atalhos e caminhos já configurados.

## Exemplo de estratégia (referência, não regra)

Corrida de 35 min, pace 1:50.3, consumo 3,3 L/volta, VE 4%/volta,
fuel ratio 80% (litros ≈ 0,8 × VE%): a volta final é decidida pelo líder,
então são ~20 voltas de corrida; planejando pelo pior caso (uma volta de
margem + formação), ~70 L e ~85% de VE. Troque os números no `config.json`
para a sua pista/carro — o cálculo está explicado em `calculos.py`
(`estrategia_por_duracao`).

## Créditos e licenças

- **Crew Chief** (CrewChiefV4, de Mr Belowski/Jim Britton e
  contribuidores; projeto originalmente em github.com/mrbelowski/CrewChiefV4
  e migrado para o GitLab) — licença **MIT**. Referência de **ideias**
  para os alertas de engenheiro/spotter (carro ao lado, bandeiras, janela
  de pit, combustível, dano, gaps, pneus, tempos, multiclasse, sessão).
  Nenhum código C#, frase
  ou áudio do Crew Chief foi copiado: o código e as frases em português
  deste pacote são próprios.
- **pyLMUSharedMemory** — cópia local em `vendor/pyLMUSharedMemory/`,
  licença **MIT** (Copyright Tony Whitley e Xiang; texto completo em
  `vendor/pyLMUSharedMemory/License.txt`), do ecossistema do projeto
  **TinyPedal**. É a biblioteca que lê a memória compartilhada do jogo
  (somente leitura); incluída para o pacote não depender de nenhuma
  outra pasta nem de instalação.
- O PitWall LMU em si é um pacote pessoal de leitura: não escreve no
  jogo, não abre janela por conta própria e não envia dados para fora.

## Alertas com voz pré-gravada (instantâneos)

Para o alerta não esperar gerar voz, as frases são gravadas **uma vez**
e guardadas em `audios/`; na hora do alerta, o áudio pronto só toca.

**Escolha da voz dos alertas** (painel → Configurações → **Voz dos
alertas pré-gravados**, ou `voz.alertas_voz` no `config.json`):

- **Noelle (feminina)** — `alertas_voz: "noelle"` (padrão): alertas e
  boas-vindas tocam os áudios de `audios/noelle/` (com
  `manifesto.json` válido e os `.wav`/`.mp3` das frases).
- **Masculina** — `alertas_voz: "masculina"`: idem, de
  `audios/masculina/`.
- **Voz do PC (local)** — `alertas_voz: "local"`: força a voz do PC
  (SAPI/Piper), mesmo com as pastas gravadas presentes.

Trocar a escolha troca o banco gravado **inteiro, sem misturar**:
masculina escolhida nunca toca áudio da Noelle (nem frase a frase) e
vice-versa. Frase dinâmica com nome de jogador que não tiver áudio
completo no banco escolhido toca a `dados.frase_sem_nome` genérica
**nessa voz**; só faltando ela é que cai para a voz local
(SAPI/Piper) da frase inteira, nunca misturando vozes no meio nem
tocando a frase fixa omitindo nome/número. Se o banco escolhido não
existir ou estiver vazio, o fallback é declarado: cai para a voz do
PC e o painel/status mostram isso (`ligacao_status.json`:
`voz_alertas: "local"` + `voz_alertas_aviso`) — nunca usa a outra voz
gravada em silêncio. A conversa com a IA (resposta dinâmica) continua
na voz SAPI/Piper configurada, com velocidade padrão 2. Os áudios
gravados (Noelle/masculina) são pessoais e ficam **fora do zip**
compartilhável. A escolha vale na próxima ligação (desligue e ligue a
ligação depois de trocar).

1. Abra o painel, aba **Configurações**, escolha a voz e clique em
   **Gerar áudios dos alertas**. Isso grava as boas-vindas ao ligar e
   todo o catálogo atual — bandeiras (inclusive amarela por setor),
   spotter, pit/boxes abertos e fechados, formação/largada/última
   volta, travamento e pneus, tempo de volta/setor lento, posição,
   chuva forte, dano, combustível, multiclasse — e os trechos
   recorrentes das frases com número/nome, na sua voz.
   (Se pular esse passo, cada áudio é gerado na primeira vez que o
   alerta acontecer e guardado para as próximas.)
2. Frase com número (gap, voltas, litros) é montada com trechos
   pré-gravados: texto + número + unidade, tudo do cache.
3. Trocar a voz ou a velocidade gera os áudios de novo na voz nova;
   o cache antigo é ignorado sozinho.
4. Alerta crítico toca na hora, fura a fila e interrompe fala menos
   importante. Por cima da sua ligação com a IA, só o crítico — e só
   se `voz.alertas_criticos_podem_interromper` estiver ligado.
5. Para desligar e voltar a gerar voz na hora: desmarque
   **Alertas com voz pré-gravada** no painel (ou
   `voz.alertas_pre_gravados: false` no `config.json`). O volume dos
   alertas é o mesmo **Volume da voz** das configurações.

Os áudios ficam só no seu PC (fora do zip): cada piloto gera os seus,
na voz dele.

### Banco externo de vozes (pacote de áudios pronto, ex.: do Google Drive)

Se você tem (ou receber) um pacote com os áudios dos alertas já
gravados — por exemplo um link do Google Drive com todos os alertas —
dá para usar esse banco sem gerar nada. **O programa não acessa o
Drive nem baixa nada**: quem baixa é você, uma vez, fora da corrida.

1. Abra o link que você recebeu, **baixe** o arquivo/pasta e, se vier
   zipado, **extraia** numa pasta local do seu PC (ex.:
   `C:\PitWall\banco-de-vozes`).
2. Aponte essa pasta: painel → **Configurações** → **Banco externo de
   vozes: pasta local** (cole o caminho da pasta que contém os
   áudios) e salve — ou, no `config.json`,
   `"voz": {"banco_externo_pasta": "C:\\PitWall\\banco-de-vozes"}`.
   Vazio/`null` (padrão) = não usar banco externo.
3. Escolha a ordem em **Banco externo na ordem**
   (`voz.banco_externo_prioridade`): `antes` (padrão quando a pasta
   está configurada) = externo, depois a voz escolhida
   (Noelle/masculina), depois voz local; `depois` = voz escolhida,
   externo, local. Sem banco externo configurado, é só a voz
   escolhida + local, sem misturar. A voz local fica sempre por
   último, porque ela gera o que faltar.

Como os áudios são achados na pasta, nesta ordem:

- **`manifesto.json` opcional** dentro da pasta, nos mesmos formatos
  dos bancos gravados (id do alerta ou texto da frase → arquivo):

  ```json
  {
    "frases": {
      "spotter_esquerda": "spotter_esquerda.mp3",
      "bandeira_amarela": "alertas/bandeira_amarela.wav",
      "Carro do seu lado direito. Segura a linha.": "direita.mp3"
    }
  }
  ```

- **arquivo nomeado pelo id do alerta**: `spotter_esquerda.wav`,
  `spotter_esquerda.mp3` etc. (na pasta ou numa subpasta dela — zip
  extraído costuma vir com uma pasta dentro da outra);
- **arquivo nomeado pelo slug da frase** (sem acento/pontuação, com
  hífens ou `_`): `carro-do-seu-lado-esquerdo-segura-a-linha.mp3`.

Formatos aceitos: `.wav`, `.mp3`, `.m4a` e `.wma`. Frase dinâmica com
nome de jogador que não tiver áudio completo no banco externo toca a
frase genérica sem nome **nesse mesmo banco** antes de cair para o
próximo; nunca mistura vozes no meio da frase nem toca a frase fixa
omitindo nome/número. Pasta inexistente ou sem áudio utilizável é
ignorada sozinha: os alertas caem para a voz escolhida/local. O
botão **Gerar áudios dos alertas** com o banco externo na frente só
informa quantos alertas já têm áudio lá — não gera nada.
