"""Testes dos alertas expandidos, só com dados simulados.

Rodar:  python teste_alertas_expandidos.py
Cobre: grupos pneus/sessao, travamento de pneus, tempo de volta, setor
lento, amarela por setor, nomes nos gaps/multiclasse, pit aberto/fechado,
formação/largada/última volta, posição ganha/perdida, chuva por
intensidade, pneu frio/quente/desgaste e os campos novos do estado do
carro (carcaça, condição restante, freio na roda, dano de carroceria).
Também: posição/gaps sempre dentro da categoria (carro de outra classe
entre não conta), fala de posição na categoria e limites de pista
(cálculo, evento de ponto novo, alerta de estado e cooldown).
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


def por_id(alertas):
    return {a["id"]: a for a in alertas}


def tempos_simulados():
    # última 1:50,7 contra melhor 1:50,3; perda maior no setor 2 (0,4 s)
    return {"ultima_volta_s": 110.7, "melhor_volta_s": 110.3,
            "ultimo_setor1_s": 35.0, "ultimo_setor2_acumulado_s": 75.6,
            "melhor_volta_setor1_s": 35.0,
            "melhor_volta_setor2_acumulado_s": 75.2,
            "delta_melhor_s": 0.4}


def fonte_travamento(rodas_travadas=1, velocidade_kmh=120, freio=0.9):
    rodas = []
    for i in range(4):
        travada = i < rodas_travadas
        rodas.append({
            "rotacao_rad_s": 5 if travada else 94,
            "raio_m": 0.35,
            "velocidade_solo_longitudinal_m_s": 33.0,
            "temperatura_carcaca_c": 95,
        })
    return {"carro": {"velocidade_kmh": velocidade_kmh,
                      "pedais": {"freio": freio}},
            "pneus": rodas}


def standings_multiclasse():
    # GT do piloto (geral 4, classe 2/3) com Hypercar logo a frente
    # (geral 3) e logo atras (geral 5): vizinhos da classe sao o
    # "GT Frente" (geral 2) e o "GT Tras" (geral 6).
    return [
        {"posicao": 1, "nome": "Hyper A", "classe": "Hypercar",
         "voltas": 12, "gap": 0.0, "nos_boxes": False},
        {"posicao": 2, "nome": "GT Frente", "classe": "LMGT3",
         "voltas": 12, "gap": 10.0, "nos_boxes": False},
        {"posicao": 3, "nome": "Hyper B", "classe": "Hypercar",
         "voltas": 12, "gap": 11.0, "nos_boxes": False},
        {"posicao": 4, "nome": "Piloto Exemplo", "classe": "gt3",
         "voltas": 12, "gap": 12.5, "nos_boxes": False},
        {"posicao": 5, "nome": "Hyper C", "classe": "Hypercar",
         "voltas": 12, "gap": 13.0, "nos_boxes": False},
        {"posicao": 6, "nome": "GT Tras", "classe": "LMGT3",
         "voltas": 12, "gap": 14.5, "nos_boxes": False},
    ]


def limites_simulados(passos_usados=8):
    # 4 passos por ponto, penalidade aos 12 passos = 3 pontos;
    # 8 passos = 2 pontos usados, resta 1.
    return {"passos_usados": passos_usados, "passos_por_ponto": 4,
            "passos_por_penalidade": 12,
            "pontos_usados": passos_usados // 4,
            "pontos_para_penalidade": 3,
            "pontos_restantes": max(3 - passos_usados // 4, 0),
            "passos_restantes": max(12 - passos_usados, 0)}


class TesteGruposELimiares(unittest.TestCase):
    def test_grupos_novos_e_cooldowns_padrao(self):
        self.assertIn("pneus", calculos.GRUPOS_ALERTA)
        self.assertIn("sessao", calculos.GRUPOS_ALERTA)
        self.assertEqual(calculos.COOLDOWN_GRUPO_PADRAO_S["pneus"], 10)
        self.assertEqual(calculos.COOLDOWN_GRUPO_PADRAO_S["sessao"], 30)
        cfg = calculos.normalizar_config_alertas({})
        self.assertTrue(cfg["grupos"]["pneus"])
        self.assertTrue(cfg["grupos"]["sessao"])

    def test_limiares_novos_padrao_e_subdict_travamento(self):
        limiares = calculos.normalizar_config_alertas({})["limiares"]
        self.assertEqual(limiares["setor_lento_acima_s"], 0.25)
        self.assertEqual(limiares["travamento_velocidade_min_kmh"], 40)
        self.assertEqual(limiares["travamento_freio_min"], 0.25)
        self.assertEqual(limiares["travamento_escorregamento_min"], 0.65)
        config = {"alertas_voz": {"limiares": {
            "setor_lento_acima_s": 0.5,
            "travamento": {"velocidade_min_kmh": 60, "freio_min": 0.4,
                           "escorregamento_min": 0.8}}}}
        limiares = calculos.normalizar_config_alertas(config)["limiares"]
        self.assertEqual(limiares["setor_lento_acima_s"], 0.5)
        self.assertEqual(limiares["travamento_velocidade_min_kmh"], 60)
        self.assertEqual(limiares["travamento_freio_min"], 0.4)
        self.assertEqual(limiares["travamento_escorregamento_min"], 0.8)

    def test_grupo_desligado_nao_gera(self):
        config = {"alertas_voz": {"grupos": {"pneus": False,
                                             "sessao": False}}}
        contexto = {
            "travamento_pneus": calculos.avaliar_travamento_pneus(
                fonte_travamento()),
            "eventos": [{"tipo": "largada", "detalhe": "largada",
                         "dados": {}}],
        }
        ids = [a["id"] for a in calculos.gerar_alertas(contexto, config)]
        self.assertNotIn("travamento_pneu", ids)
        self.assertNotIn("largada", ids)


class TesteFormatarTempoVolta(unittest.TestCase):
    def test_formatos(self):
        self.assertEqual(calculos.formatar_tempo_volta(110.3), "1:50,3")
        self.assertEqual(calculos.formatar_tempo_volta(65.04), "1:05,0")
        self.assertEqual(calculos.formatar_tempo_volta(119.96), "2:00,0")
        self.assertEqual(calculos.formatar_tempo_volta(50.3), "0:50,3")
        self.assertIsNone(calculos.formatar_tempo_volta(None))
        self.assertIsNone(calculos.formatar_tempo_volta(0))
        self.assertIsNone(calculos.formatar_tempo_volta("sem tempo"))


class TesteAnalisarSetores(unittest.TestCase):
    def test_perdas_contra_melhor_volta(self):
        analise = calculos.analisar_setores(tempos_simulados())
        self.assertTrue(analise["disponivel"])
        self.assertEqual(analise["referencia"], "melhor_volta")
        self.assertAlmostEqual(analise["ultima"]["setor2_s"], 40.6)
        self.assertAlmostEqual(analise["melhor"]["setor3_s"], 35.1)
        self.assertAlmostEqual(analise["perdas_s"]["setor2"], 0.4)
        self.assertEqual(analise["setor_mais_lento"], 2)
        self.assertAlmostEqual(analise["perda_s"], 0.4)

    def test_fallback_melhores_setores(self):
        tempos = tempos_simulados()
        for chave in ("melhor_volta_setor1_s",
                      "melhor_volta_setor2_acumulado_s"):
            del tempos[chave]
        tempos["melhor_setor1_s"] = 34.9
        tempos["melhor_setor2_acumulado_s"] = 75.2
        analise = calculos.analisar_setores(tempos)
        self.assertTrue(analise["disponivel"])
        self.assertEqual(analise["referencia"], "melhores_setores")
        self.assertAlmostEqual(analise["perdas_s"]["setor1"], 0.1)

    def test_sem_dados_nao_inventa(self):
        for tempos in (None, {}, {"ultima_volta_s": 110.3}):
            analise = calculos.analisar_setores(tempos)
            self.assertFalse(analise["disponivel"])
            self.assertIsNone(analise["setor_mais_lento"])
            self.assertIn("não expõe", analise["motivo"])


class TesteTravamentoPneus(unittest.TestCase):
    def test_roda_travada_por_rotacao(self):
        resultado = calculos.avaliar_travamento_pneus(fonte_travamento())
        self.assertTrue(resultado["disponivel"])
        self.assertTrue(resultado["travando"])
        self.assertEqual(len(resultado["rodas"]), 1)
        roda = resultado["rodas"][0]
        self.assertEqual(roda["roda"], "dianteiro_esquerdo")
        self.assertAlmostEqual(roda["velocidade_roda_m_s"], 1.75)
        self.assertAlmostEqual(roda["velocidade_solo_m_s"], 33.0)
        self.assertGreater(roda["escorregamento"], 0.9)

    def test_escorregamento_sozinho_e_raio_cm_e_contato(self):
        fonte = {"carro": {"velocidade_kmh": 100,
                           "pedais": {"freio": 0.8}},
                 "pneus": {"fl": {"escorregamento_fracao": 0.9},
                           "fr": {"rotacao_rad_s": 80, "raio_cm": 35,
                                  "velocidade_contato_longitudinal_m_s":
                                  28.0}}}
        resultado = calculos.avaliar_travamento_pneus(fonte)
        self.assertTrue(resultado["travando"])
        self.assertEqual([r["roda"] for r in resultado["rodas"]],
                         ["dianteiro_esquerdo"])

    def test_sem_campos_indisponivel_honesto(self):
        resultado = calculos.avaliar_travamento_pneus(
            {"pneus": [{"temperatura_c": 90}] * 4})
        self.assertFalse(resultado["disponivel"])
        self.assertFalse(resultado["travando"])
        self.assertIn("não expõe", resultado["motivo"])
        self.assertFalse(calculos.avaliar_travamento_pneus(None)
                         ["disponivel"])

    def test_freio_solto_e_velocidade_baixa_nao_trava(self):
        sem_freio = calculos.avaliar_travamento_pneus(
            fonte_travamento(freio=0.05))
        self.assertTrue(sem_freio["disponivel"])
        self.assertFalse(sem_freio["travando"])
        devagar = calculos.avaliar_travamento_pneus(
            fonte_travamento(velocidade_kmh=30))
        self.assertFalse(devagar["travando"])

    def test_limiar_configuravel(self):
        fonte = fonte_travamento()
        # com mínimo de 200 km/h, 120 km/h não conta como travamento
        resultado = calculos.avaliar_travamento_pneus(
            fonte, config={"alertas_voz": {"limiares": {
                "travamento_velocidade_min_kmh": 200}}})
        self.assertFalse(resultado["travando"])
        resultado = calculos.avaliar_travamento_pneus(
            fonte, config={"travamento": {"velocidade_min_kmh": 200}})
        self.assertFalse(resultado["travando"])

    def test_alerta_travamento_uma_e_varias_rodas(self):
        uma = por_id(calculos.gerar_alertas({
            "travamento_pneus": calculos.avaliar_travamento_pneus(
                fonte_travamento(1))}))["travamento_pneu"]
        self.assertEqual(uma["grupo"], "pneus")
        self.assertEqual(uma["prioridade"], "importante")
        self.assertEqual(
            uma["frase"],
            "Travamento de pneu na dianteira esquerda. Alivia o freio.")
        duas = por_id(calculos.gerar_alertas({
            "travamento_pneus": calculos.avaliar_travamento_pneus(
                fonte_travamento(2))}))["travamento_pneu"]
        self.assertEqual(duas["prioridade"], "critico")
        self.assertEqual(duas["frase"],
                         "Travamento de pneus. Alivia o freio.")
        self.assertEqual(duas["dados"]["quantidade"], 2)


class TesteEventosExpandidos(unittest.TestCase):
    def test_todo_evento_tem_dados_e_setores_parseados(self):
        eventos = calculos.detectar_eventos(
            {"bandeiras_setor": [], "posicao": 5},
            {"bandeiras_setor": ["setor 2"], "posicao": 5})
        self.assertEqual(eventos[0]["tipo"], "bandeira_amarela_setor")
        self.assertEqual(eventos[0]["dados"]["setores"], [2])
        eventos = calculos.detectar_eventos(
            {"bandeiras_setor": []},
            {"bandeiras_setor": {"1": "amarela", "3": True,
                                 "2": "verde"}})
        self.assertEqual(eventos[0]["dados"]["setores"], [1, 3])
        for evento in eventos:
            self.assertIsInstance(evento["dados"], dict)

    def test_pit_aberto_fechado_so_com_anterior_conhecido(self):
        tipos = [e["tipo"] for e in calculos.detectar_eventos(
            {"pit_aberto": False}, {"pit_aberto": True})]
        self.assertEqual(tipos, ["pit_aberto"])
        tipos = [e["tipo"] for e in calculos.detectar_eventos(
            {"pit_aberto": True}, {"pit_aberto": False})]
        self.assertEqual(tipos, ["pit_fechado"])
        # primeira leitura conhecida não é notícia
        self.assertEqual(calculos.detectar_eventos(
            {"pit_aberto": None}, {"pit_aberto": True}), [])

    def test_formacao_e_largada_por_fase_codigo(self):
        tipos = [e["tipo"] for e in calculos.detectar_eventos(
            {"fase_codigo": 2}, {"fase_codigo": 3})]
        self.assertEqual(tipos, ["volta_formacao"])
        tipos = [e["tipo"] for e in calculos.detectar_eventos(
            {"fase_codigo": 4}, {"fase_codigo": 5})]
        self.assertEqual(tipos, ["largada"])
        # verde depois de amarela geral é relargada, não largada
        tipos = [e["tipo"] for e in calculos.detectar_eventos(
            {"fase_codigo": 6}, {"fase_codigo": 5})]
        self.assertNotIn("largada", tipos)
        tipos = [e["tipo"] for e in calculos.detectar_eventos(
            {"volta_formacao": False}, {"volta_formacao": True})]
        self.assertEqual(tipos, ["volta_formacao"])

    def test_ultima_volta_corrida(self):
        eventos = calculos.detectar_eventos(
            {"ultima_volta_corrida": False},
            {"ultima_volta_corrida": True, "volta": 20})
        self.assertEqual(eventos[0]["tipo"], "ultima_volta_corrida")
        self.assertEqual(eventos[0]["dados"]["volta"], 20)

    def test_posicao_ganha_perdida_mantendo_troca_posicao(self):
        tipos = [e["tipo"] for e in calculos.detectar_eventos(
            {"posicao": 5}, {"posicao": 3})]
        self.assertIn("troca_posicao", tipos)  # compatibilidade
        self.assertIn("posicao_ganha", tipos)
        tipos = [e["tipo"] for e in calculos.detectar_eventos(
            {"posicao": 3}, {"posicao": 5})]
        self.assertIn("posicao_perdida", tipos)

    def test_volta_completada_com_tempos_e_chuva(self):
        eventos = calculos.detectar_eventos(
            {"volta": 12, "melhor_volta_s": 110.5, "chuva_0_a_1": 0.0},
            {"volta": 13, "ultima_volta_s": 110.3,
             "melhor_volta_s": 110.3, "chuva_0_a_1": 0.4})
        por_tipo = {e["tipo"]: e for e in eventos}
        dados = por_tipo["volta_completada"]["dados"]
        self.assertEqual(dados["ultima_volta_s"], 110.3)
        self.assertTrue(dados["foi_melhor_volta"])
        self.assertEqual(por_tipo["clima"]["dados"]["chuva_0_a_1"], 0.4)
        self.assertIn("melhor_volta", por_tipo)


class TesteAlertasSessaoEPosicao(unittest.TestCase):
    def test_frases_de_sessao_e_pit(self):
        contexto = {"eventos": [
            {"tipo": "pit_aberto", "detalhe": "", "dados": {}},
            {"tipo": "pit_fechado", "detalhe": "", "dados": {}},
            {"tipo": "volta_formacao", "detalhe": "", "dados": {}},
            {"tipo": "largada", "detalhe": "", "dados": {}},
            {"tipo": "ultima_volta_corrida", "detalhe": "", "dados": {}},
        ]}
        alertas = por_id(calculos.gerar_alertas(contexto))
        self.assertEqual(alertas["pit_aberto"]["grupo"], "pit")
        self.assertEqual(alertas["pit_aberto"]["frase"],
                         "Boxes abertos. Pit liberado.")
        self.assertEqual(alertas["pit_fechado"]["frase"],
                         "Boxes fechados. Não entra no pit agora.")
        self.assertEqual(alertas["volta_formacao"]["grupo"], "sessao")
        self.assertEqual(alertas["largada"]["frase"],
                         "Largada agora. Boa corrida!")
        self.assertEqual(alertas["ultima_volta_corrida"]["frase"],
                         "Última volta da corrida.")

    def test_sessao_pelo_estado_sem_evento(self):
        alertas = por_id(calculos.gerar_alertas({"sessao_estado": {
            "volta_formacao": True, "ultima_volta_corrida": False}}))
        self.assertIn("volta_formacao", alertas)
        alertas = por_id(calculos.gerar_alertas({"sessao_estado": {
            "ultima_volta_corrida": True, "tempo_restante_s": 95}}))
        self.assertIn("ultima_volta_corrida", alertas)
        # pit aberto é estado normal: sem transição, sem alerta
        alertas = calculos.gerar_alertas(
            {"sessao_estado": {"pit_aberto": True}})
        self.assertNotIn("pit_aberto", [a["id"] for a in alertas])

    def test_posicao_ganha_perdida_sem_duplicar_troca(self):
        eventos = calculos.detectar_eventos({"posicao": 5},
                                            {"posicao": 3})
        alertas = por_id(calculos.gerar_alertas({"eventos": eventos}))
        self.assertEqual(alertas["posicao_ganha"]["frase"],
                         "Você subiu para a posição 3 na sua categoria.")
        self.assertEqual(alertas["posicao_ganha"]["dados"]["escopo"],
                         "classe")
        self.assertNotIn("troca_posicao", alertas)
        eventos = calculos.detectar_eventos({"posicao": 3},
                                            {"posicao": 5})
        alertas = por_id(calculos.gerar_alertas({"eventos": eventos}))
        self.assertEqual(alertas["posicao_perdida"]["frase"],
                         "Você caiu para a posição 5 na sua categoria.")


class TesteAmarelaSetor(unittest.TestCase):
    def test_um_setor_varios_e_sem_setor(self):
        def frase(setores):
            contexto = {"eventos": [{
                "tipo": "bandeira_amarela_setor", "detalhe": "",
                "dados": {"setores": setores}}]}
            return por_id(calculos.gerar_alertas(contexto))[
                "bandeira_amarela_setor"]["frase"]
        self.assertEqual(frase([2]),
                         "Amarela no setor 2. Alivia e não ultrapassa.")
        self.assertEqual(frase([1, 3]),
                         "Amarela nos setores 1 e 3. "
                         "Alivia e não ultrapassa.")
        self.assertEqual(frase([]),
                         "Amarela no setor à frente. "
                         "Alivia e não ultrapassa.")

    def test_estado_bandeiras_setor_sem_evento(self):
        alertas = por_id(calculos.gerar_alertas(
            {"bandeiras_setor": [2], "setor_atual": 1}))
        alerta = alertas["bandeira_amarela_setor"]
        self.assertEqual(alerta["frase"],
                         "Amarela no setor 2. Alivia e não ultrapassa.")
        self.assertEqual(alerta["dados"]["setores"], [2])
        self.assertEqual(alerta["dados"]["setor_atual"], 1)


class TesteTemposESetorLento(unittest.TestCase):
    def contexto_volta(self, tempos):
        return {"eventos": [{"tipo": "volta_completada", "detalhe": "",
                             "dados": {}}],
                "tempos": tempos}

    def test_tempo_volta_com_delta(self):
        alertas = por_id(calculos.gerar_alertas(
            self.contexto_volta(tempos_simulados())))
        tempo = alertas["tempo_volta"]
        self.assertEqual(tempo["grupo"], "tempos_ritmo")
        self.assertEqual(tempo["prioridade"], "info")
        self.assertEqual(
            tempo["frase"],
            "Última volta, 1 minuto, 50 segundos e 7 décimos. Diferença para a melhor, "
            "0,4 segundos.")

    def test_tempo_volta_melhor_volta_sem_duplicar(self):
        tempos = tempos_simulados()
        tempos.update({"ultima_volta_s": 110.3, "delta_melhor_s": 0.0})
        contexto = self.contexto_volta(tempos)
        contexto["eventos"].append(
            {"tipo": "melhor_volta", "detalhe": "",
             "dados": {"melhor_volta_s": 110.3}})
        alertas = por_id(calculos.gerar_alertas(contexto))
        self.assertEqual(alertas["tempo_volta"]["frase"],
                         "Melhor volta, 1 minuto, 50 segundos e 3 décimos. Bom ritmo.")
        self.assertNotIn("melhor_volta", alertas)

    def test_sem_tempos_sem_alerta_de_tempo(self):
        alertas = calculos.gerar_alertas(
            {"eventos": [{"tipo": "volta_completada", "detalhe": "",
                          "dados": {}}]})
        self.assertNotIn("tempo_volta", [a["id"] for a in alertas])

    def test_setor_lento_acima_e_abaixo_do_limiar(self):
        alertas = por_id(calculos.gerar_alertas(
            {"analise_setores": calculos.analisar_setores(
                tempos_simulados())}))
        self.assertEqual(alertas["setor_lento"]["frase"],
                         "Você está perdendo tempo no setor 2, "
                         "0,4 segundos.")
        # perda de 0,4 com limiar de 0,5: não fala
        config = {"alertas_voz": {"limiares": {
            "setor_lento_acima_s": 0.5}}}
        alertas = calculos.gerar_alertas(
            {"tempos": tempos_simulados()}, config)
        self.assertNotIn("setor_lento", [a["id"] for a in alertas])


class TesteNomesNosGaps(unittest.TestCase):
    def test_gap_frente_e_tras_com_nome_e_frase_sem_nome(self):
        alertas = por_id(calculos.gerar_alertas({
            "gap_frente_s": 0.8, "gap_frente_nome": "Frente Exemplo",
            "gap_frente_classe": "Hypercar",
            "gap_tras_s": 0.6, "gap_tras_nome": "Atrás Exemplo",
            "gap_tras_classe": "Hypercar"}))
        frente = alertas["gap_frente_perto"]
        self.assertEqual(frente["frase"],
                         "Você colou em Frente Exemplo: 0,8 segundos.")
        self.assertEqual(frente["dados"]["frase_sem_nome"],
                         "Você colou no da frente: 0,8 segundos.")
        tras = alertas["gap_tras_perto"]
        self.assertEqual(
            tras["frase"],
            "Atrás Exemplo colou atrás: 0,6 segundos. Defende a posição.")
        self.assertIn("Carro colado atrás",
                      tras["dados"]["frase_sem_nome"])

    def test_aproximando_com_nome_dos_dois_lados(self):
        alertas = por_id(calculos.gerar_alertas({
            "gap_frente_s": 1.8, "gap_frente_nome": "Frente Exemplo",
            "tendencia_frente": {"s_por_volta": -0.4},
            "gap_tras_s": 1.9, "gap_tras_nome": "Atrás Exemplo",
            "tendencia_tras": {"s_por_volta": -0.3}}))
        self.assertEqual(
            alertas["carro_frente_aproximando"]["frase"],
            "Você vem chegando em Frente Exemplo: 1,8 segundos "
            "e fechando.")
        self.assertEqual(
            alertas["carro_tras_aproximando"]["frase"],
            "Atrás Exemplo vem chegando atrás: 1,9 segundos e fechando.")
        self.assertIn("frase_sem_nome",
                      alertas["carro_tras_aproximando"]["dados"])

    def test_sem_nome_mantem_frase_generica(self):
        alertas = por_id(calculos.gerar_alertas({"gap_frente_s": 0.8}))
        self.assertEqual(alertas["gap_frente_perto"]["frase"],
                         "Você colou no da frente: 0,8 segundos.")


class TesteMulticlasseComNome(unittest.TestCase):
    def test_classe_rapida_com_nome_e_classe(self):
        standings = [
            {"posicao": 1, "nome": "Piloto Exemplo", "classe": "LMGT3",
             "gap": 20.0},
            {"posicao": 2, "nome": "Rápido Exemplo", "classe": "Hypercar",
             "gap": 22.0},
        ]
        alertas = por_id(calculos.gerar_alertas({
            "standings": standings, "piloto_nome": "Piloto Exemplo"}))
        alerta = alertas["classe_rapida_aproximando"]
        self.assertEqual(
            alerta["frase"],
            "Hypercar de Rápido Exemplo chegando atrás, 2,0 segundos. "
            "Deixa espaço na próxima reta.")
        self.assertEqual(
            alerta["dados"]["frase_sem_nome"],
            "Classe rápida chegando atrás, 2,0 segundos. "
            "Deixa espaço na próxima reta.")

    def test_carro_lento_e_saindo_pits_com_detalhes(self):
        standings = [
            {"posicao": 1, "nome": "Lento Exemplo", "classe": "LMGT3",
             "gap": 10.0},
            {"posicao": 2, "nome": "Piloto Exemplo", "classe": "Hypercar",
             "gap": 11.0},
        ]
        alertas = por_id(calculos.gerar_alertas({
            "standings": standings, "piloto_nome": "Piloto Exemplo",
            "carros_saindo_pits_detalhes": [
                {"nome": "Saindo Exemplo", "classe": "LMP2"}]}))
        self.assertEqual(
            alertas["carro_lento_frente"]["frase"],
            "LMGT3 de Lento Exemplo à frente, 1,0 segundos. "
            "Prepara a passagem com calma.")
        saindo = alertas["carro_saindo_pits"]
        self.assertEqual(
            saindo["frase"],
            "LMP2 de Saindo Exemplo saindo dos boxes agora. "
            "Olho na saída do pit.")
        self.assertEqual(saindo["dados"]["frase_sem_nome"],
                         "Carro saindo dos boxes agora. "
                         "Olho na saída do pit.")


class TestePneuFrioQuenteDesgaste(unittest.TestCase):
    def test_grupo_pneus_frase_curta_e_dados(self):
        contexto = {"alertas_condicao": [
            {"tipo": "pneu_frio", "severidade": "info", "valor": 52,
             "roda": "dianteiro_esquerdo",
             "mensagem": "pneu dianteiro esquerdo a 52°C (abaixo de 70°C)"},
            {"tipo": "pneu_quente", "severidade": "aviso", "valor": 131,
             "roda": "traseiro_direito",
             "mensagem": "pneu traseiro direito a 131°C (acima de 115°C)"},
            {"tipo": "desgaste_pneu", "severidade": "critico", "valor": 92,
             "roda": "dianteiro_direito",
             "mensagem": "pneu dianteiro direito com 92% de desgaste"},
        ]}
        alertas = por_id(calculos.gerar_alertas(contexto))
        frio = alertas["pneu_frio"]
        self.assertEqual(frio["grupo"], "pneus")
        self.assertEqual(frio["frase"],
                         "Pneu dianteiro esquerdo frio, 52 graus. "
                         "Aquece com calma.")
        self.assertEqual(frio["dados"]["roda"], "dianteiro_esquerdo")
        self.assertEqual(frio["dados"]["valor"], 52)
        self.assertEqual(alertas["pneu_quente"]["frase"],
                         "Pneu traseiro direito quente, 131 graus. "
                         "Alivia nas curvas.")
        desgaste = alertas["desgaste_pneu"]
        self.assertEqual(desgaste["grupo"], "pneus")
        self.assertEqual(desgaste["prioridade"], "critico")
        self.assertEqual(desgaste["frase"],
                         "Pneu dianteiro direito desgastado, 92 por cento. "
                         "Prepara a troca.")

    def test_roda_lida_da_mensagem_legada(self):
        contexto = {"alertas_condicao": [
            {"tipo": "pneu_frio", "severidade": "info", "valor": 52,
             "mensagem": "pneu traseiro esquerdo a 52°C (abaixo de 70°C)"}]}
        alerta = por_id(calculos.gerar_alertas(contexto))["pneu_frio"]
        self.assertEqual(alerta["dados"]["roda"], "traseiro_esquerdo")


class TesteChuvaPorIntensidade(unittest.TestCase):
    def test_chuva_leve_forte_e_aumento_forte(self):
        leve = por_id(calculos.gerar_alertas(
            {"clima": {"chuva_0_a_1": 0.2}}))["clima_chuva"]
        self.assertEqual(leve["frase"],
                         "Pista com chuva. Freia mais cedo e evita a zebra.")
        forte = por_id(calculos.gerar_alertas(
            {"clima": {"chuva_0_a_1": 0.8}}))["chuva_forte"]
        self.assertEqual(forte["grupo"], "clima")
        aumento = por_id(calculos.gerar_alertas({
            "clima": {"chuva_0_a_1": 0.4},
            "clima_anterior": {"chuva_0_a_1": 0.05}}))["chuva_forte"]
        self.assertAlmostEqual(aumento["dados"]["chuva_0_a_1"], 0.4)
        # seco ou quase: nenhum alerta de chuva
        ids = [a["id"] for a in calculos.gerar_alertas(
            {"clima": {"chuva_0_a_1": 0.03}})]
        self.assertNotIn("clima_chuva", ids)
        self.assertNotIn("chuva_forte", ids)

    def test_evento_clima_com_numero_nao_duplica(self):
        eventos = calculos.detectar_eventos(
            {"clima": "seco", "chuva_0_a_1": 0.0},
            {"clima": "chuva", "chuva_0_a_1": 0.3})
        ids = [a["id"] for a in calculos.gerar_alertas(
            {"eventos": eventos, "clima": {"chuva_0_a_1": 0.3}})]
        self.assertIn("clima_chuva", ids)
        self.assertNotIn("clima_mudou", ids)


class TesteEstadoCarroCamposNovos(unittest.TestCase):
    def test_carcaca_condicao_restante_e_freio_na_roda(self):
        resumo = {"pneus": [
            {"temperatura_carcaca_c": 88, "condicao_restante_fracao": 0.82,
             "temperatura_freio_c": 640},
            {"temperatura_carcaca_c": 90, "condicao_restante_fracao": 0.8,
             "temperatura_freio_c": 655},
            {"temperatura_c": 85, "desgaste_pct": 25},
            {"temperatura_c": 86, "desgaste_pct": 24},
        ]}
        estado = calculos.extrair_estado_carro(resumo)
        roda = estado["pneus"]["por_roda"]["dianteiro_esquerdo"]
        self.assertEqual(roda["temperatura_c"], 88)
        self.assertAlmostEqual(roda["desgaste_pct"], 18.0)
        self.assertTrue(estado["freios"]["disponivel"])
        self.assertEqual(estado["freios"]["temperatura_max_c"], 655)
        self.assertEqual(
            estado["freios"]["por_roda_c"]["dianteiro_direito"], 655)

    def test_dano_carroceria_0_a_2(self):
        resumo = {"telemetria": {
            "danos_carroceria_0_a_2": [0, 1, 2, 0.5, 0, 0, 0, 0]}}
        estado = calculos.extrair_estado_carro(resumo)
        self.assertTrue(estado["dano"]["disponivel"])
        self.assertEqual(estado["dano"]["por_parte_pct"]["posicao_2"], 50.0)
        self.assertEqual(estado["dano"]["por_parte_pct"]["posicao_3"], 100.0)
        self.assertEqual(estado["dano"]["maximo_pct"], 100.0)
        # dano direto tem preferência sobre a lista de carroceria
        resumo["telemetria"]["dano"] = {"dianteira": 0.1}
        estado = calculos.extrair_estado_carro(resumo)
        self.assertEqual(estado["dano"]["por_parte_pct"],
                         {"dianteira": 10.0})

    def test_alertas_condicao_traz_roda(self):
        estado = {"pneus": {"por_roda": {
            "dianteiro_esquerdo": {"temperatura_c": 50,
                                   "desgaste_pct": 90}}}}
        config = {"pneu_temp_min_c": 70, "desgaste_acima_pct": 70}
        alertas = calculos.alertas_condicao(estado, config)
        self.assertTrue(all(a.get("roda") == "dianteiro_esquerdo"
                            for a in alertas))


class TesteSpotterComNomes(unittest.TestCase):
    def test_frase_fixa_e_nomes_nos_dados(self):
        spotter = calculos.avaliar_spotter(
            [{"nome": "Lado Exemplo", "lateral_m": -2.0,
              "longitudinal_m": 1.0}])
        alerta = calculos.gerar_alertas({"spotter": spotter})[0]
        self.assertEqual(alerta["id"], "spotter_esquerda")
        self.assertEqual(alerta["frase"],
                         "Carro do seu lado esquerdo. Segura a linha.")
        self.assertEqual(alerta["dados"]["carros_esquerda"][0]["nome"],
                         "Lado Exemplo")


class TestePosicaoEGapPorCategoria(unittest.TestCase):
    def test_posicao_classe_ignora_outra_classe(self):
        resultado = calculos.posicao_classe(
            standings_multiclasse(), nome="Piloto Exemplo")
        self.assertTrue(resultado["disponivel"])
        self.assertEqual(resultado["posicao_classe"], 2)
        self.assertEqual(resultado["total_classe"], 3)
        self.assertEqual(resultado["posicao_geral"], 4)
        # gt3 e LMGT3 sao a mesma categoria comparavel
        self.assertEqual(calculos.normalizar_classe(" LM GT3 "), "lmgt3")
        self.assertEqual(calculos.normalizar_classe("gt3"), "lmgt3")
        self.assertEqual(calculos.normalizar_classe("LMDh"), "hypercar")
        self.assertIsNone(calculos.normalizar_classe(""))
        self.assertIsNone(calculos.normalizar_classe(None))
        self.assertEqual(
            [c["nome"] for c in calculos.filtrar_standings_classe(
                standings_multiclasse(), "GT3")],
            ["GT Frente", "Piloto Exemplo", "GT Tras"])

    def test_gap_frente_tras_so_classe_carro_entre_nao_conta(self):
        resultado = calculos.gap_frente_tras_classe(
            standings_multiclasse(), piloto_nome="Piloto Exemplo")
        self.assertEqual(resultado["escopo"], "classe")
        self.assertEqual(resultado["posicao_classe"], 2)
        self.assertEqual(resultado["carro_frente"]["nome"], "GT Frente")
        self.assertEqual(resultado["carro_frente"]["posicao_classe"], 1)
        self.assertAlmostEqual(resultado["gap_frente_s"], 2.5)
        self.assertEqual(resultado["carro_tras"]["nome"], "GT Tras")
        self.assertEqual(resultado["carro_tras"]["posicao_classe"], 3)
        self.assertAlmostEqual(resultado["gap_tras_s"], 2.0)

    def test_gap_classe_so_com_intervalos_soma_os_do_meio(self):
        # sem gap p/ lider: intervalo do piloto (1,5) e ate o Hypercar
        # da frente, nao ate o GT Frente; soma 1,0 + 1,5 = 2,5.
        standings = [
            {"posicao": 1, "nome": "Hyper A", "classe": "Hypercar",
             "intervalo": 0},
            {"posicao": 2, "nome": "GT Frente", "classe": "LMGT3",
             "intervalo": 10.0},
            {"posicao": 3, "nome": "Hyper B", "classe": "Hypercar",
             "intervalo": 1.0},
            {"posicao": 4, "nome": "Piloto Exemplo", "classe": "LMGT3",
             "intervalo": 1.5},
            {"posicao": 5, "nome": "Hyper C", "classe": "Hypercar",
             "intervalo": 0.5},
            {"posicao": 6, "nome": "GT Tras", "classe": "LMGT3",
             "intervalo": 1.5},
        ]
        resultado = calculos.gap_frente_tras_classe(
            standings, piloto_nome="Piloto Exemplo")
        self.assertAlmostEqual(resultado["gap_frente_s"], 2.5)
        self.assertAlmostEqual(resultado["gap_tras_s"], 2.0)

    def test_classe_desconhecida_nao_usa_geral(self):
        standings = [{"posicao": 1, "nome": "A", "gap": 0},
                     {"posicao": 2, "nome": "Piloto Exemplo", "gap": 1.0},
                     {"posicao": 3, "nome": "B", "gap": 2.0}]
        posicao = calculos.posicao_classe(standings,
                                          nome="Piloto Exemplo")
        self.assertFalse(posicao["disponivel"])
        self.assertIsNone(posicao["posicao_classe"])
        self.assertIn("classe", posicao["motivo"])
        gaps = calculos.gap_frente_tras_classe(
            standings, piloto_nome="Piloto Exemplo")
        self.assertIsNone(gaps["gap_frente_s"])
        self.assertIsNone(gaps["carro_frente"])
        self.assertIn("classe", gaps["motivo"])
        # funcao legada sem somente_classe mantem o comportamento antigo
        legado = calculos.gap_frente_tras(standings,
                                          piloto_nome="Piloto Exemplo")
        self.assertAlmostEqual(legado["gap_frente_s"], 1.0)
        # classe conhecida por outra fonte (telemetria) resolve
        gaps = calculos.gap_frente_tras_classe(
            standings_multiclasse(), piloto_nome="Piloto Exemplo",
            piloto_classe="LMGT3")
        self.assertEqual(gaps["posicao_classe"], 2)

    def test_marcado_posicao_na_classe_dele_gap_tempo_real(self):
        resultado = calculos.gap_para_marcado(
            standings_multiclasse(), piloto_nome="Piloto Exemplo",
            marcado_nome="Hyper B")
        # Hyper B: geral 3, mas 2o dos 3 Hypercar; gap real 1,5s
        self.assertEqual(resultado["posicao_classe_marcado"], 2)
        self.assertEqual(resultado["total_classe_marcado"], 3)
        self.assertEqual(resultado["posicao_geral_marcado"], 3)
        self.assertEqual(resultado["posicao_classe_piloto"], 2)
        self.assertAlmostEqual(resultado["gap_marcado_s"], 1.5)
        self.assertEqual(resultado["relacao"], "frente")

    def test_alerta_gap_nome_do_vizinho_da_classe(self):
        # gap colado sem nome no contexto: o nome vem do vizinho da
        # classe (GT Frente), nao do Hypercar logo a frente na geral
        alertas = por_id(calculos.gerar_alertas({
            "standings": standings_multiclasse(),
            "piloto_nome": "Piloto Exemplo", "piloto_posicao": 2,
            "piloto_posicao_geral": 4, "piloto_classe": "LMGT3",
            "gap_frente_s": 0.8}))
        alerta = alertas["gap_frente_perto"]
        self.assertEqual(alerta["frase"],
                         "Você colou em GT Frente: 0,8 segundos.")
        self.assertEqual(alerta["dados"]["escopo"], "classe")

    def test_evento_posicao_usa_posicao_classe(self):
        # geral mudou (4 -> 3, passou um Hypercar) mas a classe nao:
        # nenhum evento de posicao
        eventos = calculos.detectar_eventos(
            {"posicao": 2, "posicao_classe": 2, "posicao_geral": 4},
            {"posicao": 2, "posicao_classe": 2, "posicao_geral": 3})
        self.assertEqual(eventos, [])
        eventos = calculos.detectar_eventos(
            {"posicao_classe": 3, "total_classe": 5, "classe": "LMGT3"},
            {"posicao_classe": 2, "total_classe": 5, "classe": "LMGT3"})
        ganha = [e for e in eventos if e["tipo"] == "posicao_ganha"][0]
        self.assertEqual(ganha["dados"]["posicao_classe"], 2)
        self.assertEqual(ganha["dados"]["escopo"], "classe")
        alerta = por_id(calculos.gerar_alertas(
            {"eventos": eventos}))["posicao_ganha"]
        self.assertEqual(
            alerta["frase"],
            "Você subiu para a posição 2 na sua categoria.")


class TesteLimitesPista(unittest.TestCase):
    def test_calculo_pontos_e_restantes(self):
        resultado = calculos.avaliar_limites_pista(
            {"telemetria": {"carro": {
                "limites_pista": limites_simulados(8)}}})
        self.assertTrue(resultado["disponivel"])
        self.assertEqual(resultado["usados"], 2)
        self.assertEqual(resultado["para_penalidade"], 3)
        self.assertEqual(resultado["restantes"], 1)
        self.assertEqual(resultado["passos_usados"], 8)
        self.assertEqual(resultado["passos_restantes"], 4)
        # campos crus da memoria compartilhada tambem servem
        cru = calculos.avaliar_limites_pista({
            "mTrackLimitsSteps": 12, "mTrackLimitsStepsPerPoint": 4,
            "mTrackLimitsStepsPerPenalty": 12})
        self.assertEqual(cru["usados"], 3)
        self.assertEqual(cru["restantes"], 0)

    def test_sem_dado_ou_sem_limiar_indisponivel_honesto(self):
        for fonte in (None, {}, {"passos_usados": 8},
                      {"passos_usados": 8, "passos_por_ponto": 4,
                       "passos_por_penalidade": 0}):
            resultado = calculos.avaliar_limites_pista(fonte)
            self.assertFalse(resultado["disponivel"])
            self.assertIsNone(resultado["restantes"])
            self.assertIn("não expõe", resultado["motivo"])

    def test_evento_ponto_novo_com_usados_e_restantes(self):
        eventos = calculos.detectar_eventos(
            {"limites_pista": limites_simulados(4),
             "limites_pista_passos": 4, "limites_pista_pontos": 1},
            {"limites_pista": limites_simulados(8),
             "limites_pista_passos": 8, "limites_pista_pontos": 2})
        self.assertEqual([e["tipo"] for e in eventos], ["limite_pista"])
        dados = eventos[0]["dados"]
        self.assertEqual(dados["usados"], 2)
        self.assertEqual(dados["restantes"], 1)
        self.assertEqual(dados["para_penalidade"], 3)
        # passo parcial sem fechar ponto nao gera evento; primeira
        # leitura conhecida tambem nao
        self.assertEqual(calculos.detectar_eventos(
            {"limites_pista": limites_simulados(8)},
            {"limites_pista": limites_simulados(10)}), [])
        self.assertEqual(calculos.detectar_eventos(
            {"limites_pista": None},
            {"limites_pista": limites_simulados(8)}), [])

    def test_alerta_aumento_frase_e_prioridades(self):
        def alerta_de(passos_antes, passos_agora):
            eventos = calculos.detectar_eventos(
                {"limites_pista": limites_simulados(passos_antes)},
                {"limites_pista": limites_simulados(passos_agora)})
            return por_id(calculos.gerar_alertas(
                {"eventos": eventos}))["limite_pista"]
        # 2 de 3, resta 1: importante, frase exata do combinado
        alerta = alerta_de(4, 8)
        self.assertEqual(alerta["grupo"], "limites_pista")
        self.assertEqual(alerta["prioridade"], "importante")
        self.assertEqual(
            alerta["frase"],
            "Limite de pista registrado. Você usou 2 de 3 pontos. "
            "Resta 1 antes da penalidade.")
        # com folga (1 de 3): info
        alerta = alerta_de(0, 4)
        self.assertEqual(alerta["prioridade"], "info")
        self.assertIn("Restam 2 antes da penalidade.", alerta["frase"])
        # esgotou: critico
        alerta = alerta_de(8, 12)
        self.assertEqual(alerta["prioridade"], "critico")
        self.assertEqual(
            alerta["frase"],
            "Limites de pista esgotados. Próximo é penalidade.")

    def test_alerta_estado_restando_pouco_e_grupo_desligado(self):
        alertas = por_id(calculos.gerar_alertas(
            {"limites_pista": limites_simulados(8)}))
        alerta = alertas["limite_pista"]
        self.assertEqual(alerta["prioridade"], "importante")
        self.assertIn("resta 1 ponto", alerta["frase"])
        # restando 2: estado nao fala
        ids = [a["id"] for a in calculos.gerar_alertas(
            {"limites_pista": limites_simulados(4)})]
        self.assertNotIn("limite_pista", ids)
        # esgotado pelo estado: critico
        alerta = por_id(calculos.gerar_alertas(
            {"limites_pista": limites_simulados(12)}))["limite_pista"]
        self.assertEqual(alerta["prioridade"], "critico")
        # grupo novo desligado nao gera; grupo ausente vale ligado
        self.assertIn("limites_pista", calculos.GRUPOS_ALERTA)
        cfg = calculos.normalizar_config_alertas({})
        self.assertTrue(cfg["grupos"]["limites_pista"])
        config = {"alertas_voz": {"grupos": {"limites_pista": False}}}
        self.assertEqual(calculos.gerar_alertas(
            {"limites_pista": limites_simulados(12)}, config), [])

    def test_cooldown_estado_e_piora_fura(self):
        alertas = calculos.gerar_alertas(
            {"limites_pista": limites_simulados(8)})
        _ordenados, fala, estado = calculos.aplicar_prioridade_cooldown(
            alertas, agora_s=1000)
        self.assertEqual(fala["id"], "limite_pista")
        # mesmo estado 10s depois: cooldown segura
        _ordenados, fala, estado = calculos.aplicar_prioridade_cooldown(
            calculos.gerar_alertas(
                {"limites_pista": limites_simulados(8)}),
            estado_anterior=estado, agora_s=1010)
        self.assertIsNone(fala)
        # piorou (esgotou): fura o cooldown na hora
        eventos = calculos.detectar_eventos(
            {"limites_pista": limites_simulados(8)},
            {"limites_pista": limites_simulados(12)})
        _ordenados, fala, _estado = calculos.aplicar_prioridade_cooldown(
            calculos.gerar_alertas({"eventos": eventos}),
            estado_anterior=estado, agora_s=1015)
        self.assertEqual(fala["id"], "limite_pista")
        self.assertEqual(fala["prioridade"], "critico")


class TesteColetorCategoriaELimites(unittest.TestCase):
    def _coletar(self, pasta, resumo, historico=None):
        pasta = Path(pasta)
        caminho_resumo = pasta / "resumo.json"
        caminho_resumo.write_text(json.dumps(resumo), encoding="utf-8")
        caminho_historico = pasta / "historico.json"
        if historico is not None:
            caminho_historico.write_text(json.dumps(historico),
                                         encoding="utf-8")
        caminhos = {"resumo": caminho_resumo,
                    "saida": pasta / "engenheiro.json",
                    "historico": caminho_historico,
                    "eventos": pasta / "eventos.jsonl",
                    "alertas_estado": pasta / "alertas_estado.json"}
        config = {"piloto_nome": "Piloto Exemplo",
                  "jogador_marcado": {"nome": "Hyper B"},
                  "fontes": {"usar_pyLMUSharedMemory": False}}
        resultado = coletor_engenheiro.coletar(config, caminhos)
        gravado_historico = json.loads(
            caminho_historico.read_text(encoding="utf-8"))
        return resultado, gravado_historico

    def _resumo(self, com_classe=True, com_limites=True):
        standings = standings_multiclasse()
        for carro in standings:
            carro["voltas"] = 12
            if not com_classe:
                carro.pop("classe")
        carro_tel = {"posicao": 4, "voltas_completadas": 12,
                     "nos_boxes": False}
        if com_classe:
            carro_tel["classe"] = "LMGT3"
        if com_limites:
            carro_tel["limites_pista"] = limites_simulados(8)
        return {
            "coletado_em": datetime.now(timezone.utc).astimezone()
                           .isoformat(),
            "jogo_acessivel": True, "sessao": "Corrida",
            "pista": "Pista Exemplo", "tempo_restante_s": 1200,
            "piloto": "Piloto Exemplo",
            "carro_piloto": {"posicao": 4, "volta": 12,
                             "nos_boxes": False,
                             **({"classe": "LMGT3"} if com_classe else {})},
            "clima": {"condicao": "seco"},
            "telemetria": {"ok": True, "carro": carro_tel},
            "standings": standings,
        }

    def test_base_posicao_gap_marcado_e_limites_na_categoria(self):
        with tempfile.TemporaryDirectory() as pasta:
            # historico geral antigo nao mistura na tendencia frente/tras
            historico = {"entradas": [
                {"volta": 10, "posicao": 6, "gap_frente_s": 9.0,
                 "gap_tras_s": 9.0, "gap_marcado_s": 2.0},
                {"volta": 11, "posicao": 5, "gap_frente_s": 8.0,
                 "gap_tras_s": 8.0, "gap_marcado_s": 1.8}],
                "ultimo_snapshot": {"posicao": 2, "posicao_classe": 2,
                                    "volta": 11, "clima": "seco",
                                    "limites_pista": limites_simulados(4),
                                    "limites_pista_passos": 4,
                                    "limites_pista_pontos": 1}}
            resultado, gravado = self._coletar(
                pasta, self._resumo(), historico)
        piloto = resultado["piloto"]
        self.assertEqual(piloto["posicao"], 2)        # categoria
        self.assertEqual(piloto["posicao_classe"], 2)
        self.assertEqual(piloto["total_classe"], 3)
        self.assertEqual(piloto["posicao_geral"], 4)  # so tecnico
        self.assertEqual(resultado["gap_frente"]["nome"], "GT Frente")
        self.assertAlmostEqual(resultado["gap_frente"]["gap_s"], 2.5)
        self.assertEqual(resultado["gap_tras"]["nome"], "GT Tras")
        marcado = resultado["jogador_marcado"]
        self.assertEqual(marcado["posicao"], 2)  # 2o Hypercar
        self.assertEqual(marcado["total_classe"], 3)
        self.assertAlmostEqual(marcado["gap_s"], 1.5)
        limites = resultado["limites_pista"]
        self.assertTrue(limites["disponivel"])
        self.assertEqual(limites["usados"], 2)
        self.assertEqual(limites["restantes"], 1)
        self.assertNotIn("limites_pista", resultado["nao_disponivel"])
        self.assertNotIn("posicao_classe", resultado["nao_disponivel"])
        # ponto novo virou evento + alerta do grupo limites_pista
        tipos = [e["tipo"] for e in resultado["ultimos_eventos"]]
        self.assertIn("limite_pista", tipos)
        alertas = por_id(resultado["alertas_ativos"])
        self.assertEqual(alertas["limite_pista"]["grupo"],
                         "limites_pista")
        self.assertIn("Você usou 2 de 3 pontos",
                      alertas["limite_pista"]["frase"])
        # snapshot e entrada novos com escopo classe
        snapshot = gravado["ultimo_snapshot"]
        self.assertEqual(snapshot["posicao"], 2)
        self.assertEqual(snapshot["posicao_classe"], 2)
        self.assertEqual(snapshot["limites_pista_passos"], 8)
        self.assertEqual(snapshot["limites_pista_pontos"], 2)
        entrada = gravado["entradas"][-1]
        self.assertEqual(entrada["escopo"], "classe")
        self.assertEqual(entrada["posicao_classe"], 2)
        # tendencia frente/tras so da entrada classe (1 amostra);
        # as antigas gerais (9,0/8,0) nao entram na serie
        self.assertEqual(
            resultado["tendencia"]["gap_frente"]["amostras"], 1)
        self.assertIsNone(
            resultado["tendencia"]["gap_frente"]["s_por_volta"])

    def test_classe_e_limites_desconhecidos_nao_disponivel(self):
        with tempfile.TemporaryDirectory() as pasta:
            resultado, _gravado = self._coletar(
                pasta, self._resumo(com_classe=False, com_limites=False))
        self.assertIsNone(resultado["piloto"]["posicao"])
        self.assertIsNone(resultado["piloto"]["posicao_classe"])
        self.assertEqual(resultado["piloto"]["posicao_geral"], 4)
        self.assertIn("posicao_classe", resultado["nao_disponivel"])
        self.assertIn("classe", resultado["nao_disponivel_motivos"]
                      ["posicao_classe"])
        self.assertIsNone(resultado["gap_frente"]["gap_s"])
        self.assertFalse(resultado["limites_pista"]["disponivel"])
        self.assertIn("limites_pista", resultado["nao_disponivel"])
        self.assertIn("limites de pista",
                      resultado["nao_disponivel_motivos"]["limites_pista"])



if __name__ == "__main__":
    unittest.main(verbosity=2)
