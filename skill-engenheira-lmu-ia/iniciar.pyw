"""Engenheira LMU — um clique liga leitor + engenheiro, sem janela.

Dois cliques neste arquivo, ANTES de entrar no jogo/sessão: sobe em
segundo plano (pythonw, sem janela e sem roubar foco)
  1. leitor_lmu.py --continuo        (API local 6397 + memória)
  2. coletor_engenheiro.py --continuo (gera dados/engenheiro.json)
Clicar de novo não duplica (heartbeat de cada parte). Sem autostart
com o Windows. Para desligar: parar.pyw.

Criado por Noelle para Romario Santos (Sector Flow).
"""

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

PASTA = Path(__file__).resolve().parent
DADOS = PASTA / "dados"


def _rodando(arquivo_status: Path) -> bool:
    try:
        status = json.loads(arquivo_status.read_text(encoding="utf-8"))
        atualizado = datetime.fromisoformat(
            status.get("atualizado_em") or status.get("heartbeat_em"))
    except (OSError, ValueError, TypeError):
        return False
    idade = (datetime.now().astimezone() - atualizado).total_seconds()
    vivo = status.get("rodando") is True or status.get("estado") == "rodando"
    return vivo and idade < 15


def _subir(script: str, *args: str) -> None:
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    executavel = str(pythonw) if pythonw.exists() else sys.executable
    subprocess.Popen(
        [executavel, str(PASTA / script), *args],
        cwd=str(PASTA),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def main() -> None:
    DADOS.mkdir(parents=True, exist_ok=True)
    # Limpa a flag de parada de um desligamento anterior.
    (DADOS / "parar.flag").unlink(missing_ok=True)
    if not _rodando(DADOS / "status.json"):
        _subir("leitor_lmu.py", "--continuo", "--intervalo", "1",
               "--duracao-maxima", "21600", "--silencioso")
    if not _rodando(DADOS / "engenheiro_status.json"):
        _subir("coletor_engenheiro.py", "--continuo", "--intervalo", "2")


if __name__ == "__main__":
    main()
