"""PitWall LMU — um clique desliga TUDO, sem abrir janela, e confirma.

Dois cliques: desliga ligação por voz (que salva o contexto da
sessão), engenheiro e coletor principal. Cria as flags de parada e
ESPERA cada parte confirmar o encerramento (status parado ou PID
morto); quem ignorar a flag por alguns segundos é encerrado pelo
PID que ele mesmo registrou. O painel não é fechado à força; feche
a janela quando quiser (fechar não desliga nada). O resultado de
cada parte fica em engenheiro-ia/status_tudo.txt.
"""

import sys
from pathlib import Path

PASTA = Path(__file__).resolve().parent
sys.path.insert(0, str(PASTA / "engenheiro-ia"))

import tudo  # noqa: E402


def main() -> None:
    tudo.desligar_tudo(origem="parar.pyw")


if __name__ == "__main__":
    main()
