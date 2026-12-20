"""Liga SÓ a ligação por voz, SEM janela e sem roubar foco.

Passa por tudo.ligar_parte: anti-duplicação por heartbeat/trava (não
repete as boas-vindas se já estiver ligada) e espera um desligamento
em andamento confirmar antes de religar. Teto de 6 horas, sem
autostart. Desligar: parar_ligacao.pyw (contexto salvo).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tudo  # noqa: E402


def main():
    tudo.ligar_parte("ligacao", origem="iniciar_ligacao.pyw")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
