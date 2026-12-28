"""Engenheira LMU — um clique desliga leitor + engenheiro, sem janela.

Cria dados/parar.flag (os dois coletores conferem a flag a cada ciclo
e param limpo, gravando status parado) e espera a confirmação de cada
parte por até ~10 segundos. A flag é apagada no fim para o próximo
iniciar.pyw não nascer parado.

Criado por Noelle para Romario Santos (Sector Flow).
"""

import json
import time
from pathlib import Path

PASTA = Path(__file__).resolve().parent
DADOS = PASTA / "dados"


def _parado(arquivo_status: Path) -> bool:
    try:
        status = json.loads(arquivo_status.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True  # sem status: nada rodando para confirmar
    return status.get("estado") == "parado" or status.get("rodando") is False


def main() -> None:
    DADOS.mkdir(parents=True, exist_ok=True)
    flag = DADOS / "parar.flag"
    flag.write_text("parar\n", encoding="utf-8")
    limite = time.monotonic() + 10
    while time.monotonic() < limite:
        if _parado(DADOS / "status.json") and _parado(
                DADOS / "engenheiro_status.json"):
            break
        time.sleep(0.25)
    flag.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
