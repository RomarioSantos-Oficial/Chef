"""Testes simulados: escolha de voz dos alertas + captura de botão.

Sem Windows, sem jogo, sem painel aberto: leitores falsos de
teclado/controle, bancos de áudios falsos em pasta temporária.
Rode: python teste_voz_botao.py
"""
import importlib.machinery
import importlib.util
import json
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import captura_botao
import ligacao
import voz_alertas

falhas = []


def checar(nome, condicao):
    print(("OK  " if condicao else "FALHOU ") + nome)
    if not condicao:
        falhas.append(nome)


# ---------------------------------------------------------------- voz
def criar_banco(pasta, voz, ids):
    destino = Path(pasta) / "audios" / voz
    destino.mkdir(parents=True, exist_ok=True)
    frases = {}
    for alerta_id in ids:
        nome = f"{alerta_id}.wav"
        (destino / nome).write_bytes(b"RIFF" + b"\0" * 100)
        frases[alerta_id] = nome
    (destino / "manifesto.json").write_text(
        json.dumps({"frases": frases}), encoding="utf-8")


def gerador_falso(registro):
    def gerar(texto, caminho, cfg):
        registro.append(texto)
        Path(caminho).parent.mkdir(parents=True, exist_ok=True)
        Path(caminho).write_bytes(b"RIFF" + b"\0" * 100)
        return True
    return gerar


with tempfile.TemporaryDirectory() as tmp:
    # os dois bancos existem, com frases DIFERENTES de propósito
    criar_banco(tmp, "noelle", ["bandeira_amarela", "pit_agora"])
    criar_banco(tmp, "masculina", ["bandeira_amarela", "boas_vindas"])

    tocados, gerados = [], []
    tocador = lambda caminho, volume: tocados.append(str(caminho))

    def banco(escolha):
        return voz_alertas.selecionar_banco(
            pasta=tmp, config_voz={"alertas_voz": escolha},
            gerador=gerador_falso(gerados), tocador=tocador)

    # masculina escolhida: toca SÓ audios/masculina
    b = banco("masculina")
    checar("masculina: origem masculina", b.origem == "masculina")
    checar("masculina: sem fallback", b.aviso_fallback is None)
    checar("masculina: .masculina presente, .noelle None",
           b.masculina is not None and b.noelle is None)
    tocados.clear(); gerados.clear()
    checar("masculina: bandeira toca",
           b.tocar_frase("", alerta_id="bandeira_amarela"))
    checar("masculina: áudio veio de audios/masculina",
           len(tocados) == 1 and "masculina" in tocados[0]
           and "noelle" not in tocados[0] and not gerados)
    # pit_agora só existe na Noelle: NÃO mistura — cai p/ local
    tocados.clear(); gerados.clear()
    checar("masculina: frase só da Noelle toca via local",
           b.tocar_frase(voz_alertas.FRASES_FIXAS["pit_agora"],
                         alerta_id="pit_agora"))
    checar("masculina: não tocou áudio da Noelle",
           all("noelle" not in t for t in tocados) and bool(gerados))
    catalogo = b.gerar_catalogo()
    checar("masculina: gerar_catalogo informa origem e conta real",
           catalogo["origem"] == "masculina"
           and catalogo["ja_existiam"] == 2
           and catalogo["gerados"] == 0)

    # noelle escolhida: idem, só audios/noelle
    b = banco("noelle")
    checar("noelle: origem noelle", b.origem == "noelle"
           and b.noelle is not None and b.masculina is None)
    tocados.clear(); gerados.clear()
    b.tocar_frase("", alerta_id="boas_vindas")  # só existe na masculina
    checar("noelle: não tocou áudio da masculina",
           all("masculina" not in t for t in tocados))

    # local: nenhum banco gravado, mesmo com os dois presentes
    b = banco("local")
    checar("local: origem local, sem banco gravado",
           b.origem == "local" and b.banco_gravado is None
           and b.aviso_fallback is None)
    tocados.clear(); gerados.clear()
    b.tocar_frase("", alerta_id="bandeira_amarela")
    checar("local: gerou/tocou do banco local",
           all("noelle" not in t and "masculina" not in t
               for t in tocados))

    # padrão (sem escolha) continua noelle
    b = voz_alertas.selecionar_banco(pasta=tmp, config_voz={},
                                     gerador=gerador_falso([]),
                                     tocador=tocador)
    checar("padrão sem escolha = noelle", b.origem == "noelle")

    # valor desconhecido: local declarado, nunca Noelle em silêncio
    b = banco("voz-do-vizinho")
    checar("desconhecido: origem local + aviso",
           b.origem == "local" and bool(b.aviso_fallback))

with tempfile.TemporaryDirectory() as tmp:
    # só a Noelle existe; masculina escolhida -> fallback honesto p/
    # local, NUNCA toca a Noelle
    criar_banco(tmp, "noelle", ["bandeira_amarela"])
    tocados, gerados = [], []
    b = voz_alertas.selecionar_banco(
        pasta=tmp, config_voz={"alertas_voz": "masculina"},
        gerador=gerador_falso(gerados),
        tocador=lambda c, v: tocados.append(str(c)))
    checar("masculina ausente: origem local", b.origem == "local")
    checar("masculina ausente: aviso declara a pasta e o fallback",
           "audios/masculina" in (b.aviso_fallback or "")
           and "local" in (b.aviso_fallback or ""))
    b.tocar_frase("", alerta_id="bandeira_amarela")
    checar("masculina ausente: não tocou a Noelle",
           all("noelle" not in t for t in tocados) and bool(gerados))
    catalogo = b.gerar_catalogo()
    checar("masculina ausente: catálogo local com aviso",
           catalogo["origem"] == "local"
           and bool(catalogo["aviso_fallback"]))
    checar("voz_masculina_disponivel False / noelle True",
           not voz_alertas.voz_masculina_disponivel(tmp)
           and voz_alertas.voz_noelle_disponivel(tmp))

# painel: rótulo <-> valor da voz
_caminho_painel = Path(__file__).resolve().parent / "painel.pyw"
spec = importlib.util.spec_from_loader(
    "painel", importlib.machinery.SourceFileLoader(
        "painel", str(_caminho_painel)))
painel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(painel)
for valor in ("noelle", "masculina", "local"):
    checar(f"painel rótulo ida-e-volta {valor}",
           painel.valor_voz_alertas(painel.rotulo_voz_alertas(valor))
           == valor)
checar("painel rótulos amigáveis",
       "Noelle (feminina)" in painel.rotulo_voz_alertas("noelle")
       and painel.rotulo_voz_alertas("masculina").startswith("Masculina")
       and "voz do pc" in painel.rotulo_voz_alertas("local").lower())

# ------------------------------------------------------------- captura
class RelogioFalso:
    def __init__(self):
        self.agora = 0.0

    def __call__(self):
        return self.agora

    def dormir(self, segundos):
        self.agora += segundos


def leitor_teclado_script(roteiro):
    """roteiro: lista de conjuntos de VKs apertados por leitura."""
    estado = {"i": 0, "atual": set()}

    def ler(vk):
        return vk in estado["atual"]

    def dormir(_s):
        estado["i"] = min(estado["i"] + 1, len(roteiro) - 1)
        estado["atual"] = set(roteiro[estado["i"]])

    estado["atual"] = set(roteiro[0])
    return ler, dormir


VK_F9, VK_V, VK_CTRL_DIR, VK_ESC = 0x78, ord("V"), 0xA3, 0x1B

# teclado: nada apertado -> F9 aperta -> captura "Tecla F9"
ler, dormir = leitor_teclado_script([set(), set(), {VK_F9}])
r = captura_botao.capturar_botao(leitor_teclado=ler,
                                 leitor_controle=lambda i: 0,
                                 dormir=dormir, relogio=RelogioFalso())
checar("captura teclado F9", r["estado"] == "capturado"
       and r["botao"] == {"tipo": "teclado", "tecla": "F9"}
       and r["descricao"] == "Tecla F9")
checar("tecla capturada é aceita pela ligação",
       ligacao.codigo_tecla(r["botao"]["tecla"]) == VK_F9)

# tecla já segurada ao clicar não conta; solta e aperta de novo, conta
ler, dormir = leitor_teclado_script(
    [{VK_V}, {VK_V}, set(), set(), {VK_V}])
r = captura_botao.capturar_botao(leitor_teclado=ler,
                                 leitor_controle=lambda i: 0,
                                 dormir=dormir, relogio=RelogioFalso())
checar("captura ignora tecla já segurada no clique",
       r["estado"] == "capturado" and r["botao"]["tecla"] == "V")

# modificador sozinho conta ao soltar; Ctrl+F9 captura F9
ler, dormir = leitor_teclado_script([set(), {VK_CTRL_DIR}, set()])
r = captura_botao.capturar_botao(leitor_teclado=ler,
                                 leitor_controle=lambda i: 0,
                                 dormir=dormir, relogio=RelogioFalso())
checar("captura CTRL_DIREITO sozinho ao soltar",
       r["botao"] == {"tipo": "teclado", "tecla": "CTRL_DIREITO"})
ler, dormir = leitor_teclado_script(
    [set(), {VK_CTRL_DIR}, {VK_CTRL_DIR, VK_F9}])
r = captura_botao.capturar_botao(leitor_teclado=ler,
                                 leitor_controle=lambda i: 0,
                                 dormir=dormir, relogio=RelogioFalso())
checar("Ctrl+F9 captura F9 (não o Ctrl)",
       r["botao"] == {"tipo": "teclado", "tecla": "F9"})

# Esc cancela
ler, dormir = leitor_teclado_script([set(), {VK_ESC}])
r = captura_botao.capturar_botao(leitor_teclado=ler,
                                 leitor_controle=lambda i: 0,
                                 dormir=dormir, relogio=RelogioFalso())
checar("Esc cancela sem botão",
       r["estado"] == "cancelado" and r["botao"] is None)

# controle: controle 0, botão 5 (bit 4) aperta depois do início
mascaras = iter([0, 0, 0, 1 << 4])
ultima = {"m": 0}


def leitor_controle(controle_id):
    if controle_id == 0:
        try:
            ultima["m"] = next(mascaras)
        except StopIteration:
            pass
        return ultima["m"]
    return 0


relogio = RelogioFalso()
r = captura_botao.capturar_botao(
    leitor_teclado=lambda vk: False, leitor_controle=leitor_controle,
    dormir=relogio.dormir, relogio=relogio)
checar("captura controle 0 botão 5", r["estado"] == "capturado"
       and r["botao"] == {"tipo": "controle", "controle_id": 0,
                          "controle_botao": 5}
       and r["descricao"] == "Controle 0, botão 5")
botao_lig = ligacao.criar_botao(
    r["botao"], leitor_controle=lambda i: 1 << 4)
checar("botão de controle capturado funciona na ligação",
       botao_lig.apertado() is True)

# timeout: ninguém aperta em 15 s (relógio falso)
relogio = RelogioFalso()
r = captura_botao.capturar_botao(
    timeout_s=15, leitor_teclado=lambda vk: False,
    leitor_controle=lambda i: 0, dormir=relogio.dormir,
    relogio=relogio, intervalo_s=1.0)
checar("timeout de 15 s sem salvar",
       r["estado"] == "timeout" and r["botao"] is None
       and relogio.agora >= 15)

# cancelar pelo evento (botão Cancelar do painel)
evento = threading.Event()
relogio = RelogioFalso()


def dormir_e_cancelar(segundos):
    relogio.dormir(segundos)
    evento.set()


r = captura_botao.capturar_botao(
    timeout_s=15, cancelar=evento, leitor_teclado=lambda vk: False,
    leitor_controle=lambda i: 0, dormir=dormir_e_cancelar,
    relogio=relogio, intervalo_s=0.5)
checar("cancelar pelo evento", r["estado"] == "cancelado"
       and r["botao"] is None and relogio.agora < 15)

# fora do Windows e sem leitores: indisponível honesto (na VM)
import os
if os.name != "nt":
    r = captura_botao.capturar_botao(timeout_s=0.01)
    checar("sem Windows/leitor: indisponível", r["estado"] == "indisponivel")

# salvar no config.json preservando o resto e o outro tipo de botão
with tempfile.TemporaryDirectory() as tmp:
    config = Path(tmp) / "config.json"
    config.write_text(json.dumps({
        "piloto_nome": "Teste",
        "ligacao": {"modo_botao": "alternar",
                    "botao": {"tipo": "teclado", "tecla": "F9",
                              "controle_id": 2, "controle_botao": 7}},
        "voz": {"alertas_voz": "masculina"}}), encoding="utf-8")
    captura_botao.salvar_botao_config(
        config, {"tipo": "controle", "controle_id": 0,
                 "controle_botao": 5})
    salvo = json.loads(config.read_text(encoding="utf-8"))
    checar("salvar captura: botão novo gravado",
           salvo["ligacao"]["botao"]["tipo"] == "controle"
           and salvo["ligacao"]["botao"]["controle_id"] == 0
           and salvo["ligacao"]["botao"]["controle_botao"] == 5)
    checar("salvar captura: resto preservado (tecla antiga, voz, modo)",
           salvo["ligacao"]["botao"]["tecla"] == "F9"
           and salvo["ligacao"]["modo_botao"] == "alternar"
           and salvo["voz"]["alertas_voz"] == "masculina"
           and salvo["piloto_nome"] == "Teste")
    # sem config.json: parte do exemplo
    exemplo = Path(tmp) / "config_exemplo.json"
    exemplo.write_text(json.dumps(
        {"voz": {"alertas_voz": "noelle"}}), encoding="utf-8")
    novo = Path(tmp) / "sub" / "config.json"
    novo.parent.mkdir()
    captura_botao.salvar_botao_config(
        novo, {"tipo": "teclado", "tecla": "F9"}, caminho_exemplo=exemplo)
    salvo = json.loads(novo.read_text(encoding="utf-8"))
    checar("salvar sem config.json parte do exemplo",
           salvo["ligacao"]["botao"]["tecla"] == "F9"
           and salvo["voz"]["alertas_voz"] == "noelle")

print()
if falhas:
    print(f"{len(falhas)} FALHAS: {falhas}")
    sys.exit(1)
print("Todos os testes de voz/captura de botão passaram.")
