# Engenheira de Corrida LMU — skill + leitor de telemetria para IA

Pacote público criado por **Noelle** para **Romario Santos**
(Sector Flow): uma skill passo a passo para qualquer IA atuar como
engenheira de corrida no **Le Mans Ultimate**, junto dos arquivos que
leem os dados do jogo — API local na **porta 6397** (somente leitura)
e memória compartilhada (pneus, pedais, velocidade, marcha, tempos,
chuva, bandeira amarela, estratégia e alertas).

## Como usar

1. Baixe esta pasta inteira para o PC do jogo (não separe os
   arquivos). Requer Windows, Python 3.10+ e o LMU no mesmo PC.
2. No jogo: `Settings > Gameplay > Enable Plugins` = **ON**.
3. Coloque **`SKILL-ENGENHEIRA-LMU.md`** na sua IA (skill, instrução
   de sistema, arquivo de projeto ou contexto) — é o manual completo
   dela, passo a passo.
4. (Opcional) Copie `config_exemplo.json` para `config.json` e ajuste
   apelido, jogador marcado, alertas, estratégia e o nome para
   chamar a IA por voz.
5. **Antes de entrar no jogo**, dois cliques em **`iniciar.pyw`**:
   sobe o leitor e o engenheiro em segundo plano, sem janela. A IA lê
   `dados/engenheiro.json` e `dados/resumo.json` durante a sessão.
6. Ao terminar, dois cliques em **`parar.pyw`**.

Sem autostart, sem janela na frente do jogo, somente leitura: nenhum
comando é enviado ao LMU.

## Arquivos

- `SKILL-ENGENHEIRA-LMU.md` — a skill (método completo para a IA)
- `leitor_lmu.py` — API local 6397 + memória compartilhada →
  `dados/resumo.json`
- `coletor_engenheiro.py` + `calculos.py` — gaps, tendência,
  estratégia e alertas → `dados/engenheiro.json`
- `iniciar.pyw` / `parar.pyw` — liga/desliga sem janela
- `config_exemplo.json` / `engenheiro_exemplo.json` — exemplos
- `vendor/pyLMUSharedMemory/` — biblioteca de memória compartilhada
  (MIT, licença no `License.txt` dela)

Licença de uso: livre para uso pessoal e compartilhamento com crédito
a Romario Santos / Sector Flow e à Noelle.
