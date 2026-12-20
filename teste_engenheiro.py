"""Testes do engenheiro de corrida, só com dados simulados.

Rodar:  python teste_engenheiro.py
Não precisa do jogo, de internet nem de nenhuma biblioteca externa.
"""

import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import calculos
import coletor_engenheiro


def standings_simulados():
    return [
        {"posicao": 1, "nome": "Líder Exemplo", "classe": "Hypercar",
         "voltas": 12, "gap": 0.0, "nos_boxes": False},
        {"posicao": 2, "nome": "Segundo Exemplo", "classe": "Hypercar",
         "voltas": 12, "gap": 5.0, "nos_boxes": False},
        {"posicao": 3, "nome": "Terceiro Exemplo", "classe": "Hypercar",
         "voltas": 12, "gap": 9.0, "nos_boxes": False},
        {"posicao": 4, "nome": "Piloto Marcado", "numero": 7,
         "classe": "Hypercar", "voltas": 12, "gap": 12.0, "nos_boxes": False},
        {"posicao": 5, "nome": "Piloto Exemplo", "classe": "Hypercar",
         "voltas": 12, "gap": 13.2, "nos_boxes": False},
        {"posicao": 6, "nome": "Atrás Exemplo", "classe": "Hypercar",
         "voltas": 12, "gap": 15.0, "nos_boxes": False},
    ]


def resumo_simulado():
    return {
        "coletado_em": datetime.now(timezone.utc).astimezone().isoformat(),
        "jogo_acessivel": True,
        "sessao": "Corrida",
        "pista": "Pista Exemplo",
        "fase": "corrida",
        "tempo_restante_s": 1200,
        "numero_de_carros": 6,
        "piloto": "Piloto Exemplo",
        "no_carro": True,
        "carro_piloto": {"posicao": 5, "classe": "Hypercar",
                         "carro": "Carro Exemplo", "nos_boxes": False,
                         "melhor_volta": 110.3, "volta": 12},
        "clima": {"condicao": "seco"},
        "pneus": {
            "dianteiro_esquerdo": {"temperatura_c": 98, "desgaste_pct": 35,
                                   "pressao": 165, "composto": "médio"},
            "dianteiro_direito": {"temperatura_c": 102, "desgaste_pct": 38,
                                  "pressao": 166, "composto": "médio"},
            "traseiro_esquerdo": {"temperatura_c": 95, "desgaste_pct": 30,
                                  "pressao": 160, "composto": "médio"},
            "traseiro_direito": {"temperatura_c": 97, "desgaste_pct": 33,
                                 "pressao": 161, "composto": "médio"},
        },
        "telemetria": {"fonte": "simulada", "ok": True, "erro": None,
                       "dano": {"dianteira": 0.05, "traseira": 0.0},
                       "freios": {"fl": 620, "fr": 640, "rl": 540, "rr": 555},
                       "temperatura_agua_c": 92, "temperatura_oleo_c": 118,
                       "bateria_pct": 78},
        "calculos": {
            "combustivel": {"litros": 45.0, "fracao_tanque": 0.45,
                            "consumo_l_por_volta": 3.3,
                            "voltas_restantes": 13.6,
                            "tempo_restante_s": 1200},
            "energia_virtual": {"fracao": 0.55, "consumo_por_volta": 0.04,
                                "voltas_restantes": 13.8},
        },
        "tempos_voltas": [110.5, 110.3, 110.8, 110.4],
        "standings": standings_simulados(),
        "endpoints_ok": [], "endpoints_erro": [],
    }


def config_simulada():
    return {
        "piloto_nome": "Piloto Exemplo",
        "jogador_marcado": {"nome": "Piloto Marcado", "numero": 7},
        "alertas": {"gap_abaixo_s": 2.0, "gap_acima_s": 10.0,
                    "aproximacao_s_por_volta": 0.3,
                    "avisar_pit_marcado": True},
        "alertas_condicao": {"dano_acima_pct": 20, "pneu_temp_min_c": 70,
                             "pneu_temp_max_c": 115, "desgaste_acima_pct": 70,
                             "freio_temp_max_c": 750, "motor_agua_max_c": 110,
                             "motor_oleo_max_c": 135,
                             "combustivel_voltas_abaixo": 3,
                             "energia_voltas_abaixo": 3},
        "estrategia": {"duracao_min": 35, "pace_s": 110.3,
                       "consumo_l_por_volta": 3.3, "ve_por_volta_pct": 4.0,
                       "fuel_ratio": 0.8, "reserva_voltas": 1,
                       "volta_formacao": True},
        "fontes": {"usar_pyLMUSharedMemory": False, "caminho_vendor": None},
    }


class TesteGaps(unittest.TestCase):
    def test_gap_frente_e_tras_por_gap_do_lider(self):
        resultado = calculos.gap_frente_tras(standings_simulados(),
                                             piloto_nome="Piloto Exemplo")
        self.assertAlmostEqual(resultado["gap_frente_s"], 1.2)
        self.assertAlmostEqual(resultado["gap_tras_s"], 1.8)
        self.assertEqual(resultado["carro_frente"]["nome"], "Piloto Marcado")

    def test_gap_por_intervalo_e_campos_em_ingles(self):
        standings = [
            {"position": 1, "driver": "A", "interval": 0},
            {"position": 2, "driver": "B", "interval": "+2.500"},
            {"position": 3, "driver": "C", "interval": "1 lap"},
        ]
        resultado = calculos.gap_frente_tras(standings, piloto_nome="B")
        self.assertAlmostEqual(resultado["gap_frente_s"], 2.5)
        self.assertIsNone(resultado["gap_tras_s"])  # gap de volta, não inventa

    def test_gap_marcado_com_sinal(self):
        resultado = calculos.gap_para_marcado(
            standings_simulados(), piloto_nome="Piloto Exemplo",
            marcado_numero=7)
        self.assertAlmostEqual(resultado["gap_marcado_s"], 1.2)  # à frente
        self.assertEqual(resultado["relacao"], "frente")


class TesteTendenciaERitmo(unittest.TestCase):
    def test_tendencia_aproximando(self):
        resultado = calculos.tendencia_gap([(10, 2.0), (11, 1.6), (12, 1.2)])
        self.assertAlmostEqual(resultado["s_por_volta"], -0.4)
        self.assertEqual(resultado["classificacao"], "aproximando")
        self.assertAlmostEqual(resultado["voltas_para_alcancar"], 3.0)

    def test_ritmo_ignora_volta_invalida(self):
        resultado = calculos.ritmo_voltas(
            [110.5, {"tempo_s": 95.0, "valida": False}, 110.3, None])
        self.assertEqual(resultado["quantidade"], 2)
        self.assertAlmostEqual(resultado["mediana_s"], 110.4)


class TesteConsumo(unittest.TestCase):
    def test_consumo_rejeita_reabastecimento_e_atipica(self):
        leituras = [(1, 70.0), (2, 66.7), (3, 63.4), (4, 90.0),  # reabasteceu
                    (5, 86.7), (6, 83.4), (7, 70.0),             # atípica
                    (8, 66.7)]
        resultado = calculos.consumo_por_volta(leituras)
        self.assertAlmostEqual(resultado["consumo_por_volta"], 3.3, places=2)
        motivos = [r["motivo"] for r in resultado["rejeitadas"]]
        self.assertIn("reabastecimento/recarga", motivos)
        self.assertIn("volta atípica", motivos)

    def test_voltas_restantes(self):
        resultado = calculos.voltas_restantes(45.0, 3.3, reserva_voltas=1)
        self.assertAlmostEqual(resultado["voltas"], 12.64, places=1)
        self.assertEqual(resultado["voltas_completas"], 12)


class TesteEstrategia(unittest.TestCase):
    def test_35min_exemplo(self):
        # Exemplo de referência: 35 min, pace 1:50.3, 3,3 L/volta, VE 4%/volta
        resultado = calculos.estrategia_por_duracao(
            duracao_min=35, pace_s=110.3, consumo_l_por_volta=3.3,
            ve_por_volta_pct=4.0, fuel_ratio=0.8, reserva_voltas=1,
            volta_formacao=True)
        self.assertEqual(resultado["voltas_corrida_estimadas"], 20)
        self.assertAlmostEqual(resultado["combustivel_recomendado_l"], 70, delta=2)
        self.assertAlmostEqual(resultado["energia_virtual_recomendada_pct"], 85, delta=2)

    def test_volta_final_pelo_lider_pior_caso(self):
        # Líder mais rápido que o piloto: mais voltas de corrida e o
        # planejamento soma a margem da volta final.
        resultado = calculos.estrategia_por_duracao(
            duracao_min=35, pace_s=115.0, pace_lider_s=110.3,
            consumo_l_por_volta=3.3, ve_por_volta_pct=4.0,
            reserva_voltas=1, volta_formacao=False)
        self.assertEqual(resultado["voltas_corrida_estimadas"], 20)
        self.assertGreaterEqual(resultado["voltas_planejamento_pior_caso"], 20)

    def test_fuel_ratio_deriva_consumo(self):
        resultado = calculos.estrategia_por_duracao(
            duracao_min=35, pace_s=110.3, ve_por_volta_pct=4.0,
            fuel_ratio=0.8, reserva_voltas=1, volta_formacao=True)
        self.assertAlmostEqual(resultado["consumo_l_por_volta"], 3.2)

    def test_janela_pit(self):
        janela = calculos.janela_pit(volta_atual=10, voltas_ate_acabar=5.6,
                                     voltas_totais=20, capacidade_voltas=14,
                                     reserva_voltas=1)
        self.assertTrue(janela["necessario"])
        self.assertEqual(janela["volta_mais_tarde"], 14)
        sem_pit = calculos.janela_pit(volta_atual=15, voltas_ate_acabar=8,
                                      voltas_totais=20)
        self.assertFalse(sem_pit["necessario"])


class TesteAlertasMarcado(unittest.TestCase):
    CONFIG = {"gap_abaixo_s": 2.0, "gap_acima_s": 10.0,
              "aproximacao_s_por_volta": 0.3, "avisar_pit_marcado": True}

    def test_alerta_gap_e_aproximacao(self):
        alertas = calculos.alertas_marcado(
            {"nome": "Piloto Marcado", "gap_s": 1.2, "nos_boxes": False},
            anterior={"gap_s": 2.4, "nos_boxes": False},
            config=self.CONFIG, tendencia_s_por_volta=-0.4)
        tipos = [a["tipo"] for a in alertas]
        self.assertIn("gap_abaixo", tipos)
        self.assertIn("aproximacao", tipos)

    def test_alerta_pit_e_troca_de_relacao(self):
        alertas = calculos.alertas_marcado(
            {"nome": "Piloto Marcado", "gap_s": -3.0, "nos_boxes": True},
            anterior={"gap_s": 1.0, "nos_boxes": False},
            config=self.CONFIG)
        tipos = [a["tipo"] for a in alertas]
        self.assertIn("pit_marcado", tipos)
        self.assertIn("troca_relacao", tipos)

    def test_sem_repetir_alerta_de_limiar(self):
        alertas = calculos.alertas_marcado(
            {"nome": "Piloto Marcado", "gap_s": 1.0, "nos_boxes": False},
            anterior={"gap_s": 1.5, "nos_boxes": False}, config=self.CONFIG)
        self.assertNotIn("gap_abaixo", [a["tipo"] for a in alertas])


class TesteEstadoCarroEAlertasCriticos(unittest.TestCase):
    def test_estado_completo_simulado(self):
        estado = calculos.extrair_estado_carro(resumo_simulado())
        self.assertTrue(estado["dano"]["disponivel"])
        self.assertAlmostEqual(estado["dano"]["maximo_pct"], 5.0)
        self.assertEqual(estado["pneus"]["por_roda"]["dianteiro_esquerdo"]
                         ["temperatura_c"], 98)
        self.assertEqual(estado["freios"]["temperatura_max_c"], 640)
        self.assertEqual(estado["motor"]["temperatura_agua_c"], 92)
        self.assertEqual(estado["bateria"]["carga_pct"], 78)

    def test_sem_fonte_fica_null_com_motivo(self):
        estado = calculos.extrair_estado_carro({"calculos": {}})
        self.assertIsNone(estado["dano"]["por_parte_pct"])
        self.assertIn("não expõe", estado["dano"]["motivo"])
        self.assertIsNone(estado["pneus"]["por_roda"])

    def test_alertas_criticos_com_severidade(self):
        resumo = resumo_simulado()
        resumo["telemetria"]["dano"] = {"dianteira": 0.45}
        resumo["pneus"]["dianteiro_esquerdo"]["temperatura_c"] = 130
        resumo["pneus"]["traseiro_direito"]["desgaste_pct"] = 92
        resumo["telemetria"]["temperatura_agua_c"] = 118
        resumo["calculos"]["combustivel"]["voltas_restantes"] = 1.2
        estado = calculos.extrair_estado_carro(resumo)
        alertas = calculos.alertas_condicao(
            estado, config_simulada()["alertas_condicao"])
        por_tipo = {a["tipo"]: a for a in alertas}
        self.assertEqual(por_tipo["dano"]["severidade"], "critico")
        self.assertIn("pneu_quente", por_tipo)
        self.assertEqual(por_tipo["desgaste_pneu"]["severidade"], "critico")
        self.assertEqual(por_tipo["motor_quente"]["severidade"], "critico")
        self.assertEqual(por_tipo["combustivel_baixo"]["severidade"], "critico")


class TesteEventos(unittest.TestCase):
    def test_eventos_por_diferenca(self):
        anterior = {"bandeira": "verde", "bandeiras_setor": [],
                    "safety_car": False, "fcy": False, "nos_boxes": False,
                    "marcado_nos_boxes": False, "marcado_nome": "Piloto Marcado",
                    "penalidades": 0, "clima": "seco", "posicao": 5,
                    "volta": 12, "melhor_volta_s": 110.5}
        atual = dict(anterior, bandeiras_setor=["setor 2"], nos_boxes=True,
                     marcado_nos_boxes=True, penalidades=1, clima="chuva leve",
                     posicao=4, volta=13, melhor_volta_s=110.3)
        tipos = [e["tipo"] for e in calculos.detectar_eventos(anterior, atual)]
        for esperado in ("bandeira_amarela_setor", "entrada_pit", "penalidade",
                         "clima", "troca_posicao", "volta_completada",
                         "melhor_volta"):
            self.assertIn(esperado, tipos)
        self.assertEqual(tipos.count("entrada_pit"), 2)  # piloto e marcado

    def test_sem_fonte_sem_evento_inventado(self):
        retrato = {"bandeira": None, "penalidades": None, "safety_car": None}
        self.assertEqual(calculos.detectar_eventos(retrato, dict(retrato)), [])
        self.assertEqual(calculos.detectar_eventos(None, retrato), [])


class TesteColetor(unittest.TestCase):
    def test_coleta_simulada_gera_engenheiro_json(self):
        with tempfile.TemporaryDirectory() as pasta:
            pasta = Path(pasta)
            resumo = pasta / "resumo.json"
            resumo.write_text(json.dumps(resumo_simulado()), encoding="utf-8")
            # histórico anterior: gap do marcado fechando 0,4s/volta
            historico = pasta / "historico.json"
            historico.write_text(json.dumps({
                "entradas": [
                    {"volta": 10, "gap_marcado_s": 2.0,
                     "marcado_nos_boxes": False},
                    {"volta": 11, "gap_marcado_s": 1.6,
                     "marcado_nos_boxes": False}],
                "ultimo_snapshot": {"posicao": 6, "volta": 11,
                                    "nos_boxes": False,
                                    "marcado_nos_boxes": False,
                                    "clima": "seco",
                                    "melhor_volta_s": 110.5}}),
                encoding="utf-8")
            caminhos = {"resumo": resumo, "saida": pasta / "engenheiro.json",
                        "historico": historico, "eventos": pasta / "eventos.jsonl",
                        "status": pasta / "status.json",
                        "alertas_estado": pasta / "alertas_estado.json",
                        "parar_flag": pasta / "parar.flag"}
            resultado = coletor_engenheiro.coletar(config_simulada(), caminhos)
            self.assertTrue(resultado["jogo_acessivel"])
            self.assertAlmostEqual(resultado["gap_frente"]["gap_s"], 1.2)
            self.assertAlmostEqual(
                resultado["tendencia"]["gap_marcado"]["s_por_volta"], -0.4)
            self.assertEqual(resultado["estrategia"]
                             ["voltas_corrida_estimadas"], 20)
            self.assertTrue(resultado["estado_carro"]["dano"]["disponivel"])
            tipos_alerta = [a["tipo"] for a in resultado["alertas_ativos"]]
            self.assertIn("aproximacao", tipos_alerta)
            tipos_evento = [e["tipo"] for e in resultado["ultimos_eventos"]]
            self.assertIn("troca_posicao", tipos_evento)
            self.assertIn("volta_completada", tipos_evento)
            # campos que a fonte simulada não expõe ficam registrados
            self.assertIn("penalidades", resultado["nao_disponivel"])
            self.assertTrue((pasta / "eventos.jsonl").exists())
            gravado = json.loads((pasta / "engenheiro.json")
                                 .read_text(encoding="utf-8"))
            self.assertEqual(gravado["piloto"]["posicao"], 5)

    def test_jogo_fechado_nao_quebra(self):
        with tempfile.TemporaryDirectory() as pasta:
            pasta = Path(pasta)
            caminhos = {"resumo": pasta / "nao_existe.json",
                        "saida": pasta / "engenheiro.json",
                        "historico": pasta / "historico.json",
                        "eventos": pasta / "eventos.jsonl",
                        "status": pasta / "status.json",
                        "alertas_estado": pasta / "alertas_estado.json",
                        "parar_flag": pasta / "parar.flag"}
            resultado = coletor_engenheiro.coletar(config_simulada(), caminhos)
            self.assertFalse(resultado["jogo_acessivel"])
            self.assertIn("coletor principal", resultado["motivo"])


def _alerta_simples(id_, prioridade, grupo="gap_posicao", severidade=None):
    alerta = {"id": id_, "tipo": id_, "grupo": grupo,
              "prioridade": prioridade, "frase": f"Frase {id_}.",
              "mensagem": f"Frase {id_}.", "dados": {}}
    if severidade is not None:
        alerta["severidade_valor"] = severidade
    return alerta


class TesteSpotter(unittest.TestCase):
    def test_esquerda_direita_dois_lados_e_livre(self):
        esquerda = calculos.avaliar_spotter(
            [{"nome": "A", "lateral_m": -2.0, "longitudinal_m": 1.0}])
        self.assertEqual(esquerda["estado"], "esquerda")
        direita = calculos.avaliar_spotter(
            [{"nome": "B", "lateral_m": 2.5, "longitudinal_m": -2.0}])
        self.assertEqual(direita["estado"], "direita")
        dois = calculos.avaliar_spotter([
            {"nome": "A", "lateral_m": -2.0, "longitudinal_m": 0.0},
            {"nome": "B", "lateral_m": 2.0, "longitudinal_m": 3.0}])
        self.assertEqual(dois["estado"], "dois_lados")
        livre = calculos.avaliar_spotter(
            [{"nome": "C", "lateral_m": -2.0, "longitudinal_m": 30.0}])
        self.assertTrue(livre["disponivel"])
        self.assertEqual(livre["estado"], "livre")

    def test_sem_dado_nao_afirma_lado(self):
        resultado = calculos.avaliar_spotter(
            standings=standings_simulados(), piloto_nome="Piloto Exemplo")
        self.assertFalse(resultado["disponivel"])
        self.assertEqual(resultado["estado"], "nao_disponivel")
        self.assertIn("não expõe", resultado["motivo"])
        # e nenhum alerta de spotter é gerado sem dado
        alertas = calculos.gerar_alertas({"spotter": resultado})
        self.assertEqual([a for a in alertas if a["grupo"] == "spotter"], [])

    def test_spotter_pelos_standings_e_alerta_livre_na_transicao(self):
        standings = standings_simulados()
        standings[3]["lateral_m"] = -1.8
        standings[3]["longitudinal_m"] = 0.5
        resultado = calculos.avaliar_spotter(
            standings=standings, piloto_nome="Piloto Exemplo")
        self.assertEqual(resultado["estado"], "esquerda")
        alertas = calculos.gerar_alertas({"spotter": resultado})
        self.assertEqual(alertas[0]["id"], "spotter_esquerda")
        self.assertEqual(alertas[0]["prioridade"], "critico")
        livre = {"disponivel": True, "estado": "livre",
                 "carros_esquerda": [], "carros_direita": []}
        # livre só avisa na transição (tinha carro ao lado)
        self.assertEqual(calculos.gerar_alertas({"spotter": livre}), [])
        transicao = calculos.gerar_alertas(
            {"spotter": livre, "spotter_anterior": "esquerda"})
        self.assertEqual(transicao[0]["id"], "spotter_livre")


class TesteMotorPrioridadeCooldown(unittest.TestCase):
    def test_critico_passa_na_frente_e_info_suprimido(self):
        alertas = [_alerta_simples("info1", "info"),
                   _alerta_simples("imp1", "importante"),
                   _alerta_simples("crit1", "critico", grupo="bandeiras")]
        ordenados, proxima, estado = calculos.aplicar_prioridade_cooldown(
            alertas, {}, agora_s=1000)
        self.assertEqual([a["id"] for a in ordenados],
                         ["crit1", "imp1", "info1"])
        self.assertEqual(proxima["id"], "crit1")
        self.assertTrue(proxima["interromper"])
        info = [a for a in ordenados if a["id"] == "info1"][0]
        self.assertFalse(info["falar_agora"])
        self.assertEqual(info["motivo_supressao"],
                         "info_suprimido_por_prioritario")

    def test_cooldown_suprime_repeticao_e_libera_apos_tempo(self):
        alerta = _alerta_simples("combustivel_baixo", "importante",
                                 grupo="combustivel_energia", severidade=-2.0)
        _, proxima, estado = calculos.aplicar_prioridade_cooldown(
            [dict(alerta)], {}, agora_s=1000)
        self.assertIsNotNone(proxima)
        # 10 s depois: dentro do cooldown de importante (45 s)
        ordenados, proxima2, estado = calculos.aplicar_prioridade_cooldown(
            [dict(alerta)], estado, agora_s=1010)
        self.assertIsNone(proxima2)
        self.assertEqual(ordenados[0]["motivo_supressao"], "cooldown")
        # depois do cooldown: fala de novo
        _, proxima3, _ = calculos.aplicar_prioridade_cooldown(
            [dict(alerta)], estado, agora_s=1000 + 46)
        self.assertIsNotNone(proxima3)

    def test_piora_fura_cooldown(self):
        _, _, estado = calculos.aplicar_prioridade_cooldown(
            [_alerta_simples("dano", "importante", grupo="danos_condicao",
                             severidade=25)], {}, agora_s=1000)
        # dano piorou de 25 para 45 dentro do cooldown: fala na hora
        _, proxima, _ = calculos.aplicar_prioridade_cooldown(
            [_alerta_simples("dano", "critico", grupo="danos_condicao",
                             severidade=45)], estado, agora_s=1005)
        self.assertIsNotNone(proxima)
        self.assertEqual(proxima["prioridade"], "critico")

    def test_info_suprimido_apos_importante_recente(self):
        _, _, estado = calculos.aplicar_prioridade_cooldown(
            [_alerta_simples("imp1", "importante")], {}, agora_s=1000)
        ordenados, proxima, _ = calculos.aplicar_prioridade_cooldown(
            [_alerta_simples("info1", "info", grupo="tempos_ritmo")],
            estado, agora_s=1010)
        self.assertIsNone(proxima)
        self.assertEqual(ordenados[0]["motivo_supressao"],
                         "info_suprimido_por_prioritario")
        # passado o tempo de supressão, o info fala (sem interromper)
        _, proxima2, _ = calculos.aplicar_prioridade_cooldown(
            [_alerta_simples("info1", "info", grupo="tempos_ritmo")],
            estado, agora_s=1030)
        self.assertIsNotNone(proxima2)
        self.assertFalse(proxima2["interromper"])

    def test_grupo_desligado_e_config_antigo(self):
        config = {"alertas_voz": {"grupos": {"spotter": False,
                                             "clima": False}}}
        contexto = {
            "spotter": {"disponivel": True, "estado": "direita",
                        "carros_esquerda": [], "carros_direita": [{}]},
            "clima": {"condicao": "chuva"},
            "eventos": [{"tipo": "penalidade", "detalhe": "nova"}],
        }
        ids = [a["id"] for a in calculos.gerar_alertas(contexto, config=config)]
        self.assertNotIn("spotter_direita", ids)
        self.assertNotIn("clima_chuva", ids)
        self.assertIn("penalidade_nova", ids)
        # config antigo, sem alertas_voz: padrões, tudo ligado
        ids_antigo = [a["id"] for a in calculos.gerar_alertas(contexto, config={})]
        self.assertIn("spotter_direita", ids_antigo)
        cfg = calculos.normalizar_config_alertas({})
        self.assertTrue(all(cfg["grupos"].values()))
        self.assertTrue(cfg["so_criticos_interrompem"])


class TesteCatalogoAlertas(unittest.TestCase):
    def test_bandeira_pit_combustivel_dano_penalidade_clima(self):
        contexto = {
            "eventos": [
                {"tipo": "bandeira_amarela_setor", "detalhe": "setor 2"},
                {"tipo": "penalidade", "detalhe": "nova penalidade"},
                {"tipo": "clima", "detalhe": "seco -> chuva leve"},
            ],
            "estrategia": {"janela_pit_combustivel": {
                "necessario": True, "volta_mais_cedo": 10,
                "volta_mais_tarde": 14}},
            "piloto": {"volta": 14, "nos_boxes": False},
            "alertas_condicao": [
                {"tipo": "combustivel_baixo", "severidade": "critico",
                 "valor": 1.2, "mensagem": "combustível para 1.2 voltas"},
                {"tipo": "dano", "severidade": "critico", "valor": 45,
                 "mensagem": "dano de 45% em dianteira (limite 20%)"},
            ],
        }
        alertas = calculos.gerar_alertas(contexto)
        por_id = {a["id"]: a for a in alertas}
        for esperado in ("bandeira_amarela_setor", "penalidade_nova",
                         "clima_mudou", "pit_agora", "combustivel_baixo",
                         "dano"):
            self.assertIn(esperado, por_id)
        self.assertEqual(por_id["pit_agora"]["prioridade"], "critico")
        self.assertEqual(por_id["pit_agora"]["grupo"], "pit")
        self.assertIn("1,2", por_id["combustivel_baixo"]["frase"])
        for alerta in alertas:  # todo alerta tem o formato do catálogo
            for campo in ("id", "grupo", "prioridade", "frase", "dados",
                          "tipo", "severidade", "mensagem"):
                self.assertIn(campo, alerta)

    def test_janela_pit_abriu_e_proxima_volta(self):
        base = {"estrategia": {"janela_pit_combustivel": {
            "necessario": True, "volta_mais_cedo": 10, "volta_mais_tarde": 14}}}
        abriu = calculos.gerar_alertas(
            {**base, "piloto": {"volta": 10, "nos_boxes": False}})
        self.assertIn("pit_janela_abriu", [a["id"] for a in abriu])
        proxima = calculos.gerar_alertas(
            {**base, "piloto": {"volta": 13, "nos_boxes": False}})
        self.assertIn("pit_proxima_volta", [a["id"] for a in proxima])

    def test_multiclasse_rapida_atras_lento_frente_e_saindo_pits(self):
        standings = [
            {"posicao": 1, "nome": "Lento Exemplo", "classe": "LMGT3",
             "gap": 10.0, "nos_boxes": False},
            {"posicao": 2, "nome": "Piloto Exemplo", "classe": "Hypercar",
             "gap": 11.0, "nos_boxes": False},
            {"posicao": 3, "nome": "Rapido Exemplo", "classe": "Hypercar",
             "gap": 12.0, "nos_boxes": False},
        ]
        # piloto de LMGT3 com Hypercar colado atrás
        standings_lento = [
            {"posicao": 1, "nome": "Piloto Exemplo", "classe": "LMGT3",
             "gap": 20.0, "nos_boxes": False},
            {"posicao": 2, "nome": "Rapido Exemplo", "classe": "Hypercar",
             "gap": 21.5, "nos_boxes": False},
        ]
        alertas = calculos.gerar_alertas({
            "standings": standings, "piloto_nome": "Piloto Exemplo",
            "carros_saindo_pits": ["Saindo Exemplo"]})
        ids = [a["id"] for a in alertas]
        self.assertIn("carro_lento_frente", ids)
        self.assertIn("carro_saindo_pits", ids)
        alertas2 = calculos.gerar_alertas({
            "standings": standings_lento, "piloto_nome": "Piloto Exemplo"})
        self.assertIn("classe_rapida_aproximando",
                      [a["id"] for a in alertas2])
        # classe desconhecida: não inventa comparação
        sem_classe = calculos.gerar_alertas({
            "standings": [{"posicao": 1, "nome": "Piloto Exemplo", "gap": 0},
                          {"posicao": 2, "nome": "Outro", "gap": 1.0}],
            "piloto_nome": "Piloto Exemplo"})
        self.assertEqual([a for a in sem_classe
                          if a["grupo"] == "multiclasse"], [])

    def test_coletor_gera_proxima_fala_e_estado(self):
        with tempfile.TemporaryDirectory() as pasta:
            pasta = Path(pasta)
            resumo = pasta / "resumo.json"
            resumo.write_text(json.dumps(resumo_simulado()), encoding="utf-8")
            caminhos = {"resumo": resumo, "saida": pasta / "engenheiro.json",
                        "historico": pasta / "historico.json",
                        "eventos": pasta / "eventos.jsonl",
                        "status": pasta / "status.json",
                        "alertas_estado": pasta / "alertas_estado.json",
                        "parar_flag": pasta / "parar.flag"}
            resultado = coletor_engenheiro.coletar(config_simulada(), caminhos)
            self.assertIn("proxima_fala", resultado)
            self.assertIn("spotter", resultado)
            # resumo simulado não tem posição relativa: spotter honesto
            self.assertEqual(resultado["spotter"]["estado"], "nao_disponivel")
            self.assertIn("spotter", resultado["nao_disponivel"])
            self.assertTrue((pasta / "alertas_estado.json").exists())
            if resultado["proxima_fala"] is not None:
                self.assertIn("frase", resultado["proxima_fala"])
            for alerta in resultado["alertas_ativos"]:
                self.assertIn("grupo", alerta)
                self.assertIn("prioridade", alerta)
                self.assertIn("cooldown_s", alerta)


class TesteVendorLocal(unittest.TestCase):
    def test_import_vendor_local_sem_jogo(self):
        # Só import/estrutura: abrir o mmap exige o jogo no Windows.
        import importlib
        pasta_vendor = Path(__file__).resolve().parent / "vendor"
        self.assertTrue((pasta_vendor / "pyLMUSharedMemory"
                         / "License.txt").exists())
        if str(pasta_vendor) not in sys.path:
            sys.path.insert(0, str(pasta_vendor))
        pacote = importlib.import_module("pyLMUSharedMemory")
        lmu_data = importlib.import_module("pyLMUSharedMemory.lmu_data")
        lmu_mmap = importlib.import_module("pyLMUSharedMemory.lmu_mmap")
        self.assertTrue(hasattr(lmu_data, "LMUObjectOut"))
        self.assertTrue(hasattr(lmu_mmap, "MMapControl"))
        self.assertIn("vendor", str(pacote.__file__))

    def test_coletor_usa_vendor_local_com_fallback(self):
        fonte, _ = coletor_engenheiro.tentar_pyLMUSharedMemory(
            {"fontes": {"usar_pyLMUSharedMemory": True}})
        self.assertTrue(fonte["disponivel"])
        self.assertIn("vendor local", fonte["origem"])
        fonte_off, _ = coletor_engenheiro.tentar_pyLMUSharedMemory(
            {"fontes": {"usar_pyLMUSharedMemory": False}})
        self.assertIsNone(fonte_off["disponivel"])



class TestePainelPitWall(unittest.TestCase):
    """Lógica do painel sem display: status, formatação, ações, marcado."""

    def _painel(self):
        import importlib.util
        caminho = Path(__file__).resolve().parent / "painel.pyw"
        spec = importlib.util.spec_from_loader(
            "painel_pitwall",
            importlib.machinery.SourceFileLoader("painel_pitwall", str(caminho)))
        modulo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modulo)
        return modulo

    def test_status_bolinhas_com_prova_fresca(self):
        painel = self._painel()
        agora = datetime.now(timezone.utc)
        iso = agora.isoformat()
        status = painel.avaliar_status(
            engenheiro={"jogo_acessivel": True, "coletado_em": iso,
                        "pista": "Pista Exemplo"},
            resumo={"jogo_acessivel": True, "coletado_em": iso},
            status_coletor={"rodando": True, "atualizado_em": iso},
            status_engenheiro={"estado": "rodando", "heartbeat_em": iso},
            agora=agora)
        self.assertTrue(status["jogo"]["ok"])
        self.assertTrue(status["coletor"]["ok"])
        self.assertTrue(status["engenheiro"]["ok"])
        self.assertEqual(status["jogo"]["cor"], "verde")
        # arquivo velho não finge que está rodando
        velho = "2020-01-01T00:00:00+00:00"
        status2 = painel.avaliar_status(
            engenheiro={"jogo_acessivel": True, "coletado_em": velho},
            resumo={"jogo_acessivel": True, "coletado_em": velho},
            status_coletor={"rodando": True, "atualizado_em": velho},
            status_engenheiro={"estado": "rodando", "heartbeat_em": velho},
            agora=agora)
        self.assertFalse(status2["jogo"]["ok"])
        self.assertFalse(status2["coletor"]["ok"])
        self.assertFalse(status2["engenheiro"]["ok"])
        self.assertEqual(status2["coletor"]["cor"], "vermelha")
        # sem arquivo nenhum: tudo vermelho, sem quebrar
        status3 = painel.avaliar_status(agora=agora)
        self.assertFalse(any(status3[k]["ok"]
                             for k in ("jogo", "coletor", "engenheiro")))

    def test_formatar_resumo_e_ausente(self):
        painel = self._painel()
        texto = painel.formatar_resumo({
            "piloto": {"posicao": 5, "volta": 12},
            "gap_frente": {"gap_s": 1.2, "carro": "Frente Exemplo"},
            "gap_tras": {"gap_s": None, "carro": None},
            "combustivel": {"litros": 45.0, "voltas_restantes": 13.6},
            "energia_virtual": {"pct": 55, "voltas_restantes": 13.8},
            "jogador_marcado": {"nome": "Marcado Exemplo", "gap_s": -2.0},
            "proxima_fala": {"frase": "Carro do seu lado esquerdo."},
            "alertas_ativos": [{"prioridade": "critico",
                                "frase": "Amarela no setor."}],
            "ultimos_eventos": [{"tipo": "clima", "detalhe": "chuva",
                                 "horario": "2026-12-20T10:00:00+00:00"}],
            "estado_carro": {"dano": {"disponivel": False},
                             "pneus": {"por_roda": None},
                             "freios": {"disponivel": False},
                             "motor": {"disponivel": False},
                             "bateria": {"disponivel": False}},
        })
        self.assertEqual(texto["posicao"], "P5")
        self.assertIn("1,2s", texto["gap_frente"])
        self.assertEqual(texto["gap_tras"], "—")
        self.assertIn("13,6 voltas", texto["combustivel"])
        self.assertIn("atrás", texto["marcado"])
        self.assertIn("esquerdo", texto["proxima_fala"])
        self.assertIn("não disponível", texto["estado_carro"][0])
        vazio = painel.formatar_resumo(None)
        self.assertEqual(vazio["posicao"], "—")
        self.assertIn("nada para falar", vazio["proxima_fala"])

    def test_acoes_reutilizam_iniciar_parar_e_salvar_marcado(self):
        painel = self._painel()
        with tempfile.TemporaryDirectory() as pasta:
            pasta = Path(pasta)
            (pasta / "engenheiro-ia").mkdir()
            caminhos = painel.caminhos_painel(pasta / "engenheiro-ia")
            chamadas = []
            resultado = painel.executar_acao(
                "ligar_tudo", caminhos,
                executor=lambda cmd, cwd: chamadas.append(cmd))
            scripts = [Path(cmd[1]).name for cmd in chamadas]
            self.assertEqual(scripts, ["noelle_lmu.py",
                                       "coletor_engenheiro.py",
                                       "ligacao.py", "painel.pyw"])
            self.assertEqual(set(resultado.values()), {"ligado"})
            # desligar confirma (nada rodando) e limpa as flags
            resultado = painel.executar_acao(
                "desligar_tudo", caminhos, espera_max_s=0.5,
                pid_vivo_fn=lambda pid: False)
            self.assertEqual(set(resultado.values()), {"ja_desligado"})
            self.assertIn("já estava desligado",
                          painel.texto_resultado("desligar_tudo", resultado))
            # ligar/desligar parte mexe SÓ naquela parte
            chamadas.clear()
            painel.executar_acao(
                "ligar_coletor", caminhos,
                executor=lambda cmd, cwd: chamadas.append(cmd))
            self.assertEqual([Path(c[1]).name for c in chamadas],
                             ["noelle_lmu.py"])
            with self.assertRaises(ValueError):
                painel.executar_acao("explodir", caminhos,
                                     executor=lambda cmd, cwd: None)
            # marcado: cria config a partir do exemplo e preserva o resto
            caminhos["config_exemplo"].write_text(
                json.dumps({"piloto_nome": "Piloto Exemplo"}),
                encoding="utf-8")
            config = painel.salvar_marcado(caminhos, "Marcado Exemplo", "#7")
            self.assertEqual(config["jogador_marcado"],
                             {"nome": "Marcado Exemplo", "numero": 7})
            self.assertEqual(config["piloto_nome"], "Piloto Exemplo")
            gravado = json.loads(caminhos["config"].read_text(encoding="utf-8"))
            self.assertEqual(gravado["jogador_marcado"]["numero"], 7)


if __name__ == "__main__":
    unittest.main(verbosity=2)
