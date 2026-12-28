"""Coletor do engenheiro de corrida (Le Mans Ultimate) — só leitura.

Lê o ``resumo.json`` do leitor (padrão: ``dados/resumo.json``
na mesma pasta deste pacote), mantém um histórico próprio de gaps por volta,
detecta eventos da sessão por diferença entre coletas e gera
``engenheiro.json`` de forma atômica, para qualquer IA ler. A saída traz
também os alertas de voz estilo engenheiro/spotter (catálogo em
``calculos.py``), já ordenados por prioridade e com cooldown aplicado a
partir de ``alertas_estado.json``; ``proxima_fala`` é a frase que a IA/voz
deve falar agora (ou ``null``). Ideias de referência: Crew Chief
(CrewChiefV4, licença MIT) — sem código, frases ou áudios copiados.

Nunca escreve no jogo, nunca abre janela e nunca quebra se o jogo estiver
fechado: nesse caso gera o ``engenheiro.json`` com ``jogo_acessivel: false``
e o motivo.

Nome do piloto: capturado automaticamente da sessão (``resumo.piloto``,
carro do piloto, ``telemetria.piloto``/mPlayerName ou linha do jogador
nos standings) e publicado em ``piloto.nome_capturado``; como chamar o
piloto é ``piloto.nome_exibicao`` (apelido opcional ``piloto.apelido``
do config tem prioridade, ``piloto.origem`` diz de onde veio).
Sem nome capturado e sem apelido, ``nome_exibicao`` é ``null`` e as
falas vão sem nome.

Uso:
    python coletor_engenheiro.py --uma-vez
    python coletor_engenheiro.py --continuo --intervalo 2
    python coletor_engenheiro.py --uma-vez --config config.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import calculos  # noqa: E402

PASTA = Path(__file__).resolve().parent
DURACAO_MAX_PADRAO_S = 6 * 3600  # teto de 6h no modo contínuo


def agora_iso():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _parse_iso(texto):
    if not texto:
        return None
    try:
        return datetime.fromisoformat(str(texto).replace("Z", "+00:00"))
    except ValueError:
        return None


def escrever_json_atomico(caminho, dados):
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temporario = caminho.with_suffix(caminho.suffix + ".tmp")
    temporario.write_text(json.dumps(dados, ensure_ascii=False, indent=2) + "\n",
                          encoding="utf-8")
    os.replace(temporario, caminho)


def ler_json(caminho):
    try:
        return json.loads(Path(caminho).read_text(encoding="utf-8")), None
    except FileNotFoundError:
        return None, f"arquivo não encontrado: {caminho}"
    except (OSError, json.JSONDecodeError) as erro:
        return None, f"não consegui ler {caminho}: {erro}"


def carregar_config(caminho_config):
    """Config do usuário; sem arquivo, usa o exemplo; sem exemplo, padrões."""
    candidatos = []
    if caminho_config:
        candidatos.append(Path(caminho_config))
    candidatos += [PASTA / "config.json", PASTA / "config_exemplo.json"]
    for candidato in candidatos:
        if candidato.exists():
            dados, erro = ler_json(candidato)
            if isinstance(dados, dict):
                return dados, str(candidato), erro
    return {}, None, "nenhum config encontrado; usando padrões"


def _carro_do_piloto(resumo):
    """Dicionário do carro do piloto no resumo, com nome de campo variado."""
    for chave, valor in resumo.items():
        if isinstance(valor, dict) and (
                chave.startswith("carro_do_") or chave in
                ("carro_piloto", "piloto_carro", "meu_carro", "carro")):
            return valor
    return {}


def _primeiro(dicionario, chaves):
    if isinstance(dicionario, dict):
        for chave in chaves:
            if dicionario.get(chave) is not None:
                return dicionario[chave]
    return None


def _dict(valor):
    return valor if isinstance(valor, dict) else {}


def _telemetria(resumo):
    return _dict(resumo.get("telemetria")) if isinstance(resumo, dict) else {}


def _sessao_memoria(resumo):
    return _dict(_telemetria(resumo).get("sessao_memoria"))


def _carro_telemetria(resumo):
    return _dict(_telemetria(resumo).get("carro"))


def _tempo_s(valor):
    """Tempo de volta em segundos: número ou texto '1:50.300'/'110.3'."""
    numero = calculos.para_float(valor)
    if numero is not None:
        return numero if numero > 0 else None
    if isinstance(valor, str) and ":" in valor:
        partes = valor.strip().split(":")
        try:
            total = 0.0
            for parte in partes:
                total = total * 60 + float(parte.replace(",", "."))
        except ValueError:
            return None
        return total if total > 0 else None
    return None


_CAMPOS_TEMPOS = (
    "ultima_volta_s", "melhor_volta_s",
    "ultimo_setor1_s", "ultimo_setor2_acumulado_s",
    "melhor_setor1_s", "melhor_setor2_acumulado_s",
    "melhor_volta_setor1_s", "melhor_volta_setor2_acumulado_s",
    "setor1_atual_s", "setor2_atual_acumulado_s",
)


def _tempos_carro(resumo, piloto_carro=None, carro_piloto=None):
    """Tempos de volta/setor do piloto (segundos), sem inventar.

    Fonte principal: telemetria.carro da memória compartilhada
    (ultima_volta_s/melhor_volta_s/setores, setor2 acumulado).
    Reserva: carro do piloto da REST (texto '1:50.300') e o piloto
    normalizado dos standings.
    """
    carro_tel = _carro_telemetria(resumo)
    fontes = [carro_tel, _dict(piloto_carro), _dict(carro_piloto)]
    tempos = {}
    for campo in _CAMPOS_TEMPOS:
        valor = None
        for fonte in fontes:
            valor = _tempo_s(fonte.get(campo))
            if valor is not None:
                break
        tempos[campo] = valor
    # apelidos sem _s da REST (melhor_volta/ultima_volta em texto)
    if tempos["ultima_volta_s"] is None:
        tempos["ultima_volta_s"] = _tempo_s(
            _primeiro(_dict(piloto_carro), ("ultima_volta", "last_lap_time")))
    if tempos["melhor_volta_s"] is None:
        tempos["melhor_volta_s"] = _tempo_s(
            _primeiro(_dict(piloto_carro), ("melhor_volta", "best_lap_time")))
    tempos["setor_atual"] = calculos.para_int(
        _primeiro(carro_tel, ("setor_atual", "setor", "sector")))
    tempos["volta_atual"] = calculos.para_int(carro_tel.get("volta_atual"))
    tempos["delta_melhor_s"] = calculos.para_float(carro_tel.get("delta_melhor_s"))
    tempos["tempo_na_volta_s"] = calculos.para_float(
        carro_tel.get("tempo_na_volta_s"))
    return tempos


def _chuva_0_a_1(resumo, clima=None):
    """Chuva 0..1 da memória (clima_memoria.chuva_0_a_1), se exposta.

    chance_chuva da REST é previsão em %, não chuva atual: não entra.
    """
    telemetria = _telemetria(resumo)
    for fonte in (_dict(telemetria.get("clima_memoria")), telemetria,
                  _dict(resumo), _dict(clima)):
        valor = calculos.para_float(
            _primeiro(fonte, ("chuva_0_a_1", "mRaining", "raining")))
        if valor is not None:
            return max(0.0, min(1.0, valor))
    return None


def _voltas_restantes(resumo, voltas_completadas):
    """Voltas que faltam (inclui a atual) se voltas_maximas for dado."""
    voltas_maximas = calculos.para_int(_sessao_memoria(resumo).get("voltas_maximas"))
    if not voltas_maximas or voltas_maximas <= 0 or voltas_completadas is None:
        return None
    return max(0, voltas_maximas - int(voltas_completadas))


def _ultima_volta_corrida(resumo, tempos, voltas_completadas):
    """True/False quando calculável, senão None (nada chutado).

    True se tempo_restante <= tempo de volta (última/melhor) OU
    voltas_restantes == 1. False se algum dos dois é calculável e
    nenhum indica última volta.
    """
    sessao = _sessao_memoria(resumo)
    tempo_restante = calculos.para_float(
        _primeiro(_dict(resumo), ("tempo_restante_s",)))
    if tempo_restante is None:
        tempo_restante = calculos.para_float(sessao.get("tempo_restante_s"))
    tempo_volta = _tempo_s(_dict(tempos).get("ultima_volta_s")) or \
        _tempo_s(_dict(tempos).get("melhor_volta_s"))
    restantes = _voltas_restantes(resumo, voltas_completadas)
    calculavel = False
    if tempo_restante is not None and tempo_restante > 0 and tempo_volta:
        calculavel = True
        if tempo_restante <= tempo_volta:
            return True
    if restantes is not None:
        calculavel = True
        if restantes == 1:
            return True
    return False if calculavel else None


def _estado_sessao(resumo, tempos, voltas_completadas):
    """Estado da sessão p/ base/contexto, da telemetria.sessao_memoria."""
    sessao = _sessao_memoria(resumo)
    fase_codigo = calculos.para_int(sessao.get("fase_codigo"))
    tempo_restante = calculos.para_float(
        _primeiro(_dict(resumo), ("tempo_restante_s",)))
    if tempo_restante is None:
        tempo_restante = calculos.para_float(sessao.get("tempo_restante_s"))
    return {
        "fase_codigo": fase_codigo,
        "fase": sessao.get("fase"),
        "pit_aberto": sessao.get("pit_aberto"),
        # fase 3 = volta de formação; largada aqui é só fase==5
        # (a transição 3/4 -> 5 é evento, detectado por diferença).
        "volta_formacao": (fase_codigo == 3) if fase_codigo is not None else None,
        "largada": (fase_codigo == 5) if fase_codigo is not None else None,
        "ultima_volta_corrida": _ultima_volta_corrida(
            resumo, tempos, voltas_completadas),
        "tempo_restante_s": tempo_restante,
        "voltas_restantes": _voltas_restantes(resumo, voltas_completadas),
        "voltas_maximas": calculos.para_int(sessao.get("voltas_maximas")),
        "bandeiras_setor": sessao.get("bandeiras_setor"),
        "bandeiras_setor_codigos": sessao.get("bandeiras_setor_codigos"),
        "bandeira_amarela_estado_codigo": calculos.para_int(
            sessao.get("bandeira_amarela_estado_codigo")),
        # fase 6 = full course yellow / safety car (a memória não
        # distingue os dois; os dois campos refletem a mesma fase).
        "safety_car": (fase_codigo == 6) if fase_codigo is not None else None,
        "fcy": (fase_codigo == 6) if fase_codigo is not None else None,
        "chuva_0_a_1": _chuva_0_a_1(resumo, _dict(resumo).get("clima")),
    }


def tentar_pyLMUSharedMemory(config):
    """Confere a cópia local do pyLMUSharedMemory (só import, sem mmap).

    A cópia local fica em ``vendor/pyLMUSharedMemory`` dentro desta pasta
    (MIT, ver vendor/pyLMUSharedMemory/License.txt) — o pacote não depende
    da pasta do SectorFlow nem de pip. ``fontes.caminho_vendor`` no config,
    se preenchido, tem prioridade (pode apontar para a pasta ``vendor`` ou
    direto para a pasta ``pyLMUSharedMemory``).

    Quem abre e lê a memória compartilhada é o coletor principal
    (``leitor_lmu.py``), que já põe a telemetria no ``resumo.json``;
    aqui só validamos que a biblioteca local importa, sem abrir um segundo
    mmap (criar o mapa antes do jogo poderia atrapalhar). Qualquer falha
    vira fonte indisponível com motivo e o coletor segue com o resumo.
    Requer ``Settings > Gameplay > Enable Plugins`` ON no jogo para a
    memória existir.
    """
    fontes = config.get("fontes") or {}
    if not fontes.get("usar_pyLMUSharedMemory"):
        return {"usada": False, "disponivel": None,
                "motivo": "desativado no config (fontes.usar_pyLMUSharedMemory)"}, None
    candidatos = []
    caminho_vendor = fontes.get("caminho_vendor")
    if caminho_vendor:
        candidatos.append(Path(caminho_vendor))
    candidatos += [PASTA / "vendor"]
    origem = None
    for candidato in candidatos:
        if (candidato / "pyLMUSharedMemory").is_dir():
            origem = candidato
            break
        if candidato.name == "pyLMUSharedMemory" and candidato.is_dir():
            origem = candidato.parent
            break
    if origem is None:
        return {"usada": False, "disponivel": False,
                "motivo": "cópia local vendor/pyLMUSharedMemory não encontrada; "
                          "seguindo só com resumo.json"}, None
    if str(origem) not in sys.path:
        sys.path.insert(0, str(origem))
    sys.dont_write_bytecode = True  # não gerar __pycache__ dentro do vendor
    try:
        import pyLMUSharedMemory  # noqa: F401  (import opcional, protegido)
        from pyLMUSharedMemory import lmu_data, lmu_mmap  # noqa: F401
    except Exception as erro:  # biblioteca ausente ou incompatível
        return {"usada": False, "disponivel": False,
                "motivo": f"pyLMUSharedMemory local não importou: {erro}; "
                          "seguindo só com resumo.json"}, None
    if not (hasattr(lmu_data, "LMUObjectOut")
            and hasattr(lmu_mmap, "MMapControl")):
        return {"usada": False, "disponivel": False,
                "motivo": "pyLMUSharedMemory local sem LMUObjectOut/"
                          "MMapControl; seguindo só com resumo.json"}, None
    return {"usada": False, "disponivel": True,
            "origem": "vendor local (vendor/)",
            "motivo": "biblioteca local ok; a leitura da memória é do "
                      "coletor principal e vem no resumo.json"}, None

def _snapshot(resumo, piloto_carro, marcado, clima, standings=None,
              posicao_classe=None, total_classe=None, classe=None,
              posicao_geral=None, limites_pista=None):
    """Retrato da sessão para detecção de eventos por diferença.

    Bandeiras/fase/pit vêm de telemetria.sessao_memoria, tempos e
    penalidades de telemetria.carro e chuva de
    telemetria.clima_memoria; campos antigos do resumo são reserva.
    ``posicao`` do retrato é a posição NA CATEGORIA (a geral vai em
    ``posicao_geral``, só dado técnico); limites de pista vão em
    ``limites_pista`` + ``limites_pista_passos``/``limites_pista_pontos``.
    """
    telemetria = _telemetria(resumo)
    sessao = _sessao_memoria(resumo)
    carro_tel = _carro_telemetria(resumo)
    tempos = _tempos_carro(resumo, piloto_carro)
    fase_codigo = calculos.para_int(sessao.get("fase_codigo"))
    bandeiras_setor = sessao.get("bandeiras_setor")
    if bandeiras_setor is None:
        bandeiras_setor = _primeiro(resumo, ("bandeiras_setor", "sector_flags",
                                             "bandeiras_por_setor"))
        if bandeiras_setor is None:
            bandeiras_setor = _primeiro(telemetria, ("bandeiras_setor",
                                                     "sector_flags"))
    bandeira_jogador = calculos.para_int(carro_tel.get("bandeira_jogador_codigo"))
    # Bandeira geral do piloto: fase 6 manda (amarela geral); senão
    # azul p/ o jogador (mFlag=6), verde em fase 5; reserva: resumo.
    if fase_codigo == 6:
        bandeira = "amarela"
    elif bandeira_jogador == 6:
        bandeira = "azul"
    elif fase_codigo == 5:
        bandeira = "verde"
    elif sessao.get("fase"):
        bandeira = sessao["fase"]
    else:
        bandeira = _primeiro(resumo, ("bandeira", "flag", "bandeira_atual"))
        if bandeira is None:
            bandeira = _primeiro(telemetria, ("bandeira", "flag"))
    safety_car = fcy = None
    if fase_codigo is not None:
        # fase 6 = FCY/safety car; a memória não distingue os dois.
        safety_car = fcy = fase_codigo == 6
    else:
        safety_car = _primeiro(resumo, ("safety_car", "safetyCar"))
        fcy = _primeiro(resumo, ("fcy", "full_course_yellow"))
    volta = piloto_carro.get("volta")
    if volta is None:
        volta = piloto_carro.get("voltas")
    if volta is None:
        volta = carro_tel.get("voltas_completadas")
    voltas_completadas = calculos.para_int(volta)
    penalidades = carro_tel.get("penalidades")
    if penalidades is None:
        penalidades = _primeiro(resumo, ("penalidades", "penalties",
                                         "penalidade"))
    # quem estava nos boxes, para detectar carro saindo dos pits:
    # carros_nos_boxes (nome->bool) é o formato compatível;
    # carros_detalhes traz classe/posição/pit junto.
    carros_nos_boxes = {}
    carros_detalhes = {}
    contagem_classe = {}
    carros_ordenados = sorted(
        (c for c in (calculos.normalizar_carro(i) for i in standings or [])
         if c and c.get("nome")),
        key=lambda c: c.get("posicao") or 999)
    for carro in carros_ordenados:
        nome = str(carro["nome"])
        classe_ref = calculos.normalizar_classe(carro.get("classe"))
        pos_classe_carro = None
        if classe_ref is not None:
            contagem_classe[classe_ref] = \
                contagem_classe.get(classe_ref, 0) + 1
            pos_classe_carro = contagem_classe[classe_ref]
        carros_nos_boxes[nome] = bool(carro["nos_boxes"])
        carros_detalhes[nome] = {
            "nos_boxes": bool(carro["nos_boxes"]),
            "classe": carro.get("classe"),
            "posicao": pos_classe_carro,
            "posicao_classe": pos_classe_carro,
            "posicao_geral": carro.get("posicao"),
            "pit_estado_codigo": calculos.para_int(
                _primeiro(_dict(carro.get("bruto")),
                          ("pit_estado_codigo", "pit_state",
                           "estado_boxes_codigo"))),
        }
    limites = _dict(limites_pista)
    return {
        "bandeira": bandeira,
        "bandeira_jogador_codigo": bandeira_jogador,
        "bandeiras_setor": bandeiras_setor,
        "safety_car": safety_car,
        "fcy": fcy,
        "pit_aberto": sessao.get("pit_aberto"),
        "fase_codigo": fase_codigo,
        "fase": sessao.get("fase"),
        "volta_formacao": (fase_codigo == 3) if fase_codigo is not None else None,
        "ultima_volta_corrida": _ultima_volta_corrida(
            resumo, tempos, voltas_completadas),
        "chuva_0_a_1": _chuva_0_a_1(resumo, _dict(resumo).get("clima")),
        "nos_boxes": piloto_carro.get("nos_boxes")
                     if piloto_carro.get("nos_boxes") is not None
                     else carro_tel.get("nos_boxes"),
        "marcado_nos_boxes": marcado.get("nos_boxes") if marcado else None,
        "marcado_nome": marcado.get("nome") if marcado else None,
        "penalidades": penalidades,
        "incidentes": _primeiro(resumo, ("incidentes", "incidents"))
                      if _primeiro(resumo, ("incidentes", "incidents")) is not None
                      else _primeiro(telemetria, ("incidentes", "incidents")),
        "clima": clima,
        # posicao do retrato = categoria; geral e so dado tecnico
        "posicao": posicao_classe,
        "posicao_classe": posicao_classe,
        "total_classe": total_classe,
        "classe": classe,
        "posicao_geral": posicao_geral,
        "escopo_posicao": "classe",
        "limites_pista": limites or None,
        "limites_pista_passos": limites.get("passos_usados"),
        "limites_pista_pontos": limites.get("pontos_usados"),
        "volta": volta,
        "setor_atual": tempos.get("setor_atual"),
        "ultima_volta_s": tempos.get("ultima_volta_s"),
        "melhor_volta_s": tempos.get("melhor_volta_s")
                          or calculos.para_float(piloto_carro.get("melhor_volta")),
        "carros_nos_boxes": carros_nos_boxes,
        "carros_detalhes": carros_detalhes,
    }


_CAMPOS_EVENTO = ("bandeira", "bandeiras_setor", "safety_car", "fcy",
                  "penalidades", "incidentes")


def _ler_ultimos_eventos(caminho_eventos, limite=20):
    try:
        linhas = Path(caminho_eventos).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    eventos = []
    for linha in linhas[-limite:]:
        try:
            eventos.append(json.loads(linha))
        except json.JSONDecodeError:
            continue
    return eventos


def _registrar_eventos(caminho_eventos, eventos):
    if not eventos:
        return
    caminho_eventos = Path(caminho_eventos)
    caminho_eventos.parent.mkdir(parents=True, exist_ok=True)
    with caminho_eventos.open("a", encoding="utf-8") as arquivo:
        for evento in eventos:
            arquivo.write(json.dumps(evento, ensure_ascii=False) + "\n")


def _piloto_sem_sessao(config):
    """Bloco piloto sem sessão: só o apelido do config, se houver.

    Sem nome capturado e sem apelido, nome_exibicao/origem são None e
    as falas vão sem nome — nunca inventamos um nome.
    """
    apelido = calculos.apelido_do_config(config)
    return {"nome": None, "nome_capturado": None, "apelido": apelido,
            "nome_exibicao": apelido,
            "origem": "apelido" if apelido else None,
            "fonte_captura": None, "posicao": None,
            "posicao_classe": None, "total_classe": None,
            "posicao_geral": None, "classe": None, "carro": None,
            "nos_boxes": None, "volta": None, "setor_atual": None,
            "ultima_volta_s": None, "melhor_volta_s": None,
            "ritmo": None}


def coletar(config, caminhos):
    """Uma coleta completa. Devolve o dicionário do engenheiro.json."""
    erros = []
    resumo, erro_resumo = ler_json(caminhos["resumo"])
    fonte_memoria, telemetria_extra = tentar_pyLMUSharedMemory(config)

    base = {
        "coletado_em": agora_iso(),
        "idade_s": None,
        "jogo_acessivel": False,
        "motivo": None,
        "sessao": None, "pista": None, "fase": None, "tempo_restante_s": None,
        "piloto": _piloto_sem_sessao(config),
        "gap_frente": None, "gap_tras": None,
        "tendencia": None, "combustivel": None, "energia_virtual": None,
        "estado_carro": None, "estrategia": None,
        "alertas_ativos": [], "proxima_fala": None,
        "spotter": {"disponivel": False, "estado": "nao_disponivel",
                    "carros_esquerda": [], "carros_direita": [],
                    "motivo": "sem leitura da sessão"},
        "jogador_marcado": None,
        "tempos": None, "analise_setores": None, "travamento_pneus": None,
        "limites_pista": None,
        "sessao_estado": None,
        "ultimos_eventos": _ler_ultimos_eventos(caminhos["eventos"]),
        "nao_disponivel": [],
        "nao_disponivel_motivos": {},
        "fontes": {"resumo_json": {"caminho": str(caminhos["resumo"]),
                                   "ok": resumo is not None, "erro": erro_resumo},
                   "pyLMUSharedMemory": fonte_memoria},
        "erros": erros,
    }
    if resumo is None:
        base["motivo"] = ("resumo.json inacessível — o coletor principal "
                          "está ligado? " + (erro_resumo or ""))
        erros.append(base["motivo"])
        escrever_json_atomico(caminhos["saida"], base)
        return base
    if not isinstance(resumo, dict):
        base["motivo"] = "resumo.json não é um objeto JSON"
        erros.append(base["motivo"])
        escrever_json_atomico(caminhos["saida"], base)
        return base

    if telemetria_extra:
        telemetria = resumo.get("telemetria")
        if isinstance(telemetria, dict):
            telemetria.update({k: v for k, v in telemetria_extra.items()
                               if telemetria.get(k) is None})
        else:
            resumo["telemetria"] = telemetria_extra

    coletado_em = _parse_iso(resumo.get("coletado_em"))
    if coletado_em is not None:
        agora = datetime.now(timezone.utc)
        if coletado_em.tzinfo is None:
            coletado_em = coletado_em.replace(tzinfo=timezone.utc)
        base["idade_s"] = round((agora - coletado_em).total_seconds(), 1)
    base["dados_velhos"] = base["idade_s"] is not None and base["idade_s"] > 30
    base["jogo_acessivel"] = bool(resumo.get("jogo_acessivel", True))
    if not base["jogo_acessivel"]:
        base["motivo"] = resumo.get("motivo") or "jogo fechado ou sessão inacessível"
    base["sessao"] = resumo.get("sessao")
    base["pista"] = resumo.get("pista")
    base["fase"] = resumo.get("fase")
    base["tempo_restante_s"] = calculos.para_float(resumo.get("tempo_restante_s"))
    base["numero_de_carros"] = resumo.get("numero_de_carros")
    base["clima"] = resumo.get("clima")

    piloto_carro = _carro_do_piloto(resumo)
    telemetria_resumo = _telemetria(resumo)
    carro_tel = _carro_telemetria(resumo)
    standings = resumo.get("standings")
    if not isinstance(standings, list) or not standings:
        # REST sem standings: usa a lista da memória compartilhada
        # (nome/classe/posição/voltas/boxes/gaps já no formato que
        # normalizar_carro entende).
        memoria_standings = telemetria_resumo.get("standings_memoria")
        standings = memoria_standings if isinstance(memoria_standings, list) else []
    # Nome do piloto capturado automaticamente da sessão (resumo,
    # carro do piloto, telemetria/mPlayerName ou linha do jogador nos
    # standings). É ele que identifica o carro nos standings.
    nome_capturado, fonte_captura = calculos.nome_capturado_da_sessao(
        resumo, standings)
    # piloto_nome é o campo legado (nome no jogo digitado no config):
    # só entra como reserva de identificação/exibição quando a sessão
    # não expôs nome nenhum. O apelido (piloto.apelido do config >
    # Configurações) tem prioridade na exibição/falas e NUNCA procura
    # o carro nos standings.
    nome_legado = calculos.limpar_nome_piloto(config.get("piloto_nome"))
    nome_piloto = nome_capturado or nome_legado
    apelido = calculos.apelido_do_config(config)
    nome_exibicao, origem_nome = calculos.resolver_nome_exibicao(
        apelido=apelido, capturado=nome_capturado)
    if nome_exibicao is None and nome_legado:
        nome_exibicao, origem_nome = nome_legado, "config"
    # posicao da fonte e a GERAL: so identifica o carro nos standings
    # (e vai como dado tecnico); posicao mostrada/falada e a da classe.
    posicao_geral = calculos.para_int(piloto_carro.get("posicao"))
    if posicao_geral is None:
        posicao_geral = calculos.para_int(carro_tel.get("posicao"))

    classe_conhecida = (piloto_carro.get("classe")
                        or carro_tel.get("classe"))
    # gap frente/tras e posicao: SO dentro da categoria do piloto
    gaps = calculos.gap_frente_tras_classe(
        standings, piloto_nome=nome_piloto, piloto_posicao=posicao_geral,
        piloto_classe=classe_conhecida)
    carro_piloto = gaps["piloto"] or {}
    volta_atual = (carro_piloto.get("voltas") or
                   calculos.para_int(piloto_carro.get("volta")) or
                   calculos.para_int(piloto_carro.get("voltas")))
    tempos = resumo.get("tempos_voltas") or piloto_carro.get("tempos_voltas") or []
    ritmo = calculos.ritmo_voltas(tempos)
    tempos = _tempos_carro(resumo, piloto_carro, carro_piloto)
    base["tempos"] = tempos
    voltas_completadas = calculos.para_int(
        carro_piloto.get("voltas")
        if carro_piloto.get("voltas") is not None
        else _primeiro(piloto_carro, ("voltas_completadas", "voltas"))
        if _primeiro(piloto_carro, ("voltas_completadas", "voltas")) is not None
        else carro_tel.get("voltas_completadas"))
    base["sessao_estado"] = _estado_sessao(resumo, tempos, voltas_completadas)
    classe_piloto = (gaps.get("classe") or classe_conhecida
                     or carro_piloto.get("classe"))
    posicao_classe = gaps.get("posicao_classe")
    base["piloto"] = {
        "nome": nome_piloto,
        # nome capturado da sessão x como chamar o piloto: apelido do
        # config (piloto.apelido) tem prioridade; origem diz de onde
        # veio o nome_exibicao ("apelido" | "jogo" | "config" legado |
        # None = sem nome, falas sem nome, sem inventar)
        "nome_capturado": nome_capturado,
        "apelido": apelido,
        "nome_exibicao": nome_exibicao,
        "origem": origem_nome,
        "fonte_captura": fonte_captura,
        # posicao = categoria (falas); geral so dado tecnico.
        # Classe desconhecida: posicao None + nao_disponivel, nunca a
        # geral disfarcada de categoria.
        "posicao": posicao_classe,
        "posicao_classe": posicao_classe,
        "total_classe": gaps.get("total_classe"),
        "posicao_geral": gaps.get("posicao_geral") or posicao_geral,
        "classe": classe_piloto,
        "carro": piloto_carro.get("carro"),
        "nos_boxes": piloto_carro.get("nos_boxes")
                     if piloto_carro.get("nos_boxes") is not None
                     else carro_tel.get("nos_boxes"),
        "volta": volta_atual,
        "setor_atual": tempos.get("setor_atual"),
        "ultima_volta_s": tempos.get("ultima_volta_s"),
        "melhor_volta_s": tempos.get("melhor_volta_s")
                          or calculos.para_float(piloto_carro.get("melhor_volta"))
                          or carro_piloto.get("melhor_volta_s"),
        "ritmo": ritmo if ritmo["quantidade"] else None,
    }
    carro_frente = gaps["carro_frente"] or {}
    carro_tras = gaps["carro_tras"] or {}
    base["gap_frente"] = {"gap_s": gaps["gap_frente_s"],
                          "carro": carro_frente.get("nome"),
                          "nome": carro_frente.get("nome"),
                          "classe": carro_frente.get("classe"),
                          "posicao_classe":
                              carro_frente.get("posicao_classe"),
                          "escopo": "classe"}
    base["gap_tras"] = {"gap_s": gaps["gap_tras_s"],
                        "carro": carro_tras.get("nome"),
                        "nome": carro_tras.get("nome"),
                        "classe": carro_tras.get("classe"),
                        "posicao_classe": carro_tras.get("posicao_classe"),
                        "escopo": "classe"}
    # limites de pista (telemetria.carro.limites_pista do coletor
    # principal; sem o dado, indisponivel honesto mais abaixo)
    limites_pista = calculos.avaliar_limites_pista(resumo, config)
    base["limites_pista"] = limites_pista
    if gaps["motivo"]:
        erros.append(gaps["motivo"])

    # --- jogador marcado ---
    marcado_cfg = config.get("jogador_marcado") or {}
    marcado_info = calculos.gap_para_marcado(
        standings, piloto_nome=nome_piloto, piloto_posicao=posicao_geral,
        marcado_nome=marcado_cfg.get("nome"),
        marcado_numero=marcado_cfg.get("numero"),
        piloto_classe=classe_piloto)
    marcado = marcado_info["marcado"]
    base["jogador_marcado"] = {
        "nome": (marcado or {}).get("nome") or marcado_cfg.get("nome"),
        "classe": marcado_info.get("classe_marcado")
                  or (marcado or {}).get("classe"),
        "numero": (marcado or {}).get("numero") or marcado_cfg.get("numero"),
        # posicao do marcado = na categoria DELE; gap segue tempo real
        "posicao": marcado_info.get("posicao_classe_marcado"),
        "posicao_classe": marcado_info.get("posicao_classe_marcado"),
        "total_classe": marcado_info.get("total_classe_marcado"),
        "posicao_geral": marcado_info.get("posicao_geral_marcado"),
        "gap_s": marcado_info["gap_marcado_s"],  # + à frente, - atrás
        "relacao": marcado_info["relacao"],
        "nos_boxes": (marcado or {}).get("nos_boxes"),
        "motivo": marcado_info["motivo"],
    }

    # --- histórico próprio (gaps por volta) e eventos ---
    historico, _ = ler_json(caminhos["historico"])
    if isinstance(historico, list):  # formato antigo: só a lista de entradas
        historico = {"entradas": historico, "ultimo_snapshot": None}
    if not isinstance(historico, dict):
        historico = {"entradas": [], "ultimo_snapshot": None}
    entradas = historico.get("entradas") or []

    clima_resumo = resumo.get("clima")
    if isinstance(clima_resumo, dict):
        clima_snapshot = _primeiro(clima_resumo, ("condicao", "descricao", "chuva"))
        if clima_snapshot is None:
            clima_snapshot = json.dumps(clima_resumo, sort_keys=True, ensure_ascii=False)
    else:
        clima_snapshot = clima_resumo
    snapshot = _snapshot(
        resumo, {**piloto_carro, "posicao": posicao_classe,
                 "volta": volta_atual,
                 "melhor_volta": base["piloto"]["melhor_volta_s"]},
        marcado, clima_snapshot, standings=standings,
        posicao_classe=posicao_classe,
        total_classe=gaps.get("total_classe"), classe=classe_piloto,
        posicao_geral=base["piloto"]["posicao_geral"],
        limites_pista=limites_pista)
    snapshot_anterior = historico.get("ultimo_snapshot") or {}
    # Campo que a fonte não expunha antes (None) e agora expõe não é
    # transição: sem isso, ligar a memória geraria "bandeira verde"
    # espúria. Para detectar_eventos, desconhecido->conhecido = igual.
    anterior_eventos = dict(snapshot_anterior)
    for campo in _CAMPOS_EVENTO + ("nos_boxes", "marcado_nos_boxes", "clima",
                                   "posicao", "volta",
                                   "melhor_volta_s", "fase_codigo",
                                   "pit_aberto", "ultima_volta_corrida",
                                   "limites_pista",
                                   "limites_pista_passos",
                                   "limites_pista_pontos"):
        if anterior_eventos.get(campo) is None \
                and snapshot.get(campo) is not None:
            anterior_eventos[campo] = snapshot[campo]
    if anterior_eventos.get("posicao") is None \
            and anterior_eventos.get("posicao_classe") is None:
        anterior_eventos["posicao"] = snapshot.get("posicao")
        anterior_eventos["posicao_classe"] = snapshot.get("posicao_classe")
    # snapshot antigo (sem escopo) guardava posicao GERAL: em
    # multiclasse, comparar com a da categoria geraria evento falso na
    # primeira coleta apos a mudanca; em classe unica geral == classe
    # e a comparacao vale.
    if snapshot_anterior and "posicao_classe" not in snapshot_anterior \
            and "escopo_posicao" not in snapshot_anterior:
        classes_standings = {calculos.normalizar_classe(
            calculos.normalizar_carro(item).get("classe"))
            for item in standings or []
            if calculos.normalizar_carro(item)} - {None}
        if len(classes_standings) > 1:
            anterior_eventos["posicao"] = snapshot.get("posicao")
            anterior_eventos["posicao_classe"] = \
                snapshot.get("posicao_classe")
    eventos = calculos.detectar_eventos(anterior_eventos, snapshot)
    # carros (que não o piloto) que estavam nos boxes e saíram agora
    boxes_antes = snapshot_anterior.get("carros_nos_boxes") or {}
    carros_saindo_pits = [nome for nome, estava in boxes_antes.items()
                          if estava and snapshot["carros_nos_boxes"].get(nome) is False
                          and nome != nome_piloto]
    detalhes_antes = _dict(snapshot_anterior.get("carros_detalhes"))
    detalhes_agora = _dict(snapshot.get("carros_detalhes"))
    carros_saindo_pits_detalhes = [
        {"nome": nome,
         "classe": (_dict(detalhes_agora.get(nome)).get("classe")
                    or _dict(detalhes_antes.get(nome)).get("classe")),
         "posicao": _dict(detalhes_agora.get(nome)).get("posicao_classe"),
         "posicao_classe":
             _dict(detalhes_agora.get(nome)).get("posicao_classe"),
         "posicao_geral":
             _dict(detalhes_agora.get(nome)).get("posicao_geral"),
         "nos_boxes": False,
         "pit_estado_codigo": _dict(
             detalhes_agora.get(nome)).get("pit_estado_codigo")}
        for nome in carros_saindo_pits]
    for evento in eventos:
        evento["horario"] = base["coletado_em"]
    _registrar_eventos(caminhos["eventos"], eventos)
    if eventos:
        base["ultimos_eventos"] = _ler_ultimos_eventos(caminhos["eventos"])
    base["nao_disponivel"] = [campo for campo in _CAMPOS_EVENTO
                              if snapshot.get(campo) is None]
    if posicao_classe is None:
        base["nao_disponivel"].append("posicao_classe")
    if not limites_pista.get("disponivel"):
        base["nao_disponivel"].append("limites_pista")

    entradas_classe = [e for e in entradas
                       if isinstance(e, dict) and e.get("escopo") == "classe"]
    ultima_classe = entradas_classe[-1] if entradas_classe else None
    if volta_atual is not None and (ultima_classe is None or
                                    ultima_classe.get("volta") != volta_atual):
        estado_tmp = calculos.extrair_estado_carro(resumo)
        entradas.append({
            "coletado_em": base["coletado_em"],
            "volta": volta_atual,
            "escopo": "classe",
            "posicao": posicao_classe,
            "posicao_classe": posicao_classe,
            "total_classe": gaps.get("total_classe"),
            "classe": classe_piloto,
            "gap_frente_s": gaps["gap_frente_s"],
            "gap_tras_s": gaps["gap_tras_s"],
            "gap_marcado_s": marcado_info["gap_marcado_s"],
            "marcado_posicao_classe":
                marcado_info.get("posicao_classe_marcado"),
            "marcado_nos_boxes": (marcado or {}).get("nos_boxes"),
            "limites_pista_pontos": limites_pista.get("pontos_usados"),
            "combustivel_l": estado_tmp["combustivel"]["litros"],
            "energia_virtual_fracao": estado_tmp["energia_virtual"]["fracao"],
        })
        entradas = entradas[-500:]  # histórico enxuto: últimas 500 voltas
        entradas_classe = [e for e in entradas
                           if isinstance(e, dict)
                           and e.get("escopo") == "classe"]
    historico["entradas"] = entradas
    historico["ultimo_snapshot"] = snapshot
    escrever_json_atomico(caminhos["historico"], historico)

    def serie(chave, somente_classe=False):
        fonte = entradas_classe if somente_classe else entradas
        return [(e["volta"], e[chave]) for e in fonte
                if isinstance(e, dict) and e.get("volta") is not None
                and e.get(chave) is not None]

    base["tendencia"] = {
        # frente/tras: tendencia so das entradas escopo classe
        "gap_frente": calculos.tendencia_gap(
            serie("gap_frente_s", somente_classe=True)),
        "gap_tras": calculos.tendencia_gap(
            serie("gap_tras_s", somente_classe=True)),
        "gap_marcado": calculos.tendencia_gap(serie("gap_marcado_s")),
    }

    # --- estado do carro, combustível/VE e estratégia ---
    estado = calculos.extrair_estado_carro(resumo)
    base["estado_carro"] = estado
    base["combustivel"] = estado["combustivel"]
    base["energia_virtual"] = estado["energia_virtual"]
    motivos = base["nao_disponivel_motivos"]
    for campo in base["nao_disponivel"]:
        motivos.setdefault(
            campo, "fonte não expõe este campo na coleta atual "
                   "(resumo/telemetria sem o dado)")
    if posicao_classe is None:
        motivos["posicao_classe"] = (
            gaps.get("motivo")
            or "classe do piloto desconhecida; posição na categoria "
               "não disponível (posição geral não é usada)")
    if not limites_pista.get("disponivel"):
        motivos["limites_pista"] = (
            limites_pista.get("motivo")
            or "fonte não expõe limites de pista")
    for secao in ("dano", "pneus", "freios", "motor", "bateria"):
        if not estado[secao]["disponivel"]:
            base["nao_disponivel"].append(secao)
            if estado[secao].get("motivo"):
                motivos[secao] = estado[secao]["motivo"]

    # --- tempos/setores e travamento de pneus (calculos novo; usa
    # getattr/try p/ não quebrar se a função ainda não existir) ---
    if tempos.get("ultima_volta_s") is None \
            and tempos.get("melhor_volta_s") is None:
        base["nao_disponivel"].append("tempos")
        motivos["tempos"] = ("fonte não expõe ultima_volta_s/melhor_volta_s "
                             "(telemetria.carro sem tempos de volta)")
    analisar_setores = getattr(calculos, "analisar_setores", None)
    if analisar_setores is None:
        base["analise_setores"] = None
        base["nao_disponivel"].append("setores")
        motivos["setores"] = "calculos.analisar_setores ainda não disponível"
    else:
        try:
            base["analise_setores"] = analisar_setores(tempos)
        except Exception as erro:
            base["analise_setores"] = None
            base["nao_disponivel"].append("setores")
            motivos["setores"] = f"analisar_setores falhou: {erro}"
        else:
            analise = base["analise_setores"]
            setores_conhecidos = any(
                tempos.get(campo) is not None for campo in _CAMPOS_TEMPOS
                if "setor" in campo)
            if analise is None or (isinstance(analise, dict)
                                   and analise.get("disponivel") is False) \
                    or not setores_conhecidos:
                base["nao_disponivel"].append("setores")
                motivos["setores"] = (
                    _dict(analise).get("motivo")
                    or "fonte não expõe tempos de setor "
                       "(telemetria.carro sem setores)")
    avaliar_travamento = getattr(calculos, "avaliar_travamento_pneus", None)
    if avaliar_travamento is None:
        base["travamento_pneus"] = None
        base["nao_disponivel"].append("travamento_pneus")
        motivos["travamento_pneus"] = (
            "calculos.avaliar_travamento_pneus ainda não disponível")
    else:
        try:
            # fonte = resumo inteiro: telemetria.pneus (rotação,
            # velocidades de contato/solo, raio, pressão de freio) e
            # telemetria.carro.velocidade_m_s estão lá dentro.
            base["travamento_pneus"] = avaliar_travamento(resumo, config)
        except Exception as erro:
            base["travamento_pneus"] = None
            base["nao_disponivel"].append("travamento_pneus")
            motivos["travamento_pneus"] = (
                f"avaliar_travamento_pneus falhou: {erro}")
        else:
            travamento = base["travamento_pneus"]
            pneus_tel = telemetria_resumo.get("pneus")
            fonte_expoe = isinstance(pneus_tel, list) and any(
                isinstance(roda, dict)
                and roda.get("rotacao_rad_s") is not None
                and roda.get("velocidade_solo_longitudinal_m_s") is not None
                for roda in pneus_tel)
            if travamento is None or (isinstance(travamento, dict)
                                      and travamento.get("disponivel") is False) \
                    or not fonte_expoe:
                base["nao_disponivel"].append("travamento_pneus")
                motivos["travamento_pneus"] = (
                    _dict(travamento).get("motivo")
                    or "fonte não expõe rotação/velocidades das rodas "
                       "(telemetria.pneus sem rotacao_rad_s/"
                       "velocidade_solo_longitudinal_m_s)")

    estrategia_cfg = config.get("estrategia") or {}
    if estrategia_cfg:
        base["estrategia"] = calculos.estrategia_por_duracao(
            duracao_min=estrategia_cfg.get("duracao_min"),
            pace_s=estrategia_cfg.get("pace_s"),
            pace_lider_s=estrategia_cfg.get("pace_lider_s"),
            consumo_l_por_volta=estrategia_cfg.get("consumo_l_por_volta"),
            ve_por_volta_pct=estrategia_cfg.get("ve_por_volta_pct"),
            fuel_ratio=estrategia_cfg.get("fuel_ratio"),
            reserva_voltas=estrategia_cfg.get("reserva_voltas", 1),
            volta_formacao=bool(estrategia_cfg.get("volta_formacao")))
        voltas_totais = base["estrategia"].get("voltas_corrida_estimadas")
        autonomia = estado["combustivel"]["voltas_restantes"]
        if autonomia is not None and volta_atual is not None:
            base["estrategia"]["janela_pit_combustivel"] = calculos.janela_pit(
                volta_atual, autonomia, voltas_totais=voltas_totais,
                reserva_voltas=estrategia_cfg.get("reserva_voltas", 1))

    # --- alertas de voz: catálogo + prioridade/cooldown com estado ---
    anterior_marcado = None
    if len(entradas) >= 2:
        anterior_marcado = {"gap_s": entradas[-2].get("gap_marcado_s"),
                            "nos_boxes": entradas[-2].get("marcado_nos_boxes")}
    alertas_marcado = calculos.alertas_marcado(
        {"nome": base["jogador_marcado"]["nome"],
         "gap_s": marcado_info["gap_marcado_s"],
         "nos_boxes": (marcado or {}).get("nos_boxes")},
        anterior=anterior_marcado,
        config=config.get("alertas") or {},
        tendencia_s_por_volta=base["tendencia"]["gap_marcado"]["s_por_volta"])
    alertas_condicao = calculos.alertas_condicao(
        estado, config.get("alertas_condicao") or {})

    # spotter: posições relativas, se resumo/telemetria expuserem
    telemetria = resumo.get("telemetria") if isinstance(
        resumo.get("telemetria"), dict) else {}
    carros_relativos = _primeiro(resumo, ("posicoes_relativas",
                                          "carros_relativos",
                                          "relative_positions", "spotter")) \
        or _primeiro(telemetria, ("posicoes_relativas", "carros_relativos",
                                  "relative_positions", "spotter"))
    if isinstance(carros_relativos, dict):
        carros_relativos = carros_relativos.get("carros") or []
    spotter = calculos.avaliar_spotter(
        carros_relativos=carros_relativos, standings=standings,
        piloto_nome=nome_piloto, piloto_posicao=posicao_geral,
        config=config)
    # telemetria.posicoes_relativas vazia COM motivo = orientação
    # inválida/fora do carro (motivo da memória, não "fonte não
    # expõe"); vazia SEM motivo = nenhum carro a até 60 m: spotter
    # disponível e livre, que avaliar_spotter sozinho não distingue.
    motivo_relativos = telemetria.get("posicoes_relativas_motivo")
    if not spotter["disponivel"] \
            and "desligado" not in str(spotter.get("motivo") or ""):
        if isinstance(telemetria.get("posicoes_relativas"), list) \
                and motivo_relativos is None:
            spotter = {"disponivel": True, "estado": "livre",
                       "carros_esquerda": [], "carros_direita": [],
                       "motivo": None}
        elif motivo_relativos:
            spotter = {**spotter, "motivo": motivo_relativos}
    base["spotter"] = spotter
    if not spotter["disponivel"] and "spotter" not in base["nao_disponivel"]:
        base["nao_disponivel"].append("spotter")
        if spotter.get("motivo"):
            motivos["spotter"] = spotter["motivo"]
    # nao_disponivel sem repetição, ordem preservada
    base["nao_disponivel"] = list(dict.fromkeys(base["nao_disponivel"]))

    estado_alertas, _ = ler_json(caminhos.get("alertas_estado")
                                 or PASTA / "dados" / "alertas_estado.json")
    if not isinstance(estado_alertas, dict):
        estado_alertas = {}
    contexto = {
        "spotter": spotter,
        "spotter_anterior": estado_alertas.get("ultimo_spotter"),
        "carros_relativos": carros_relativos,
        "posicoes_relativas": telemetria.get("posicoes_relativas"),
        "eventos": eventos,
        "bandeira": snapshot.get("bandeira"),
        "bandeira_jogador_codigo": snapshot.get("bandeira_jogador_codigo"),
        "bandeiras_setor": snapshot.get("bandeiras_setor"),
        "safety_car": snapshot.get("safety_car"),
        "fcy": snapshot.get("fcy"),
        "pit_aberto": snapshot.get("pit_aberto"),
        "fase_codigo": snapshot.get("fase_codigo"),
        "ultima_volta_corrida": snapshot.get("ultima_volta_corrida"),
        "chuva_0_a_1": snapshot.get("chuva_0_a_1"),
        "penalidades": snapshot.get("penalidades"),
        "limites_pista": limites_pista,
        "sessao_estado": base.get("sessao_estado"),
        "setor_atual": tempos.get("setor_atual"),
        "tempos": tempos,
        "analise_setores": base.get("analise_setores"),
        "travamento_pneus": base.get("travamento_pneus"),
        "estado_carro": estado,
        "alertas_marcado": alertas_marcado,
        "alertas_condicao": alertas_condicao,
        "estrategia": base.get("estrategia"),
        "piloto": {**base["piloto"],
                   "ultima_volta_s": tempos.get("ultima_volta_s")
                   if tempos.get("ultima_volta_s") is not None
                   else carro_piloto.get("ultima_volta_s")},
        "gap_frente_s": gaps["gap_frente_s"],
        "gap_frente_nome": carro_frente.get("nome"),
        "gap_frente_classe": carro_frente.get("classe"),
        "gap_tras_s": gaps["gap_tras_s"],
        "gap_tras_nome": carro_tras.get("nome"),
        "gap_tras_classe": carro_tras.get("classe"),
        "tendencia_frente": base["tendencia"]["gap_frente"],
        "tendencia_tras": base["tendencia"]["gap_tras"],
        "tendencia_marcado": base["tendencia"]["gap_marcado"],
        "clima": clima_resumo,
        "clima_anterior": snapshot_anterior.get("clima"),
        "standings": standings,
        "piloto_nome": nome_piloto,
        # vocativo das falas (apelido > capturado); piloto_nome acima
        # continua sendo só identificação do carro nos standings
        "piloto_nome_exibicao": nome_exibicao,
        # piloto_posicao = categoria; geral so p/ identificar o carro
        # na lista geral (multiclasse/spotter), nunca p/ fala de posicao
        "piloto_posicao": posicao_classe,
        "piloto_posicao_classe": posicao_classe,
        "piloto_total_classe": gaps.get("total_classe"),
        "piloto_posicao_geral": base["piloto"].get("posicao_geral"),
        "piloto_classe": base["piloto"].get("classe"),
        "carros_saindo_pits": carros_saindo_pits,
        "carros_saindo_pits_detalhes": carros_saindo_pits_detalhes,
        "marcado_nome": base["jogador_marcado"]["nome"],
        "marcado_classe": base["jogador_marcado"].get("classe"),
        "marcado_posicao_classe":
            base["jogador_marcado"].get("posicao_classe"),
        "marcado_total_classe":
            base["jogador_marcado"].get("total_classe"),
        "marcado_gap_s": marcado_info["gap_marcado_s"],
        "marcado_nos_boxes": (marcado or {}).get("nos_boxes"),
        "marcado": base["jogador_marcado"],
        "nao_disponivel": base["nao_disponivel"],
        "nao_disponivel_motivos": motivos,
    }
    alertas = calculos.gerar_alertas(contexto, config=config)
    ordenados, proxima_fala, novo_estado = \
        calculos.aplicar_prioridade_cooldown(
            alertas, estado_anterior=estado_alertas, config=config)
    novo_estado["ultimo_spotter"] = spotter["estado"] \
        if spotter["disponivel"] else estado_alertas.get("ultimo_spotter")
    base["alertas_ativos"] = ordenados
    base["proxima_fala"] = proxima_fala
    try:
        escrever_json_atomico(caminhos.get("alertas_estado")
                              or PASTA / "dados" / "alertas_estado.json", novo_estado)
    except OSError as erro:
        erros.append(f"não consegui gravar alertas_estado.json: {erro}")

    if resumo.get("endpoints_erro"):
        erros.append(f"endpoints com erro no coletor principal: "
                     f"{resumo['endpoints_erro']}")
    escrever_json_atomico(caminhos["saida"], base)
    return base


def _caminhos(config, args):
    fontes = config.get("fontes") or {}
    resumo = args.resumo or fontes.get("resumo_caminho") or \
        str(PASTA / "dados" / "resumo.json")
    return {
        "resumo": Path(resumo),
        "saida": Path(args.saida) if args.saida else PASTA / "dados" / "engenheiro.json",
        "historico": Path(args.historico) if args.historico else PASTA / "dados" / "historico.json",
        "eventos": Path(args.eventos) if args.eventos else PASTA / "dados" / "eventos.jsonl",
        "alertas_estado": Path(args.alertas_estado) if getattr(
            args, "alertas_estado", None) else PASTA / "dados" / "alertas_estado.json",
        "status": PASTA / "dados" / "engenheiro_status.json",
        "parar_flag": PASTA / "dados" / "parar.flag",
        "trava": PASTA / "dados" / "engenheiro.lock",
    }


def _escrever_status(caminhos, estado):
    agora = datetime.now(timezone.utc).astimezone()
    iso = agora.isoformat(timespec="seconds")
    dados = {"estado": estado, "pid": os.getpid(), "heartbeat_em": iso,
             "valido_ate": (agora + timedelta(seconds=10)).isoformat(
                 timespec="seconds") if estado == "rodando" else iso}
    if estado == "parado":
        dados["parado_em"] = iso
    try:
        escrever_json_atomico(caminhos["status"], dados)
    except OSError:
        pass


def _dormir_conferindo_flag(segundos, parar_flag):
    """Dorme em fatias de 0,2 s; True se a flag de parada apareceu."""
    limite = time.monotonic() + max(0.0, segundos)
    while time.monotonic() < limite:
        if parar_flag.exists():
            return True
        time.sleep(min(0.2, limite - time.monotonic()))
    return parar_flag.exists()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    grupo = parser.add_mutually_exclusive_group()
    grupo.add_argument("--uma-vez", action="store_true",
                       help="coleta uma vez, gera engenheiro.json e sai")
    grupo.add_argument("--continuo", action="store_true",
                       help="coleta em loop (padrão se nada for informado)")
    parser.add_argument("--intervalo", type=float, default=2.0,
                        help="segundos entre coletas no modo contínuo (padrão 2)")
    parser.add_argument("--config", default=None, help="caminho do config.json")
    parser.add_argument("--resumo", default=None,
                        help="caminho do resumo.json (padrão dados/resumo.json)")
    parser.add_argument("--saida", default=None, help="caminho do engenheiro.json")
    parser.add_argument("--historico", default=None, help="caminho do historico.json")
    parser.add_argument("--eventos", default=None, help="caminho do eventos.jsonl")
    parser.add_argument("--alertas-estado", default=None,
                        help="caminho do alertas_estado.json (cooldown)")
    parser.add_argument("--duracao-max-segundos", type=float,
                        default=DURACAO_MAX_PADRAO_S,
                        help="teto do modo contínuo (padrão 6h = 21600s)")
    args = parser.parse_args(argv)

    config, caminho_config, _ = carregar_config(args.config)
    caminhos = _caminhos(config, args)

    if args.uma_vez:
        resultado = coletar(config, caminhos)
        print(json.dumps({"jogo_acessivel": resultado["jogo_acessivel"],
                          "motivo": resultado["motivo"],
                          "saida": str(caminhos["saida"])},
                         ensure_ascii=False))
        return 0

    # uma cópia só: heartbeat fresco de outra cópia = já está rodando
    try:
        _status = json.loads(caminhos["status"].read_text(encoding="utf-8"))
        _hb = _parse_iso(_status.get("heartbeat_em"))
        if (_status.get("estado") == "rodando" and _hb is not None
                and _status.get("pid") != os.getpid()
                and (datetime.now(timezone.utc).astimezone() - _hb)
                .total_seconds() < 10):
            return 0
    except (OSError, ValueError):
        pass
    inicio = time.monotonic()
    _escrever_status(caminhos, "rodando")
    try:
        while True:
            if caminhos["parar_flag"].exists():
                # NÃO apaga a flag: quem desligou apaga após confirmar
                break
            if time.monotonic() - inicio >= args.duracao_max_segundos:
                break
            try:
                coletar(config, caminhos)
            except Exception as erro:  # nunca quebra o loop por uma coleta
                try:
                    escrever_json_atomico(caminhos["saida"], {
                        "coletado_em": agora_iso(), "jogo_acessivel": False,
                        "motivo": f"erro interno na coleta: {erro}",
                        "erros": [str(erro)]})
                except OSError:
                    pass
            _escrever_status(caminhos, "rodando")
            if _dormir_conferindo_flag(max(args.intervalo, 0.2),
                                       caminhos["parar_flag"]):
                break
    finally:
        _escrever_status(caminhos, "parado")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
