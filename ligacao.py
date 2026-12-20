"""PitWall LMU — ligação por voz com a IA (push-to-talk em 2º plano).

O piloto aperta um botão escolhido (teclado, volante, controle de PS5 ou
qualquer controle que o Windows enxergue como joystick) e fala com a IA
que ele quiser, sem tirar o jogo da frente:

- o botão resolve a ligação daquela pergunta, conforme
  ``ligacao.modo_botao``: ``segurar`` = apertou começa a ouvir, soltou
  envia; ``alternar`` = aperta abre o microfone, aperta de novo fecha,
  envia e encerra aquela conversa. Ao abrir e ao enviar/encerrar, o
  programa confirma com um "OK" falado curto (``ligacao.confirmacao_ok``,
  padrão ligado), com ou sem o bip de ``ligacao.som_confirmacao``;
- a IA responde EM ÁUDIO (voz SAPI do Windows, já instalada; Piper é
  opção documentada) e o contexto fica salvo em
  ``sessoes/<data-hora>/`` (histórico, alertas falados, estratégia e
  eventos), retomável na próxima pergunta/ligação;
- alertas automáticos (``proxima_fala`` do engenheiro.json, já com
  prioridade/cooldown) são falados sozinhos, mas NUNCA por cima da
  ligação: entram numa fila e esperam a conversa acabar (crítico pode
  furar a fila dos outros alertas, não a conversa).

Modos de IA (``ligacao.modo_ia`` no config.json) — a IA/modelo que o
piloto usa, escolhida por ele no painel (Configurações) ou no config:
  "ponte"   a IA/agente externo dele: a pergunta vai para
            ``ponte/pergunta.txt`` (com o engenheiro.json ao lado) e a
            resposta é lida de ``ponte/resposta.txt`` (o modelo é o
            desse agente; o campo Modelo Ollama não se aplica);
  "ollama"  modelo local via Ollama (http://127.0.0.1:11434), com o
            engenheiro.json e o contexto da sessão no prompt. Usa o
            modelo de ``ligacao.ollama.modelo`` (padrão ``qwen3:8b``):
            o piloto baixa/escolhe o modelo que quiser no Ollama e
            escreve o nome dele no painel;
  "alertas" sem conversa: só os alertas automáticos falados.
O modo/modelo ativo fica em ``ligacao_status.json`` (``modo_ia`` +
``modelo_ia``) e no registro da sessão, sem nenhum segredo.

Ouvir (STT) é opcional e local: faster-whisper, se o piloto instalar
(``pip install faster-whisper sounddevice``). Nada é baixado/instalado
por este pacote. Sem STT, a pergunta entra por texto na ponte
(``ponte/pergunta.txt``) e a resposta continua falada.

Só biblioteca padrão. Teclado global: GetAsyncKeyState (ctypes/user32).
Controle/volante: joyGetPosEx (ctypes/winmm) — o Windows trata volante
e DualSense (com fio ou via Steam Input/DS4Windows) como joystick.
Nenhuma janela é aberta e nenhum foco é roubado: tudo roda escondido.
"""

from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

PASTA = Path(__file__).resolve().parent
DURACAO_MAX_PADRAO_S = 6 * 3600
# Falada uma vez quando a ligação liga (iniciar.pyw / Ligar tudo),
# pré-gravada na voz configurada; desliga em ligacao.boas_vindas.
MENSAGEM_BOAS_VINDAS = ("Seja bem-vindo ao PitWall, seu melhor engenheiro do automobilismo virtual.")


def _limpar_nome(valor):
    """Nome aproveitável ou None (vazio/placeholder = sem nome)."""
    if not isinstance(valor, str):
        return None
    texto = " ".join(valor.split()).strip(" ,.;:!?\"'")
    if not texto or texto.lower() in ("seu nome no jogo", "null", "none",
                                       "-", "--"):
        return None
    if not any(c.isalpha() for c in texto) or len(texto) > 80:
        return None
    return texto


def nome_exibicao_piloto(config_completa=None, engenheiro=None):
    """Como chamar o piloto: apelido do config > nome da sessão.

    Apelido é ``piloto.apelido`` (painel > Configurações, opcional);
    sem ele vale o nome capturado do player no jogo, publicado pelo
    coletor em ``engenheiro.json`` (``piloto.nome_exibicao`` /
    ``piloto.nome_capturado``). Sem nenhum dos dois, None — as falas
    vão sem nome, sem inventar.
    """
    piloto_cfg = (config_completa or {}).get("piloto") \
        if isinstance(config_completa, dict) else None
    if isinstance(piloto_cfg, dict):
        apelido = _limpar_nome(piloto_cfg.get("apelido"))
        if apelido:
            return apelido
    piloto = (engenheiro or {}).get("piloto") \
        if isinstance(engenheiro, dict) else None
    if isinstance(piloto, dict):
        for chave in ("nome_exibicao", "nome_capturado", "nome"):
            nome = _limpar_nome(piloto.get(chave))
            if nome:
                return nome
    return None


def mensagem_boas_vindas(nome=None):
    """Boas-vindas com o nome do piloto, ou a frase genérica sem nome."""
    nome = _limpar_nome(nome)
    if not nome:
        return MENSAGEM_BOAS_VINDAS
    return (f"Seja bem-vindo ao PitWall, {nome}, seu melhor engenheiro "
            "do automobilismo virtual.")
# Confirmação falada curta ao abrir o microfone e ao enviar/encerrar
# (ligacao.confirmacao_ok). Não é pergunta nem resposta da IA: não entra
# no contexto/histórico.
CONFIRMACAO_OK = "OK"
OLLAMA_URL_PADRAO = "http://127.0.0.1:11434"
OLLAMA_MODELO_PADRAO = "qwen3:8b"

# --------------------------------------------------------------------------
# Configuração (padrões + config.json do piloto; painel edita o mesmo arquivo)
# --------------------------------------------------------------------------

CONFIG_PADRAO = {
    "piloto": {
        # como quer ser chamado (opcional; painel > Configurações).
        # Vazio = nome capturado do player no jogo; sem nome, sem nome.
        "apelido": None,
    },
    "ligacao": {
        "habilitada": True,
        "modo_ia": "ponte",            # ponte | ollama | alertas
        "modo_botao": "segurar",       # segurar | alternar
        "botao": {
            "tipo": "teclado",         # teclado | controle
            "tecla": "F9",             # nome da tecla (ver TECLAS) ou VK numérico
            "controle_id": 0,          # 0..15 (ordem do Windows)
            "controle_botao": 1,       # 1..32
        },
        "som_confirmacao": True,       # bip curto ao abrir/enviar
        "confirmacao_ok": True,        # fala "OK" ao abrir e ao enviar
        "alertas_automaticos": True,
        "boas_vindas": True,           # fala a frase ao ligar, 1x
        "timeout_resposta_s": 60,
        # modelo que o piloto escolher/baixar no Ollama (painel edita)
        "ollama": {"url": OLLAMA_URL_PADRAO, "modelo": OLLAMA_MODELO_PADRAO},
        "stt": {"habilitado": True, "modelo": "small", "idioma": "pt"},
        "retomar_contexto": True,
    },
    "voz": {
        "motor": "sapi",               # sapi | piper | nenhum
        "voz_nome": None,              # None = voz padrão do Windows
        "velocidade": 2,               # SAPI: -10 (lenta) .. 10 (rápida)
        "volume": 100,                 # 0..100
        "piper_executavel": None,      # caminho do piper.exe (opcional)
        "piper_modelo": None,          # caminho do .onnx da voz (opcional)
        "nome_para_chamar": "Engenheiro",
        "responder_falando": True,
        "alertas_criticos_podem_interromper": True,
        "alertas_pre_gravados": True,  # alerta toca áudio pronto (audios/)
        "alertas_voz": "noelle",       # noelle | masculina | local (PC)
    },
}

# Teclas nomeadas -> código virtual do Windows (VK). Também aceita número.
TECLAS = {
    "F1": 0x70, "F2": 0x71, "F3": 0x72, "F4": 0x73, "F5": 0x74, "F6": 0x75,
    "F7": 0x76, "F8": 0x77, "F9": 0x78, "F10": 0x79, "F11": 0x7A, "F12": 0x7B,
    "F13": 0x7C, "F14": 0x7D, "F15": 0x7E, "F16": 0x7F,
    "CTRL": 0x11, "CONTROL": 0x11, "SHIFT": 0x10, "ALT": 0x12,
    "CTRL_ESQUERDO": 0xA2, "CTRL_DIREITO": 0xA3,
    "SHIFT_ESQUERDO": 0xA0, "SHIFT_DIREITO": 0xA1,
    "ALT_ESQUERDO": 0xA4, "ALT_DIREITO": 0xA5,
    "ESPACO": 0x20, "SPACE": 0x20, "ENTER": 0x0D, "TAB": 0x09,
    "CAPSLOCK": 0x14, "INSERT": 0x2D, "DELETE": 0x2E, "HOME": 0x24,
    "END": 0x23, "PAGEUP": 0x21, "PAGEDOWN": 0x22,
    "BACKSPACE": 0x08, "PAUSE": 0x13, "PRINTSCREEN": 0x2C,
    "SETA_ESQUERDA": 0x25, "SETA_CIMA": 0x26, "SETA_DIREITA": 0x27,
    "SETA_BAIXO": 0x28, "WIN_ESQUERDO": 0x5B, "WIN_DIREITO": 0x5C,
    "MENU": 0x5D, "NUMPAD_MULTIPLICAR": 0x6A, "NUMPAD_SOMAR": 0x6B,
    "NUMPAD_SUBTRAIR": 0x6D, "NUMPAD_PONTO": 0x6E,
    "NUMPAD_DIVIDIR": 0x6F, "NUMLOCK": 0x90, "SCROLLLOCK": 0x91,
    "F17": 0x80, "F18": 0x81, "F19": 0x82, "F20": 0x83, "F21": 0x84,
    "F22": 0x85, "F23": 0x86, "F24": 0x87,
    "NUMPAD0": 0x60, "NUMPAD1": 0x61, "NUMPAD2": 0x62, "NUMPAD3": 0x63,
    "NUMPAD4": 0x64, "NUMPAD5": 0x65, "NUMPAD6": 0x66, "NUMPAD7": 0x67,
    "NUMPAD8": 0x68, "NUMPAD9": 0x69,
    "MOUSE_MEIO": 0x04, "MOUSE_4": 0x05, "MOUSE_5": 0x06,
}
for _letra in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
    TECLAS[_letra] = ord(_letra)


def codigo_tecla(tecla):
    """Nome ('F9', 'V', 'CTRL_DIREITO') ou número -> VK, ou None."""
    if isinstance(tecla, (int, float)) and not isinstance(tecla, bool):
        return int(tecla) if 1 <= int(tecla) <= 254 else None
    if isinstance(tecla, str):
        texto = tecla.strip().upper().replace(" ", "_").replace("-", "_")
        if texto in TECLAS:
            return TECLAS[texto]
        if texto.isdigit():
            return codigo_tecla(int(texto))
    return None


def _mesclar(padrao, usuario):
    """Mescla profunda: o config do piloto sobrescreve só o que ele pôs."""
    resultado = dict(padrao)
    for chave, valor in (usuario or {}).items():
        if isinstance(valor, dict) and isinstance(resultado.get(chave), dict):
            resultado[chave] = _mesclar(resultado[chave], valor)
        elif not chave.startswith("_"):
            resultado[chave] = valor
    return resultado


def config_ligacao(config):
    """Seções ligacao+voz com padrões aplicados (config antigo funciona)."""
    config = config or {}
    return {
        "ligacao": _mesclar(CONFIG_PADRAO["ligacao"], config.get("ligacao")),
        "voz": _mesclar(CONFIG_PADRAO["voz"], config.get("voz")),
    }


def ia_ativa(config_ligacao_dict):
    """Modo/modelo de IA ativos, a partir da seção ``ligacao``.

    ``modelo_ia`` só vem preenchido no modo ollama (o modelo que o
    piloto escolheu/baixou, ``ligacao.ollama.modelo``); na ponte quem
    responde é o agente externo dele e em alertas não há conversa.
    ``descricao`` é para status/log, sem URL nem segredo.
    """
    cfg = config_ligacao_dict or {}
    modo = str(cfg.get("modo_ia") or "ponte").strip().lower()
    if modo not in ("ponte", "ollama", "alertas"):
        modo = "ponte"
    ollama = cfg.get("ollama") if isinstance(cfg.get("ollama"), dict) else {}
    modelo = str(ollama.get("modelo") or "").strip() or OLLAMA_MODELO_PADRAO
    url = str(ollama.get("url") or "").strip() or OLLAMA_URL_PADRAO
    if modo == "ollama":
        descricao = f"modo ollama, modelo {modelo}"
    elif modo == "alertas":
        descricao = "modo alertas (sem conversa)"
    else:
        descricao = "modo ponte (agente externo do piloto)"
    return {"modo_ia": modo,
            "modelo_ia": modelo if modo == "ollama" else None,
            "ollama_modelo": modelo, "ollama_url": url,
            "descricao": descricao}


def limpar_confirmacao_captada(texto, confirmacao_ok=True):
    """Tira um "OK" inicial que o microfone capturou da confirmação.

    O OK de abertura é falado com o microfone já aberto; se o alto-
    falante vazar para a gravação, a transcrição começa com "OK".
    Esse OK não é pergunta do piloto. Sem confirmação ligada, o texto
    volta intacto.
    """
    texto = " ".join(str(texto or "").split())
    if not confirmacao_ok:
        return texto
    return re.sub(r"^ok\b[\s,.:;!¡¿?\-—]*", "", texto,
                  flags=re.IGNORECASE).strip()


def carregar_config(pasta=None):
    """config.json da pasta; sem ele, config_exemplo.json; senão padrões."""
    pasta = Path(pasta) if pasta else PASTA
    for nome in ("config.json", "config_exemplo.json"):
        try:
            dados = json.loads((pasta / nome).read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(dados, dict):
            return dados
    return {}


def salvar_config(pasta, alteracoes):
    """Grava alterações no config.json preservando o resto (atômico)."""
    pasta = Path(pasta) if pasta else PASTA
    atual = {}
    for nome in ("config.json", "config_exemplo.json"):
        try:
            dados = json.loads((pasta / nome).read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(dados, dict):
            atual = dados
            break
    novo = _mesclar(atual, alteracoes)
    caminho = pasta / "config.json"
    temporario = caminho.with_suffix(".json.tmp")
    temporario.write_text(json.dumps(novo, ensure_ascii=False, indent=2) + "\n",
                          encoding="utf-8")
    os.replace(temporario, caminho)
    return novo


def agora_iso():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def ler_json(caminho):
    try:
        dados = json.loads(Path(caminho).read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return None
    return dados if isinstance(dados, dict) else None


def escrever_texto_atomico(caminho, texto):
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temporario = caminho.with_suffix(caminho.suffix + ".tmp")
    temporario.write_text(texto, encoding="utf-8")
    os.replace(temporario, caminho)


# --------------------------------------------------------------------------
# Botão push-to-talk (teclado global e controle/volante, sem janela)
# --------------------------------------------------------------------------

class BotaoTeclado:
    """Tecla global via GetAsyncKeyState — funciona com o jogo na frente."""

    def __init__(self, tecla, leitor=None):
        self.vk = codigo_tecla(tecla)
        self._leitor = leitor  # injetável para teste: leitor(vk) -> bool

    def apertado(self):
        if self.vk is None:
            return False
        if self._leitor is not None:
            return bool(self._leitor(self.vk))
        if os.name != "nt":
            return False
        import ctypes
        # bit alto = tecla apertada agora
        return bool(ctypes.windll.user32.GetAsyncKeyState(self.vk) & 0x8000)


class BotaoControle:
    """Botão de joystick/volante/PS5 via winmm joyGetPosEx (stdlib).

    O Windows enxerga volante e controle como joystick numerado
    (0..15); cada botão é um bit. DualSense por Bluetooth pode precisar
    de Steam Input ou DS4Windows para aparecer como joystick — com fio
    costuma aparecer direto. Alternativa opcional: pygame (documentada).
    """

    def __init__(self, controle_id=0, botao=1, leitor=None):
        self.controle_id = max(0, min(15, int(controle_id or 0)))
        self.botao = max(1, min(32, int(botao or 1)))
        self._leitor = leitor  # injetável: leitor(id) -> máscara de botões

    def mascara(self):
        if self._leitor is not None:
            return int(self._leitor(self.controle_id))
        if os.name != "nt":
            return 0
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

        info = JOYINFOEX()
        info.dwSize = ctypes.sizeof(JOYINFOEX)
        info.dwFlags = 0x00000080  # JOY_RETURNBUTTONS
        resultado = ctypes.windll.winmm.joyGetPosEx(
            self.controle_id, ctypes.byref(info))
        return int(info.dwButtons) if resultado == 0 else 0

    def apertado(self):
        return bool(self.mascara() & (1 << (self.botao - 1)))


def criar_botao(config_botao, leitor_tecla=None, leitor_controle=None):
    config_botao = config_botao or {}
    if str(config_botao.get("tipo") or "teclado").lower() == "controle":
        return BotaoControle(config_botao.get("controle_id", 0),
                             config_botao.get("controle_botao", 1),
                             leitor=leitor_controle)
    return BotaoTeclado(config_botao.get("tecla", "F9"), leitor=leitor_tecla)


class DetectorPushToTalk:
    """Transforma o estado do botão em eventos comecou/terminou.

    modo "segurar": apertou começa, soltou envia/encerra a pergunta.
    modo "alternar": aperta abre o microfone, aperta de novo fecha,
    envia e encerra a conversa daquela pergunta (o botão resolve a
    ligação; soltar entre os dois apertos não faz nada).
    """

    def __init__(self, modo="segurar"):
        self.modo = "alternar" if modo == "alternar" else "segurar"
        self.ouvindo = False
        self._anterior = False

    def atualizar(self, apertado):
        apertado = bool(apertado)
        borda_subida = apertado and not self._anterior
        borda_descida = not apertado and self._anterior
        self._anterior = apertado
        if self.modo == "segurar":
            if borda_subida and not self.ouvindo:
                self.ouvindo = True
                return "comecou"
            if borda_descida and self.ouvindo:
                self.ouvindo = False
                return "terminou"
        else:
            if borda_subida:
                self.ouvindo = not self.ouvindo
                return "comecou" if self.ouvindo else "terminou"
        return None


# --------------------------------------------------------------------------
# Voz de resposta (TTS): SAPI do Windows, Piper opcional, ou nenhuma
# --------------------------------------------------------------------------

_SCRIPT_SAPI = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$sintetizador = New-Object System.Speech.Synthesis.SpeechSynthesizer
if ($env:PITWALL_VOZ) {
  try { $sintetizador.SelectVoice($env:PITWALL_VOZ) } catch {}
}
$sintetizador.Rate = [int]$env:PITWALL_VELOCIDADE
$sintetizador.Volume = [int]$env:PITWALL_VOLUME
$texto = [Console]::In.ReadToEnd()
if ($texto.Trim()) { $sintetizador.Speak($texto) }
"""

_SCRIPT_LISTAR_VOZES = r"""
Add-Type -AssemblyName System.Speech
$sintetizador = New-Object System.Speech.Synthesis.SpeechSynthesizer
$sintetizador.GetInstalledVoices() | ForEach-Object {
  $info = $_.VoiceInfo
  "$($info.Name)|$($info.Culture.Name)|$($info.Gender)"
}
"""


_processos_fala = set()
_trava_fala = threading.Lock()


def interromper_fala():
    """Mata o PowerShell/Piper que está falando agora (desligar/crítico).

    Antes a fala SAPI era um subprocess.run de até 120 s que ninguém
    interrompia: desligar parava o daemon mas a voz continuava órfã.
    """
    with _trava_fala:
        processos = list(_processos_fala)
    for processo in processos:
        try:
            processo.terminate()
        except Exception:
            pass


def _velocidade_voz(config):
    velocidade = (config or {}).get("velocidade")
    velocidade = 2 if velocidade is None else int(velocidade)
    return max(-10, min(10, velocidade))


def _powershell_oculto(script, entrada=None, ambiente=None, timeout=120):
    """PowerShell sem janela (nunca rouba foco), texto pela entrada.

    Registrado em _processos_fala: interromper_fala() mata na hora."""
    opcoes = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE,
              "stderr": subprocess.DEVNULL, "text": True,
              "encoding": "utf-8", "errors": "replace"}
    if os.name == "nt":
        opcoes["creationflags"] = subprocess.CREATE_NO_WINDOW
    env = dict(os.environ)
    env.update(ambiente or {})
    processo = subprocess.Popen(
        ["powershell", "-NoProfile", "-NonInteractive",
         "-WindowStyle", "Hidden", "-Command", script],
        env=env, **opcoes)
    with _trava_fala:
        _processos_fala.add(processo)
    try:
        saida, _ = processo.communicate(input=entrada, timeout=timeout)
    except subprocess.TimeoutExpired:
        processo.kill()
        saida, _ = processo.communicate()
        raise
    finally:
        with _trava_fala:
            _processos_fala.discard(processo)

    class _Resultado:
        pass
    resultado = _Resultado()
    resultado.stdout = saida
    resultado.returncode = processo.returncode
    return resultado


def listar_vozes_sapi(executor=None):
    """Vozes instaladas no Windows: [{nome, idioma, genero}]. [] fora do Win."""
    if executor is None and os.name != "nt":
        return []
    try:
        resultado = (executor or _powershell_oculto)(_SCRIPT_LISTAR_VOZES)
        saida = resultado.stdout or ""
    except Exception:
        return []
    vozes = []
    for linha in saida.splitlines():
        partes = [p.strip() for p in linha.split("|")]
        if partes and partes[0]:
            vozes.append({"nome": partes[0],
                          "idioma": partes[1] if len(partes) > 1 else "",
                          "genero": partes[2] if len(partes) > 2 else ""})
    return vozes


def escolher_voz(vozes, nome_desejado=None):
    """Voz pedida se existir; senão pt-BR; senão a primeira; senão None."""
    vozes = list(vozes or [])
    if not vozes:
        return None
    if nome_desejado:
        for voz in vozes:
            if voz["nome"].lower() == str(nome_desejado).strip().lower():
                return voz["nome"]
    for voz in vozes:
        if str(voz.get("idioma", "")).lower().startswith("pt"):
            return voz["nome"]
    return vozes[0]["nome"]


class Falante:
    """Fala um texto por vez (a fila garante que nunca sobrepõe)."""

    def __init__(self, config_voz, executor=None, pasta=None, banco=None):
        self.config = config_voz or {}
        self._executor = executor  # injetável p/ teste: executor(texto, cfg)
        self._banco = banco
        if self._banco is None and self.config.get(
                "alertas_pre_gravados", True):
            try:
                import voz_alertas
                # voz.alertas_voz: "noelle" (padrão, audios/noelle/),
                # "masculina" (audios/masculina/) ou "local" (voz do
                # PC) — só o banco escolhido toca, sem misturar; banco
                # faltando cai p/ local com aviso (aviso_fallback)
                self._banco = voz_alertas.selecionar_banco(
                    pasta=pasta, config_voz=self.config)
            except Exception:
                self._banco = None

    @property
    def origem_voz_alertas(self):
        """Voz que os alertas realmente tocam: noelle|masculina|local
        (ou externo, se configurado). Banco escolhido faltando =
        'local', nunca a outra voz gravada."""
        return getattr(self._banco, "origem", "local")

    @property
    def aviso_voz_alertas(self):
        """Fallback declarado (banco escolhido ausente) ou None."""
        return getattr(self._banco, "aviso_fallback", None)

    def falar_alerta(self, texto, alerta_id=None, frase_sem_nome=None,
                     nome_piloto=None):
        """Alerta: toca o áudio pré-gravado na hora; sem banco/áudio,
        gera a voz na hora como antes.

        ``frase_sem_nome`` é a versão genérica da frase dinâmica com
        nome de jogador: na voz gravada escolhida, se a frase completa
        não tiver áudio, toca a genérica nessa voz antes de cair para
        a voz local/SAPI da frase inteira. ``nome_piloto`` é o vocativo
        do piloto na frase: o banco gravado tenta montar os trechos
        (incl. o trecho do nome) na MESMA voz e, faltando qualquer um,
        toca a ``frase_sem_nome`` nessa voz — nunca mistura vozes."""
        if str(self.config.get("motor") or "sapi").lower() == "nenhum":
            return False
        if self._banco is not None and self.config.get(
                "alertas_pre_gravados", True):
            try:
                kwargs = {"alerta_id": alerta_id,
                          "frase_sem_nome": frase_sem_nome}
                if nome_piloto:
                    kwargs["nome_piloto"] = nome_piloto
                try:
                    tocou = self._banco.tocar_frase(texto, **kwargs)
                except TypeError:  # banco antigo/dublê sem nome_piloto
                    kwargs.pop("nome_piloto", None)
                    tocou = self._banco.tocar_frase(texto, **kwargs)
                if tocou:
                    return True
            except Exception:
                pass
        return self.falar(texto)

    def interromper(self):
        """Para a fala atual (crítico furando a fila ou desligar):
        áudio pré-gravado, geração e SAPI/Piper em andamento."""
        if self._banco is not None:
            self._banco.interromper()
        interromper_fala()
        if os.name == "nt" and self._executor is None:
            try:
                import winsound
                winsound.PlaySound(None, winsound.SND_PURGE)
            except Exception:
                pass

    def falar(self, texto):
        texto = " ".join(str(texto or "").split())
        if not texto:
            return False
        motor = str(self.config.get("motor") or "sapi").lower()
        if motor == "nenhum":
            return False
        if self._executor is not None:
            self._executor(texto, self.config)
            return True
        if motor == "piper":
            return self._falar_piper(texto)
        return self._falar_sapi(texto)

    def _falar_sapi(self, texto):
        if os.name != "nt":
            return False
        velocidade = _velocidade_voz(self.config)
        volume = max(0, min(100, int(self.config.get("volume", 100))))
        ambiente = {"PITWALL_VOZ": str(self.config.get("voz_nome") or ""),
                    "PITWALL_VELOCIDADE": str(velocidade),
                    "PITWALL_VOLUME": str(volume)}
        try:
            _powershell_oculto(_SCRIPT_SAPI, entrada=texto, ambiente=ambiente)
            return True
        except Exception:
            return False

    def _falar_piper(self, texto):
        executavel = self.config.get("piper_executavel")
        modelo = self.config.get("piper_modelo")
        if not executavel or not modelo:
            return self._falar_sapi(texto)  # sem Piper configurado, SAPI
        try:
            processo = subprocess.Popen(
                [str(executavel), "--model", str(modelo), "--output-raw"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW
                if os.name == "nt" else 0)
            with _trava_fala:
                _processos_fala.add(processo)
            try:
                audio, _ = processo.communicate(
                    texto.encode("utf-8"), timeout=60)
            finally:
                with _trava_fala:
                    _processos_fala.discard(processo)
            if os.name == "nt" and audio:
                import winsound
                # Piper entrega PCM 16-bit mono; toca via arquivo wav temp.
                import tempfile
                import wave
                with tempfile.NamedTemporaryFile(suffix=".wav",
                                                 delete=False) as arquivo:
                    caminho = arquivo.name
                with wave.open(caminho, "wb") as wav:
                    wav.setnchannels(1)
                    wav.setsampwidth(2)
                    wav.setframerate(22050)
                    wav.writeframes(audio)
                winsound.PlaySound(caminho, winsound.SND_FILENAME)
                os.unlink(caminho)
            return bool(audio)
        except Exception:
            return False


def bip_confirmacao(tipo="inicio"):
    """Som curto de 'pode falar'/'recebido', sem janela. Silencioso se falhar."""
    if os.name != "nt":
        return
    try:
        import winsound
        winsound.Beep(880 if tipo == "inicio" else 660, 90)
    except Exception:
        pass


class FilaDeFala:
    """Fila de falas: conversa primeiro, alerta crítico fura os alertas,
    nada fala por cima de outra fala nem da ligação em andamento.

    Alerta enfileirado durante a ligação ESPERA, mas não bloqueia a
    resposta da conversa: a escolha do próximo item ignora alertas
    enquanto ``em_ligacao`` estiver ligado. A confirmação "OK"
    (origem ``confirmacao``, prioridade de conversa) entra na mesma
    fila: fala na ordem em que foi enfileirada, antes da resposta e
    nunca por cima de outra fala.
    """

    PRIORIDADES = {"conversa": 0, "critico": 1, "importante": 2, "info": 3}

    def __init__(self, falante, ao_falar=None,
                 critico_interrompe_ligacao=False):
        self.falante = falante
        # Crítico nunca fala por cima da ligação, salvo se configurado.
        self.critico_interrompe_ligacao = bool(critico_interrompe_ligacao)
        self._falando = None  # item tocando agora (p/ interrupção)
        self.ao_falar = ao_falar  # callback(item) p/ registrar no contexto
        self._itens = []          # (nivel, sequencia, item)
        self._sequencia = 0
        self._condicao = threading.Condition()
        self.em_ligacao = False   # True enquanto ouve/espera/responde
        self._parar = threading.Event()
        self._thread = None

    def enfileirar(self, texto, prioridade="info", origem="alerta",
                   alerta_id=None, interromper=False, frase_sem_nome=None,
                   nome_piloto=None):
        texto = " ".join(str(texto or "").split())
        if not texto:
            return False
        with self._condicao:
            self._sequencia += 1
            nivel = self.PRIORIDADES.get(prioridade, 3)
            self._itens.append((nivel, self._sequencia,
                                {"texto": texto, "prioridade": prioridade,
                                 "origem": origem, "alerta_id": alerta_id,
                                 "frase_sem_nome": frase_sem_nome,
                                 "nome_piloto": nome_piloto,
                                 "horario": agora_iso()}))
            # Crítico pré-gravado fura a fila: descarta alertas menos
            # importantes esperando e interrompe a fala atual se ela for
            # menos importante. Por cima da ligação, só se configurado.
            if origem == "alerta" and prioridade == "critico" \
                    and interromper:
                self._itens = [e for e in self._itens
                               if e[2]["origem"] != "alerta"
                               or e[0] <= nivel]
                falando = self._falando
                pode_interromper = falando is not None and (
                    falando["prioridade"] not in ("critico", "conversa")
                    or (falando["prioridade"] == "conversa"
                        and self.critico_interrompe_ligacao))
                if pode_interromper:
                    try:
                        self.falante.interromper()
                    except Exception:
                        pass
            self._condicao.notify_all()
        return True

    def definir_em_ligacao(self, valor):
        with self._condicao:
            self.em_ligacao = bool(valor)
            self._condicao.notify_all()

    def pendentes(self):
        with self._condicao:
            return len(self._itens)

    def _proximo(self):
        """Item mais prioritário que pode falar agora, ou None."""
        candidatos = [entrada for entrada in self._itens
                      if entrada[2]["origem"] != "alerta"
                      or not self.em_ligacao
                      or (entrada[2]["prioridade"] == "critico"
                          and self.critico_interrompe_ligacao)]
        if not candidatos:
            return None
        escolhido = min(candidatos)
        self._itens.remove(escolhido)
        return escolhido[2]

    def _trabalhar(self):
        while not self._parar.is_set():
            with self._condicao:
                item = self._proximo()
                if item is None:
                    self._condicao.wait(timeout=0.2)
                    continue
            with self._condicao:
                self._falando = item
            try:
                if item["origem"] == "alerta" and hasattr(
                        self.falante, "falar_alerta"):
                    # kwargs só com o que existe: dublês antigos de
                    # falar_alerta(texto, alerta_id) continuam valendo
                    kwargs = {"alerta_id": item.get("alerta_id")}
                    if item.get("frase_sem_nome"):
                        kwargs["frase_sem_nome"] = item["frase_sem_nome"]
                    if item.get("nome_piloto"):
                        kwargs["nome_piloto"] = item["nome_piloto"]
                    try:
                        self.falante.falar_alerta(item["texto"], **kwargs)
                    except TypeError:
                        kwargs.pop("nome_piloto", None)
                        kwargs.pop("frase_sem_nome", None)
                        self.falante.falar_alerta(item["texto"], **kwargs)
                else:
                    self.falante.falar(item["texto"])
            except Exception:
                pass
            finally:
                with self._condicao:
                    self._falando = None
            if self.ao_falar:
                try:
                    self.ao_falar(item)
                except Exception:
                    pass

    def iniciar(self):
        with self._condicao:
            self._parar.clear()
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._trabalhar,
                                                daemon=True)
                self._thread.start()
            self._condicao.notify_all()

    def parar(self):
        """Desligar: descarta a fila e interrompe a fala atual."""
        self._parar.set()
        with self._condicao:
            self._itens.clear()
            self._condicao.notify_all()
        try:
            self.falante.interromper()
        except Exception:
            pass


# --------------------------------------------------------------------------
# Contexto da sessão: salvo ao desligar, retomado na próxima ligação
# --------------------------------------------------------------------------

class ContextoSessao:
    """Histórico da ligação + alertas falados + estratégia/eventos.

    Grava em ``sessoes/<data-hora>/conversa.jsonl`` e ``resumo.md`` a
    cada troca (se o programa fechar de repente, o contexto já está no
    disco). ``retomar`` lê a sessão mais recente para a IA continuar de
    onde parou.
    """

    def __init__(self, pasta, retomar=True, agora=None):
        self.pasta_base = Path(pasta) / "sessoes"
        momento = agora or datetime.now()
        self.nome = momento.strftime("%Y-%m-%d_%H-%M-%S")
        self.pasta = self.pasta_base / self.nome
        self.registros = []
        self.anterior = self._ler_anterior() if retomar else []

    def _ler_anterior(self, limite=20):
        if not self.pasta_base.exists():
            return []
        sessoes = sorted((p for p in self.pasta_base.iterdir() if p.is_dir()),
                         reverse=True)
        for sessao in sessoes:
            arquivo = sessao / "conversa.jsonl"
            if not arquivo.exists():
                continue
            registros = []
            for linha in arquivo.read_text(encoding="utf-8-sig",
                                           errors="replace").splitlines():
                try:
                    registros.append(json.loads(linha))
                except json.JSONDecodeError:
                    continue
            if registros:
                return registros[-limite:]
        return []

    def registrar(self, tipo, texto, **extra):
        registro = {"horario": agora_iso(), "tipo": tipo,
                    "texto": str(texto or ""), **extra}
        self.registros.append(registro)
        try:
            self.pasta.mkdir(parents=True, exist_ok=True)
            with open(self.pasta / "conversa.jsonl", "a",
                      encoding="utf-8") as arquivo:
                arquivo.write(json.dumps(registro, ensure_ascii=False) + "\n")
        except OSError:
            pass
        return registro

    def fechar(self, engenheiro=None):
        """Resumo legível da sessão (estratégia, eventos, conversa)."""
        engenheiro = engenheiro or {}
        linhas = [f"# Sessão PitWall LMU — {self.nome}", ""]
        if engenheiro.get("pista"):
            linhas.append(f"- Pista: {engenheiro['pista']}")
        estrategia = engenheiro.get("estrategia") or {}
        if estrategia:
            linhas.append(f"- Estratégia: {json.dumps(estrategia, ensure_ascii=False)}")
        eventos = engenheiro.get("ultimos_eventos") or []
        if eventos:
            linhas += ["", "## Eventos"]
            linhas += [f"- {e.get('horario', '')} {e.get('tipo')}: "
                       f"{e.get('detalhe')}" for e in eventos]
        linhas += ["", "## Conversa e alertas falados"]
        rotulos = {"piloto": "Piloto", "ia": "Engenheiro (IA)",
                   "alerta": "Alerta falado", "sistema": "Sistema"}
        for registro in self.registros:
            rotulo = rotulos.get(registro["tipo"], registro["tipo"])
            linhas.append(f"- [{registro['horario']}] **{rotulo}:** "
                           f"{registro['texto']}")
        try:
            self.pasta.mkdir(parents=True, exist_ok=True)
            escrever_texto_atomico(self.pasta / "resumo.md",
                                   "\n".join(linhas) + "\n")
        except OSError:
            pass
        return self.pasta

    def historico_para_ia(self, limite=10):
        """Últimas trocas (sessão anterior + esta) em texto curto."""
        todos = self.anterior + self.registros
        linhas = []
        for registro in todos[-limite:]:
            if registro["tipo"] in ("piloto", "ia"):
                quem = "Piloto" if registro["tipo"] == "piloto" else "Engenheiro"
                linhas.append(f"{quem}: {registro['texto']}")
        return "\n".join(linhas)


# --------------------------------------------------------------------------
# Quem responde: ponte (qualquer IA), Ollama local, ou só alertas
# --------------------------------------------------------------------------

def resumo_engenheiro_para_ia(engenheiro):
    """Versão enxuta do engenheiro.json para o prompt/ponte."""
    engenheiro = engenheiro or {}
    chaves = ("coletado_em", "idade_s", "jogo_acessivel", "motivo", "pista",
              "sessao", "piloto", "gap_frente", "gap_tras", "tendencia",
              "combustivel", "energia_virtual", "jogador_marcado",
              "estrategia", "estado_carro", "clima", "alertas_ativos",
              "proxima_fala", "ultimos_eventos", "nao_disponivel")
    return {chave: engenheiro[chave] for chave in chaves
            if chave in engenheiro}


class PonteIA:
    """Qualquer IA/agente externo pela pasta ponte/.

    Escreve pergunta.txt (pergunta + contexto + resumo do engenheiro) e
    espera resposta.txt ser atualizada pelo agente. É o mesmo padrão da
    ponte do Projeto Noelle: arquivo entra, arquivo sai, sem janela.
    """

    def __init__(self, pasta):
        self.pasta = Path(pasta) / "ponte"
        self.pergunta = self.pasta / "pergunta.txt"
        self.resposta = self.pasta / "resposta.txt"
        self.estado = self.pasta / "estado.json"

    def perguntar(self, pergunta, engenheiro=None, historico="",
                  timeout_s=60, intervalo_s=0.25, dormir=time.sleep,
                  parar_event=None):
        self.pasta.mkdir(parents=True, exist_ok=True)
        antes = self.resposta.stat().st_mtime if self.resposta.exists() else 0
        conteudo = [
            "# Pergunta do piloto (PitWall LMU — ligação por voz)",
            f"horario: {agora_iso()}",
            "",
            "## Pergunta",
            pergunta,
            "",
            "## Histórico recente",
            historico or "(sem histórico)",
            "",
            "## Dados do engenheiro (engenheiro.json resumido)",
            json.dumps(resumo_engenheiro_para_ia(engenheiro),
                       ensure_ascii=False, indent=2),
            "",
            "## Como responder",
            "Escreva a resposta em ponte/resposta.txt: português, curta,",
            "uma ideia por frase, números claros para ouvir dirigindo.",
            "Se piloto.nome_exibicao existir, pode chamar o piloto por",
            "esse nome de vez em quando; sem nome, não invente um.",
            "Detalhes em INSTRUCOES_PARA_IA.md (protocolo da ligação).",
        ]
        escrever_texto_atomico(self.pergunta, "\n".join(conteudo) + "\n")
        escrever_texto_atomico(self.estado, json.dumps(
            {"estado": "aguardando_resposta", "horario": agora_iso()},
            ensure_ascii=False) + "\n")
        limite = time.monotonic() + timeout_s
        while time.monotonic() < limite:
            if parar_event is not None and parar_event.is_set():
                return None  # desligando: não espera a IA por até 60 s
            if self.resposta.exists() and \
                    self.resposta.stat().st_mtime > antes:
                texto = self.resposta.read_text(
                    encoding="utf-8-sig", errors="replace").strip()
                if texto:
                    escrever_texto_atomico(self.estado, json.dumps(
                        {"estado": "respondido", "horario": agora_iso()},
                        ensure_ascii=False) + "\n")
                    return texto
            dormir(intervalo_s)
        return None


PROMPT_ENGENHEIRO = """Você é o engenheiro de corrida do piloto no Le Mans Ultimate, falando por voz durante a corrida.
Regras: português brasileiro, resposta curta (no máximo 2 frases), uma ideia por frase, número primeiro e claro para ouvir dirigindo (ex.: "gap de dois segundos e três décimos"). Nunca invente dado ausente: se estiver null ou nao_disponivel, diga que não tem esse dado. Confira a idade dos dados; se estiverem velhos, avise. Confirme o entendimento quando o piloto pedir uma ação. Se piloto.nome_exibicao existir nos dados, pode chamar o piloto por esse nome de vez em quando, sem exagerar; sem nome, não invente um. Sem emoji, sem markdown."""


def perguntar_ollama(pergunta, engenheiro=None, historico="",
                     url=OLLAMA_URL_PADRAO, modelo=OLLAMA_MODELO_PADRAO,
                     timeout_s=60, abridor=None):
    """Modelo local via Ollama (o configurado pelo piloto).

    None se o Ollama não responder."""
    prompt = (f"{PROMPT_ENGENHEIRO}\n\nHistórico recente:\n"
              f"{historico or '(sem histórico)'}\n\n"
              f"Dados do engenheiro:\n"
              f"{json.dumps(resumo_engenheiro_para_ia(engenheiro), ensure_ascii=False)}\n\n"
              f"Pergunta do piloto: {pergunta}\nResposta falada:")
    corpo = json.dumps({"model": modelo, "prompt": prompt,
                        "stream": False}).encode("utf-8")
    requisicao = urllib.request.Request(
        url.rstrip("/") + "/api/generate", data=corpo,
        headers={"Content-Type": "application/json"})
    abrir = abridor or urllib.request.urlopen
    try:
        with abrir(requisicao, timeout=timeout_s) as resposta:
            dados = json.loads(resposta.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError):
        return None
    texto = " ".join(str(dados.get("response") or "").split())
    return texto or None


# --------------------------------------------------------------------------
# Ouvir o piloto (STT local opcional; sem ele, pergunta por texto na ponte)
# --------------------------------------------------------------------------

def stt_disponivel():
    try:
        import faster_whisper  # noqa: F401
        import sounddevice  # noqa: F401
        return True
    except Exception:
        return False


class Gravador:
    """Grava o microfone enquanto o botão está apertado (sounddevice).

    Sem sounddevice/faster-whisper instalados, ``disponivel`` é False e
    a ligação cai para o modo texto da ponte — nada é instalado aqui.
    """

    def __init__(self, config_stt):
        self.config = config_stt or {}
        self.disponivel = bool(self.config.get("habilitado", True)) \
            and stt_disponivel()
        self._quadros = []
        self._fluxo = None
        self._modelo = None

    def comecar(self):
        if not self.disponivel:
            return False
        import sounddevice as sd
        self._quadros = []

        def retorno(dados, _quadros, _tempo, _estado):
            self._quadros.append(dados.copy())

        self._fluxo = sd.InputStream(samplerate=16000, channels=1,
                                     dtype="float32", callback=retorno)
        self._fluxo.start()
        return True

    def terminar_e_transcrever(self):
        if not self.disponivel or self._fluxo is None:
            return None
        import numpy as np
        self._fluxo.stop()
        self._fluxo.close()
        self._fluxo = None
        if not self._quadros:
            return None
        audio = np.concatenate(self._quadros, axis=0).flatten()
        if self._modelo is None:
            from faster_whisper import WhisperModel
            self._modelo = WhisperModel(
                str(self.config.get("modelo") or "small"),
                device="cpu", compute_type="int8")
        segmentos, _info = self._modelo.transcribe(
            audio, language=str(self.config.get("idioma") or "pt"))
        texto = " ".join(segmento.text.strip() for segmento in segmentos)
        return texto.strip() or None


def outra_ligacao_rodando(pasta=None, agora=None, pid=None):
    """Outra ligação viva? Heartbeat fresco de outro processo = sim.

    É a trava das boas-vindas (e da duplicação): religar com a ligação
    já rodando não sobe outra nem repete a frase. Status velho/parado
    ou do próprio processo não conta.
    """
    pasta = Path(pasta) if pasta else PASTA
    status = ler_json(pasta / "ligacao_status.json") or {}
    if status.get("estado") != "rodando":
        return False
    if status.get("pid") == (pid if pid is not None else os.getpid()):
        return False
    try:
        heartbeat = datetime.fromisoformat(
            str(status.get("heartbeat_em")).replace("Z", "+00:00"))
    except ValueError:
        return False
    if heartbeat.tzinfo is None:
        heartbeat = heartbeat.replace(tzinfo=timezone.utc)
    agora = agora or datetime.now(timezone.utc)
    if agora.tzinfo is None:
        agora = agora.replace(tzinfo=timezone.utc)
    return (agora - heartbeat).total_seconds() < 10


# --------------------------------------------------------------------------
# A ligação em si (daemon sem janela)
# --------------------------------------------------------------------------

class Ligacao:
    """Escuta o botão, conversa com a IA e fala alertas — em 2º plano."""

    def __init__(self, pasta=None, falante=None, botao=None, gravador=None,
                 ponte=None, perguntar_ollama_fn=None):
        self.pasta = Path(pasta) if pasta else PASTA
        self.config_completa = carregar_config(self.pasta)
        secoes = config_ligacao(self.config_completa)
        self.cfg = secoes["ligacao"]
        self.cfg_voz = secoes["voz"]
        self.contexto = ContextoSessao(
            self.pasta, retomar=bool(self.cfg.get("retomar_contexto", True)))
        self.fila = FilaDeFala(
            falante or Falante(self.cfg_voz, pasta=self.pasta),
            critico_interrompe_ligacao=bool(self.cfg_voz.get(
                "alertas_criticos_podem_interromper", True)),
            ao_falar=self._registrar_fala)
        self.botao = botao or criar_botao(self.cfg.get("botao"))
        self.detector = DetectorPushToTalk(self.cfg.get("modo_botao"))
        self.gravador = gravador if gravador is not None else \
            Gravador(self.cfg.get("stt"))
        self.ponte = ponte or PonteIA(self.pasta)
        self._perguntar_ollama = perguntar_ollama_fn or perguntar_ollama
        self._ultima_fala_alerta = None
        self._boas_vindas_faladas = False
        # confirmação (bip/OK) uma vez por abertura e uma por envio
        self._confirmacao_feita = {"inicio": False, "fim": False}
        self.microfone_aberto = False
        self._parar = threading.Event()

    # -- dados ------------------------------------------------------------
    def ler_engenheiro(self):
        return ler_json(self.pasta / "engenheiro.json") or {}

    def ia_ativa(self):
        """Modo/modelo ativos (ver ia_ativa() do módulo)."""
        return ia_ativa(self.cfg)

    def _registrar_fala(self, item):
        # O "OK" de confirmação não é fala da IA nem alerta: fora do
        # contexto/histórico, para não poluir a próxima pergunta.
        if item.get("origem") == "confirmacao":
            return
        self.contexto.registrar(
            "alerta" if item["origem"] == "alerta" else "ia",
            item["texto"], prioridade=item["prioridade"])

    def _confirmar(self, momento):
        """Confirma abrir/enviar uma vez: bip e/ou "OK" falado.

        ``som_confirmacao`` liga o bip e ``confirmacao_ok`` (padrão
        ligado) o "OK" curto — independentes: bip+OK, só bip, só OK
        ou silêncio. O OK entra na fila com prioridade de conversa:
        fala antes da resposta (enfileirado antes dela) e nunca por
        cima de outra fala. Repetir o mesmo momento não repete.
        """
        if self._confirmacao_feita.get(momento):
            return False
        self._confirmacao_feita[momento] = True
        if self.cfg.get("som_confirmacao", True):
            bip_confirmacao(momento)
        if self.cfg.get("confirmacao_ok", True):
            self.fila.enfileirar(CONFIRMACAO_OK, prioridade="conversa",
                                 origem="confirmacao")
        return True

    # -- alertas automáticos ----------------------------------------------
    def verificar_alerta(self, engenheiro=None):
        """Fala a proxima_fala nova (prioridade/cooldown já aplicados)."""
        if not self.cfg.get("alertas_automaticos", True):
            return False
        engenheiro = engenheiro if engenheiro is not None \
            else self.ler_engenheiro()
        fala = engenheiro.get("proxima_fala") or {}
        frase = fala.get("frase")
        if not frase:
            self._ultima_fala_alerta = None
            return False
        chave = (fala.get("id"), frase)
        if chave == self._ultima_fala_alerta:
            return False
        self._ultima_fala_alerta = chave
        # frase dinâmica com nome de jogador: a genérica sem nome vai
        # junto para a voz gravada usar quando não tiver a completa
        dados_fala = fala.get("dados") if isinstance(
            fala.get("dados"), dict) else {}
        frase_sem_nome = dados_fala.get("frase_sem_nome") \
            or fala.get("frase_sem_nome")
        return self.fila.enfileirar(
            frase, prioridade=fala.get("prioridade") or "info",
            origem="alerta", alerta_id=fala.get("id"),
            interromper=bool(fala.get("interromper")),
            frase_sem_nome=frase_sem_nome,
            nome_piloto=dados_fala.get("nome_piloto"))

    def falar_boas_vindas(self):
        """Frase de boas-vindas, uma vez por ligação, se configurada.

        Entra na fila como alerta pré-gravado (áudio pronto na voz
        configurada, gerado uma vez e guardado em audios/); sem áudio
        pronto, a voz gera na hora. Abrir só o painel não chama isto:
        quem fala é a ligação ao subir (iniciar.pyw / Ligar tudo /
        Ligar ligação). Devolve True se enfileirou.

        Chama o piloto pelo nome quando houver (apelido do config ou
        nome capturado da sessão no engenheiro.json); sem nome, fala
        a frase genérica. Na voz gravada, sem os trechos com nome,
        toca a genérica sem nome na mesma voz (frase_sem_nome).
        """
        if self._boas_vindas_faladas:
            return False
        if not self.cfg.get("boas_vindas", True):
            return False
        self._boas_vindas_faladas = True
        nome = nome_exibicao_piloto(self.config_completa,
                                    self.ler_engenheiro())
        return self.fila.enfileirar(
            mensagem_boas_vindas(nome), prioridade="importante",
            origem="alerta", alerta_id="boas_vindas",
            frase_sem_nome=MENSAGEM_BOAS_VINDAS if nome else None,
            nome_piloto=nome)

    # -- conversa ----------------------------------------------------------
    def responder_pergunta(self, pergunta):
        """Pergunta do piloto -> resposta falada + contexto salvo."""
        pergunta = " ".join(str(pergunta or "").split())
        if not pergunta:
            return None
        ia = self.ia_ativa()
        modo = ia["modo_ia"]
        self.contexto.registrar("piloto", pergunta)
        self.fila.definir_em_ligacao(True)
        try:
            engenheiro = self.ler_engenheiro()
            historico = self.contexto.historico_para_ia()
            timeout = float(self.cfg.get("timeout_resposta_s") or 60)
            if modo == "alertas":
                resposta = None
            elif modo == "ollama":
                # o modelo que o piloto escolheu/baixou (painel/config)
                resposta = self._perguntar_ollama(
                    pergunta, engenheiro=engenheiro, historico=historico,
                    url=ia["ollama_url"], modelo=ia["ollama_modelo"],
                    timeout_s=timeout)
            else:  # ponte: qualquer IA
                resposta = self.ponte.perguntar(
                    pergunta, engenheiro=engenheiro, historico=historico,
                    timeout_s=timeout, parar_event=self._parar)
            if self._parar.is_set():
                return None  # desligou durante a espera: nada de falar
            if not resposta:
                resposta = ("Não consegui falar com a IA agora. "
                            "Confere o modo de ligação no painel.")
                self.contexto.registrar("sistema", "IA não respondeu "
                                        f"({ia['descricao']}).")
            self.fila.enfileirar(resposta, prioridade="conversa",
                                 origem="conversa")
            return resposta
        finally:
            # Alertas voltam a falar depois que a resposta sair da fila.
            threading.Thread(target=self._liberar_alertas, daemon=True).start()

    def _liberar_alertas(self):
        while self.fila.pendentes() > 0 and not self._parar.is_set():
            time.sleep(0.1)
        self.fila.definir_em_ligacao(False)

    def _ao_comecar_ouvir(self):
        # Botão apertado (segurar) ou 1º aperto (alternar) = microfone
        # aberto gravando + confirmação. Indicador só no painel/log
        # (ligacao_status.json), nenhuma janela nova. Apertar de novo
        # com o microfone já aberto não repete o OK nem reinicia a
        # gravação.
        if self.microfone_aberto:
            return False
        self._confirmacao_feita = {"inicio": False, "fim": False}
        self.microfone_aberto = True
        self._escrever_status("rodando")
        self.fila.definir_em_ligacao(True)
        self._confirmar("inicio")
        if not self.gravador.comecar():
            self.contexto.registrar(
                "sistema", "Sem STT local: pergunta entra por texto em "
                           "ponte/pergunta.txt (instale faster-whisper e "
                           "sounddevice para falar).")
        return True

    def _ao_terminar_ouvir(self):
        # Soltou (segurar) ou apertou de novo (alternar) = o botão
        # resolve/encerra a ligação daquela pergunta: fecha o
        # microfone, confirma "OK" ANTES de processar (o OK entra na
        # fila antes da resposta, sem falar por cima dela), transcreve,
        # junta engenheiro.json + contexto da sessão e responde em voz
        # (responder_pergunta). O contexto de cada troca já fica salvo
        # em sessoes/<data-hora>/conversa.jsonl. Fechar de novo sem
        # microfone aberto não repete o OK nem reenvia.
        if not self.microfone_aberto:
            return False
        self.microfone_aberto = False
        self._escrever_status("rodando")
        self.fila.definir_em_ligacao(True)
        self._confirmar("fim")
        # transcrever pode demorar (carregar modelo): fora do loop
        # principal, para a flag de desligar e o heartbeat não
        # ficarem presos esperando o Whisper
        threading.Thread(target=self._transcrever_e_responder,
                         daemon=True).start()
        return True

    def _transcrever_e_responder(self):
        pergunta = limpar_confirmacao_captada(
            self.gravador.terminar_e_transcrever(),
            confirmacao_ok=bool(self.cfg.get("confirmacao_ok", True)))
        if pergunta and not self._parar.is_set():
            self.responder_pergunta(pergunta)
        else:
            self.fila.definir_em_ligacao(False)

    # -- loop ---------------------------------------------------------------
    def _escrever_status(self, estado):
        from datetime import timedelta
        agora = datetime.now(timezone.utc).astimezone()
        iso = agora.isoformat(timespec="seconds")
        dados = {"estado": estado, "pid": os.getpid(),
                 "heartbeat_em": iso,
                 "valido_ate": (agora + timedelta(seconds=10)).isoformat(
                     timespec="seconds") if estado == "rodando" else iso,
                 "modo_ia": self.ia_ativa()["modo_ia"],
                 # modelo ativo só no ollama; ponte = agente externo
                 "modelo_ia": self.ia_ativa()["modelo_ia"],
                 "modo_botao": self.cfg.get("modo_botao"),
                 "confirmacao_ok": bool(
                     self.cfg.get("confirmacao_ok", True)),
                 "botao": self.cfg.get("botao"),
                 "microfone_aberto": self.microfone_aberto,
                 "stt_disponivel": bool(
                     getattr(self.gravador, "disponivel", False)),
                 "voz_alertas": getattr(self.fila.falante,
                                        "origem_voz_alertas", "local"),
                 # fallback honesto: banco escolhido faltando
                 "voz_alertas_aviso": getattr(
                     self.fila.falante, "aviso_voz_alertas", None),
                 "sessao": self.contexto.nome}
        if estado == "parado":
            dados["parado_em"] = iso
        try:
            escrever_texto_atomico(
                self.pasta / "ligacao_status.json",
                json.dumps(dados, ensure_ascii=False, indent=2) + "\n")
        except OSError:
            pass

    def rodar(self, duracao_max_s=DURACAO_MAX_PADRAO_S, intervalo_s=0.03):
        """Loop do daemon. Para com ligacao_parar.flag ou no teto de tempo."""
        if not self.cfg.get("habilitada", True):
            self._escrever_status("desabilitada")
            return 0
        if outra_ligacao_rodando(self.pasta):
            # Já tem ligação viva (heartbeat fresco): não duplica e
            # NÃO repete as boas-vindas.
            return 0
        try:
            import tudo as _tudo
            if not _tudo.adquirir_trava(
                    self.pasta / "ligacao.lock",
                    self.pasta / "ligacao_status.json"):
                return 0  # outra cópia subindo/rodando (corrida do ligar)
        except Exception:
            _tudo = None
        self.fila.iniciar()
        # Heartbeat já, para um segundo clique ver a ligação rodando.
        self._escrever_status("rodando")
        self.falar_boas_vindas()
        self.contexto.registrar(
            "sistema", f"Ligação ligada ({self.ia_ativa()['descricao']}, "
                       f"botão {self.cfg.get('botao')}, "
                       f"modo_botao {self.cfg.get('modo_botao')}).")
        if self.contexto.anterior:
            self.contexto.registrar(
                "sistema", "Contexto da sessão anterior retomado "
                           f"({len(self.contexto.anterior)} registros).")
        inicio = time.monotonic()
        ultimo_status = 0.0
        ultima_verificacao_alerta = 0.0
        try:
            while not self._parar.is_set():
                if (self.pasta / "ligacao_parar.flag").exists():
                    # NÃO apaga a flag: quem desligou apaga depois de
                    # confirmar (cópia duplicada precisa ver a mesma)
                    break
                if time.monotonic() - inicio >= duracao_max_s:
                    break
                # Relê o config: mudança no painel vale sem reiniciar o
                # botão/modo (o detector é recriado se o modo mudar).
                evento = self.detector.atualizar(self.botao.apertado())
                if evento == "comecou":
                    self._ao_comecar_ouvir()
                elif evento == "terminou":
                    self._ao_terminar_ouvir()
                agora = time.monotonic()
                if agora - ultima_verificacao_alerta >= 1.0:
                    ultima_verificacao_alerta = agora
                    self.verificar_alerta()
                if agora - ultimo_status >= 1.0:
                    ultimo_status = agora
                    self._escrever_status("rodando")
                time.sleep(intervalo_s)
        finally:
            self._parar.set()
            self.fila.parar()  # descarta fila e interrompe a fala atual
            self.contexto.registrar("sistema", "Ligação desligada.")
            self.contexto.fechar(self.ler_engenheiro())
            self._escrever_status("parado")
            try:
                import tudo as _tudo
                _tudo.liberar_trava(self.pasta / "ligacao.lock")
            except Exception:
                pass
        return 0


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duracao-max-segundos", type=float,
                        default=DURACAO_MAX_PADRAO_S)
    parser.add_argument("--listar-vozes", action="store_true",
                        help="lista as vozes SAPI instaladas e sai")
    args = parser.parse_args(argv)
    if args.listar_vozes:
        for voz in listar_vozes_sapi():
            print(f"{voz['nome']} | {voz['idioma']} | {voz['genero']}")
        return 0
    return Ligacao().rodar(duracao_max_s=args.duracao_max_segundos)


if __name__ == "__main__":
    raise SystemExit(main())
