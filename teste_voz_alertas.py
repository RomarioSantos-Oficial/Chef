"""Testes dos alertas com voz pré-gravada (sem Windows, sem jogo)."""
import json
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import voz_alertas
from ligacao import FilaDeFala

falhas = []


def checar(nome, condicao):
    print(("OK  " if condicao else "FALHOU ") + nome)
    if not condicao:
        falhas.append(nome)


def gerador_falso(registro):
    def gerar(texto, caminho, cfg):
        registro.append(texto)
        Path(caminho).parent.mkdir(parents=True, exist_ok=True)
        Path(caminho).write_bytes(b"RIFF" + b"\0" * 100)
        return True
    return gerar


with tempfile.TemporaryDirectory() as tmp:
    gerados, tocados = [], []
    banco = voz_alertas.BancoAudios(
        pasta=tmp, config_voz={"motor": "sapi", "voz_nome": "Voz A",
                               "velocidade": 0, "volume": 80},
        gerador=gerador_falso(gerados),
        tocador=lambda caminho, volume: tocados.append((str(caminho), volume)))

    # frase fixa: primeira vez gera (miss), segunda toca do cache (hit)
    checar("fixa toca", banco.tocar_frase(
        "qualquer", alerta_id="bandeira_amarela"))
    checar("fixa gerou 1 áudio", len(gerados) == 1 and len(tocados) == 1)
    checar("volume aplicado", tocados[0][1] == 80)
    banco.tocar_frase("qualquer", alerta_id="bandeira_amarela")
    checar("cache hit não gera de novo", len(gerados) == 1)
    checar("cache hit toca de novo", len(tocados) == 2)

    # frase com número: monta texto + número + unidade
    trechos = voz_alertas.dividir_em_trechos("Gap pra frente, 3,5 segundos.")
    checar("divide número+unidade",
           trechos == ["Gap pra frente,", "3,5", "segundos."])
    gerados.clear(); tocados.clear()
    checar("frase com número toca",
           banco.tocar_frase("Gap pra frente, 3,5 segundos."))
    checar("montou 3 trechos", len(tocados) == 3 and len(gerados) == 3)
    gerados.clear()
    banco.tocar_frase("Gap pra frente, 2,0 segundos.")
    checar("número novo gera só o número", gerados == ["2,0"])

    # boas-vindas fazem parte do catálogo pré-gravado
    checar("boas-vindas no catálogo",
           voz_alertas.FRASES_FIXAS.get("boas_vindas") ==
           "Seja bem-vindo ao PitWall, seu melhor engenheiro do "
           "automobilismo virtual.")
    gerados.clear(); tocados.clear()
    checar("boas-vindas tocam do banco",
           banco.tocar_frase("", alerta_id="boas_vindas"))
    checar("boas-vindas geraram 1 áudio e tocaram",
           len(gerados) == 1 and len(tocados) == 1)

    # catálogo inteiro de uma vez (botão do painel)
    resultado = banco.gerar_catalogo()
    checar("catálogo sem falhas", resultado["falhas"] == 0)
    checar("catálogo gerou o resto", resultado["gerados"] > 20)
    resultado2 = banco.gerar_catalogo()
    checar("catálogo 2ª vez tudo do cache",
           resultado2["gerados"] == 0 and resultado2["ja_existiam"] > 20)

    # trocar a voz invalida o cache (pasta/assinatura novas)
    gerados_b = []
    banco_b = voz_alertas.BancoAudios(
        pasta=tmp, config_voz={"motor": "sapi", "voz_nome": "Voz B",
                               "velocidade": 0},
        gerador=gerador_falso(gerados_b),
        tocador=lambda caminho, volume: None)
    checar("voz nova = cache vazio",
           not banco_b.tem_audio(voz_alertas.FRASES_FIXAS["bandeira_amarela"]))
    banco_b.tocar_frase("", alerta_id="bandeira_amarela")
    checar("voz nova gera de novo", len(gerados_b) == 1)
    # trocar só a velocidade também invalida
    banco_c = voz_alertas.BancoAudios(
        pasta=tmp, config_voz={"motor": "sapi", "voz_nome": "Voz A",
                               "velocidade": 3},
        gerador=gerador_falso([]), tocador=lambda c, v: None)
    checar("velocidade nova = cache vazio",
           not banco_c.tem_audio(voz_alertas.FRASES_FIXAS["bandeira_amarela"]))

    # sem gerador possível -> False (quem chama fala gerando na hora)
    banco_sem = voz_alertas.BancoAudios(
        pasta=tmp, config_voz={"motor": "sapi", "voz_nome": "Voz C"},
        gerador=lambda t, c, cfg: False, tocador=lambda c, v: None)
    checar("sem áudio devolve False",
           banco_sem.tocar_frase("", alerta_id="pit_agora") is False)


# prioridade/interrupção na fila
class FalanteLento:
    def __init__(self):
        self.falados = []
        self.interrompeu = threading.Event()
        self.comecou = threading.Event()

    def falar(self, texto):
        self.comecou.set()
        self.interrompeu.wait(timeout=3)
        self.falados.append(texto)

    def falar_alerta(self, texto, alerta_id=None):
        self.falar(texto)

    def interromper(self):
        self.interrompeu.set()


falante = FalanteLento()
fila = FilaDeFala(falante, critico_interrompe_ligacao=False)
fila.iniciar()
fila.enfileirar("info longa", prioridade="info", origem="alerta")
falante.comecou.wait(timeout=2)
fila.enfileirar("importante esperando", prioridade="importante",
                origem="alerta")
fila.enfileirar("CRÍTICO", prioridade="critico", origem="alerta",
                alerta_id="bandeira_vermelha", interromper=True)
time.sleep(0.5)
fila.parar()
checar("crítico interrompeu a fala menor", falante.interrompeu.is_set())
checar("crítico falou", "CRÍTICO" in falante.falados)
checar("importante descartado pelo crítico",
       "importante esperando" not in falante.falados)

# crítico NÃO fala por cima da ligação sem configuração
class FalanteRapido(FalanteLento):
    def falar(self, texto):
        self.falados.append(texto)


falante2 = FalanteRapido()
fila2 = FilaDeFala(falante2, critico_interrompe_ligacao=False)
fila2.definir_em_ligacao(True)
fila2.iniciar()
fila2.enfileirar("CRÍTICO", prioridade="critico", origem="alerta",
                 interromper=True)
time.sleep(0.4)
checar("crítico espera a ligação acabar", falante2.falados == [])
fila2.definir_em_ligacao(False)
time.sleep(0.4)
fila2.parar()
checar("crítico fala depois da ligação", "CRÍTICO" in falante2.falados)

# banco externo de vozes (pasta local apontada em voz.banco_externo_pasta)
def criar_audio(caminho):
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes(b"RIFF" + b"\0" * 100)
    return caminho


with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp)
    tocados_ext = []
    tocador_ext = lambda caminho, volume: tocados_ext.append(
        Path(caminho).name) or True

    # manifesto.json: id -> arquivo e texto -> arquivo (formato Noelle)
    pasta_manifesto = base / "banco-manifesto"
    criar_audio(pasta_manifesto / "esquerda.mp3")
    criar_audio(pasta_manifesto / "direita.wav")
    (pasta_manifesto / "manifesto.json").write_text(json.dumps({
        "frases": {
            "spotter_esquerda": "esquerda.mp3",
            voz_alertas.FRASES_FIXAS["spotter_direita"]: "direita.wav",
        }}), encoding="utf-8")
    banco_ext = voz_alertas.BancoExterno(pasta=pasta_manifesto,
                                         tocador=tocador_ext)
    checar("externo com manifesto disponível", banco_ext.disponivel())
    checar("externo manifesto por id toca", banco_ext.tocar_frase(
        voz_alertas.FRASES_FIXAS["spotter_esquerda"],
        alerta_id="spotter_esquerda"))
    checar("externo manifesto por texto toca", banco_ext.tocar_frase(
        voz_alertas.FRASES_FIXAS["spotter_direita"],
        alerta_id="spotter_direita"))
    checar("externo manifesto tocou os arquivos certos",
           tocados_ext == ["esquerda.mp3", "direita.wav"])

    # sem manifesto: arquivo nomeado pelo id do alerta
    pasta_id = base / "banco-por-id"
    criar_audio(pasta_id / "spotter_esquerda.wav")
    criar_audio(pasta_id / "subpasta" / "bandeira_verde.mp3")
    tocados_ext.clear()
    banco_ext = voz_alertas.BancoExterno(pasta=pasta_id,
                                         tocador=tocador_ext)
    checar("externo por id disponível", banco_ext.disponivel())
    checar("externo arquivo por id toca", banco_ext.tocar_frase(
        voz_alertas.FRASES_FIXAS["spotter_esquerda"],
        alerta_id="spotter_esquerda"))
    checar("externo arquivo por id em subpasta toca",
           banco_ext.tocar_frase("", alerta_id="bandeira_verde"))
    checar("externo por id tocou os arquivos certos",
           tocados_ext == ["spotter_esquerda.wav", "bandeira_verde.mp3"])

    # sem manifesto: arquivo nomeado pelo slug da frase (hífen ou _)
    pasta_slug = base / "banco-por-slug"
    slug_pit = voz_alertas.slug_frase(
        voz_alertas.FRASES_FIXAS["pit_agora"])
    checar("slug da frase sem acento/pontuação",
           slug_pit == "pit-nesta-volta-e-o-limite-da-autonomia")
    criar_audio(pasta_slug / f"{slug_pit}.mp3")
    slug_verde = voz_alertas.slug_frase(
        voz_alertas.FRASES_FIXAS["bandeira_verde"]).replace("-", "_")
    criar_audio(pasta_slug / f"{slug_verde}.wav")
    tocados_ext.clear()
    banco_ext = voz_alertas.BancoExterno(pasta=pasta_slug,
                                         tocador=tocador_ext)
    checar("externo arquivo por slug toca", banco_ext.tocar_frase(
        voz_alertas.FRASES_FIXAS["pit_agora"], alerta_id="pit_agora"))
    checar("externo arquivo por slug com _ toca", banco_ext.tocar_frase(
        voz_alertas.FRASES_FIXAS["bandeira_verde"],
        alerta_id="bandeira_verde"))
    checar("externo por slug tocou os arquivos certos",
           tocados_ext == [f"{slug_pit}.mp3", f"{slug_verde}.wav"])

    # frase dinâmica sem áudio completo: frase_sem_nome no MESMO banco,
    # sem misturar trecho solto da frase completa
    pasta_generica = base / "banco-generica"
    generica = "Carro colado atrás. Deixa espaço na próxima reta."
    criar_audio(pasta_generica /
                f"{voz_alertas.slug_frase(generica)}.mp3")
    criar_audio(pasta_generica / "segundos.mp3")  # trecho solto: não usa
    tocados_ext.clear()
    banco_ext = voz_alertas.BancoExterno(pasta=pasta_generica,
                                         tocador=tocador_ext)
    checar("externo dinâmica cai para frase_sem_nome do mesmo banco",
           banco_ext.tocar_frase(
               "Você colou em Fulano, 0,5 segundos.",
               alerta_id="carro_colado", frase_sem_nome=generica))
    checar("externo não misturou trecho da frase completa",
           tocados_ext == [f"{voz_alertas.slug_frase(generica)}.mp3"])
    checar("externo sem frase nem genérica devolve False",
           banco_ext.tocar_frase("Frase que não existe no banco.") is False)

    # prioridade antes/depois em relação à Noelle (local sempre por último)
    pasta_pacote = base / "pacote"
    criar_audio(pasta_pacote / "audios" / "noelle" / "noelle_esq.mp3")
    (pasta_pacote / "audios" / "noelle" / "manifesto.json").write_text(
        json.dumps({"frases": {"spotter_esquerda": "noelle_esq.mp3"}}),
        encoding="utf-8")
    pasta_externa = base / "banco-externo"
    criar_audio(pasta_externa / "spotter_esquerda.wav")
    gerados_local, tocados_ordem = [], []
    tocador_ordem = lambda caminho, volume: tocados_ordem.append(
        str(caminho)) or True
    frase_esq = voz_alertas.FRASES_FIXAS["spotter_esquerda"]

    banco_antes = voz_alertas.BancoAlertas(
        pasta=pasta_pacote,
        config_voz={"alertas_voz": "noelle",
                    "banco_externo_pasta": str(pasta_externa),
                    "banco_externo_prioridade": "antes"},
        gerador=gerador_falso(gerados_local), tocador=tocador_ordem)
    checar("prioridade antes: origem externo",
           banco_antes.origem == "externo" and banco_antes.externo)
    checar("prioridade antes toca o externo primeiro",
           banco_antes.tocar_frase(frase_esq,
                                   alerta_id="spotter_esquerda")
           and tocados_ordem[-1].endswith("spotter_esquerda.wav"))
    catalogo = banco_antes.gerar_catalogo()
    checar("gerar_catalogo informa origem externa sem gerar",
           catalogo["origem"] == "externo" and catalogo["gerados"] == 0
           and catalogo["ja_existiam"] == 1 and gerados_local == [])
    banco_antes.interromper()
    checar("interromper cobre o banco externo",
           banco_antes.externo._interromper.is_set()
           and banco_antes.noelle._interromper.is_set()
           and banco_antes.local._interromper.is_set())

    banco_depois = voz_alertas.BancoAlertas(
        pasta=pasta_pacote,
        config_voz={"alertas_voz": "noelle",
                    "banco_externo_pasta": str(pasta_externa),
                    "banco_externo_prioridade": "depois"},
        gerador=gerador_falso(gerados_local), tocador=tocador_ordem)
    checar("prioridade depois: origem noelle",
           banco_depois.origem == "noelle" and banco_depois.externo)
    checar("prioridade depois toca a Noelle primeiro",
           banco_depois.tocar_frase(frase_esq,
                                    alerta_id="spotter_esquerda")
           and tocados_ordem[-1].endswith("noelle_esq.mp3"))
    catalogo = banco_depois.gerar_catalogo()
    checar("gerar_catalogo depois informa Noelle e banco externo",
           catalogo["origem"] == "noelle"
           and catalogo["banco_externo"] is True
           and catalogo["gerados"] == 0 and gerados_local == [])
    # depois, frase que a Noelle não tem cai para o externo (antes do local)
    criar_audio(pasta_externa / "bandeira_verde.mp3")
    banco_depois = voz_alertas.BancoAlertas(
        pasta=pasta_pacote,
        config_voz={"alertas_voz": "noelle",
                    "banco_externo_pasta": str(pasta_externa),
                    "banco_externo_prioridade": "depois"},
        gerador=gerador_falso(gerados_local), tocador=tocador_ordem)
    checar("prioridade depois: sem Noelle, externo antes do local",
           banco_depois.tocar_frase(
               voz_alertas.FRASES_FIXAS["bandeira_verde"],
               alerta_id="bandeira_verde")
           and tocados_ordem[-1].endswith("bandeira_verde.mp3")
           and gerados_local == [])

    # pasta externa inexistente: cai para Noelle; sem Noelle, para o local
    banco_sem_pasta = voz_alertas.BancoAlertas(
        pasta=pasta_pacote,
        config_voz={"alertas_voz": "noelle",
                    "banco_externo_pasta": str(base / "nao-existe"),
                    "banco_externo_prioridade": "antes"},
        gerador=gerador_falso(gerados_local), tocador=tocador_ordem)
    checar("pasta externa inexistente é ignorada",
           banco_sem_pasta.externo is None
           and banco_sem_pasta.origem == "noelle")
    checar("pasta externa inexistente cai para a Noelle",
           banco_sem_pasta.tocar_frase(frase_esq,
                                       alerta_id="spotter_esquerda")
           and tocados_ordem[-1].endswith("noelle_esq.mp3"))

    pasta_vazia = base / "pacote-sem-noelle"
    pasta_vazia.mkdir()
    banco_local = voz_alertas.BancoAlertas(
        pasta=pasta_vazia,
        config_voz={"alertas_voz": "noelle",
                    "banco_externo_pasta": str(base / "nao-existe")},
        gerador=gerador_falso(gerados_local), tocador=tocador_ordem)
    checar("sem externo nem Noelle: origem local",
           banco_local.externo is None and banco_local.origem == "local")
    checar("pasta externa inexistente cai para o local",
           banco_local.tocar_frase(frase_esq,
                                   alerta_id="spotter_esquerda")
           and gerados_local == [frase_esq])

    # caminho relativo resolve a partir da pasta do pacote
    criar_audio(pasta_pacote / "banco-relativo" / "spotter_direita.wav")
    banco_relativo = voz_alertas.BancoAlertas(
        pasta=pasta_pacote,
        config_voz={"banco_externo_pasta": "banco-relativo"},
        gerador=gerador_falso([]), tocador=tocador_ordem)
    checar("pasta externa relativa resolve pelo pacote",
           banco_relativo.externo is not None
           and banco_relativo.origem == "externo")

print()
if falhas:
    print(f"{len(falhas)} FALHAS: {falhas}")
    sys.exit(1)
print("Todos os testes de voz pré-gravada passaram.")
