"""Testes simulados da ligação por voz do PitWall LMU (sem jogo/Windows).

Cobre: config com padrões, botão teclado/controle (leitores falsos),
push-to-talk segurar/alternar (o botão abre e resolve/encerra a
pergunta), confirmação "OK" falada ao abrir/enviar sem duplicar e
antes da resposta (bip configurável à parte), ponte pergunta/resposta,
Ollama mockado com o modelo configurado pelo piloto (status/log com
modo/modelo), contexto salvo/retomado, fila de fala sem sobrepor a
ligação, seleção de voz, alertas automáticos sem repetir, boas-vindas
ao ligar (uma vez, sem repetir em religação duplicada) e painel
salvando configurações.
"""

import importlib.util
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

PASTA = Path(__file__).resolve().parent
sys.path.insert(0, str(PASTA))
import ligacao  # noqa: E402


def carregar_painel():
    from importlib.machinery import SourceFileLoader
    spec = importlib.util.spec_from_loader(
        "painel", SourceFileLoader("painel", str(PASTA / "painel.pyw")))
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


class FalanteFalso:
    def __init__(self):
        self.faladas = []
        self.trava = threading.Lock()

    def falar(self, texto):
        with self.trava:
            self.faladas.append(texto)
        return True


class GravadorFalso:
    disponivel = True

    def __init__(self, texto="qual o gap para o carro da frente?"):
        self.texto = texto
        self.aberto = False

    def comecar(self):
        self.aberto = True
        return True

    def terminar_e_transcrever(self):
        self.aberto = False
        return self.texto


def esperar(condicao, timeout=3.0):
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        if condicao():
            return True
        time.sleep(0.02)
    return condicao()


class TesteConfigEBotao(unittest.TestCase):
    def test_config_antigo_ganha_padroes(self):
        secoes = ligacao.config_ligacao({"voz": {"velocidade": 3}})
        self.assertEqual(secoes["ligacao"]["modo_ia"], "ponte")
        self.assertEqual(secoes["ligacao"]["botao"]["tecla"], "F9")
        self.assertTrue(secoes["ligacao"]["confirmacao_ok"])
        self.assertTrue(secoes["ligacao"]["som_confirmacao"])
        self.assertEqual(secoes["ligacao"]["ollama"]["modelo"], "qwen3:8b")
        self.assertEqual(secoes["voz"]["velocidade"], 3)
        self.assertEqual(secoes["voz"]["volume"], 100)

    def test_salvar_config_preserva_resto(self):
        with tempfile.TemporaryDirectory() as pasta:
            pasta = Path(pasta)
            (pasta / "config.json").write_text(json.dumps(
                {"piloto_nome": "Piloto Exemplo",
                 "estrategia": {"pace_s": 110.3}}), encoding="utf-8")
            novo = ligacao.salvar_config(
                pasta, {"ligacao": {"modo_ia": "ollama"}})
            self.assertEqual(novo["piloto_nome"], "Piloto Exemplo")
            self.assertEqual(novo["estrategia"]["pace_s"], 110.3)
            self.assertEqual(novo["ligacao"]["modo_ia"], "ollama")

    def test_tecla_nome_numero_e_invalida(self):
        self.assertEqual(ligacao.codigo_tecla("F9"), 0x78)
        self.assertEqual(ligacao.codigo_tecla("v"), ord("V"))
        self.assertEqual(ligacao.codigo_tecla("CTRL_DIREITO"), 0xA3)
        self.assertEqual(ligacao.codigo_tecla(120), 120)
        self.assertIsNone(ligacao.codigo_tecla("TECLA_QUE_NAO_EXISTE"))

    def test_botao_teclado_e_controle_com_leitor_falso(self):
        teclado = ligacao.BotaoTeclado("F9", leitor=lambda vk: vk == 0x78)
        self.assertTrue(teclado.apertado())
        # botão 5 do controle = bit 4
        controle = ligacao.BotaoControle(0, 5, leitor=lambda _id: 1 << 4)
        self.assertTrue(controle.apertado())
        controle_errado = ligacao.BotaoControle(0, 6, leitor=lambda _id: 1 << 4)
        self.assertFalse(controle_errado.apertado())

    def test_push_to_talk_segurar_e_alternar(self):
        detector = ligacao.DetectorPushToTalk("segurar")
        eventos = [detector.atualizar(x)
                   for x in (False, True, True, False, False)]
        self.assertEqual(eventos,
                         [None, "comecou", None, "terminou", None])
        detector = ligacao.DetectorPushToTalk("alternar")
        eventos = [detector.atualizar(x) for x in (True, False, True, False)]
        self.assertEqual(eventos, ["comecou", None, "terminou", None])


class TesteVozEFila(unittest.TestCase):
    def test_escolher_voz(self):
        vozes = [{"nome": "Microsoft Zira", "idioma": "en-US"},
                 {"nome": "Microsoft Maria", "idioma": "pt-BR"}]
        self.assertEqual(ligacao.escolher_voz(vozes), "Microsoft Maria")
        self.assertEqual(
            ligacao.escolher_voz(vozes, "microsoft zira"), "Microsoft Zira")
        self.assertEqual(
            ligacao.escolher_voz(vozes, "Voz Que Nao Existe"),
            "Microsoft Maria")
        self.assertIsNone(ligacao.escolher_voz([]))

    def test_listar_vozes_mock(self):
        class Resultado:
            stdout = "Microsoft Maria|pt-BR|Female\nMicrosoft Zira|en-US|Female\n"
        vozes = ligacao.listar_vozes_sapi(executor=lambda _s: Resultado())
        self.assertEqual([v["nome"] for v in vozes],
                         ["Microsoft Maria", "Microsoft Zira"])
        self.assertEqual(vozes[0]["idioma"], "pt-BR")

    def test_fila_nao_sobrepoe_ligacao_e_critico_fura_alertas(self):
        falante = FalanteFalso()
        fila = ligacao.FilaDeFala(falante)
        fila.definir_em_ligacao(True)
        fila.iniciar()
        try:
            fila.enfileirar("alerta info", prioridade="info")
            fila.enfileirar("alerta crítico", prioridade="critico")
            time.sleep(0.3)
            self.assertEqual(falante.faladas, [])  # nada por cima da ligação
            fila.enfileirar("resposta da IA", prioridade="conversa",
                            origem="conversa")
            self.assertTrue(esperar(lambda: falante.faladas ==
                                    ["resposta da IA"]))
            fila.definir_em_ligacao(False)
            self.assertTrue(esperar(lambda: len(falante.faladas) == 3))
            self.assertEqual(falante.faladas[1:], ["alerta crítico",
                                                   "alerta info"])
        finally:
            fila.parar()


class TestePonteOllamaContexto(unittest.TestCase):
    def test_ponte_pergunta_e_resposta(self):
        with tempfile.TemporaryDirectory() as pasta:
            ponte = ligacao.PonteIA(Path(pasta))

            def agente():
                self.assertTrue(esperar(lambda: ponte.pergunta.exists()))
                conteudo = ponte.pergunta.read_text(encoding="utf-8")
                self.assertIn("qual o gap?", conteudo)
                self.assertIn("gap_frente", conteudo)
                ponte.resposta.write_text("Gap de dois segundos.",
                                          encoding="utf-8")

            thread = threading.Thread(target=agente)
            thread.start()
            resposta = ponte.perguntar(
                "qual o gap?",
                engenheiro={"gap_frente": {"gap_s": 2.0}},
                timeout_s=5, intervalo_s=0.02)
            thread.join()
            self.assertEqual(resposta, "Gap de dois segundos.")

    def test_ollama_mock_e_fora_do_ar(self):
        class Resposta:
            def read(self):
                return json.dumps(
                    {"response": "  Faltam   dez voltas. "}).encode()
            def __enter__(self):
                return self
            def __exit__(self, *_a):
                return False

        texto = ligacao.perguntar_ollama(
            "quantas voltas faltam?", abridor=lambda _r, timeout: Resposta())
        self.assertEqual(texto, "Faltam dez voltas.")

        def fora_do_ar(_r, timeout):
            raise OSError("sem conexão")
        self.assertIsNone(ligacao.perguntar_ollama("oi?", abridor=fora_do_ar))

    def test_contexto_salvo_e_retomado(self):
        with tempfile.TemporaryDirectory() as pasta:
            pasta = Path(pasta)
            contexto = ligacao.ContextoSessao(pasta, retomar=False)
            contexto.registrar("piloto", "qual o gap?")
            contexto.registrar("ia", "Dois segundos.")
            contexto.registrar("alerta", "Bandeira amarela setor dois.",
                               prioridade="critico")
            pasta_sessao = contexto.fechar(
                {"pista": "Monza", "estrategia": {"voltas": 20},
                 "ultimos_eventos": [{"horario": "2026-01-01T00:00:00",
                                      "tipo": "pit", "detalhe": "parou"}]})
            self.assertTrue((pasta_sessao / "conversa.jsonl").exists())
            resumo = (pasta_sessao / "resumo.md").read_text(encoding="utf-8")
            self.assertIn("Monza", resumo)
            self.assertIn("Bandeira amarela", resumo)
            # próxima ligação retoma o histórico
            novo = ligacao.ContextoSessao(pasta, retomar=True)
            self.assertEqual(len(novo.anterior), 3)
            self.assertIn("Piloto: qual o gap?", novo.historico_para_ia())


class TesteLigacaoCompleta(unittest.TestCase):
    def _ligacao(self, pasta, modo="ponte", boas_vindas=True,
                 confirmacao_ok=False, texto_gravador=None,
                 extra_ligacao=None):
        # confirmacao_ok desligado por padrão aqui para os testes
        # antigos medirem só a resposta; os testes do OK ligam.
        pasta = Path(pasta)
        cfg_ligacao = {"modo_ia": modo, "som_confirmacao": False,
                       "confirmacao_ok": confirmacao_ok,
                       "boas_vindas": boas_vindas}
        cfg_ligacao.update(extra_ligacao or {})
        (pasta / "config.json").write_text(json.dumps(
            {"ligacao": cfg_ligacao,
             "voz": {"motor": "sapi"}}), encoding="utf-8")
        (pasta / "engenheiro.json").write_text(json.dumps(
            {"jogo_acessivel": True, "pista": "Monza",
             "gap_frente": {"gap_s": 2.3},
             "proxima_fala": {"id": "gap", "frase": "Gap caindo.",
                              "prioridade": "importante"}}),
            encoding="utf-8")
        falante = FalanteFalso()
        lig = ligacao.Ligacao(
            pasta=pasta, falante=falante,
            botao=ligacao.BotaoTeclado("F9", leitor=lambda _vk: False),
            gravador=(GravadorFalso() if texto_gravador is None
                      else GravadorFalso(texto_gravador)))
        lig.fila.iniciar()
        return lig, falante

    def test_fluxo_botao_microfone_resposta_voz_contexto(self):
        with tempfile.TemporaryDirectory() as pasta:
            lig, falante = self._ligacao(pasta)

            def agente():
                ponte = lig.ponte
                self.assertTrue(esperar(lambda: ponte.pergunta.exists()))
                ponte.resposta.write_text(
                    "Gap de dois segundos e três décimos.", encoding="utf-8")

            thread = threading.Thread(target=agente)
            thread.start()
            # apertou = microfone aberto; soltou = fecha, transcreve, responde
            lig._ao_comecar_ouvir()
            self.assertTrue(lig.microfone_aberto)
            self.assertTrue(lig.gravador.aberto)
            status = json.loads(
                (Path(pasta) / "ligacao_status.json").read_text())
            self.assertTrue(status["microfone_aberto"])
            lig._ao_terminar_ouvir()
            self.assertFalse(lig.microfone_aberto)
            self.assertTrue(esperar(lambda: falante.faladas and
                                    "dois segundos" in falante.faladas[0]))
            thread.join()
            lig.fila.parar()
            registros = lig.contexto.registros
            self.assertEqual([r["tipo"] for r in registros],
                             ["piloto", "ia"])

    def test_alerta_automatico_sem_repetir(self):
        with tempfile.TemporaryDirectory() as pasta:
            lig, falante = self._ligacao(pasta)
            self.assertTrue(lig.verificar_alerta())
            self.assertFalse(lig.verificar_alerta())  # mesma fala: não repete
            self.assertTrue(esperar(lambda: falante.faladas == ["Gap caindo."]))
            lig.fila.parar()

    def test_modo_ollama_e_modo_alertas(self):
        with tempfile.TemporaryDirectory() as pasta:
            lig, falante = self._ligacao(pasta, modo="ollama")
            lig._perguntar_ollama = lambda *a, **k: "Estratégia boa, segue."
            resposta = lig.responder_pergunta("e a estratégia?")
            self.assertEqual(resposta, "Estratégia boa, segue.")
            self.assertTrue(esperar(lambda: falante.faladas))
            lig.fila.parar()

    def test_confirmacao_ok_alternar_abrir_enviar_sem_duplicar(self):
        # alternar: aperta abre (OK), aperta de novo envia/encerra
        # (OK antes da resposta). Repetir o evento não repete o OK,
        # e o OK não entra no contexto como fala da IA.
        with tempfile.TemporaryDirectory() as pasta:
            lig, falante = self._ligacao(
                pasta, confirmacao_ok=True,
                extra_ligacao={"modo_botao": "alternar"})

            def agente():
                ponte = lig.ponte
                self.assertTrue(esperar(lambda: ponte.pergunta.exists()))
                ponte.resposta.write_text(
                    "Gap de dois segundos e três décimos.",
                    encoding="utf-8")

            thread = threading.Thread(target=agente)
            thread.start()
            self.assertEqual(lig.detector.atualizar(True), "comecou")
            self.assertTrue(lig._ao_comecar_ouvir())
            self.assertFalse(lig._ao_comecar_ouvir())  # duplicado: nada
            self.assertIsNone(lig.detector.atualizar(False))
            self.assertTrue(esperar(lambda: falante.faladas == ["OK"]))
            self.assertEqual(lig.detector.atualizar(True), "terminou")
            self.assertTrue(lig._ao_terminar_ouvir())
            self.assertFalse(lig._ao_terminar_ouvir())  # já encerrou
            self.assertTrue(esperar(lambda: falante.faladas == [
                "OK", "OK", "Gap de dois segundos e três décimos."]))
            thread.join()
            lig.fila.parar()
            self.assertEqual(
                [r["tipo"] for r in lig.contexto.registros],
                ["piloto", "ia"])

    def test_confirmacao_bip_e_ok_independentes(self):
        bips = []
        bip_original = ligacao.bip_confirmacao
        ligacao.bip_confirmacao = bips.append
        try:
            # só bip: confirmacao_ok desligado, som ligado
            with tempfile.TemporaryDirectory() as pasta:
                lig, falante = self._ligacao(
                    pasta, confirmacao_ok=False, texto_gravador="",
                    extra_ligacao={"som_confirmacao": True})
                lig._ao_comecar_ouvir()
                lig._ao_terminar_ouvir()
                time.sleep(0.2)
                self.assertEqual(bips, ["inicio", "fim"])
                self.assertEqual(falante.faladas, [])
                lig.fila.parar()
            # bip+OK: os dois ligados
            bips.clear()
            with tempfile.TemporaryDirectory() as pasta:
                lig, falante = self._ligacao(
                    pasta, confirmacao_ok=True, texto_gravador="",
                    extra_ligacao={"som_confirmacao": True})
                lig._ao_comecar_ouvir()
                lig._ao_terminar_ouvir()
                self.assertTrue(esperar(
                    lambda: falante.faladas == ["OK", "OK"]))
                self.assertEqual(bips, ["inicio", "fim"])
                lig.fila.parar()
        finally:
            ligacao.bip_confirmacao = bip_original

    def test_ok_captado_pelo_microfone_nao_vira_pergunta(self):
        limpar = ligacao.limpar_confirmacao_captada
        self.assertEqual(limpar("OK, qual o gap?"), "qual o gap?")
        self.assertEqual(limpar("ok"), "")
        self.assertEqual(limpar("OK, qual o gap?", confirmacao_ok=False),
                         "OK, qual o gap?")

    def test_modelo_ollama_configurado_usado_e_no_status(self):
        with tempfile.TemporaryDirectory() as pasta:
            lig, falante = self._ligacao(
                pasta, modo="ollama",
                extra_ligacao={"ollama": {
                    "modelo": "modelo-do-piloto:7b",
                    "url": "http://127.0.0.1:9999"}})
            chamada = {}

            def ollama_mock(pergunta, **kwargs):
                chamada.update(kwargs)
                return "Estratégia boa, segue."

            lig._perguntar_ollama = ollama_mock
            self.assertEqual(lig.responder_pergunta("e a estratégia?"),
                             "Estratégia boa, segue.")
            self.assertEqual(chamada["modelo"], "modelo-do-piloto:7b")
            self.assertEqual(chamada["url"], "http://127.0.0.1:9999")
            self.assertTrue(esperar(lambda: falante.faladas))
            lig._escrever_status("rodando")
            status = json.loads(
                (Path(pasta) / "ligacao_status.json").read_text())
            self.assertEqual(status["modo_ia"], "ollama")
            self.assertEqual(status["modelo_ia"], "modelo-do-piloto:7b")
            self.assertIn("modelo-do-piloto:7b",
                          lig.ia_ativa()["descricao"])
            self.assertNotIn("9999", lig.ia_ativa()["descricao"])
            lig.fila.parar()
        # ponte: quem responde é o agente externo, sem modelo Ollama
        ia = ligacao.ia_ativa({"modo_ia": "ponte",
                               "ollama": {"modelo": "qwen3:8b"}})
        self.assertIsNone(ia["modelo_ia"])
        self.assertIn("agente externo", ia["descricao"])

    def test_boas_vindas_uma_vez_ao_ligar(self):
        with tempfile.TemporaryDirectory() as pasta:
            lig, falante = self._ligacao(pasta)
            self.assertTrue(lig.falar_boas_vindas())
            self.assertFalse(lig.falar_boas_vindas())
            self.assertTrue(esperar(
                lambda: falante.faladas == [ligacao.MENSAGEM_BOAS_VINDAS]))
            self.assertIn("Seja bem-vindo ao PitWall",
                          ligacao.MENSAGEM_BOAS_VINDAS)
            lig.fila.parar()

    def test_boas_vindas_desligadas_na_config(self):
        with tempfile.TemporaryDirectory() as pasta:
            lig, falante = self._ligacao(pasta, boas_vindas=False)
            self.assertFalse(lig.falar_boas_vindas())
            time.sleep(0.15)
            self.assertEqual(falante.faladas, [])
            lig.fila.parar()

    def test_rodar_fala_boas_vindas_e_nao_repete(self):
        with tempfile.TemporaryDirectory() as pasta:
            lig, falante = self._ligacao(pasta)
            # sem alerta pendente: só as boas-vindas devem falar
            (Path(pasta) / "engenheiro.json").write_text(
                "{}", encoding="utf-8")
            lig.fila.parar()  # rodar() inicia a fila de novo
            lig.rodar(duracao_max_s=0.3, intervalo_s=0.02)
            self.assertEqual(falante.faladas,
                             [ligacao.MENSAGEM_BOAS_VINDAS])
            lig.rodar(duracao_max_s=0.3, intervalo_s=0.02)
            self.assertEqual(falante.faladas,
                             [ligacao.MENSAGEM_BOAS_VINDAS])

    def test_religacao_duplicada_heartbeat_fresco_nao_fala(self):
        import os
        from datetime import datetime, timezone
        with tempfile.TemporaryDirectory() as pasta:
            lig, falante = self._ligacao(pasta)
            lig.fila.parar()
            status = {"estado": "rodando", "pid": os.getpid() + 999,
                      "heartbeat_em": datetime.now(
                          timezone.utc).isoformat()}
            caminho = Path(pasta) / "ligacao_status.json"
            caminho.write_text(json.dumps(status), encoding="utf-8")
            self.assertTrue(ligacao.outra_ligacao_rodando(pasta))
            self.assertEqual(
                lig.rodar(duracao_max_s=0.3, intervalo_s=0.02), 0)
            self.assertEqual(falante.faladas, [])
            self.assertEqual(json.loads(caminho.read_text())["pid"],
                             os.getpid() + 999)
            status["heartbeat_em"] = "2020-01-01T00:00:00+00:00"
            caminho.write_text(json.dumps(status), encoding="utf-8")
            self.assertFalse(ligacao.outra_ligacao_rodando(pasta))

    def test_painel_salva_boas_vindas(self):
        painel = carregar_painel()
        with tempfile.TemporaryDirectory() as pasta:
            pasta = Path(pasta)
            (pasta / "engenheiro-ia").mkdir()
            caminhos = painel.caminhos_painel(pasta / "engenheiro-ia")
            caminhos["config_exemplo"].write_text(json.dumps(
                {"ligacao": {"boas_vindas": True}}), encoding="utf-8")
            novo = painel.salvar_configuracoes(
                caminhos, {"ligacao": {"boas_vindas": False}})
            self.assertFalse(novo["ligacao"]["boas_vindas"])
            self.assertTrue(ligacao.config_ligacao({})["ligacao"]
                            ["boas_vindas"])


class TestePainelConfiguracoes(unittest.TestCase):
    def test_salvar_configuracoes_e_status_ligacao(self):
        painel = carregar_painel()
        with tempfile.TemporaryDirectory() as pasta:
            pasta = Path(pasta)
            (pasta / "engenheiro-ia").mkdir()
            caminhos = painel.caminhos_painel(pasta / "engenheiro-ia")
            caminhos["config_exemplo"].write_text(json.dumps(
                {"piloto_nome": "Piloto Exemplo",
                 "ligacao": {"modo_ia": "ponte"}}), encoding="utf-8")
            novo = painel.salvar_configuracoes(caminhos, {
                "ligacao": {"modo_ia": "ollama",
                            "botao": {"tipo": "controle",
                                      "controle_botao": 5}},
                "voz": {"voz_nome": "Microsoft Maria", "velocidade": 2}})
            self.assertEqual(novo["piloto_nome"], "Piloto Exemplo")
            self.assertEqual(novo["ligacao"]["modo_ia"], "ollama")
            self.assertEqual(novo["ligacao"]["botao"]["controle_botao"], 5)
            self.assertEqual(novo["voz"]["voz_nome"], "Microsoft Maria")

            from datetime import datetime, timezone
            agora = datetime.now(timezone.utc)
            status = painel.avaliar_status(
                status_ligacao={"estado": "rodando", "modo_ia": "ponte",
                                "microfone_aberto": True,
                                "heartbeat_em": agora.isoformat()},
                agora=agora)
            self.assertTrue(status["ligacao"]["ok"])
            self.assertIn("MICROFONE ABERTO", status["ligacao"]["detalhe"])

    def test_painel_salva_modelo_url_ok_alternar_e_status(self):
        painel = carregar_painel()
        with tempfile.TemporaryDirectory() as pasta:
            pasta = Path(pasta)
            (pasta / "engenheiro-ia").mkdir()
            caminhos = painel.caminhos_painel(pasta / "engenheiro-ia")
            caminhos["config_exemplo"].write_text(json.dumps(
                {"ligacao": {"modo_ia": "ponte"}}), encoding="utf-8")
            # mesmas chaves que Configurações > Salvar grava
            novo = painel.salvar_configuracoes(caminhos, {
                "ligacao": {
                    "modo_ia": "ollama", "modo_botao": "alternar",
                    "confirmacao_ok": False,
                    "ollama": {"modelo": "modelo-do-piloto:7b",
                               "url": "http://127.0.0.1:9999"}}})
            self.assertEqual(novo["ligacao"]["modo_botao"], "alternar")
            self.assertFalse(novo["ligacao"]["confirmacao_ok"])
            self.assertEqual(novo["ligacao"]["ollama"]["modelo"],
                             "modelo-do-piloto:7b")
            self.assertEqual(novo["ligacao"]["ollama"]["url"],
                             "http://127.0.0.1:9999")

            from datetime import datetime, timezone
            agora = datetime.now(timezone.utc)
            status = painel.avaliar_status(
                status_ligacao={"estado": "rodando", "modo_ia": "ollama",
                                "modelo_ia": "modelo-do-piloto:7b",
                                "heartbeat_em": agora.isoformat()},
                agora=agora)
            self.assertIn("modelo modelo-do-piloto:7b",
                          status["ligacao"]["detalhe"])

    def test_ligar_tudo_inclui_ligacao(self):
        painel = carregar_painel()
        with tempfile.TemporaryDirectory() as pasta:
            pasta = Path(pasta)
            (pasta / "engenheiro-ia").mkdir()
            caminhos = painel.caminhos_painel(pasta / "engenheiro-ia")
            comandos = []
            resultado = painel.executar_acao(
                "ligar_tudo", caminhos,
                executor=lambda cmd, cwd: comandos.append(cmd))
            scripts = [Path(cmd[1]).name for cmd in comandos]
            self.assertEqual(scripts, ["noelle_lmu.py",
                                       "coletor_engenheiro.py",
                                       "ligacao.py", "painel.pyw"])
            self.assertEqual(resultado["ligacao"], "ligado")


if __name__ == "__main__":
    unittest.main(verbosity=2)
