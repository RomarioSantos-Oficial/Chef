"""PitWall LMU — um clique liga TUDO.

Dois cliques neste arquivo, ANTES da sessão, e ele liga de uma vez:
coletor principal + engenheiro + ligação por voz, todos em segundo
plano sem janela e sem roubar o foco, e abre o painel visual (janela
que você pediu ao clicar; para não abrir, ponha
``"iniciar": {"abrir_painel": false}`` no engenheiro-ia/config.json).

NÃO clique durante a corrida: o painel abriria na frente do jogo.
Clicar de novo não duplica nada (heartbeat + trava de cada parte).
Sem autostart com o Windows. Para desligar tudo: parar.pyw.
O que ligou fica registrado em engenheiro-ia/status_tudo.txt.
"""

import sys
from pathlib import Path

PASTA = Path(__file__).resolve().parent
sys.path.insert(0, str(PASTA / "engenheiro-ia"))

import tudo  # noqa: E402


def main() -> None:
    tudo.ligar_tudo(origem="iniciar.pyw")


if __name__ == "__main__":
    main()
