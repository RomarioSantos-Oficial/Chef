"""PitWall LMU — captura do botão da ligação (tecla ou controle).

Usado SÓ pelo painel, quando o piloto clica em "Escolher botão da
ligação": espera até ~15 s o próximo aperto — tecla do teclado (via
``GetAsyncKeyState``/user32) ou botão de volante/controle/PS5 que o
Windows enxerga como joystick (via ``joyGetPosEx``/winmm) — e devolve
o botão no formato do ``config.json`` (``ligacao.botao``). Nada fica
escutando fora dessa espera: sem clique no painel, sem captura.

Detalhes que evitam capturar o clique errado:

- o estado inicial é fotografado: tecla/botão que JÁ estava apertado
  ao clicar (ex.: o clique do mouse, um botão segurado) só conta
  depois de soltar e apertar de novo;
- modificador sozinho (Ctrl/Shift/Alt) conta ao SOLTAR, se nenhuma
  outra tecla foi apertada junto — Ctrl+F9 captura F9, Ctrl sozinho
  captura o Ctrl;
- Esc cancela a captura (não vira botão da ligação);
- botões do mouse não são capturados (o clique em "Escolher" não pode
  virar o botão da ligação);
- timeout e cancelamento devolvem estado próprio, sem salvar nada.

Leitores são injetáveis para teste sem Windows:
``leitor_teclado(vk) -> bool`` e ``leitor_controle(id) -> máscara``.
Sem leitor e fora do Windows, devolve ``indisponivel`` (honesto: a
captura de verdade só funciona no PC Windows do piloto).

Só biblioteca padrão.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

TIMEOUT_PADRAO_S = 15.0
INTERVALO_PADRAO_S = 0.02

# VK (Windows) -> nome gravado em ligacao.botao.tecla. Os nomes são os
# que ligacao.TECLAS entende; tecla fora da tabela grava o VK numérico
# como texto ("145"), que ligacao.codigo_tecla também aceita.
NOMES_VK = {
    0x08: "BACKSPACE", 0x09: "TAB", 0x0D: "ENTER", 0x13: "PAUSE",
    0x14: "CAPSLOCK", 0x1B: "ESC", 0x20: "ESPACO",
    0x21: "PAGEUP", 0x22: "PAGEDOWN", 0x23: "END", 0x24: "HOME",
    0x25: "SETA_ESQUERDA", 0x26: "SETA_CIMA", 0x27: "SETA_DIREITA",
    0x28: "SETA_BAIXO", 0x2C: "PRINTSCREEN", 0x2D: "INSERT",
    0x2E: "DELETE", 0x5B: "WIN_ESQUERDO", 0x5C: "WIN_DIREITO",
    0x5D: "MENU", 0x6A: "NUMPAD_MULTIPLICAR", 0x6B: "NUMPAD_SOMAR",
    0x6D: "NUMPAD_SUBTRAIR", 0x6E: "NUMPAD_PONTO",
    0x6F: "NUMPAD_DIVIDIR", 0x90: "NUMLOCK", 0x91: "SCROLLLOCK",
    0xA0: "SHIFT_ESQUERDO", 0xA1: "SHIFT_DIREITO",
    0xA2: "CTRL_ESQUERDO", 0xA3: "CTRL_DIREITO",
    0xA4: "ALT_ESQUERDO", 0xA5: "ALT_DIREITO",
}
for _i in range(24):  # F1..F24
    NOMES_VK[0x70 + _i] = f"F{_i + 1}"
for _i in range(10):  # NUMPAD0..9
    NOMES_VK[0x60 + _i] = f"NUMPAD{_i}"
for _c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
    NOMES_VK[ord(_c)] = _c

# Modificadores: capturados ao soltar sozinhos (ver docstring).
_VKS_MODIFICADORES = {0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5}
# Genéricos (CTRL/SHIFT/ALT sem lado) não entram na varredura: o
# Windows acende o genérico junto com o esquerdo/direito e a captura
# pegaria o genérico em vez do lado que o piloto apertou.
_VKS_IGNORADOS = {0x01, 0x02, 0x04, 0x05, 0x06,  # mouse
                  0x10, 0x11, 0x12}              # modificadores genéricos
_VK_ESC = 0x1B

# Varredura padrão: teclas nomeadas + OEM/pontuação (VK numérico).
VKS_CAPTURA = sorted((set(NOMES_VK) | set(range(0xBA, 0xE3)))
                     - _VKS_IGNORADOS)


def nome_tecla(vk):
    """VK -> nome p/ config ('F9', 'CTRL_DIREITO') ou o número em texto."""
    return NOMES_VK.get(int(vk), str(int(vk)))


def descrever_botao(botao):
    """Botão do config -> texto p/ mostrar ao piloto."""
    botao = botao or {}
    if str(botao.get("tipo") or "").lower() == "controle":
        return (f"Controle {botao.get('controle_id', 0)}, "
                f"botão {botao.get('controle_botao', 1)}")
    return f"Tecla {botao.get('tecla') or 'F9'}"


def _leitor_teclado_windows():
    import ctypes
    user32 = ctypes.windll.user32
    return lambda vk: bool(user32.GetAsyncKeyState(vk) & 0x8000)


def _leitor_controle_windows():
    import ctypes

    class JOYINFOEX(ctypes.Structure):
        _fields_ = [("dwSize", ctypes.c_uint), ("dwFlags", ctypes.c_uint),
                    ("dwXpos", ctypes.c_uint), ("dwYpos", ctypes.c_uint),
                    ("dwZpos", ctypes.c_uint), ("dwRpos", ctypes.c_uint),
                    ("dwUpos", ctypes.c_uint), ("dwVpos", ctypes.c_uint),
                    ("dwButtons", ctypes.c_uint),
                    ("dwButtonNumber", ctypes.c_uint),
                    ("dwPOV", ctypes.c_uint),
                    ("dwReserved1", ctypes.c_uint),
                    ("dwReserved2", ctypes.c_uint)]

    winmm = ctypes.windll.winmm

    def ler(controle_id):
        info = JOYINFOEX()
        info.dwSize = ctypes.sizeof(JOYINFOEX)
        info.dwFlags = 0x00000080  # JOY_RETURNBUTTONS
        resultado = winmm.joyGetPosEx(int(controle_id), ctypes.byref(info))
        return int(info.dwButtons) if resultado == 0 else 0

    return ler


def _cancelado(cancelar):
    if cancelar is None:
        return False
    if isinstance(cancelar, threading.Event):
        return cancelar.is_set()
    try:
        return bool(cancelar())
    except Exception:
        return False


def capturar_botao(timeout_s=TIMEOUT_PADRAO_S, cancelar=None,
                   leitor_teclado=None, leitor_controle=None,
                   intervalo_s=INTERVALO_PADRAO_S, relogio=None,
                   dormir=None, ids_controle=None, vks=None):
    """Espera o próximo aperto e devolve o botão capturado.

    Retorna dict com ``estado``: ``capturado`` (com ``botao`` no
    formato de ``ligacao.botao`` e ``descricao`` pronta p/ mostrar),
    ``timeout``, ``cancelado`` ou ``indisponivel`` (fora do Windows e
    sem leitores injetados). Bloqueia quem chama — o painel roda isto
    numa thread e acompanha com ``after``, sem travar a janela.
    """
    relogio = relogio or time.monotonic
    dormir = dormir or time.sleep
    if leitor_teclado is None and leitor_controle is None:
        if os.name != "nt":
            return {"estado": "indisponivel", "botao": None,
                    "descricao": "Captura de botão só funciona no "
                                 "Windows (teclado/controle do PC)."}
        leitor_teclado = _leitor_teclado_windows()
        leitor_controle = _leitor_controle_windows()
    vks = list(vks) if vks is not None else list(VKS_CAPTURA)
    ids = list(ids_controle) if ids_controle is not None else list(range(16))

    def ler_teclas():
        if leitor_teclado is None:
            return set()
        apertadas = set()
        for vk in vks:
            try:
                if leitor_teclado(vk):
                    apertadas.add(vk)
            except Exception:
                pass
        return apertadas

    def ler_controles():
        mascaras = {}
        if leitor_controle is None:
            return mascaras
        for controle_id in ids:
            try:
                mascaras[controle_id] = int(leitor_controle(controle_id)) \
                    & 0xFFFFFFFF
            except Exception:
                mascaras[controle_id] = 0
        return mascaras

    # Foto inicial: o que já está apertado não conta (clique do mouse
    # no botão, tecla segurada) até soltar e apertar de novo.
    teclas_antes = ler_teclas()
    controles_antes = ler_controles()
    modificador_pendente = None  # VK segurado sozinho, conta ao soltar
    inicio = relogio()
    while True:
        if _cancelado(cancelar):
            return {"estado": "cancelado", "botao": None,
                    "descricao": "Captura cancelada — nada foi salvo."}
        if relogio() - inicio >= float(timeout_s):
            return {"estado": "timeout", "botao": None,
                    "descricao": "Nenhum botão apertado a tempo — "
                                 "nada foi salvo."}
        teclas = ler_teclas()
        novas = teclas - teclas_antes
        if _VK_ESC in novas:
            return {"estado": "cancelado", "botao": None,
                    "descricao": "Captura cancelada (Esc) — "
                                 "nada foi salvo."}
        # tecla comum nova ganha na hora (inclusive com modificador junto)
        comuns = sorted(novas - _VKS_MODIFICADORES)
        if comuns:
            botao = {"tipo": "teclado", "tecla": nome_tecla(comuns[0])}
            return {"estado": "capturado", "botao": botao,
                    "descricao": descrever_botao(botao)}
        novos_mod = sorted(novas & _VKS_MODIFICADORES)
        if novos_mod and modificador_pendente is None:
            modificador_pendente = novos_mod[0]
        if modificador_pendente is not None \
                and modificador_pendente not in teclas:
            botao = {"tipo": "teclado",
                     "tecla": nome_tecla(modificador_pendente)}
            return {"estado": "capturado", "botao": botao,
                    "descricao": descrever_botao(botao)}
        teclas_antes = teclas

        controles = ler_controles()
        for controle_id in ids:
            antes = controles_antes.get(controle_id, 0)
            novos_bits = controles.get(controle_id, 0) & ~antes
            if novos_bits:
                numero = (novos_bits & -novos_bits).bit_length()  # 1..32
                botao = {"tipo": "controle", "controle_id": controle_id,
                         "controle_botao": numero}
                return {"estado": "capturado", "botao": botao,
                        "descricao": descrever_botao(botao)}
        controles_antes = controles
        dormir(intervalo_s)


def salvar_botao_config(caminho_config, botao, caminho_exemplo=None):
    """Grava ``ligacao.botao`` no config.json preservando o resto.

    Sem config.json, parte do config_exemplo (se dado/existir). Os
    campos do outro tipo são mantidos (capturou tecla, o controle
    antigo continua guardado e vice-versa). Escrita atômica.
    Devolve o config inteiro gravado.
    """
    caminho_config = Path(caminho_config)
    config = None
    for caminho in (caminho_config, caminho_exemplo):
        if caminho is None:
            continue
        try:
            dados = json.loads(Path(caminho).read_text(
                encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(dados, dict):
            config = dados
            break
    config = config or {}
    ligacao = config.get("ligacao")
    if not isinstance(ligacao, dict):
        ligacao = {}
        config["ligacao"] = ligacao
    atual = ligacao.get("botao")
    novo_botao = dict(atual) if isinstance(atual, dict) else {}
    novo_botao.update(botao or {})
    ligacao["botao"] = novo_botao
    temporario = caminho_config.with_suffix(".json.tmp")
    temporario.write_text(
        json.dumps(config, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    os.replace(temporario, caminho_config)
    return config
