# Banco de vozes do Drive — VBCrew_BR-Premium_V8: inventário e mapeamento

Inventário feito em 2026-12-20, com autorização do piloto, sobre
`VBCrew_BR-Premium_V8_202609022129.zip` (126 MB; sha256 do zip baixado:
`127b7af9e30cae42bcd559711df8a16bf1531d9793200e371ac6688829af349f`).
**Nenhum script do pacote foi executado.** Foram extraídos só `.wav` e
`.txt` (16.409 arquivos); `INSTALL.bat` e `copy.ps1` foram apenas lidos
como texto (análise abaixo). O mapeamento gerado é
`docs/banco-vozes-drive-manifesto.json` (formato do banco externo do
PitWall) e o detalhe com alternativas/confiança é
`docs/banco-vozes-drive-mapeamento.json`.

## Resumo

| Item | Contagem |
|---|---|
| Entradas no zip | 19.797 (3.386 pastas) |
| `.wav` | 16.404 (171 MB descompactados; 283,9 min de áudio) |
| `.txt` | 5 |
| Scripts | 1 `.bat` + 1 `.ps1` (não executados, nem extraídos) |
| Duplicados exatos (hash) | **0** — todos os 16.404 `.wav` são distintos |
| `.wav` inválidos | 0 |
| Idioma declarado | `pt-br` (`sound_pack_language.txt`; `speech_recognition_config.txt`: "PT-BR command map") |
| Licença | **nenhuma** no pacote — não redistribuir no zip do PitWall; uso pessoal/local |

Estrutura: é um pacote de sons do Crew Chief —
`Sounds/alt/VBCrew_BR-Premium/` (voz principal `voice/`, `driver_names/`,
`personalisations/`) + `Sounds/voice/spotter_VBCrew_BR-Premium/` (spotter)
+ `Sounds/voice/radio_check_VBCrew_BR-Premium/` (4 testes de rádio).

### Qualidade/formato

- 16.397 `.wav` em **10 kHz, 8 bits, mono** (qualidade baixa, tipo rádio/
  telefone — audível e clara p/ alerta, mas bem abaixo da voz Noelle);
  só 7 arquivos (`voice/numbers/and/`) em 48 kHz/16 bits.
- Duração mediana 0,75 s; média 1,04 s; máx. 12,38 s. Sem clipping
  relevante nas variantes escolhidas (≤0,03%).
- Cada frase tem em geral 3+ variantes numeradas (`1.wav`, `2.wav`…),
  algumas com prefixo/sufixo opcional no nome (`_op_prefix_ok`,
  `_op_suffix_please`: 351 arquivos) e 135 variantes `sweary`
  (palavrão — **excluídas** do mapeamento).
- A variante mapeada foi escolhida por análise de áudio (duração e volume
  próximos da mediana da pasta, sem clipping, pouco silêncio nas bordas,
  penalizando prefixo/sufixo opcional). **As frases não foram ouvidas nem
  transcritas** (sem transcritor local): o mapeamento é pela semântica das
  pastas do CrewChief + idioma `pt-br` declarado. Confira ouvindo os
  alertas principais antes de usar prioridade `antes`.

## Scripts do pacote (só leitura, nada executado)

- **`INSTALL.bat`** (409 bytes): só chama
  `powershell -NoProfile -ExecutionPolicy Bypass -File copy.ps1` da mesma
  pasta e mostra erro/`pause` se falhar. Não faz mais nada.
- **`copy.ps1`** (3.637 bytes): copia recursivamente `Sounds\*` para
  `%LOCALAPPDATA%\CrewChiefV4\Sounds\` e os `*.txt` da raiz do pacote
  (`sounds_config.txt`, `speech_recognition_config.txt`) para
  `%LOCALAPPDATA%\CrewChiefV4\`, usando o Shell do Windows
  (`Shell.Application.CopyHere`) com flags 16+512 (sem confirmação —
  **sobrescreve arquivos existentes em silêncio**). Cria as pastas de
  destino se faltarem e espera conferindo tamanho dos arquivos.
- **Não** acessa rede, **não** mexe em registro, **não** apaga nada, **não**
  pede administrador e **não** executa outro programa além do PowerShell
  acima. Ou seja: pela leitura, é só um instalador de cópia p/ a pasta do
  Crew Chief — condiz com o piloto já ter testado sem problema.
- Ressalvas mesmo assim: `ExecutionPolicy Bypass` + sobrescrita silenciosa
  (pode trocar `sounds_config.txt`/`speech_recognition_config.txt` que já
  existam no CrewChiefV4) e o laço de espera não tem limite (se a cópia
  falhar no meio, ele espera para sempre). **Para o PitWall os scripts são
  desnecessários**: ele só lê áudios de uma pasta local; não rode o
  instalador só para usar o banco externo.

## Categorias do pacote

### `voice/` — 9.098 `.wav`, 32 categorias

| Categoria | Frases (subpastas) | `.wav` | Serve p/ PitWall? |
|---|---:|---:|---|
| numbers | 1.076 | 1.223 | **Sim** — inteiros 0–99 e decimais `X,Y` (mapeados) |
| codriver | 441 | 1.836 | Não — notas de rally (curva esquerda/direita…) |
| corners | 600 | 960 | Não — nomes de curvas de outros circuitos |
| tyre_monitor | 182 | 583 | **Sim** — frio/quente/desgaste/travamento/freio |
| flags | 118 | 529 | **Sim** — amarela/azul/FCY/boxes; sem vermelha |
| mandatory_pit_stops | 112 | 516 | **Sim** — box agora, limitador, janela |
| penalties | 71 | 455 | **Sim** — penalidade, limite de pista |
| lap_times | 92 | 300 | Parcial — melhor volta; resto é trecho de ritmo |
| multiclass | 67 | 292 | **Sim** — carro rápido atrás/lento à frente, classes |
| position | 80 | 282 | Parcial — P1–P56 e largada; sem frase de ganho/perda pronta |
| frozen_order | 48 | 217 | Parcial — safety car/FCY (regras EU/USA; mapeado EU) |
| timings | 27 | 218 | **Sim** — gap à frente/atrás (trechos) |
| damage_reporting | 37 | 197 | Parcial — dano específico (aero/suspensão/…), sem genérico |
| fuel | 42 | 179 | **Sim** — combustível crítico/baixo, litros |
| lap_counter | 32 | 177 | **Sim** — largada, última volta, formação |
| strategy | 20 | 124 | Não direto — trechos de estratégia do CrewChief |
| watched_opponents | 25 | 125 | Não direto — rival/companheiro vigiado |
| battery | 36 | 119 | **Sim** — energia virtual crítica/baixa, % |
| opponents | 28 | 115 | Parcial — carro saindo dos boxes (mapeado) |
| conditions | 30 | 105 | Parcial — chuva forte; resto é trecho de previsão |
| acknowledge | 23 | 96 | Não — confirmações de comando de voz |
| push_now | 11 | 85 | Não direto |
| pearls_of_wisdom | 3 | 69 | Não — frases motivacionais |
| race_time | 18 | 63 | **Sim** — última volta/minutos restantes |
| engine_monitor | 9 | 43 | **Sim** — motor quente |
| driver_swaps | 7 | 35 | Não — troca de piloto |
| rants | 1 | 30 | Não — reclamações (inclui palavrão) |
| incidents | 7 | 21 | Não — trechos de contagem de incidentes |
| licence | 6 | 18 | Não — classes de licença iRacing |
| pace_notes | 4 | 17 | Não |
| overtaking_aids | 14 | 56 | Não — DRS/Push-to-Pass |
| alarm_clock | 4 | 13 | Não |

### Spotter — 124 `.wav` (`Sounds/voice/spotter_VBCrew_BR-Premium/`)

`car_left` (8), `car_right` (8), `in_the_middle` (5), `clear_all_round`
(3), `clear`/`clear_left`/`clear_right`/`clear_inside`/`clear_outside`,
`hold_your_line` (11), `still_there` (12), `three_wide_*`. Mapeados:
esquerda/direita/dois lados/livre. **Não mapeados**: `car_inside`/
`car_outside` (dentro/fora depende do sentido da pista — afirmar o lado
errado é pior que não falar) e `three_wide_*` (PitWall não tem esse
alerta).

### `driver_names/` — 6.968 nomes

Um `.wav` por nome/sobrenome (ex.: `Senna.wav`, `Verstappen.wav`,
`Hamilton.wav`, `Romário.wav`, `Santos.wav`; 89 com espaço, 96 com acento;
sem colisão de caixa) + `guessed_names.txt` (704 apelidos→nome, ex.
`otavio:otávio`). **Limite atual do PitWall**: a frase dinâmica traz o nome
embutido no texto ("Você colou em Fulano: 2,5 segundos.") e o banco externo
só casa frase inteira ou trechos separados por número — não há montagem
"trecho + nome + trecho". Então os nomes **ainda não são utilizáveis** sem
mudança de código; hoje vale a frase genérica sem nome na voz configurada.
Fica registrado como o maior potencial do pacote se um dia o PitWall
montar frases com nome.

### `personalisations/` — 210 `.wav`

7 nomes (Bortoleto, Bruno Costa, Everton, Fabiano, Senna, Valdson,
Verstappen) × 30 frases de prefixo/sufixo (`come_on`, `well_done`,
`bad_luck`, `oh_dear` incl. `sweary`). Personalização de outros pilotos:
**não usar** (não é o nome do piloto e mistura contexto).

### Documentos `.txt` (5)

`sound_pack_language.txt` (`pt-br`), `sounds_config.txt` (×2, idênticos —
regras de leitura de números, texto em inglês), `speech_recognition_config.txt`
(1.525 linhas, mapa de comandos de voz PT-BR do CrewChief 4.19.4.3 — útil
só p/ CrewChief, não p/ PitWall) e `driver_names/guessed_names.txt`.
Nenhum arquivo de licença/autor.

## Mapeamento p/ o PitWall (banco externo opcional)

Cobertura: **39 das 45 frases fixas** (26 confiança alta, 13 média),
3 frases dinâmicas exatas (amarela setor 1/2/3), 17 trechos recorrentes e
699 números (inteiros 0–99 + 599 decimais de uma casa `0,0`–`99,9` que
existem no pacote). Validado com o código real (`BancoExterno`, tocador
falso): catálogo 39/45 e frases de gap/multiclasse/amarela-setor montam
com os arquivos certos; frase sem correspondência cai p/ Noelle/local,
como previsto.

### Frases fixas mapeadas

| Alerta PitWall | Confiança | Arquivo no pacote | Duração | Obs. |
|---|---|---|---:|---|
| `spotter_esquerda` | alta | `Sounds/voice/spotter_VBCrew_BR-Premium/car_left/4.wav` | 0.71 s | carro à esquerda |
| `spotter_direita` | alta | `Sounds/voice/spotter_VBCrew_BR-Premium/car_right/5.wav` | 0.75 s | carro à direita |
| `spotter_dois_lados` | alta | `Sounds/voice/spotter_VBCrew_BR-Premium/in_the_middle/5.wav` | 1.19 s | no meio / dois lados |
| `spotter_livre` | alta | `Sounds/voice/spotter_VBCrew_BR-Premium/clear_all_round/2.wav` | 1.02 s | livre dos dois lados |
| `bandeira_amarela_setor` | média | `Sounds/alt/VBCrew_BR-Premium/voice/flags/local_yellow_ahead/2.wav` | 1.38 s | amarela local à frente; setor falado vai nas frases exatas abaixo |
| `bandeira_amarela` | alta | `Sounds/alt/VBCrew_BR-Premium/voice/flags/yellow_flag/7.wav` | 0.87 s |  |
| `bandeira_azul` | alta | `Sounds/alt/VBCrew_BR-Premium/voice/flags/blue_flag/2.wav` | 0.71 s |  |
| `bandeira_verde` | média | `Sounds/alt/VBCrew_BR-Premium/voice/flags/fc_yellow_green_flag/1.wav` | 1.6 s | verde após FCY; não há verde genérica |
| `safety_car` | média | `Sounds/alt/VBCrew_BR-Premium/voice/frozen_order/safetycar_out_eu/4.wav` | 1.33 s | safety car na pista (regra EU) |
| `safety_car_fim` | média | `Sounds/alt/VBCrew_BR-Premium/voice/flags/fc_yellow_prepare_for_green_eu/2.wav` | 1.84 s | prepara p/ verde (EU) |
| `fcy` | alta | `Sounds/alt/VBCrew_BR-Premium/voice/flags/fc_yellow_start_eu/3.wav` | 1.94 s | início FCY (EU) |
| `fcy_fim` | alta | `Sounds/alt/VBCrew_BR-Premium/voice/flags/fc_yellow_green_flag/1.wav` | 1.6 s | verde após FCY |
| `pit_agora` | alta | `Sounds/alt/VBCrew_BR-Premium/voice/mandatory_pit_stops/box_now/4.wav` | 1.08 s | box agora |
| `pit_proxima_volta` | média | `Sounds/alt/VBCrew_BR-Premium/voice/mandatory_pit_stops/pit_this_lap/1_rq_suffix_please.wav` | 1.95 s | pit nesta volta (aprox. da próxima) |
| `pit_entrada` | alta | `Sounds/alt/VBCrew_BR-Premium/voice/mandatory_pit_stops/engage_limiter/2_op_suffix_please.wav` | 0.91 s | aciona limitador |
| `pit_saida` | alta | `Sounds/alt/VBCrew_BR-Premium/voice/mandatory_pit_stops/disengage_limiter/5.wav` | 1.19 s | desliga limitador |
| `pit_aberto` | alta | `Sounds/alt/VBCrew_BR-Premium/voice/flags/fc_yellow_pits_open_eu/1.wav` | 2.6 s | boxes abertos no FCY (EU) |
| `pit_fechado` | alta | `Sounds/alt/VBCrew_BR-Premium/voice/flags/fc_yellow_pits_closed_eu/1.wav` | 2.27 s | boxes fechados no FCY (EU) |
| `volta_formacao` | média | `Sounds/alt/VBCrew_BR-Premium/voice/lap_counter/form_up_behind/3.wav` | 0.95 s | alinha atrás (formação) |
| `largada` | alta | `Sounds/alt/VBCrew_BR-Premium/voice/lap_counter/green_green_green/6.wav` | 0.55 s | verde, verde, verde |
| `ultima_volta_corrida` | alta | `Sounds/alt/VBCrew_BR-Premium/voice/race_time/this_is_the_last_lap/1.wav` | 0.77 s |  |
| `combustivel_critico` | alta | `Sounds/alt/VBCrew_BR-Premium/voice/fuel/about_to_run_out/1.wav` | 1.4 s | prestes a acabar |
| `energia_critica` | alta | `Sounds/alt/VBCrew_BR-Premium/voice/battery/critical_battery/1.wav` | 1.48 s | bateria/energia crítica |
| `combustivel_baixo` | média | `Sounds/alt/VBCrew_BR-Premium/voice/fuel/we_will_need_to_pit_for_fuel/1_op_prefix_ok.wav` | 1.6 s | vai precisar parar p/ combustível |
| `energia_baixa` | alta | `Sounds/alt/VBCrew_BR-Premium/voice/battery/low_battery/2.wav` | 1.48 s |  |
| `dano_critico` | média | `Sounds/alt/VBCrew_BR-Premium/voice/mandatory_pit_stops/car_has_too_much_damage/3.wav` | 2.95 s | dano demais no carro |
| `pneu_critico` | média | `Sounds/alt/VBCrew_BR-Premium/voice/tyre_monitor/knackered_all_round/3.wav` | 1.99 s | pneus acabados (todos) |
| `freio_quente` | alta | `Sounds/alt/VBCrew_BR-Premium/voice/tyre_monitor/cooking_brakes_all_round/2.wav` | 1.41 s | freios cozinhando |
| `motor_quente` | média | `Sounds/alt/VBCrew_BR-Premium/voice/engine_monitor/hot_oil_and_water/2.wav` | 2.76 s | óleo e água quentes |
| `travamento_pneu` | média | `Sounds/alt/VBCrew_BR-Premium/voice/tyre_monitor/locking_fronts_lap_warning/2.wav` | 1.98 s | travamento dianteiro (genérica aprox.) |
| `pneu_frio` | alta | `Sounds/alt/VBCrew_BR-Premium/voice/tyre_monitor/cold_tyres_all_round/1.wav` | 1.66 s |  |
| `pneu_quente` | alta | `Sounds/alt/VBCrew_BR-Premium/voice/tyre_monitor/cooking_tyres_all_round/3.wav` | 2.87 s |  |
| `desgaste_pneu` | alta | `Sounds/alt/VBCrew_BR-Premium/voice/tyre_monitor/worn_all_round/1.wav` | 2.02 s | desgastados (todos) |
| `penalidade_nova` | alta | `Sounds/alt/VBCrew_BR-Premium/voice/penalties/you_have_a_penalty/1.wav` | 1.08 s |  |
| `chuva_forte` | média | `Sounds/alt/VBCrew_BR-Premium/voice/conditions/heavy_rain_increasing/2_op_prefix_ok.wav` | 2.89 s | chuva forte aumentando |
| `melhor_volta` | alta | `Sounds/alt/VBCrew_BR-Premium/voice/lap_times/personal_best/3.wav` | 2.18 s | melhor volta pessoal |
| `limite_pista` | alta | `Sounds/alt/VBCrew_BR-Premium/voice/penalties/cut_track_in_race/5.wav` | 1.92 s | corte/limite em corrida |
| `limites_pista_esgotados` | média | `Sounds/alt/VBCrew_BR-Premium/voice/penalties/one_more_off_track_before_kick/8.wav` | 2.81 s | mais um fora e penalidade |
| `carro_saindo_pits` | alta | `Sounds/alt/VBCrew_BR-Premium/voice/opponents/car_exiting_pits_be_careful/1.wav` | 2.04 s | carro saindo dos boxes, cuidado |

### Sem correspondência (continua Noelle/local)

- `boas_vindas` — sem frase equivalente no pacote.
- `bandeira_vermelha` — não há bandeira vermelha no pacote.
- `dano_alto` — só dano específico/leve; sem genérica.
- `incidente_novo` — `incidents/` são trechos de contagem.
- `clima_mudou` — só mudanças específicas.
- `chuva_chegando` — `we_expect_rain_in_the_next` é trecho incompleto.

### Trechos mapeados

| Trecho PitWall | Arquivo | Duração |
|---|---|---:|
| `Gap pra frente,` | `Sounds/alt/VBCrew_BR-Premium/voice/timings/gap_in_front_is_now/1.wav` | 1.82 s |
| `Gap pra trás,` | `Sounds/alt/VBCrew_BR-Premium/voice/timings/gap_behind_is_now/1.wav` | 1.38 s |
| `segundos.` | `Sounds/alt/VBCrew_BR-Premium/voice/numbers/seconds/1.wav` | 0.71 s |
| `segundo.` | `Sounds/alt/VBCrew_BR-Premium/voice/numbers/second/1.wav` | 0.53 s |
| `voltas.` | `Sounds/alt/VBCrew_BR-Premium/voice/battery/laps/3.wav` | 0.6 s |
| `litros.` | `Sounds/alt/VBCrew_BR-Premium/voice/fuel/litres/1.wav` | 0.33 s |
| `litro.` | `Sounds/alt/VBCrew_BR-Premium/voice/fuel/litre/1.wav` | 0.41 s |
| `por cento.` | `Sounds/alt/VBCrew_BR-Premium/voice/battery/percent/2.wav` | 0.57 s |
| `minuto,` | `Sounds/alt/VBCrew_BR-Premium/voice/numbers/minute/1.wav` | 0.45 s |
| `minutos,` | `Sounds/alt/VBCrew_BR-Premium/voice/numbers/minutes/3.wav` | 0.71 s |
| `Classe rápida chegando atrás,` | `Sounds/alt/VBCrew_BR-Premium/voice/multiclass/faster_car_behind/5.wav` | 2.02 s |
| `Carro lento à frente,` | `Sounds/alt/VBCrew_BR-Premium/voice/multiclass/slower_car_ahead/4.wav` | 2.04 s |
| `LMP2` | `Sounds/alt/VBCrew_BR-Premium/voice/multiclass/lmp2/4.wav` | 1.06 s |
| `GT3` | `Sounds/alt/VBCrew_BR-Premium/voice/multiclass/gt3/27.wav` | 0.76 s |
| `LMGT3` | `Sounds/alt/VBCrew_BR-Premium/voice/multiclass/gt3/27.wav` | 0.76 s |
| `Hypercar` | `Sounds/alt/VBCrew_BR-Premium/voice/multiclass/lmdh/1.wav` | 0.95 s |
| `graus.` | `Sounds/alt/VBCrew_BR-Premium/voice/conditions/celsius/4.wav` | 0.82 s |

Números: chave `"3"` → `voice/numbers/3/…`, chave `"3,5"` →
`voice/numbers/3point5/3point5.wav` etc. (ver manifesto). Decimais com
duas casas (ex.: `1,50`) e inteiros >99 não estão mapeados — a frase
inteira cai p/ Noelle/local, sem misturar vozes.

## Como usar (opcional; padrão continua Noelle)

1. Extraia o zip numa pasta local (sem rodar `INSTALL.bat`/`copy.ps1`).
2. Copie `docs/banco-vozes-drive-manifesto.json` para a **raiz da pasta
   extraída** (a que contém `Sounds/`) com o nome **`manifesto.json`**.
   Os caminhos do manifesto são relativos a essa raiz.
3. No painel do PitWall (Configurações > Banco externo de vozes) ou no
   `config.json`, aponte `voz.banco_externo_pasta` para essa raiz.
4. Comece com `voz.banco_externo_prioridade: "depois"` (Noelle primeiro,
   externo só no que faltar) e confira ouvindo; só use `"antes"` se
   preferir essa voz nos alertas mapeados. Sem pasta configurada
   (`null`, padrão atual), nada muda: **Noelle continua a voz padrão** e a
   voz local/masculina continua fallback — este inventário não alterou
   nenhuma configuração.
5. Não redistribua os áudios nem o manifesto com áudios no zip
   compartilhável do PitWall (sem licença clara). O manifesto sozinho
   (só caminhos) pode ir na documentação.

## Não utilizável / não recomendado

- `INSTALL.bat`, `copy.ps1` — desnecessários p/ PitWall (ver análise).
- `codriver/` (1.836), `corners/` (960), `pace_notes/`, `licence/`,
  `alarm_clock/`, `acknowledge/`, `rants/`, `pearls_of_wisdom/`,
  `overtaking_aids/`, `driver_swaps/` — sem alerta correspondente no LMU.
- `personalisations/` — nomes de outros pilotos; variantes `sweary`.
- `driver_names/` — ainda não montável pelo PitWall (ver limite acima).
- Variantes `_usa` de FCY/safety car — regra americana; mapeadas as `_eu`.
- Qualidade 10 kHz/8 bits: não substitui a voz Noelle como padrão; é
  alternativa de rádio p/ quem preferir essa voz.
