"""Desliga SÓ o engenheiro, SEM abrir janela — e confirma.

Cria parar.flag e espera o engenheiro encerrar (status parado ou PID
morto); se ele ignorar a flag, encerra pelo PID que ele registrou.
Resultado em status_tudo.txt. Não mexe no jogo nem nas outras partes.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tudo  # noqa: E402


def main():
    tudo.desligar_parte("engenheiro", origem="parar_engenheiro.pyw")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
