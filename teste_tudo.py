"""Testes do ligar/desligar tudo (dados simulados, sem jogo).

Rode: python teste_tudo.py
"""

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import tudo

AGORA = datetime(2026, 12, 20, 11, 0, tzinfo=timezone.utc)


def montar_pastas(base):
    raiz = Path(base) / "noelle-lmu"
    pasta = raiz / "engenheiro-ia"
    (raiz / "dados").mkdir(parents=True)
    pasta.mkdir(parents=True)
    return raiz, pasta


def gravar_status(caminho, dados):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(json.dumps(dados), encoding="utf-8")


class TestTudo(unittest.TestCase):
    def test_ligar_tudo_liga_os_quatro(self):
        with tempfile.TemporaryDirectory() as base:
            raiz, pasta = montar_pastas(base)
            comandos = []
            resultado = tudo.ligar_tudo(
                base=pasta, agora=AGORA,
                executor=lambda cmd, cwd: comandos.append(cmd))
            self.assertEqual(resultado, {"coletor": "ligado",
                                         "engenheiro": "ligado",
                                         "ligacao": "ligado",
                                         "painel": "ligado"})
            scripts = [Path(cmd[1]).name for cmd in comandos]
            self.assertEqual(scripts, ["noelle_lmu.py",
                                       "coletor_engenheiro.py",
                                       "ligacao.py", "painel.pyw"])
            status = (pasta / "status_tudo.txt").read_text(encoding="utf-8")
            self.assertIn("Coletor principal ligado", status)
            self.assertIn("Engenheiro ligado", status)
            self.assertIn("Ligação por voz ligada", status)
            self.assertIn("Painel visual aberto", status)

    def test_nao_duplica_com_heartbeat_fresco(self):
        with tempfile.TemporaryDirectory() as base:
            raiz, pasta = montar_pastas(base)
            fresco = AGORA.isoformat()
            gravar_status(raiz / "dados" / "status.json",
                          {"rodando": True, "atualizado_em": fresco})
            gravar_status(pasta / "engenheiro_status.json",
                          {"estado": "rodando", "heartbeat_em": fresco})
            gravar_status(pasta / "ligacao_status.json",
                          {"estado": "rodando", "heartbeat_em": fresco})
            gravar_status(pasta / "painel_status.json",
                          {"estado": "aberto", "heartbeat_em": fresco})
            comandos = []
            resultado = tudo.ligar_tudo(
                base=pasta, agora=AGORA,
                executor=lambda cmd, cwd: comandos.append(cmd))
            self.assertEqual(set(resultado.values()), {"ja_rodando"})
            self.assertEqual(comandos, [])
            status = (pasta / "status_tudo.txt").read_text(encoding="utf-8")
            self.assertIn("não duplicado", status)

    def test_heartbeat_velho_relanca(self):
        with tempfile.TemporaryDirectory() as base:
            raiz, pasta = montar_pastas(base)
            velho = (AGORA - timedelta(minutes=5)).isoformat()
            gravar_status(raiz / "dados" / "status.json",
                          {"rodando": True, "atualizado_em": velho})
            gravar_status(pasta / "engenheiro_status.json",
                          {"estado": "rodando", "heartbeat_em": velho})
            gravar_status(pasta / "ligacao_status.json",
                          {"estado": "rodando", "heartbeat_em": velho})
            gravar_status(pasta / "painel_status.json",
                          {"estado": "aberto", "heartbeat_em": velho})
            comandos = []
            resultado = tudo.ligar_tudo(
                base=pasta, agora=AGORA,
                executor=lambda cmd, cwd: comandos.append(cmd))
            self.assertEqual(set(resultado.values()), {"ligado"})
            self.assertEqual(len(comandos), 4)

    def test_config_sem_painel(self):
        with tempfile.TemporaryDirectory() as base:
            raiz, pasta = montar_pastas(base)
            gravar_status(pasta / "config.json",
                          {"iniciar": {"abrir_painel": False}})
            comandos = []
            resultado = tudo.ligar_tudo(
                base=pasta, agora=AGORA,
                executor=lambda cmd, cwd: comandos.append(cmd))
            self.assertEqual(resultado["painel"], "desligado")
            scripts = [Path(cmd[1]).name for cmd in comandos]
            self.assertNotIn("painel.pyw", scripts)
            self.assertEqual(len(comandos), 3)

    def test_desligar_tudo_sem_nada_rodando_confirma(self):
        with tempfile.TemporaryDirectory() as base:
            raiz, pasta = montar_pastas(base)
            resultado = tudo.desligar_tudo(
                base=pasta, agora=AGORA, espera_max_s=0.5,
                pid_vivo_fn=lambda pid: False)
            self.assertEqual(set(resultado.values()), {"ja_desligado"})
            # flag é limpa depois de confirmar (não fica para o próximo)
            self.assertFalse((raiz / "dados" / "parar.flag").exists())
            self.assertFalse((pasta / "parar.flag").exists())
            self.assertFalse((pasta / "ligacao_parar.flag").exists())
            status = (pasta / "status_tudo.txt").read_text(encoding="utf-8")
            self.assertIn("já estava desligado", status)
            self.assertIn("Painel continua aberto", status)

    def test_ligar_limpa_flag_antiga(self):
        with tempfile.TemporaryDirectory() as base:
            raiz, pasta = montar_pastas(base)
            for flag in (raiz / "dados" / "parar.flag",
                         pasta / "parar.flag",
                         pasta / "ligacao_parar.flag"):
                flag.write_text("parar\n", encoding="utf-8")
            tudo.ligar_tudo(base=pasta, agora=AGORA,
                            executor=lambda cmd, cwd: None)
            self.assertFalse((raiz / "dados" / "parar.flag").exists())
            self.assertFalse((pasta / "parar.flag").exists())
            self.assertFalse((pasta / "ligacao_parar.flag").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
