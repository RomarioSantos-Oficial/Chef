"""Liga SÓ o engenheiro, SEM abrir janela e sem roubar o foco.

Passa por tudo.ligar_parte: anti-duplicação por heartbeat/trava e,
se houver desligamento em andamento, espera ele confirmar antes de
religar. Teto de 6 horas, sem autostart. Desligar: parar_engenheiro.pyw.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tudo  # noqa: E402


def main():
    tudo.ligar_parte("engenheiro", origem="iniciar_engenheiro.pyw")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
