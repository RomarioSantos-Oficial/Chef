"""PitWall LMU — um clique liga tudo, um clique desliga tudo (de verdade).

Quem chama é o ``iniciar.pyw`` / ``parar.pyw`` da pasta acima
(noelle-lmu), os botões do painel e os ``iniciar_*``/``parar_*`` desta
pasta — todos passam por aqui, para existir UM caminho só de
ligar/desligar (antes o painel disparava três scripts em paralelo e
"Ligar coletor" chamava o iniciar de tudo; isso duplicava processo e
a flag de parada era consumida por uma cópia só).

- **ligar_tudo / ligar_parte**: coletor principal + engenheiro +
  ligação por voz, em segundo plano, sem janela e sem roubar o foco;
  por último o painel (config ``iniciar.abrir_painel``). Não clique
  em iniciar durante a corrida: o painel abriria na frente do jogo.
- **desligar_tudo / desligar_parte**: cria a flag de parada de cada
  parte e ESPERA a confirmação (status ``parado`` gravado pelo próprio
  processo ou PID registrado morto), em ciclos de 0,2 s. A ligação
  salva o contexto da sessão ao encerrar. Se uma parte ignorar a flag
  pelo tempo de graça (padrão 8 s — fala/espera/polling longo), ela é
  encerrada pelo PID que ELA MESMA registrou no status (só esse PID,
  e só se a imagem do processo for python/pythonw), e o status é
  marcado ``parado`` para a bolinha apagar na hora. O resultado de
  cada parte (desligado / já desligado / forçado / falha) fica em
  ``status_tudo.txt`` com horário. O painel NÃO é fechado à força:
  fechar a janela é com o piloto, e fechar não desliga nada.

Anti-duplicação: heartbeat com horário e validade (``valido_ate``) em
arquivo + trava de instância (``*.lock`` com PID) em cada processo.
Parte já rodando com heartbeat fresco não é duplicada; flag de parada
presente na hora de ligar = espera desligar primeiro, nunca limpa a
flag por baixo de um processo vivo (era assim que uma cópia
sobrevivia ao Desligar). Sem autostart: nada inicia com o Windows.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

PASTA = Path(__file__).resolve().parent          # engenheiro-ia/
RAIZ = PASTA.parent                              # noelle-lmu/
DURACAO_MAXIMA_S = str(6 * 3600)                 # teto de 6 horas
PARTES = ("coletor", "engenheiro", "ligacao")
ROTULOS = {"coletor": "Coletor principal", "engenheiro": "Engenheiro",
           "ligacao": "Ligação por voz"}
_LIGADO = {"coletor": "ligado", "engenheiro": "ligado", "ligacao": "ligada"}
_RELIGADO = {"coletor": "religado", "engenheiro": "religado",
             "ligacao": "religada"}
# Heartbeat mais velho que isso = processo morto/travado (não é prova
# de vida). Os processos gravam valido_ate = heartbeat + este limite.
LIMITE_HEARTBEAT_S = {"coletor": 15, "engenheiro": 10, "ligacao": 10,
                      "painel": 5}
ESPERA_DESLIGAR_S = 8.0       # graça para a flag funcionar sozinha
ESPERA_APOS_FORCAR_S = 3.0    # espera depois de encerrar pelo PID
INTERVALO_ESPERA_S = 0.2      # ciclo curto de conferência


def caminhos_tudo(base=None):
    pasta = Path(base) if base else PASTA
    raiz = pasta.parent
    return {
        "pasta": pasta,
        "raiz": raiz,
        "config": pasta / "config.json",
        "config_exemplo": pasta / "config_exemplo.json",
        "status_tudo": pasta / "status_tudo.txt",
        "status_coletor": raiz / "dados" / "status.json",
        "parar_coletor": raiz / "dados" / "parar.flag",
        "trava_coletor": raiz / "dados" / "coletor.lock",
        "status_engenheiro": pasta / "engenheiro_status.json",
        "parar_engenheiro": pasta / "parar.flag",
        "trava_engenheiro": pasta / "engenheiro.lock",
        "status_ligacao": pasta / "ligacao_status.json",
        "parar_ligacao": pasta / "ligacao_parar.flag",
        "trava_ligacao": pasta / "ligacao.lock",
        "status_painel": pasta / "painel_status.json",
        "painel": pasta / "painel.pyw",
    }


# --------------------------------------------------------------------------
# Leitura de status / heartbeat com validade
# --------------------------------------------------------------------------

def _ler_json(caminho):
    try:
        dados = json.loads(Path(caminho).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return dados if isinstance(dados, dict) else None


def _parse_iso(texto):
    if not texto:
        return None
    try:
        momento = datetime.fromisoformat(str(texto).replace("Z", "+00:00"))
    except ValueError:
        return None
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=timezone.utc)
    return momento


def _idade_s(texto_iso, agora):
    momento = _parse_iso(texto_iso)
    return None if momento is None else (agora - momento).total_seconds()


def _heartbeat_vivo(status, campo, limite_s, agora):
    """Heartbeat fresco E dentro da validade gravada (valido_ate)."""
    if not status:
        return False
    idade = _idade_s(status.get(campo), agora)
    if idade is None or idade < -5 or idade >= limite_s:
        return False
    valido_ate = _parse_iso(status.get("valido_ate"))
    if valido_ate is not None and agora > valido_ate + timedelta(seconds=1):
        return False
    return True


def _estado_parado(status):
    if not status:
        return False
    if status.get("estado") in ("parado", "desabilitada", "fechado"):
        return True
    return status.get("rodando") is False


def parte_rodando(nome, caminhos, agora=None):
    """Prova fresca de vida da parte (nunca arquivo velho fingindo)."""
    agora = agora or datetime.now(timezone.utc)
    status = _ler_json(caminhos[f"status_{nome}"])
    if not status or _estado_parado(status):
        return False
    if nome == "coletor":
        return bool(status.get("rodando")) and _heartbeat_vivo(
            status, "atualizado_em", LIMITE_HEARTBEAT_S[nome], agora)
    return status.get("estado") == "rodando" and _heartbeat_vivo(
        status, "heartbeat_em", LIMITE_HEARTBEAT_S[nome], agora)


def coletor_rodando(caminhos, agora=None):
    return parte_rodando("coletor", caminhos, agora)


def engenheiro_rodando(caminhos, agora=None):
    return parte_rodando("engenheiro", caminhos, agora)


def ligacao_rodando(caminhos, agora=None):
    return parte_rodando("ligacao", caminhos, agora)


def painel_aberto(caminhos, agora=None):
    agora = agora or datetime.now(timezone.utc)
    status = _ler_json(caminhos["status_painel"])
    return bool(status and status.get("estado") == "aberto") and \
        _heartbeat_vivo(status, "heartbeat_em",
                        LIMITE_HEARTBEAT_S["painel"], agora)


def abrir_painel_configurado(caminhos):
    """config.json manda; sem config, vale o exemplo; padrão: abrir."""
    for chave in ("config", "config_exemplo"):
        config = _ler_json(caminhos[chave])
        if config is not None:
            secao = config.get("iniciar") or {}
            if "abrir_painel" in secao:
                return bool(secao["abrir_painel"])
            if chave == "config":
                continue  # config sem a seção: cai para o exemplo
    return True


# --------------------------------------------------------------------------
# PID: vivo? encerrar só o PID registrado pelo próprio programa
# --------------------------------------------------------------------------

def pid_vivo(pid):
    """True se o processo existe (sem abrir janela, sem sinalizar)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            codigo = ctypes.c_ulong(0)
            if not kernel32.GetExitCodeProcess(handle,
                                               ctypes.byref(codigo)):
                return False
            return codigo.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        # zumbi (filho morto ainda não recolhido) não está vivo
        estado = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[-1]
        if estado.split()[0] == "Z":
            return False
    except (OSError, IndexError):
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _imagem_processo(pid):
    """Nome do executável do PID (ex.: pythonw.exe) ou None."""
    if os.name == "nt":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return None
        try:
            tamanho = ctypes.c_ulong(1024)
            buffer = ctypes.create_unicode_buffer(1024)
            if kernel32.QueryFullProcessImageNameW(
                    handle, 0, buffer, ctypes.byref(tamanho)):
                return Path(buffer.value).name.lower()
            return None
        finally:
            kernel32.CloseHandle(handle)
    try:
        cmdline = Path(f"/proc/{int(pid)}/cmdline").read_bytes()
        primeiro = cmdline.split(b"\0")[0].decode("utf-8", "replace")
        return Path(primeiro).name.lower() or None
    except OSError:
        return None


def encerrar_pid_registrado(pid):
    """Encerra o PID que o próprio programa registrou no status.

    Trava de segurança: nunca o próprio processo, nunca PID sem prova
    de ser python/pythonw (PID reaproveitado pelo Windows para outro
    programa não é tocado). Devolve True se o encerramento foi pedido.
    """
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0 or pid == os.getpid() or not pid_vivo(pid):
        return False
    imagem = _imagem_processo(pid)
    if imagem not in ("python.exe", "pythonw.exe", "python", "pythonw",
                      "python3"):
        return False
    if os.name == "nt":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x0001, False, pid)  # TERMINATE
        if not handle:
            return False
        try:
            return bool(kernel32.TerminateProcess(handle, 0))
        finally:
            kernel32.CloseHandle(handle)
    import signal
    try:
        os.kill(pid, signal.SIGTERM)
        return True
    except OSError:
        return False


# --------------------------------------------------------------------------
# Trava de instância (uma cópia só de cada parte)
# --------------------------------------------------------------------------

def adquirir_trava(caminho_trava, caminho_status=None, limite_s=10):
    """True se esta cópia pode rodar; False se já há outra viva.

    A trava guarda PID + horário. Trava de processo morto, ou com
    heartbeat velho no status, é reaproveitada (status velho não pode
    travar a religação). Trava recém-criada de outro PID vivo conta
    como ocupada mesmo antes do primeiro heartbeat — é a janela da
    corrida em que duas cópias subiam juntas.
    """
    caminho_trava = Path(caminho_trava)
    caminho_trava.parent.mkdir(parents=True, exist_ok=True)
    for _tentativa in range(2):
        try:
            descritor = os.open(str(caminho_trava),
                                os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            pass
        except OSError:
            return True  # sem trava possível, heartbeat ainda protege
        else:
            with os.fdopen(descritor, "w", encoding="utf-8") as arquivo:
                arquivo.write(json.dumps(
                    {"pid": os.getpid(),
                     "desde": datetime.now(timezone.utc).isoformat()}) + "\n")
            return True
        # já existe: quem é o dono?
        dono = _ler_json(caminho_trava) or {}
        pid_dono = dono.get("pid")
        if pid_dono == os.getpid():
            return True
        if pid_dono and pid_vivo(pid_dono):
            status = _ler_json(caminho_status) if caminho_status else None
            if status and status.get("pid") == pid_dono and \
                    not _estado_parado(status):
                idade = _idade_s(
                    status.get("heartbeat_em") or status.get("atualizado_em"),
                    datetime.now(timezone.utc))
                if idade is not None and idade < limite_s:
                    return False  # dono vivo e batendo heartbeat
            # dono vivo mas sem heartbeat fresco: pode estar subindo
            try:
                idade_trava = time.time() - caminho_trava.stat().st_mtime
            except OSError:
                idade_trava = limite_s + 1
            if idade_trava < limite_s:
                return False
            # dono vivo, trava velha, heartbeat velho = travado/morto
            # reaproveitando PID: assume a trava (o heartbeat manda).
        try:
            caminho_trava.unlink()
        except OSError:
            return False
    return False


def liberar_trava(caminho_trava):
    """Solta a trava só se ela for desta cópia."""
    caminho_trava = Path(caminho_trava)
    dono = _ler_json(caminho_trava) or {}
    if dono.get("pid") == os.getpid():
        try:
            caminho_trava.unlink()
        except OSError:
            pass


# --------------------------------------------------------------------------
# Registro em status_tudo.txt
# --------------------------------------------------------------------------

def _registrar(caminhos, linhas, agora=None):
    agora = agora or datetime.now(timezone.utc)
    carimbo = agora.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    texto = "".join(f"{carimbo} - {linha}\n" for linha in linhas)
    caminho = Path(caminhos["status_tudo"])
    try:
        anterior = caminho.read_text(encoding="utf-8")
    except OSError:
        anterior = ""
    combinado = (anterior + texto).splitlines(keepends=True)[-80:]
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temporario = caminho.with_suffix(".txt.tmp")
    temporario.write_text("".join(combinado), encoding="utf-8")
    os.replace(temporario, caminho)


def _marcar_parado(caminhos, nome, agora, motivo):
    """Status parado gravado por quem desligou (processo forçado não
    consegue gravar o dele; sem isto a bolinha ficava verde até o
    heartbeat vencer). Preserva os outros campos e o PID."""
    caminho = Path(caminhos[f"status_{nome}"])
    status = _ler_json(caminho) or {}
    iso = agora.astimezone().isoformat(timespec="seconds")
    status.update({"estado": "parado", "rodando": False,
                   "parado_em": iso, "motivo_parada": motivo,
                   "heartbeat_em": iso, "atualizado_em": iso,
                   "valido_ate": iso})
    try:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        temporario = caminho.with_suffix(caminho.suffix + ".tmp")
        temporario.write_text(
            json.dumps(status, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
        os.replace(temporario, caminho)
    except OSError:
        pass


# --------------------------------------------------------------------------
# Desligar: flag + espera de confirmação + PID registrado como último recurso
# --------------------------------------------------------------------------

def desligar_partes(nomes, base=None, agora=None,
                    espera_max_s=ESPERA_DESLIGAR_S,
                    espera_apos_forcar_s=ESPERA_APOS_FORCAR_S,
                    intervalo_s=INTERVALO_ESPERA_S,
                    dormir=time.sleep, relogio=time.monotonic,
                    pid_vivo_fn=None, encerrar_fn=None, origem="desligar"):
    """Desliga as partes pedidas e confirma de verdade.

    Devolve {parte: "desligado"|"ja_desligado"|"forcado"|"falha"}.
    A flag NÃO é apagada pelo processo que morre (duas cópias vivas
    precisam ver a mesma flag); quem desliga apaga depois de confirmar.
    Em falha a flag fica, para o processo morrer se voltar a olhar.
    """
    caminhos = caminhos_tudo(base)
    agora = agora or datetime.now(timezone.utc)
    vivo = pid_vivo_fn or pid_vivo
    encerrar = encerrar_fn or encerrar_pid_registrado
    nomes = [n for n in nomes if n in PARTES]
    inicio = relogio()
    info = {}
    for nome in nomes:
        status = _ler_json(caminhos[f"status_{nome}"]) or {}
        pid = status.get("pid")
        pids = {int(pid)} if isinstance(pid, int) and pid > 0 else set()
        trava = _ler_json(caminhos[f"trava_{nome}"]) or {}
        if isinstance(trava.get("pid"), int) and trava["pid"] > 0:
            pids.add(trava["pid"])  # cópia subindo, ainda sem heartbeat
        info[nome] = {
            "pids": pids,
            "estava_rodando": parte_rodando(nome, caminhos, agora),
            "estado_inicial": status.get("estado"),
            "resultado": None,
        }
    linhas = [f"Desligar ({origem}): " +
              ", ".join(ROTULOS[n].lower() for n in nomes) + "."]
    # flags primeiro, todas juntas: ninguém fica para trás
    carimbo = agora.astimezone().isoformat(timespec="seconds")
    for nome in nomes:
        flag = Path(caminhos[f"parar_{nome}"])
        flag.parent.mkdir(parents=True, exist_ok=True)
        flag.write_text(carimbo + "\n", encoding="utf-8")

    def confirmada(nome):
        dados = info[nome]
        status = _ler_json(caminhos[f"status_{nome}"]) or {}
        pid = status.get("pid")
        if isinstance(pid, int) and pid > 0:
            dados["pids"].add(pid)  # cópia duplicada que assumiu o status
        if _estado_parado(status) and not any(
                vivo(p) for p in dados["pids"]):
            return True
        if dados["pids"] and not any(vivo(p) for p in dados["pids"]):
            return True  # PID registrado morto = desligado, mesmo sem status
        if not dados["pids"] and not dados["estava_rodando"]:
            return True  # nada rodando e nenhum PID: já estava desligado
        return False

    pendentes = [n for n in nomes if not confirmada(n)]
    for nome in nomes:
        if nome not in pendentes:
            info[nome]["resultado"] = (
                "desligado" if info[nome]["estava_rodando"]
                else "ja_desligado")
    limite = inicio + max(0.0, espera_max_s)
    while pendentes and relogio() < limite:
        dormir(min(intervalo_s, max(0.0, limite - relogio())))
        pendentes = [n for n in pendentes if not confirmada(n)]
        for nome in nomes:
            if nome not in pendentes and info[nome]["resultado"] is None:
                info[nome]["resultado"] = "desligado"
    # quem ignorou a flag: encerra pelo PID registrado por ele mesmo
    forcadas = []
    for nome in list(pendentes):
        pedidos = [p for p in sorted(info[nome]["pids"]) if vivo(p)]
        if pedidos and all(encerrar(p) for p in pedidos):
            forcadas.append(nome)
            linhas.append(
                f"{ROTULOS[nome]} ignorou a flag por "
                f"{espera_max_s:.0f} s; encerrado pelo PID registrado "
                f"({', '.join(str(p) for p in pedidos)}).")
    if forcadas:
        limite = relogio() + max(0.0, espera_apos_forcar_s)
        while pendentes and relogio() < limite:
            dormir(min(intervalo_s, max(0.0, limite - relogio())))
            pendentes = [n for n in pendentes if not confirmada(n)]
        for nome in forcadas:
            if nome not in pendentes:
                info[nome]["resultado"] = "forcado"
                _marcar_parado(caminhos, nome,
                               datetime.now(timezone.utc),
                               "encerrado pelo desligar (PID registrado)")
    for nome in pendentes:
        info[nome]["resultado"] = "falha"
    duracao = relogio() - inicio
    resultado = {}
    for nome in nomes:
        resultado[nome] = info[nome]["resultado"]
        if resultado[nome] != "falha":
            try:
                Path(caminhos[f"parar_{nome}"]).unlink(missing_ok=True)
            except OSError:
                pass
        rotulo = ROTULOS[nome]
        if resultado[nome] == "desligado":
            extra = (" (contexto da sessão salvo)"
                     if nome == "ligacao" else "")
            linhas.append(f"{rotulo} desligado e confirmado{extra}.")
        elif resultado[nome] == "ja_desligado":
            linhas.append(f"{rotulo} já estava desligado.")
        elif resultado[nome] == "forcado":
            extra = (" Contexto: conversa já estava gravada a cada "
                     "registro; resumo final pode faltar."
                     if nome == "ligacao" else "")
            linhas.append(f"{rotulo} desligado à força e confirmado.{extra}")
        else:
            linhas.append(
                f"{rotulo} NÃO confirmou o desligamento em "
                f"{duracao:.0f} s (flag mantida; tente de novo).")
    _registrar(caminhos, linhas, agora)
    return resultado


def desligar_parte(nome, base=None, **opcoes):
    origem = opcoes.pop("origem", f"parar_{nome}")
    return desligar_partes([nome], base=base, origem=origem,
                           **opcoes)[nome]


def desligar_tudo(base=None, agora=None, **opcoes):
    """Desliga coletor + engenheiro + ligação, com confirmação.

    A ligação salva o contexto ao ver a flag. O painel não é fechado
    à força. Devolve {parte: resultado} (ver desligar_partes).
    """
    origem = opcoes.pop("origem", "parar.pyw")
    resultado = desligar_partes(
        ["ligacao", "engenheiro", "coletor"], base=base, agora=agora,
        origem=origem, **opcoes)
    caminhos = caminhos_tudo(base)
    _registrar(caminhos,
               ["Painel continua aberto; feche a janela quando quiser "
                "(fechar não desliga nada)."], agora)
    return resultado


# --------------------------------------------------------------------------
# Ligar: uma parte ou tudo, sem duplicar e sem ressuscitar quem está morrendo
# --------------------------------------------------------------------------

def _pythonw():
    executavel = Path(sys.executable)
    pythonw = executavel.with_name(
        "pythonw.exe" if os.name == "nt" else "pythonw")
    return str(pythonw) if pythonw.exists() else str(executavel)


def _executar_padrao(comando, cwd):
    opcoes = {"cwd": cwd, "stdin": subprocess.DEVNULL,
              "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        opcoes["creationflags"] = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0))
    else:
        opcoes["start_new_session"] = True
    subprocess.Popen(comando, **opcoes)


def _comando_parte(nome, caminhos, python):
    raiz, pasta = caminhos["raiz"], caminhos["pasta"]
    if nome == "coletor":
        return ([python, str(raiz / "noelle_lmu.py"), "--continuo",
                 "--intervalo", "2", "--duracao-maxima", DURACAO_MAXIMA_S,
                 "--silencioso"], raiz)
    if nome == "engenheiro":
        return ([python, str(pasta / "coletor_engenheiro.py"),
                 "--continuo", "--intervalo", "2",
                 "--duracao-max-segundos", DURACAO_MAXIMA_S], pasta)
    return ([python, str(pasta / "ligacao.py"),
             "--duracao-max-segundos", DURACAO_MAXIMA_S], pasta)


def _pid_registrado_vivo(nome, caminhos):
    for chave in (f"status_{nome}", f"trava_{nome}"):
        dados = _ler_json(caminhos[chave]) or {}
        pid = dados.get("pid")
        if isinstance(pid, int) and pid > 0 and pid != os.getpid() \
                and pid_vivo(pid) and not _estado_parado(dados) \
                and not parte_rodando(nome, caminhos):
            return True
    return False


def ligar_partes(nomes, base=None, executor=None, agora=None,
                 origem="ligar", **opcoes_desligar):
    """Liga só as partes pedidas. {parte: ligado|ja_rodando|falha}.

    Flag de parada presente = desligamento em andamento: espera ele
    terminar (com confirmação) antes de religar, em vez de limpar a
    flag por baixo do processo vivo.
    """
    caminhos = caminhos_tudo(base)
    agora = agora or datetime.now(timezone.utc)
    executar = executor or _executar_padrao
    python = _pythonw()
    resultado = {}
    linhas = [f"Ligar ({origem}): " +
              ", ".join(ROTULOS[n].lower() for n in nomes) + "."]
    for nome in nomes:
        flag = Path(caminhos[f"parar_{nome}"])
        if flag.exists():
            desligado = desligar_partes(
                [nome], base=base, agora=agora,
                origem=f"{origem} (esperando desligar antes de religar)",
                **opcoes_desligar)[nome]
            if desligado == "falha":
                resultado[nome] = "falha"
                linhas.append(
                    f"{ROTULOS[nome]} não religado: o desligamento "
                    "anterior não confirmou.")
                continue
        elif _pid_registrado_vivo(nome, caminhos):
            # heartbeat velho mas PID vivo = travado: desliga antes de
            # subir outra cópia por cima dele
            desligado = desligar_partes(
                [nome], base=base, agora=agora,
                origem=f"{origem} (encerrando cópia travada)",
                **opcoes_desligar)[nome]
            if desligado == "falha":
                resultado[nome] = "falha"
                linhas.append(f"{ROTULOS[nome]} não religado: cópia "
                              "travada não encerrou.")
                continue
            comando, cwd = _comando_parte(nome, caminhos, python)
            executar(comando, str(cwd))
            resultado[nome] = "ligado"
            linhas.append(f"{ROTULOS[nome]} {_RELIGADO[nome]} "
                              "em segundo plano.")
            continue
        elif parte_rodando(nome, caminhos, agora):
            resultado[nome] = "ja_rodando"
            linhas.append(f"{ROTULOS[nome]} já estava rodando "
                          "(não duplicado).")
            continue
        flag.parent.mkdir(parents=True, exist_ok=True)
        comando, cwd = _comando_parte(nome, caminhos, python)
        executar(comando, str(cwd))
        resultado[nome] = "ligado"
        linhas.append(f"{ROTULOS[nome]} {_LIGADO[nome]} "
                              "em segundo plano.")
    _registrar(caminhos, linhas, agora)
    return resultado


def ligar_parte(nome, base=None, **opcoes):
    origem = opcoes.pop("origem", f"iniciar_{nome}")
    return ligar_partes([nome], base=base, origem=origem, **opcoes)[nome]


def ligar_tudo(base=None, executor=None, abrir_painel=None, agora=None,
               origem="iniciar.pyw", **opcoes_desligar):
    """Liga coletor + engenheiro + ligação (+ painel) sem duplicar."""
    caminhos = caminhos_tudo(base)
    agora = agora or datetime.now(timezone.utc)
    executar = executor or _executar_padrao
    resultado = ligar_partes(list(PARTES), base=base, executor=executor,
                             agora=agora, origem=origem, **opcoes_desligar)
    linhas = []
    if abrir_painel is None:
        abrir_painel = abrir_painel_configurado(caminhos)
    if not abrir_painel:
        resultado["painel"] = "desligado"
        linhas.append("Painel não aberto (iniciar.abrir_painel=false "
                      "no config).")
    elif painel_aberto(caminhos, agora):
        resultado["painel"] = "ja_rodando"
        linhas.append("Painel já estava aberto (não duplicado).")
    else:
        executar([_pythonw(), str(caminhos["painel"])],
                 str(caminhos["pasta"]))
        resultado["painel"] = "ligado"
        linhas.append("Painel visual aberto.")
    if linhas:
        _registrar(caminhos, linhas, agora)
    return resultado
