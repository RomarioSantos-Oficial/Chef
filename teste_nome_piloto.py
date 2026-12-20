"""Testes do nome do piloto (capturado da sessão x apelido), simulados.

Rodar:  python teste_nome_piloto.py
Não precisa do jogo, de internet nem de nenhuma biblioteca externa.

Cobre: captura do nome (resumo/carro/telemetria/standings), apelido
com prioridade (config piloto.apelido), sem nome = fala sem nome,
alertas com nome só onde faz sentido + frase_sem_nome, boas-vindas
com nome, painel (texto do piloto + salvar apelido) e voz gravada
(trechos com nome na mesma voz ou genérica sem nome, sem misturar).
"""

import importlib.machinery
import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import calculos
import coletor_engenheiro
import ligacao
import voz_alertas


def _carregar_painel():
    caminho = Path(__file__).resolve().parent / "painel.pyw"
    spec = importlib.util.spec_from_loader(
        "painel_pitwall",
        importlib.machinery.SourceFileLoader("painel_pitwall", str(caminho)))
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


painel = _carregar_painel()


def resumo_simulado(**extra):
    resumo = {
        "coletado_em": datetime.now(timezone.utc).astimezone().isoformat(),
        "jogo_acessivel": True,
        "sessao": "Corrida",
        "pista": "Pista Exemplo",
        "fase": "corrida",
        "tempo_restante_s": 1200,
        "numero_de_carros": 3,
        "piloto": "Piloto Exemplo",
        "no_carro": True,
        "carro_piloto": {"posicao": 2, "classe": "Hypercar",
                         "carro": "Carro Exemplo", "nos_boxes": False,
                         "melhor_volta": 110.3, "volta": 12},
        "standings": [
            {"posicao": 1, "nome": "Líder Exemplo", "classe": "Hypercar",
             "voltas": 12, "gap": 0.0, "nos_boxes": False},
            {"posicao": 2, "nome": "Piloto Exemplo", "classe": "Hypercar",
             "voltas": 12, "gap": 1.2, "nos_boxes": False,
             "jogador": True},
            {"posicao": 3, "nome": "Atrás Exemplo", "classe": "Hypercar",
             "voltas": 12, "gap": 2.4, "nos_boxes": False},
        ],
    }
    resumo.update(extra)
    return resumo


def coletar_simulado(resumo, config=None):
    with tempfile.TemporaryDirectory() as tmp:
        pasta = Path(tmp)
        (pasta / "resumo.json").write_text(
            json.dumps(resumo, ensure_ascii=False), encoding="utf-8")
        caminhos = {
            "resumo": pasta / "resumo.json",
            "saida": pasta / "engenheiro.json",
            "historico": pasta / "historico.json",
            "eventos": pasta / "eventos.jsonl",
            "alertas_estado": pasta / "alertas_estado.json",
        }
        cfg = {"fontes": {"usar_pyLMUSharedMemory": False}}
        cfg.update(config or {})
        return coletor_engenheiro.coletar(cfg, caminhos)


class TesteCapturaNome(unittest.TestCase):
    def test_fontes_de_captura_em_ordem(self):
        nome, fonte = calculos.nome_capturado_da_sessao(
            {"piloto": "Ana Exemplo"})
        self.assertEqual((nome, fonte), ("Ana Exemplo", "resumo"))
        nome, fonte = calculos.nome_capturado_da_sessao(
            {"carro_do_piloto": {"piloto": "Beto Exemplo"}})
        self.assertEqual((nome, fonte), ("Beto Exemplo", "carro_do_piloto"))
        nome, fonte = calculos.nome_capturado_da_sessao(
            {"telemetria": {"piloto": "Cris Exemplo"}})
        self.assertEqual((nome, fonte), ("Cris Exemplo", "telemetria"))
        nome, fonte = calculos.nome_capturado_da_sessao(
            {"standings": [
                {"nome": "Outro Exemplo"},
                {"nome": "Duda Exemplo", "jogador": True}]})
        self.assertEqual((nome, fonte), ("Duda Exemplo", "standings"))
        nome, fonte = calculos.nome_capturado_da_sessao(
            {"telemetria": {"standings_memoria": [
                {"nome": "Eva Exemplo", "player": True}]}})
        self.assertEqual((nome, fonte), ("Eva Exemplo", "standings_memoria"))

    def test_sem_nome_nao_inventa(self):
        self.assertEqual(calculos.nome_capturado_da_sessao({}), (None, None))
        self.assertEqual(
            calculos.nome_capturado_da_sessao(
                {"piloto": "Seu Nome no Jogo",
                 "standings": [{"nome": "Outro Exemplo"}]}),
            (None, None))
        self.assertIsNone(calculos.limpar_nome_piloto("  "))
        self.assertIsNone(calculos.limpar_nome_piloto(None))
        self.assertEqual(calculos.limpar_nome_piloto("  Ana   Exemplo "),
                         "Ana Exemplo")

    def test_resolver_apelido_tem_prioridade(self):
        self.assertEqual(
            calculos.resolver_nome_exibicao(
                apelido="Apelido Exemplo", capturado="Nome do Jogo"),
            ("Apelido Exemplo", "apelido"))
        self.assertEqual(
            calculos.resolver_nome_exibicao(capturado="Nome do Jogo"),
            ("Nome do Jogo", "jogo"))
        self.assertEqual(calculos.resolver_nome_exibicao(), (None, None))
        self.assertEqual(
            calculos.resolver_nome_exibicao(
                config={"piloto": {"apelido": "Do Config"}},
                capturado="Nome do Jogo"),
            ("Do Config", "apelido"))


class TesteColetorNome(unittest.TestCase):
    def test_capturado_vai_para_engenheiro(self):
        resultado = coletar_simulado(resumo_simulado())
        piloto = resultado["piloto"]
        self.assertEqual(piloto["nome_capturado"], "Piloto Exemplo")
        self.assertEqual(piloto["nome_exibicao"], "Piloto Exemplo")
        self.assertEqual(piloto["origem"], "jogo")
        self.assertEqual(piloto["fonte_captura"], "resumo")
        self.assertIsNone(piloto["apelido"])

    def test_apelido_prioridade_sem_quebrar_standings(self):
        # apelido diferente do nome no jogo: exibição usa o apelido,
        # mas a identificação do carro continua pelo nome capturado
        resultado = coletar_simulado(
            resumo_simulado(),
            config={"piloto": {"apelido": "Apelido Exemplo"}})
        piloto = resultado["piloto"]
        self.assertEqual(piloto["nome_capturado"], "Piloto Exemplo")
        self.assertEqual(piloto["nome_exibicao"], "Apelido Exemplo")
        self.assertEqual(piloto["origem"], "apelido")
        self.assertEqual(piloto["posicao"], 2)  # achou o carro mesmo assim

    def test_sem_nome_capturado_sem_apelido(self):
        resumo = resumo_simulado(piloto=None)
        resumo["carro_piloto"] = dict(resumo["carro_piloto"])
        for linha in resumo["standings"]:
            linha.pop("jogador", None)
        resultado = coletar_simulado(resumo)
        piloto = resultado["piloto"]
        self.assertIsNone(piloto["nome_capturado"])
        self.assertIsNone(piloto["nome_exibicao"])
        self.assertIsNone(piloto["origem"])

    def test_sem_resumo_apelido_ainda_vale(self):
        with tempfile.TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            caminhos = {
                "resumo": pasta / "resumo.json",  # não existe
                "saida": pasta / "engenheiro.json",
                "historico": pasta / "historico.json",
                "eventos": pasta / "eventos.jsonl",
                "alertas_estado": pasta / "alertas_estado.json",
            }
            resultado = coletor_engenheiro.coletar(
                {"fontes": {"usar_pyLMUSharedMemory": False},
                 "piloto": {"apelido": "Apelido Exemplo"}}, caminhos)
        self.assertEqual(resultado["piloto"]["nome_exibicao"],
                         "Apelido Exemplo")
        self.assertEqual(resultado["piloto"]["origem"], "apelido")
        self.assertIsNone(resultado["piloto"]["nome_capturado"])

    def test_legado_piloto_nome_so_reserva(self):
        resumo = resumo_simulado(piloto=None)
        for linha in resumo["standings"]:
            linha.pop("jogador", None)
        resultado = coletar_simulado(
            resumo, config={"piloto_nome": "Nome Legado"})
        self.assertEqual(resultado["piloto"]["nome_exibicao"], "Nome Legado")
        self.assertEqual(resultado["piloto"]["origem"], "config")
        # com nome capturado, o legado não sobrescreve
        resultado = coletar_simulado(
            resumo_simulado(), config={"piloto_nome": "Nome Legado"})
        self.assertEqual(resultado["piloto"]["nome_exibicao"],
                         "Piloto Exemplo")
        self.assertEqual(resultado["piloto"]["origem"], "jogo")


class TesteAlertasComNome(unittest.TestCase):
    def _alertas(self, nome=None):
        contexto = {"eventos": [
            {"tipo": "largada", "detalhe": "", "dados": {}},
            {"tipo": "ultima_volta_corrida", "detalhe": "", "dados": {}},
            {"tipo": "volta_formacao", "detalhe": "", "dados": {}},
        ], "piloto_nome_exibicao": nome}
        return {a["id"]: a for a in calculos.gerar_alertas(contexto)}

    def test_nome_so_onde_faz_sentido(self):
        alertas = self._alertas("Ana Exemplo")
        self.assertEqual(alertas["largada"]["frase"],
                         "Largada agora, Ana Exemplo. Boa corrida!")
        self.assertEqual(alertas["largada"]["dados"]["frase_sem_nome"],
                         "Largada agora. Boa corrida!")
        self.assertEqual(alertas["largada"]["dados"]["nome_piloto"],
                         "Ana Exemplo")
        self.assertEqual(alertas["ultima_volta_corrida"]["frase"],
                         "Última volta da corrida, Ana Exemplo.")
        # formação não chama pelo nome (sem exagerar)
        self.assertNotIn("Ana Exemplo",
                         alertas["volta_formacao"]["frase"])

    def test_sem_nome_frase_intacta(self):
        alertas = self._alertas(None)
        self.assertEqual(alertas["largada"]["frase"],
                         "Largada agora. Boa corrida!")
        self.assertNotIn("frase_sem_nome", alertas["largada"]["dados"])

    def test_pit_agora_e_melhor_volta(self):
        contexto = {
            "piloto": {"volta": 20, "nos_boxes": False},
            "piloto_nome_exibicao": "Ana Exemplo",
            "estrategia": {"janela_pit_combustivel": {
                "necessario": True, "volta_mais_cedo": 18,
                "volta_mais_tarde": 20}},
            "eventos": [{"tipo": "melhor_volta", "detalhe": "",
                         "dados": {"melhor_volta_s": 110.3}}],
        }
        alertas = {a["id"]: a for a in calculos.gerar_alertas(contexto)}
        self.assertTrue(alertas["pit_agora"]["frase"].startswith(
            "Ana Exemplo, pit nesta volta"))
        self.assertEqual(alertas["pit_agora"]["dados"]["frase_sem_nome"],
                         "Pit nesta volta, é o limite da autonomia.")
        self.assertIn("Ana Exemplo", alertas["melhor_volta"]["frase"])
        self.assertNotIn("Ana Exemplo",
                         alertas["melhor_volta"]["dados"]["frase_sem_nome"])


class TesteBoasVindasEPainel(unittest.TestCase):
    def test_mensagem_boas_vindas(self):
        self.assertEqual(ligacao.mensagem_boas_vindas(None),
                         ligacao.MENSAGEM_BOAS_VINDAS)
        self.assertEqual(
            ligacao.mensagem_boas_vindas("Ana Exemplo"),
            "Seja bem-vindo ao PitWall, Ana Exemplo, seu melhor "
            "engenheiro do automobilismo virtual.")

    def test_nome_exibicao_ligacao(self):
        engenheiro = {"piloto": {"nome_exibicao": "Nome do Jogo",
                                 "nome_capturado": "Nome do Jogo"}}
        self.assertEqual(ligacao.nome_exibicao_piloto({}, engenheiro),
                         "Nome do Jogo")
        self.assertEqual(
            ligacao.nome_exibicao_piloto(
                {"piloto": {"apelido": "Apelido Exemplo"}}, engenheiro),
            "Apelido Exemplo")
        self.assertIsNone(ligacao.nome_exibicao_piloto({}, {}))
        self.assertIsNone(ligacao.nome_exibicao_piloto(
            {"piloto": {"apelido": "  "}}, {"piloto": {}}))

    def test_painel_texto_piloto(self):
        texto = painel.formatar_resumo({"piloto": {
            "nome_exibicao": "Ana Exemplo", "origem": "jogo"}})
        self.assertIn("Piloto: Ana Exemplo", texto["piloto_nome"])
        self.assertIn("nome capturado do jogo", texto["piloto_nome"])
        texto = painel.formatar_resumo({"piloto": {
            "nome_exibicao": "Apelido Exemplo", "origem": "apelido"}})
        self.assertIn("apelido", texto["piloto_nome"])
        texto = painel.formatar_resumo({"piloto": {}})
        self.assertIn("sem nome capturado", texto["piloto_nome"])

    def test_painel_salva_apelido_preservando_resto(self):
        with tempfile.TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            (pasta / "config.json").write_text(json.dumps(
                {"voz": {"motor": "sapi"}, "piloto_nome": "Legado"}),
                encoding="utf-8")
            caminhos = {"config": pasta / "config.json",
                        "config_exemplo": pasta / "config_exemplo.json"}
            novo = painel.salvar_configuracoes(
                caminhos, {"piloto": {"apelido": "Apelido Exemplo"}})
            self.assertEqual(novo["piloto"]["apelido"], "Apelido Exemplo")
            self.assertEqual(novo["voz"]["motor"], "sapi")
            self.assertEqual(novo["piloto_nome"], "Legado")
            gravado = json.loads(
                (pasta / "config.json").read_text(encoding="utf-8"))
            self.assertEqual(gravado["piloto"]["apelido"],
                             "Apelido Exemplo")


class TesteVozGravadaComNome(unittest.TestCase):
    def _banco(self, tmp, textos):
        pasta = Path(tmp)
        audios = pasta / "audios" / "noelle"
        audios.mkdir(parents=True)
        arquivos = {}
        for indice, texto in enumerate(textos):
            nome_arquivo = f"audio_{indice}.wav"
            (audios / nome_arquivo).write_bytes(b"RIFF" + b"\0" * 100)
            arquivos[texto] = nome_arquivo
        (audios / "manifesto.json").write_text(
            json.dumps({"arquivos": arquivos}, ensure_ascii=False),
            encoding="utf-8")
        tocados = []
        banco = voz_alertas.BancoGravado(
            pasta=pasta, nome_voz="noelle",
            tocador=lambda caminho, volume: tocados.append(
                Path(caminho).name) or True)
        return banco, tocados

    def test_trechos_com_nome_na_mesma_voz(self):
        with tempfile.TemporaryDirectory() as tmp:
            banco, tocados = self._banco(tmp, [
                "Seja bem-vindo ao PitWall,", "Ana Exemplo,",
                "seu melhor engenheiro do automobilismo virtual.",
                ligacao.MENSAGEM_BOAS_VINDAS])
            ok = banco.tocar_frase(
                ligacao.mensagem_boas_vindas("Ana Exemplo"),
                alerta_id="boas_vindas",
                frase_sem_nome=ligacao.MENSAGEM_BOAS_VINDAS,
                nome_piloto="Ana Exemplo")
            self.assertTrue(ok)
            self.assertEqual(len(tocados), 3)  # trechos, incl. o nome

    def test_sem_trecho_do_nome_toca_generica_na_mesma_voz(self):
        with tempfile.TemporaryDirectory() as tmp:
            banco, tocados = self._banco(tmp, [
                "Seja bem-vindo ao PitWall,",
                "seu melhor engenheiro do automobilismo virtual.",
                ligacao.MENSAGEM_BOAS_VINDAS])
            ok = banco.tocar_frase(
                ligacao.mensagem_boas_vindas("Ana Exemplo"),
                alerta_id="boas_vindas",
                frase_sem_nome=ligacao.MENSAGEM_BOAS_VINDAS,
                nome_piloto="Ana Exemplo")
            self.assertTrue(ok)
            # só a genérica sem nome (1 áudio), nada de outra voz
            self.assertEqual(tocados, ["audio_2.wav"])

    def test_dividir_trechos_com_nome(self):
        trechos = voz_alertas.dividir_em_trechos_com_nome(
            "Largada agora, Ana Exemplo. Boa corrida!", "Ana Exemplo")
        self.assertEqual(trechos, ["Largada agora,", "Ana Exemplo.",
                                   "Boa corrida!"])
        self.assertEqual(
            voz_alertas.dividir_em_trechos_com_nome("Sem nome aqui.", None),
            [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
