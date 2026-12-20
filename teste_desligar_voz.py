"""Testes do desligar confirmado + voz Noelle pré-gravada.

Simula os processos com threads/status falsos (sem jogo, sem Windows):
quem obedece à flag, quem ignora (encerrado pelo PID registrado),
quem já estava desligado, falha mantendo a flag, trava duplicada,
bolinha que apaga na hora e seleção da voz Noelle/fallback.

Rode: python teste_desligar_voz.py
"""

import json
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ligacao
import tudo
import voz_alertas

AGORA = datetime.now(timezone.utc)


def montar(base):
    raiz = Path(base) / "noelle-lmu"
    pasta = raiz / "engenheiro-ia"
    (raiz / "dados").mkdir(parents=True)
    pasta.mkdir(parents=True)
    return raiz, pasta


def gravar(caminho, dados):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(json.dumps(dados), encoding="utf-8")


def status_rodando(pid=4242):
    iso = AGORA.isoformat()
    return {"estado": "rodando", "rodando": True, "pid": pid,
            "heartbeat_em": iso, "atualizado_em": iso,
            "valido_ate": (AGORA + timedelta(seconds=10)).isoformat()}


class TestDesligar(unittest.TestCase):
    def test_processo_obedece_flag_e_confirma(self):
        with tempfile.TemporaryDirectory() as base:
            raiz, pasta = montar(base)
            gravar(pasta / "engenheiro_status.json", status_rodando())
            vivos = {4242}

            def processo_falso():
                # espera a flag, grava parado e "morre" (sem apagar flag)
                for _ in range(100):
                    if (pasta / "parar.flag").exists():
                        break
                    time.sleep(0.02)
                dados = status_rodando()
                dados.update({"estado": "parado", "rodando": False,
                              "parado_em": AGORA.isoformat()})
                gravar(pasta / "engenheiro_status.json", dados)
                vivos.discard(4242)

            thread = threading.Thread(target=processo_falso)
            thread.start()
            resultado = tudo.desligar_parte(
                "engenheiro", base=pasta, espera_max_s=3,
                pid_vivo_fn=lambda pid: pid in vivos)
            thread.join()
            self.assertEqual(resultado, "desligado")
            self.assertFalse((pasta / "parar.flag").exists())
            log = (pasta / "status_tudo.txt").read_text(encoding="utf-8")
            self.assertIn("desligado e confirmado", log)

    def test_processo_ignora_flag_e_encerrado_pelo_pid_registrado(self):
        with tempfile.TemporaryDirectory() as base:
            raiz, pasta = montar(base)
            gravar(pasta / "ligacao_status.json", status_rodando(777))
            vivos = {777}
            encerrados = []

            def encerrar(pid):
                encerrados.append(pid)
                vivos.discard(pid)
                return True

            resultado = tudo.desligar_parte(
                "ligacao", base=pasta, espera_max_s=0.3,
                espera_apos_forcar_s=1,
                pid_vivo_fn=lambda pid: pid in vivos,
                encerrar_fn=encerrar)
            self.assertEqual(resultado, "forcado")
            self.assertEqual(encerrados, [777])  # só o PID registrado
            status = json.loads((pasta / "ligacao_status.json")
                                .read_text(encoding="utf-8"))
            self.assertEqual(status["estado"], "parado")
            self.assertIn("parado_em", status)
            self.assertFalse((pasta / "ligacao_parar.flag").exists())

    def test_falha_mantem_flag(self):
        with tempfile.TemporaryDirectory() as base:
            raiz, pasta = montar(base)
            gravar(raiz / "dados" / "status.json", status_rodando(999))
            resultado = tudo.desligar_parte(
                "coletor", base=pasta, espera_max_s=0.2,
                espera_apos_forcar_s=0.2,
                pid_vivo_fn=lambda pid: True,
                encerrar_fn=lambda pid: False)
            self.assertEqual(resultado, "falha")
            self.assertTrue((raiz / "dados" / "parar.flag").exists())
            log = (pasta / "status_tudo.txt").read_text(encoding="utf-8")
            self.assertIn("NÃO confirmou", log)

    def test_desligar_parte_nao_mexe_nas_outras(self):
        with tempfile.TemporaryDirectory() as base:
            raiz, pasta = montar(base)
            gravar(raiz / "dados" / "status.json", status_rodando(111))
            gravar(pasta / "engenheiro_status.json", status_rodando(222))
            resultado = tudo.desligar_parte(
                "coletor", base=pasta, espera_max_s=0.2,
                espera_apos_forcar_s=0.5,
                pid_vivo_fn=lambda pid: pid == 222,
                encerrar_fn=lambda pid: True)
            # coletor PID morto = desligado; engenheiro intacto
            self.assertEqual(resultado, "desligado")
            self.assertFalse((pasta / "parar.flag").exists())

    def test_ligar_com_flag_espera_desligar_antes(self):
        with tempfile.TemporaryDirectory() as base:
            raiz, pasta = montar(base)
            (pasta / "parar.flag").write_text("parar\n", encoding="utf-8")
            comandos = []
            resultado = tudo.ligar_parte(
                "engenheiro", base=pasta,
                executor=lambda cmd, cwd: comandos.append(cmd),
                espera_max_s=0.5, pid_vivo_fn=lambda pid: False)
            self.assertEqual(resultado, "ligado")
            self.assertFalse((pasta / "parar.flag").exists())
            self.assertEqual(Path(comandos[0][1]).name,
                             "coletor_engenheiro.py")

    def test_trava_impede_segunda_copia(self):
        with tempfile.TemporaryDirectory() as base:
            pasta = Path(base)
            trava = pasta / "engenheiro.lock"
            status = pasta / "engenheiro_status.json"
            self.assertTrue(tudo.adquirir_trava(trava, status))
            # mesma cópia (mesmo PID) pode; dono morto libera
            self.assertTrue(tudo.adquirir_trava(trava, status))
            tudo.liberar_trava(trava)
            self.assertFalse(trava.exists())
            # trava de PID morto é reaproveitada (não trava a religação)
            gravar(trava, {"pid": 999999})
            self.assertTrue(tudo.adquirir_trava(trava, status))
            tudo.liberar_trava(trava)

    def test_bolinha_apaga_com_status_parado_e_resumo_fresco(self):
        import importlib.machinery
        import importlib.util
        caminho = Path(__file__).resolve().parent / "painel.pyw"
        spec = importlib.util.spec_from_loader(
            "painel_teste", importlib.machinery.SourceFileLoader(
                "painel_teste", str(caminho)))
        painel = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(painel)
        iso = AGORA.isoformat()
        status = painel.avaliar_status(
            engenheiro={"jogo_acessivel": True, "coletado_em": iso},
            resumo={"jogo_acessivel": True, "coletado_em": iso},
            status_coletor={"rodando": False, "estado": "parado",
                            "atualizado_em": iso, "parado_em": iso},
            status_engenheiro={"estado": "parado", "heartbeat_em": iso,
                               "parado_em": iso},
            status_ligacao={"estado": "parado", "heartbeat_em": iso,
                            "parado_em": iso},
            agora=AGORA)
        self.assertFalse(status["coletor"]["ok"])
        self.assertFalse(status["engenheiro"]["ok"])
        self.assertFalse(status["ligacao"]["ok"])
        self.assertFalse(status["jogo"]["ok"])
        self.assertIn("desligado às", status["coletor"]["detalhe"])
        # valido_ate vencido também apaga, mesmo com heartbeat "fresco"
        vencido = (AGORA - timedelta(seconds=1)).isoformat()
        status2 = painel.avaliar_status(
            status_engenheiro={"estado": "rodando", "heartbeat_em": iso,
                               "valido_ate": vencido},
            agora=AGORA)
        self.assertFalse(status2["engenheiro"]["ok"])


def montar_noelle(pasta, manifesto, arquivos):
    destino = Path(pasta) / "audios" / "noelle"
    destino.mkdir(parents=True)
    for nome in arquivos:
        (destino / nome).write_bytes(b"ID3" + b"\0" * 200)
    (destino / "manifesto.json").write_text(
        json.dumps(manifesto, ensure_ascii=False), encoding="utf-8")
    return destino


class TestVozNoelle(unittest.TestCase):
    def test_manifesto_id_arquivo_mp3_e_wav(self):
        with tempfile.TemporaryDirectory() as pasta:
            montar_noelle(pasta, {"frases": {
                "boas_vindas": "boas_vindas.mp3",
                "bandeira_amarela": {"arquivo": "amarela.wav",
                                     "texto": "Bandeira amarela. "
                                              "Alivia o ritmo."}}},
                ["boas_vindas.mp3", "amarela.wav"])
            tocados = []
            banco = voz_alertas.selecionar_banco(
                pasta=pasta, config_voz={"alertas_voz": "noelle"},
                tocador=lambda c, v: tocados.append(Path(c).name) or True)
            self.assertEqual(banco.origem, "noelle")
            self.assertTrue(banco.tocar_frase("", alerta_id="boas_vindas"))
            self.assertTrue(banco.tocar_frase(
                "Bandeira amarela. Alivia o ritmo.",
                alerta_id="bandeira_amarela"))
            self.assertEqual(tocados, ["boas_vindas.mp3", "amarela.wav"])

    def test_manifesto_lista_e_texto(self):
        with tempfile.TemporaryDirectory() as pasta:
            montar_noelle(pasta, {"frases": [
                {"id": "pit_agora", "texto": "Pit nesta volta, é o limite "
                                             "da autonomia.",
                 "arquivo": "pit.mp3"}]}, ["pit.mp3"])
            banco = voz_alertas.BancoNoelle(pasta=pasta)
            self.assertTrue(banco.disponivel())
            self.assertIsNotNone(banco.arquivo_para(alerta_id="pit_agora"))

    def test_manifesto_formato_real_texto_e_frases_fixas(self):
        with tempfile.TemporaryDirectory() as pasta:
            montar_noelle(pasta, {
                "assinatura": {"motor": "noelle", "voz": "noelle"},
                "arquivos": {
                    "Seja bem-vindo ao PitWall, seu melhor engenheiro do "
                    "automobilismo virtual.": "boas_vindas.wav",
                    "Gap pra frente,": "trecho_gap_pra_frente.wav",
                    "3,5": "num_3_5.wav",
                    "segundos.": "trecho_segundos.wav"},
                "frases_fixas": {"boas_vindas": {
                    "texto": "Seja bem-vindo ao PitWall, seu melhor "
                             "engenheiro do automobilismo virtual.",
                    "arquivo": "boas_vindas.wav"}}},
                ["boas_vindas.wav", "trecho_gap_pra_frente.wav",
                 "num_3_5.wav", "trecho_segundos.wav"])
            tocados = []
            banco = voz_alertas.BancoNoelle(
                pasta=pasta,
                tocador=lambda c, v: tocados.append(Path(c).name) or True)
            self.assertTrue(banco.disponivel())
            self.assertTrue(banco.tocar_frase("", alerta_id="boas_vindas"))
            self.assertTrue(banco.tocar_frase(
                "Gap pra frente, 3,5 segundos."))
            self.assertEqual(tocados, ["boas_vindas.wav",
                                       "trecho_gap_pra_frente.wav",
                                       "num_3_5.wav",
                                       "trecho_segundos.wav"])

    def test_frase_que_falta_cai_para_local(self):
        with tempfile.TemporaryDirectory() as pasta:
            montar_noelle(pasta, {"frases": {"boas_vindas": "bv.mp3"}},
                          ["bv.mp3"])
            gerados, tocados = [], []

            def gerador(texto, caminho, cfg):
                gerados.append(texto)
                Path(caminho).parent.mkdir(parents=True, exist_ok=True)
                Path(caminho).write_bytes(b"RIFF" + b"\0" * 100)
                return True

            banco = voz_alertas.selecionar_banco(
                pasta=pasta, config_voz={"alertas_voz": "noelle",
                                         "velocidade": 2},
                gerador=gerador,
                tocador=lambda c, v: tocados.append(Path(c).name) or True)
            self.assertTrue(banco.tocar_frase("", alerta_id="boas_vindas"))
            self.assertEqual(tocados, ["bv.mp3"])
            self.assertTrue(banco.tocar_frase(
                "", alerta_id="bandeira_vermelha"))
            self.assertEqual(len(gerados), 1)  # fallback local gerou

    def test_alertas_voz_local_forca_pc(self):
        with tempfile.TemporaryDirectory() as pasta:
            montar_noelle(pasta, {"frases": {"boas_vindas": "bv.mp3"}},
                          ["bv.mp3"])
            banco = voz_alertas.selecionar_banco(
                pasta=pasta, config_voz={"alertas_voz": "local"},
                gerador=lambda t, c, cfg: False,
                tocador=lambda c, v: True)
            self.assertEqual(banco.origem, "local")

    def test_sem_manifesto_fallback_local(self):
        with tempfile.TemporaryDirectory() as pasta:
            banco = voz_alertas.selecionar_banco(
                pasta=pasta, config_voz={},
                gerador=lambda t, c, cfg: False,
                tocador=lambda c, v: True)
            self.assertEqual(banco.origem, "local")
            self.assertFalse(voz_alertas.voz_noelle_disponivel(pasta))

    def test_trecho_faltando_nao_mistura_vozes(self):
        with tempfile.TemporaryDirectory() as pasta:
            montar_noelle(pasta, {"frases": {
                "Gap pra frente,": "gap.mp3"}}, ["gap.mp3"])
            banco = voz_alertas.BancoNoelle(
                pasta=pasta, tocador=lambda c, v: True)
            self.assertFalse(banco.tocar_frase(
                "Gap pra frente, 3,5 segundos."))

    def test_velocidade_padrao_mais_rapida(self):
        self.assertEqual(ligacao.CONFIG_PADRAO["voz"]["velocidade"], 2)
        self.assertEqual(ligacao.CONFIG_PADRAO["voz"]["alertas_voz"],
                         "noelle")
        self.assertEqual(
            voz_alertas.assinatura_voz({})["velocidade"], 2)
        # config antigo com 0 continua respeitado
        self.assertEqual(voz_alertas.assinatura_voz(
            {"velocidade": 0})["velocidade"], 0)

    def test_fila_parar_limpa_e_interrompe(self):
        class Falante:
            def __init__(self):
                self.interrompeu = False

            def falar(self, texto):
                pass

            def interromper(self):
                self.interrompeu = True
        falante = Falante()
        fila = ligacao.FilaDeFala(falante)
        fila.enfileirar("alerta", origem="alerta")
        fila.parar()
        self.assertTrue(falante.interrompeu)
        self.assertEqual(fila.pendentes(), 0)

    def test_ponte_aborta_ao_desligar(self):
        with tempfile.TemporaryDirectory() as pasta:
            ponte = ligacao.PonteIA(pasta)
            parar = threading.Event()
            parar.set()
            inicio = time.monotonic()
            self.assertIsNone(ponte.perguntar(
                "gap?", timeout_s=30, parar_event=parar))
            self.assertLess(time.monotonic() - inicio, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
