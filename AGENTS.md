# AGENTS.md — PitWall LMU (engenheiro de corrida, Le Mans Ultimate)

Resumo para IAs que leem `AGENTS.md`. O manual completo é
**`INSTRUCOES_PARA_IA.md`** — leia ele antes de atuar; em caso de dúvida,
ele manda. O manual do jogador é o `README.md`.

- **Leia primeiro `engenheiro.json`** (releia a cada pergunta), depois
  `../dados/resumo.json` se precisar do bruto, e `eventos.jsonl` para o
  histórico de eventos. `config.json` traz piloto, jogador marcado,
  alertas, estratégia e voz.
- **Confira `coletado_em`/`idade_s`** antes de responder; dados velhos
  (>~30 s) ou `jogo_acessivel: false` devem ser avisados, com o motivo.
- **Não invente dado ausente**: `null`, `nao_disponivel` e `motivo`
  significam que a fonte não expõe (dano, penalidades, bandeiras etc.).
- **Nome do piloto**: `piloto.nome_capturado` é o player no jogo,
  capturado automaticamente da sessão (standings/memória via
  `resumo.json`); `piloto.nome_exibicao` é como chamá-lo (apelido
  opcional `piloto.apelido` do config/painel tem prioridade,
  `piloto.origem` diz de onde veio). Chame pelo nome só de vez em
  quando (boas-vindas/largada/última volta/melhor volta/pit urgente já
  fazem isso); sem nome (`null`), fale sem nome e nunca invente um.
  Frase com nome na voz gravada: trechos da mesma voz ou a
  `frase_sem_nome` genérica nessa voz, sem misturar vozes.
- **Fale como engenheiro profissional**: português, curto, número primeiro.
  Dirigindo, só quando chamado pelo nome; fale a `proxima_fala` do
  `engenheiro.json` quando vier preenchida (já passou por prioridade e
  cooldown; só crítico interrompe por padrão) e nada quando for `null`.
  `spotter` (carro ao lado) só com posição relativa real; sem esse
  dado é `nao_disponivel`: nunca afirme um lado. Alertas cobrem também
  amarela com setor falado, travamento/pneu frio/quente/desgaste,
  tempo de volta e setor lento, posição ganha/perdida, carro colado,
  multiclasse pelo nome da classe, boxes abertos/fechados, volta de
  formação/largada/última volta e chuva forte e limites de pista (pontos usados/restantes antes da penalidade) — posição e gaps sempre dentro da categoria do piloto, nunca lista geral; sempre só com dado que
  a fonte expõe (`null`/`nao_disponivel` = não invente). Frase dinâmica
  com nome de jogador traz `dados.frase_sem_nome` (genérica) no
  alerta/`proxima_fala`: na voz gravada, sem a frase completa toca a
  genérica; nunca a fixa do id omitindo nome/número. Grupos desligados
  em `alertas_voz.grupos` (spotter, bandeiras, pit,
  combustivel_energia, danos_condicao, pneus, tempos_ritmo,
  gap_posicao, penalidades, clima, marcado, multiclasse, sessao, limites_pista) não
  geram alerta; grupo ausente em config antigo vale ligado.
- **Ligação por voz (push-to-talk)**: o botão escolhido (tecla/volante/
  PS5) resolve a ligação daquela pergunta — `segurar`: apertou abre o
  microfone, soltou fecha/envia; `alternar`: aperta abre, aperta de
  novo fecha/envia e encerra aquela conversa salvando o contexto. Ao
  abrir e ao enviar/encerrar, o programa confirma com um "OK" falado
  curto (`ligacao.confirmacao_ok`, padrão ligado; bip de
  `ligacao.som_confirmacao` independente), antes da resposta e sem
  repetir — não repita esse OK. A IA/modelo é a que o piloto usa
  (painel: Modo de IA, Modelo Ollama, URL Ollama): `ponte` = agente
  externo dele, pergunta em `ponte/pergunta.txt` com dados+contexto,
  responda em `ponte/resposta.txt` só o texto falado (português, curto,
  uma ideia por frase, número claro); `ollama` = modelo local que ele
  escolheu/baixou (`ligacao.ollama.modelo`, padrão `qwen3:8b`).
  Modo/modelo ativo em `ligacao_status.json` (`modo_ia`/`modelo_ia`),
  sem segredo. O programa fala na voz configurada e salva o contexto em
  `sessoes/<data-hora>/`, retomado na próxima pergunta/ligação. Alertas
  automáticos (`proxima_fala`) nunca falam por cima da conversa.
  Protocolo completo em `INSTRUCOES_PARA_IA.md`.
- **Um clique liga tudo**: `../iniciar.pyw` liga coletor + engenheiro +
  ligação por voz em segundo plano e abre o **painel PitWall LMU**
  (`painel.pyw`, abas Status e Configurações) antes da sessão (ideal:
  segundo monitor); `../parar.pyw` (ou Desligar no painel) desliga
  tudo salvando o contexto e confirmando cada parte em
  `status_tudo.txt` — bolinha verde só com heartbeat fresco dentro de
  `valido_ate`. Alertas/boas-vindas usam a voz escolhida em
  `voz.alertas_voz` (painel: Noelle (feminina)=`audios/noelle/`,
  padrão; Masculina=`audios/masculina/`; Voz do PC=`local`), fora do
  zip; trocar troca o banco inteiro sem misturar, banco escolhido
  ausente cai p/ local com aviso declarado (nunca a outra voz).
  Botão da ligação: painel → **Escolher botão da ligação** captura
  tecla/botão de volante/controle/PS5 em até 15 s (Esc/cancelar
  desiste) e salva sozinho em `ligacao.botao`; campos manuais valem. Banco
  externo de vozes opcional: `voz.banco_externo_pasta` aponta uma
  pasta local já baixada/extraída pelo piloto (ex.: pacote vindo do
  Google Drive — o programa não acessa link nem baixa nada; nunca
  invente um link) e `voz.banco_externo_prioridade` põe ele na ordem
  (`antes`, padrão com pasta configurada: externo, voz escolhida,
  local; `depois`: voz escolhida, externo, local). Áudios achados por
  `manifesto.json` opcional (formatos dos bancos gravados), arquivo pelo
  id do alerta (`spotter_esquerda.wav`/`.mp3`) ou pelo slug da frase;
  frase dinâmica sem áudio completo toca a `frase_sem_nome` nesse
  mesmo banco antes do próximo, sem misturar vozes; pasta
  inexistente/vazia cai para voz escolhida/local. Configura no painel
  (Configurações) ou no `config.json`.
  Nunca clique em iniciar durante a corrida (o painel abriria na frente
  do jogo), nunca abra o painel por ele; fechar o painel não desliga
  nada. Registro do que ligou em `status_tudo.txt`.
- **Vendor local**: `vendor/pyLMUSharedMemory/` (MIT, TinyPedal) é a
  cópia da biblioteca de memória compartilhada; o pacote não depende da
  pasta do SectorFlow. Alertas inspirados nas ideias do Crew Chief
  (MIT), sem código/frases/áudios copiados.
- **Estratégia**: volta final pelo líder, planejamento pelo pior caso,
  combustível/VE com reserva e formação — contas em `calculos.py`,
  números do piloto no `config.json` (exemplos não são regra).
- **Nunca** abra janela/roube foco do PC do piloto, **nunca** ligue coletor
  ou engenheiro sem permissão, **nunca** escreva no jogo (só leitura),
  **nunca** envie os dados locais para fora sem o piloto pedir.
