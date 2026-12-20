"""Desliga SÓ a ligação por voz, SEM abrir janela — e confirma.

Cria ligacao_parar.flag e espera a ligação salvar o contexto da
sessão em sessoes/<data-hora>/ e encerrar; se ela ignorar a flag
(fala/espera longa), interrompe e encerra pelo PID registrado.
Resultado em status_tudo.txt.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tudo  # noqa: E402


def main():
    tudo.desligar_parte("ligacao", origem="parar_ligacao.pyw")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
