"""Programa da Noelle de acesso ao localhost do Le Mans Ultimate (LMU).

Baseado no SectorFlowOverley, nas duas fontes que ele usa:
  1. cliente REST (src\\telemetry\\lmu_rest_client.py): mesma base
     http://127.0.0.1:6397, mesmos endpoints GET e intervalos de polling,
     com backoff quando o jogo esta fechado ou fora de sessao;
  2. memoria compartilhada (copia local em
     engenheiro-ia\\vendor\\pyLMUSharedMemory, MIT, importada por caminho;
     o noelle-lmu e separado do SectorFlowOverley e nao depende da pasta
     dele): telemetria fina do carro do piloto -- temperatura, pressao
     e desgaste dos pneus, pedais, velocidade, marcha, RPM, combustivel,
     bateria, danos e tempos de volta/setor.

Somente biblioteca padrao do Python (+ a copia local do
pyLMUSharedMemory para a memoria). Somente leitura: nenhum
POST/PUT/DELETE, nenhuma alteracao no jogo. Se a memoria nao estiver
disponivel (Enable Plugins desligado, vendor local ausente etc.),
a coleta segue so com REST e o motivo fica registrado na saida.

Saidas (pasta dados\\ ao lado deste script):
  ultima_coleta.json  JSON bruto de todos os endpoints + telemetria da
                      memoria compartilhada, com horario e erros
  resumo.json         resumo legivel: sessao, pista, fase, tempo restante,
                      numero de carros, standings resumidos, o carro do
                      piloto (posicao, classe, boxes, melhor volta), o
                      clima, os pneus e a secao telemetria (memoria)

Uso:
  python noelle_lmu.py                      coleta pontual e sai
  python noelle_lmu.py --continuo           coleta repetindo (Ctrl+C para)
  python noelle_lmu.py --continuo --intervalo 5
                                            ciclo base de 5 s (endpoints lentos
                                            respeitam o intervalo proprio)

Segundo plano (fluxo do piloto): ele da dois cliques em iniciar.pyw UMA
vez, antes de entrar no jogo; o coletor continuo sobe sem janela nenhuma
(pythonw), grava dados/resumo.json a cada poucos segundos com escrita
atomica e a Noelle le esse arquivo quando ele pede, sem abrir tela e sem
roubar o foco do jogo (que fica sempre em primeiro plano). Para parar,
dois cliques em parar.pyw (cria dados/parar.flag) ou o tempo maximo.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

BASE_URL = "http://127.0.0.1:6397"
PASTA_DADOS = Path(__file__).resolve().parent / "dados"
ARQUIVO_BRUTO = PASTA_DADOS / "ultima_coleta.json"
ARQUIVO_RESUMO = PASTA_DADOS / "resumo.json"
ARQUIVO_STATUS = PASTA_DADOS / "status.json"
ARQUIVO_PARAR = PASTA_DADOS / "parar.flag"
ARQUIVO_TRAVA = PASTA_DADOS / "coletor.lock"

# Mesmos endpoints e intervalos do LMULocalRestClient do SectorFlow.
# (nome, caminho, intervalo_s, timeout_s)
ENDPOINTS = (
    ("game_state", "/rest/sessions/GetGameState", 0.5, 0.45),
    ("navigation_state", "/navigation/state", 1.0, 0.45),
    ("session_info", "/rest/watch/sessionInfo", 1.0, 0.45),
    ("session_settings", "/rest/sessions", 30.0, 0.60),
    ("standings", "/rest/watch/standings", 1.0, 0.60),
    ("vehicle_condition", "/rest/garage/getVehicleCondition", 1.0, 0.45),
    ("strategy_usage", "/rest/strategy/usage", 3.0, 0.60),
    ("pitstop_estimate", "/rest/strategy/pitstop-estimate", 2.0, 0.45),
    ("incidents", "/rest/watch/getIncidentsList/1", 3.0, 0.45),
    ("weather", "/rest/sessions/weather", 10.0, 0.60),
    ("event_sessions", "/rest/sessions/GetSessionsInfoForEvent", 15.0, 0.45),
    ("loading_screen", "/navigation/GetLoadingScreen", 30.0, 0.60),
)


def agora_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def gravar_atomico(caminho: Path, objeto: Any) -> None:
    """Grava JSON sem nunca deixar arquivo pela metade para quem le:
    escreve num temporario na mesma pasta e troca com os.replace."""
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temporario = caminho.with_name(f".{caminho.name}.{os.getpid()}.tmp")
    texto = json.dumps(objeto, ensure_ascii=False, indent=2)
    with open(temporario, "w", encoding="utf-8") as arquivo:
        arquivo.write(texto)
        arquivo.flush()
        os.fsync(arquivo.fileno())
    os.replace(temporario, caminho)


_estado: dict[str, Any] = {
    "iniciado_em": None,
    "coletas": 0,
    "ultimo_erro": None,
}
# Amostras da sessao p/ tendencias (consumo/desgaste por volta).
_historico: list[dict[str, Any]] = []


def gravar_status(rodando: bool, modo: str, motivo: str | None = None) -> None:
    """Heartbeat com validade: a Noelle confere daqui se o coletor esta
    vivo e quao recente e a ultima coleta, sem abrir janela nenhuma.
    Parado grava estado/parado_em na hora (bolinha apaga sem esperar
    o heartbeat vencer)."""
    agora = datetime.now().astimezone()
    iso = agora.isoformat(timespec="seconds")
    dados = {
        "rodando": rodando,
        "estado": "rodando" if rodando else "parado",
        "modo": modo,
        "pid": os.getpid(),
        "iniciado_em": _estado["iniciado_em"],
        "ultima_coleta_em": _estado.get("ultima_coleta_em"),
        "coletas": _estado["coletas"],
        "ultimo_erro": _estado["ultimo_erro"],
        "atualizado_em": iso,
        "heartbeat_em": iso,
        "valido_ate": (agora + timedelta(seconds=15)).isoformat(
            timespec="seconds") if rodando else iso,
        "motivo_parada": motivo,
    }
    if not rodando:
        dados["parado_em"] = iso
    try:
        gravar_atomico(ARQUIVO_STATUS, dados)
    except OSError:
        pass  # status e acessorio; nunca derruba a coleta


def buscar(caminho: str, timeout_s: float) -> dict[str, Any]:
    """GET somente leitura; nunca levanta excecao para o chamador."""
    pedido = urllib.request.Request(
        BASE_URL + caminho,
        headers={"Accept": "application/json", "User-Agent": "NoelleLMU/1.0"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(pedido, timeout=max(0.15, timeout_s)) as resp:
            bruto = resp.read()
            status = resp.status
        dados = json.loads(bruto.decode("utf-8", errors="replace")) if bruto else None
        return {"ok": True, "status": status, "dados": dados}
    except urllib.error.HTTPError as exc:
        return {"ok": False, "status": exc.code, "erro": f"HTTPError: {exc}"}
    except (OSError, TimeoutError, ValueError, urllib.error.URLError) as exc:
        # Jogo fechado / fora de sessao cai aqui (conexao recusada, timeout).
        return {"ok": False, "erro": f"{type(exc).__name__}: {exc}"}


def _num(valor: Any) -> float | None:
    return float(valor) if isinstance(valor, (int, float)) else None


def _tempo_volta(segundos: Any) -> str | None:
    valor = _num(segundos)
    if valor is None or valor <= 0:
        return None
    minutos = int(valor // 60)
    resto = valor - minutos * 60
    return f"{minutos}:{resto:06.3f}" if minutos else f"{resto:.3f}"


def _clima(session_info: dict[str, Any], weather: Any) -> dict[str, Any] | None:
    """Clima da sessao atual: temperaturas ao vivo do sessionInfo +
    previsao do endpoint weather para a sessao (no START)."""
    clima: dict[str, Any] = {}
    ambiente = _num(session_info.get("ambientTemp"))
    pista = _num(session_info.get("trackTemp"))
    if ambiente is not None:
        clima["temperatura_ar_c"] = round(ambiente, 1)
    if pista is not None:
        clima["temperatura_pista_c"] = round(pista, 1)
    sessao = str(session_info.get("session") or "")
    chave = next(
        (k for k in ("PRACTICE", "QUALIFY", "RACE") if sessao.startswith(k)), None
    )
    nos = weather.get(chave) if chave and isinstance(weather, dict) else None
    no = nos.get("START") if isinstance(nos, dict) else None
    if isinstance(no, dict):
        def valor(nome: str) -> Any:
            item = no.get(nome) or {}
            return item.get("stringValue") if isinstance(item, dict) else None
        clima["ceu"] = valor("WNV_SKY")
        clima["chance_chuva"] = valor("WNV_RAIN_CHANCE")
        clima["umidade"] = valor("WNV_HUMIDITY")
        clima["vento_direcao"] = valor("WNV_WINDDIRECTION")
        vento = valor("WNV_WINDSPEED")
        clima["vento"] = vento.strip() if isinstance(vento, str) else vento
    return clima or None


def _pneus(
    vehicle_condition: Any,
    strategy_usage: Any,
    piloto: Any,
    memoria: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Pneus: condicao/desgaste da REST + temperatura/pressao/composto da
    memoria compartilhada, quando ela respondeu."""
    pneus: dict[str, Any] = {"temperatura_pneus_c": None}
    if memoria and memoria.get("ok") and memoria.get("pneus"):
        rodas = memoria["pneus"]
        pneus["temperatura_pneus_c"] = memoria.get(
            "temperatura_pneus_carcaca_c"
        )
        pneus["temperatura_superficie_centro_c"] = [
            (roda.get("temperatura_superficie_c") or {}).get("centro")
            for roda in rodas
        ]
        pneus["pressao_kpa"] = [roda.get("pressao_kpa") for roda in rodas]
        pneus["condicao_restante_fracao"] = [
            roda.get("condicao_restante_fracao") for roda in rodas
        ]
        pneus["composto"] = [roda.get("composto") for roda in rodas]
        pneus["temperatura_freios_c"] = [
            roda.get("temperatura_freio_c") for roda in rodas
        ]
        pneus["nota"] = (
            "temperatura da carcaca (superficie/interna por roda na secao "
            "telemetria), pressao e composto vem da memoria compartilhada; "
            "ordem das rodas: dianteiro esquerdo, dianteiro direito, "
            "traseiro esquerdo, traseiro direito"
        )
    else:
        motivo = (memoria or {}).get("erro") or "memoria nao lida"
        pneus["nota"] = (
            "temperatura/pressao/composto nao vem na API REST e a memoria "
            f"compartilhada nao respondeu nesta coleta ({motivo})"
        )
    if isinstance(vehicle_condition, dict):
        condicao = vehicle_condition.get("tireCondition")
        if isinstance(condicao, list):
            pneus["condicao_percentual"] = [
                round(v * 100, 2) if isinstance(v, (int, float)) else None
                for v in condicao
            ]
    if isinstance(strategy_usage, dict) and piloto in strategy_usage:
        uso = strategy_usage[piloto]
        if isinstance(uso, list) and uso and isinstance(uso[0], dict):
            pneus["uso_strategy_percentual"] = uso[0].get("tyres")
    return pneus


# ---------------------------------------------------------------------------
# Memoria compartilhada (telemetria fina), pela copia local do vendor
# ---------------------------------------------------------------------------
# Importa lmu_data/lmu_mmap da copia local do pyLMUSharedMemory (MIT, ver
# engenheiro-ia/vendor/pyLMUSharedMemory/License.txt; credito ao projeto
# TinyPedal e aos autores da biblioteca) e abre
# MMapControl(LMUConstants.LMU_SHARED_MEMORY_FILE, LMUObjectOut) em copy
# access. O noelle-lmu e separado do SectorFlowOverley: nada aqui importa
# da pasta dele. E dai que vem a temperatura/pressao/desgaste dos pneus,
# pedais, danos, bateria etc., que a API REST nao expoe. Requer
# Settings > Gameplay > Enable Plugins ON no jogo.

PASTA_PROGRAMA = Path(__file__).resolve().parent
# Copia local primeiro; vendor/ ao lado do coletor como alternativa.
# Sem nenhuma das duas, a coleta segue so com REST (fallback gracioso).
_CANDIDATOS_VENDOR_MEMORIA = (
    PASTA_PROGRAMA / "engenheiro-ia" / "vendor" / "pyLMUSharedMemory",
    PASTA_PROGRAMA / "vendor" / "pyLMUSharedMemory",
)
VENDOR_MEMORIA = next(
    (c for c in _CANDIDATOS_VENDOR_MEMORIA if c.is_dir()),
    _CANDIDATOS_VENDOR_MEMORIA[0],
)
NOMES_RODAS = (
    "dianteiro_esquerdo",
    "dianteiro_direito",
    "traseiro_esquerdo",
    "traseiro_direito",
)
COMPOSTOS = {0: "Soft", 1: "Medium", 2: "Hard", 3: "Wet"}

_memoria: Any = None  # MMapControl aberto, reaproveitado no modo continuo


def _f(valor: Any) -> float:
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return 0.0
    return numero if math.isfinite(numero) else 0.0


def _i(valor: Any) -> int:
    # c_char do vendor (ex.: mYellowFlagState) chega como bytes de 1 byte
    # assinado (-1 = invalido); int(b"\x04") falharia e viraria 0.
    if isinstance(valor, (bytes, bytearray)) and len(valor) == 1:
        return int.from_bytes(valor, "little", signed=True)
    try:
        return int(valor)
    except (TypeError, ValueError):
        return 0


def _r(valor: Any, casas: int = 1) -> float:
    return round(_f(valor), casas)


def _kelvin_c(valor: Any) -> float | None:
    """Temperaturas da memoria vem em Kelvin; 0 = sem dado."""
    kelvin = _f(valor)
    return round(kelvin - 273.15, 1) if kelvin > 100.0 else None


def _texto(valor: Any) -> str:
    if isinstance(valor, bytes):
        bruto = valor
    else:
        try:
            bruto = bytes(valor)
        except (TypeError, ValueError):
            return str(valor or "")
    return bruto.split(b"\x00", 1)[0].decode("utf-8", errors="replace").strip()


def _roda(nome: str, wheel: Any) -> dict[str, Any]:
    superficie = list(getattr(wheel, "mTemperature", (0.0, 0.0, 0.0)))
    interna = list(getattr(wheel, "mTireInnerLayerTemperature", (0.0, 0.0, 0.0)))
    # mBrakeTemp chega em Kelvin, apesar do comentario do vendor (prova
    # registrada no lmu_adapter.py do SectorFlow).
    return {
        "roda": nome,
        "temperatura_carcaca_c": _kelvin_c(
            getattr(wheel, "mTireCarcassTemperature", 0.0)
        ),
        "temperatura_superficie_c": {
            "esquerda": _kelvin_c(superficie[0]) if len(superficie) > 0 else None,
            "centro": _kelvin_c(superficie[1]) if len(superficie) > 1 else None,
            "direita": _kelvin_c(superficie[2]) if len(superficie) > 2 else None,
        },
        "temperatura_camada_interna_c": {
            "esquerda": _kelvin_c(interna[0]) if len(interna) > 0 else None,
            "centro": _kelvin_c(interna[1]) if len(interna) > 1 else None,
            "direita": _kelvin_c(interna[2]) if len(interna) > 2 else None,
        },
        "temperatura_otima_c": _r(getattr(wheel, "mOptimalTemp", 0.0)) or None,
        "pressao_kpa": _r(getattr(wheel, "mPressure", 0.0)),
        # mWear e a fracao RESTANTE do pneu (1 = novo), como a REST
        # tireCondition confirma; nao e o desgaste acumulado.
        "condicao_restante_fracao": round(_f(getattr(wheel, "mWear", 0.0)), 4),
        "temperatura_freio_c": _kelvin_c(getattr(wheel, "mBrakeTemp", 0.0)),
        "composto": COMPOSTOS.get(_i(getattr(wheel, "mCompoundType", -1))),
        "composto_indice": _i(getattr(wheel, "mCompoundIndex", 0)),
        "furado": bool(getattr(wheel, "mFlat", False)),
        "solto": bool(getattr(wheel, "mDetached", False)),
        "carga_n": _r(getattr(wheel, "mTireLoad", 0.0), 0),
        "superficie_tipo": _i(getattr(wheel, "mSurfaceType", 0)),
        "terreno": _texto(getattr(wheel, "mTerrainName", b"")) or None,
        # Dinamica da roda p/ detectar travamento/escorregamento:
        # rotacao (rad/s) x raio ~= velocidade de contato; comparar com
        # a velocidade do solo (ground) mostra a roda travando/patinando.
        "rotacao_rad_s": _r(getattr(wheel, "mRotation", 0.0), 3),
        "velocidade_contato_longitudinal_m_s": _r(
            getattr(wheel, "mLongitudinalPatchVel", 0.0), 3),
        "velocidade_solo_longitudinal_m_s": _r(
            getattr(wheel, "mLongitudinalGroundVel", 0.0), 3),
        "velocidade_contato_lateral_m_s": _r(
            getattr(wheel, "mLateralPatchVel", 0.0), 3),
        "velocidade_solo_lateral_m_s": _r(
            getattr(wheel, "mLateralGroundVel", 0.0), 3),
        # mGripFract: fracao aproximada da area de contato deslizando.
        "escorregamento_fracao": round(_f(getattr(wheel, "mGripFract", 0.0)), 4),
        # mBrakePressure: hoje 0.0-1.0 (entrada x balanco), nao kPa.
        "pressao_freio": round(_f(getattr(wheel, "mBrakePressure", 0.0)), 4),
        "raio_cm": _i(getattr(wheel, "mStaticUndeflectedRadius", 0)),
        "raio_m": (round(_i(getattr(wheel, "mStaticUndeflectedRadius", 0)) / 100.0, 4)
                   if _i(getattr(wheel, "mStaticUndeflectedRadius", 0)) > 0
                   else None),
    }


def _tempo_positivo_s(valor: Any) -> float | None:
    """Tempo de volta/setor em segundos; <= 0 na memoria = sem dado."""
    numero = _f(valor)
    return round(numero, 3) if numero > 0 else None


# mGamePhase (vendor): 0 antes da sessao ... 9 pausado (heartbeat).
FASES_SESSAO = {
    0: "garagem",
    1: "reconhecimento",
    2: "grid",
    3: "formacao",
    4: "contagem_largada",
    5: "verde",
    6: "safety_car_fcy",
    7: "sessao_parada",
    8: "sessao_encerrada",
    9: "pausado",
}


def _limites_pista(bruto: Any, info: Any) -> dict[str, Any]:
    """Limites de pista: passos usados do carro x limiares da sessao.

    mTrackLimitsSteps (telemetria do carro) ja vem normalizado em
    passos (pontos x passos por ponto); mTrackLimitsStepsPerPoint e
    mTrackLimitsStepsPerPenalty vem do scoring info. Conta:
    pontos_usados = passos_usados // passos_por_ponto,
    pontos_para_penalidade = passos_por_penalidade // passos_por_ponto.
    Campo ausente na memoria ou limiar 0 (sem penalidade configurada)
    vira None no derivado — nunca um restante chutado.
    """
    def campo(objeto: Any, nome: str) -> int | None:
        return _i(getattr(objeto, nome)) if hasattr(objeto, nome) else None

    passos_usados = campo(bruto, "mTrackLimitsSteps")
    passos_por_ponto = campo(info, "mTrackLimitsStepsPerPoint")
    passos_por_penalidade = campo(info, "mTrackLimitsStepsPerPenalty")
    pontos_usados = (passos_usados // passos_por_ponto
                     if passos_usados is not None and passos_por_ponto
                     else None)
    pontos_para = (passos_por_penalidade // passos_por_ponto
                   if passos_por_penalidade and passos_por_ponto
                   else None)
    return {
        "passos_usados": passos_usados,
        "passos_por_ponto": passos_por_ponto or None,
        "passos_por_penalidade": passos_por_penalidade,
        "pontos_usados": pontos_usados,
        "pontos_para_penalidade": pontos_para or None,
        "pontos_restantes": (max(pontos_para - pontos_usados, 0)
                             if pontos_para and pontos_usados is not None
                             else None),
        "passos_restantes": (max(passos_por_penalidade - passos_usados, 0)
                             if passos_por_penalidade
                             and passos_usados is not None else None),
    }


def _sessao_memoria(info: Any) -> dict[str, Any]:
    """Fase/bandeiras/pit da sessao, direto do ScoringInfo da memoria."""
    fase_codigo = _i(getattr(info, "mGamePhase", 0))
    # mYellowFlagState: -1 invalido, 0 nenhuma, 1 pendente, 2 pits
    # fechados, 3 pit da volta do lider, 4 pits abertos, 5 ultima
    # volta, 6 retomar, 7 corrida parada.
    amarela_codigo = _i(getattr(info, "mYellowFlagState", 0))
    codigos_setor = [_i(v) for v in list(getattr(info, "mSectorFlag", ()))[:3]]
    codigos_setor += [0] * (3 - len(codigos_setor))
    # ATENCAO: o vendor nao garante a ordem de mSectorFlag -- comentario
    # original: "not sure if sector 0 is first or last, so test".
    # Assumimos indice+1 (indice 0 = setor 1) e registramos a ordem como
    # a confirmar em pista; se estiver invertida, so bandeiras_setor
    # muda (os codigos brutos vao em bandeiras_setor_codigos).
    if amarela_codigo == 4:
        pit_aberto: bool | None = True
    elif amarela_codigo == 2:
        pit_aberto = False
    elif fase_codigo == 5 and amarela_codigo <= 0:
        pit_aberto = True  # verde sem amarela geral: pit liberado
    else:
        pit_aberto = None
    return {
        "fase_codigo": fase_codigo,
        "fase": FASES_SESSAO.get(fase_codigo),
        "bandeira_amarela_estado_codigo": amarela_codigo,
        "bandeiras_setor_codigos": codigos_setor,
        "bandeiras_setor": [i + 1 for i, c in enumerate(codigos_setor) if c != 0],
        "bandeiras_setor_ordem": "indice_mais_um_a_confirmar",
        "pit_aberto": pit_aberto,
        "voltas_maximas": _i(getattr(info, "mMaxLaps", 0)),
        "tempo_restante_s": _r(getattr(info, "mSessionTimeRemaining", 0.0)),
    }


def _linha_standings_memoria(linha: Any) -> dict[str, Any]:
    return {
        "nome": _texto(getattr(linha, "mDriverName", b"")) or None,
        # linha do player: é dela que sai o nome capturado do piloto
        "jogador": bool(getattr(linha, "mIsPlayer", False)),
        "classe": _texto(getattr(linha, "mVehicleClass", b"")) or None,
        "posicao": _i(getattr(linha, "mPlace", 0)) or None,
        "voltas": _i(getattr(linha, "mTotalLaps", 0)),
        "nos_boxes": bool(getattr(linha, "mInPits", False)),
        # mPitState: 0 nenhum, 1 pedido, 2 entrando, 3 parado, 4 saindo.
        "pit_estado_codigo": _i(getattr(linha, "mPitState", 0)),
        "melhor_volta_s": _tempo_positivo_s(getattr(linha, "mBestLapTime", 0.0)),
        "ultima_volta_s": _tempo_positivo_s(getattr(linha, "mLastLapTime", 0.0)),
        "gap_lider_s": _r(getattr(linha, "mTimeBehindLeader", 0.0), 3),
        "intervalo_s": _r(getattr(linha, "mTimeBehindNext", 0.0), 3),
        # mSector bruto: 0=setor 3, 1=setor 1, 2=setor 2 (vendor).
        "setor_codigo": _i(getattr(linha, "mSector", 0)),
    }


def _vetor3(valor: Any) -> tuple[float, float, float]:
    return (_f(getattr(valor, "x", 0.0)), _f(getattr(valor, "y", 0.0)),
            _f(getattr(valor, "z", 0.0)))


def _posicoes_relativas(
    dados: Any, info: Any, linha_jogador: Any, slot_jogador: int,
) -> tuple[list[dict[str, Any]], str | None]:
    """Carros a ate 60 m em relacao ao jogador (base do spotter).

    mOri sao as LINHAS da matriz de orientacao; as colunas dao os eixos
    do carro no mundo: esquerda = coluna x ([mOri[0].x, mOri[1].x,
    mOri[2].x]) e frente = -coluna z ([-mOri[0].z, -mOri[1].z,
    -mOri[2].z]). Convencao da saida: lateral_m positivo = DIREITA
    (=-dot(delta, esquerda)), longitudinal_m positivo = a frente
    (=dot(delta, frente)). Orientacao invalida (norma ~0) = lista
    vazia + motivo, nunca um lado chutado.
    """
    if linha_jogador is None:
        return [], "linha de scoring do jogador nao encontrada na memoria"
    pos_jogador = _vetor3(getattr(linha_jogador, "mPos", None))
    ori = list(getattr(linha_jogador, "mOri", ()) or ())
    if len(ori) < 3:
        return [], "mOri do jogador ausente/incompleto na memoria"
    esquerda = (_f(getattr(ori[0], "x", 0.0)), _f(getattr(ori[1], "x", 0.0)),
                _f(getattr(ori[2], "x", 0.0)))
    frente = (-_f(getattr(ori[0], "z", 0.0)), -_f(getattr(ori[1], "z", 0.0)),
              -_f(getattr(ori[2], "z", 0.0)))
    norma_esq = math.sqrt(sum(v * v for v in esquerda))
    norma_fre = math.sqrt(sum(v * v for v in frente))
    if norma_esq < 1e-6 or norma_fre < 1e-6:
        return [], (f"orientacao do jogador invalida na memoria "
                    f"(norma esquerda={norma_esq:.2g}, frente={norma_fre:.2g})")
    relativos: list[dict[str, Any]] = []
    total = max(0, min(_i(getattr(info, "mNumVehicles", 0)), 104))
    for i in range(total):
        linha = dados.scoring.vehScoringInfo[i]
        if linha is linha_jogador or _i(getattr(linha, "mID", -2)) == slot_jogador \
                or bool(getattr(linha, "mIsPlayer", False)):
            continue
        pos = _vetor3(getattr(linha, "mPos", None))
        delta = tuple(pos[k] - pos_jogador[k] for k in range(3))
        distancia = math.sqrt(sum(v * v for v in delta))
        if distancia > 60.0:
            continue
        relativos.append({
            "nome": _texto(getattr(linha, "mDriverName", b"")) or None,
            "classe": _texto(getattr(linha, "mVehicleClass", b"")) or None,
            "posicao": _i(getattr(linha, "mPlace", 0)) or None,
            "lateral_m": round(-sum(delta[k] * esquerda[k] for k in range(3)), 2),
            "longitudinal_m": round(sum(delta[k] * frente[k] for k in range(3)), 2),
            "distancia_m": round(distancia, 2),
            "nos_boxes": bool(getattr(linha, "mInPits", False)),
            "pit_estado_codigo": _i(getattr(linha, "mPitState", 0)),
            "setor_codigo": _i(getattr(linha, "mSector", 0)),
        })
    relativos.sort(key=lambda c: c["distancia_m"])
    return relativos, None


def _abrir_memoria() -> Any:
    """Abre (uma vez) o MMapControl do vendor local, copy access."""
    global _memoria
    if _memoria is not None:
        return _memoria
    if not VENDOR_MEMORIA.is_dir():
        raise FileNotFoundError(f"vendor nao encontrado: {VENDOR_MEMORIA}")
    if str(VENDOR_MEMORIA) not in sys.path:
        sys.path.insert(0, str(VENDOR_MEMORIA))
    # Nao gerar __pycache__ dentro do vendor local.
    sys.dont_write_bytecode = True
    import lmu_data  # noqa: PLC0415  (vendor local, por caminho)
    import lmu_mmap  # noqa: PLC0415

    controle = lmu_mmap.MMapControl(
        lmu_data.LMUConstants.LMU_SHARED_MEMORY_FILE,
        lmu_data.LMUObjectOut,
    )
    controle.create(0)  # 0 = copy access (somente leitura)
    _memoria = controle
    return controle


def fechar_memoria() -> None:
    global _memoria
    if _memoria is not None:
        try:
            _memoria.close()
        except Exception:
            pass
        _memoria = None


def ler_memoria_compartilhada(jogo_acessivel_rest: bool) -> dict[str, Any]:
    """Le a telemetria fina; nunca levanta excecao para o chamador.

    So tenta abrir o mapa quando a REST respondeu: criar o mapa nomeado
    antes do jogo poderia deixar um mapa vazio no lugar do dele. Sem jogo,
    o programa segue so com REST e registra o motivo aqui.
    """
    base = {"fonte": "memoria_compartilhada", "coletado_em": agora_iso()}
    if not jogo_acessivel_rest:
        return {
            **base,
            "ok": False,
            "erro": "REST nao respondeu (jogo fechado/fora de sessao); "
            "memoria compartilhada nao tentada",
        }
    try:
        controle = _abrir_memoria()
        controle.update()
        time.sleep(0.05)
        controle.update()
        dados = controle.data
        versao = _i(dados.generic.gameVersion)
        if versao <= 0:
            return {
                **base,
                "ok": False,
                "erro": "memoria aberta, mas gameVersion=0 (LMU sem dados)",
            }

        info = dados.scoring.scoringInfo
        telemetria = dados.telemetry
        ativos = max(0, min(_i(telemetria.activeVehicles), 104))
        indice_jogador = _i(telemetria.playerVehicleIdx)
        tem_carro = bool(telemetria.playerHasVehicle) and 0 <= indice_jogador < 104

        resultado: dict[str, Any] = {
            **base,
            "ok": True,
            "versao_jogo": versao,
            "pista": _texto(info.mTrackName) or None,
            "piloto": _texto(info.mPlayerName) or None,
            "sessao_codigo": _i(info.mSession),
            "tempo_sessao_s": _r(info.mCurrentET),
            "tempo_restante_s": _r(info.mSessionTimeRemaining),
            "numero_de_carros": _i(info.mNumVehicles),
            "carros_ativos_telemetria": ativos,
            "clima_memoria": {
                "temperatura_ar_c": _r(info.mAmbientTemp),
                "temperatura_pista_c": _r(info.mTrackTemp),
                "chuva_0_a_1": round(_f(info.mRaining), 3),
                "pista_molhada_media_0_a_1": round(_f(info.mAvgPathWetness), 3),
            },
            "jogador_no_carro": tem_carro,
            # Sessao/standings da memoria valem mesmo fora do carro
            # (garagem/grid): fase, bandeiras, pit aberto e a lista de
            # carros com nome/classe/gaps quando a REST falhar.
            "sessao_memoria": _sessao_memoria(info),
            "standings_memoria": sorted(
                (_linha_standings_memoria(dados.scoring.vehScoringInfo[i])
                 for i in range(max(0, min(_i(info.mNumVehicles), 104)))),
                key=lambda c: c["posicao"] or 999,
            ),
        }
        if not tem_carro:
            resultado["posicoes_relativas"] = []
            resultado["posicoes_relativas_motivo"] = (
                "jogador fora do carro (playerHasVehicle falso)")
            resultado["erro"] = "jogador fora do carro (playerHasVehicle falso)"
            return resultado

        bruto = telemetria.telemInfo[indice_jogador]
        slot = _i(getattr(bruto, "mID", -1))
        # Linha de scoring do jogador: pelo slot, com mIsPlayer de reserva.
        linha = None
        for i in range(max(0, min(_i(info.mNumVehicles), 104))):
            candidata = dados.scoring.vehScoringInfo[i]
            if _i(getattr(candidata, "mID", -2)) == slot or bool(
                getattr(candidata, "mIsPlayer", False)
            ):
                linha = candidata
                if _i(getattr(candidata, "mID", -2)) == slot:
                    break

        velocidade = bruto.mLocalVel
        velocidade_kmh = (
            math.sqrt(_f(velocidade.x) ** 2 + _f(velocidade.y) ** 2
                      + _f(velocidade.z) ** 2)
            * 3.6
        )
        rodas = [
            _roda(nome, roda)
            for nome, roda in zip(NOMES_RODAS, list(bruto.mWheels)[:4])
        ]
        resultado["carro"] = {
            "veiculo": _texto(bruto.mVehicleName) or None,
            "modelo": _texto(getattr(bruto, "mVehicleModel", b"")) or None,
            "composto_dianteiro": _texto(bruto.mFrontTireCompoundName) or None,
            "composto_traseiro": _texto(bruto.mRearTireCompoundName) or None,
            "velocidade_kmh": _r(velocidade_kmh),
            "velocidade_m_s": _r(velocidade_kmh / 3.6, 3),
            "marcha": _i(bruto.mGear),
            "rpm": _r(bruto.mEngineRPM, 0),
            "rpm_maximo": _r(bruto.mEngineMaxRPM, 0) or None,
            "pedais": {
                "acelerador": round(_f(bruto.mUnfilteredThrottle), 3),
                "freio": round(_f(bruto.mUnfilteredBrake), 3),
                "embreagem": round(_f(bruto.mUnfilteredClutch), 3),
                "volante": round(_f(bruto.mUnfilteredSteering), 3),
            },
            "combustivel_litros": _r(bruto.mFuel, 2),
            "combustivel_capacidade_litros": _r(bruto.mFuelCapacity, 2) or None,
            "bateria_fracao": round(_f(bruto.mBatteryChargeFraction), 4),
            "bateria_estado_carga_percentual": _r(bruto.mStateOfCharge),
            "energia_virtual_fracao": round(_f(bruto.mVirtualEnergy), 4),
            "volta_atual": _i(bruto.mLapNumber),
            "setor_atual": _i(bruto.mCurrentSector) & 0x7FFFFFFF,
            "delta_melhor_s": round(_f(bruto.mDeltaBest), 3),
            "gap_carro_frente_s": round(_f(bruto.mTimeGapCarAhead), 3),
            "gap_carro_atras_s": round(_f(bruto.mTimeGapCarBehind), 3),
            "danos_carroceria_0_a_2": [
                _i(v) for v in list(getattr(bruto, "mDentSeverity", ()))[:8]
            ],
            "peca_solta": bool(getattr(bruto, "mDetached", False)),
            "superaquecimento": bool(getattr(bruto, "mOverheating", False)),
            "temperatura_agua_motor_c": _r(bruto.mEngineWaterTemp),
            "temperatura_oleo_motor_c": _r(bruto.mEngineOilTemp),
            "balanco_freio_traseiro_fracao": round(_f(bruto.mRearBrakeBias), 3),
            "limitador_velocidade_ativo": bool(
                getattr(bruto, "mSpeedLimiterActive", False)
            ),
            "tc_ativo": bool(getattr(bruto, "mTCActive", False)),
            "abs_ativo": bool(getattr(bruto, "mABSActive", False)),
            "volta_invalidada": bool(getattr(bruto, "mLapInvalidated", False)),
            # Limites de pista: passos do carro + limiares do scoring
            # info, ja com pontos usados/restantes calculados.
            "limites_pista": _limites_pista(bruto, info),
            # Tempos/bandeira/pit vem da linha de scoring (abaixo);
            # None = linha nao encontrada ou memoria sem o dado ainda.
            "ultima_volta_s": None,
            "melhor_volta_s": None,
            "ultimo_setor1_s": None,
            "ultimo_setor2_acumulado_s": None,
            "melhor_setor1_s": None,
            "melhor_setor2_acumulado_s": None,
            "melhor_volta_setor1_s": None,
            "melhor_volta_setor2_acumulado_s": None,
            "setor1_atual_s": None,
            "setor2_atual_acumulado_s": None,
            # mFlag: 0=verde, 6=azul (vendor); mPitState: 0 nenhum,
            # 1 pedido, 2 entrando, 3 parado, 4 saindo.
            "bandeira_jogador_codigo": None,
            "pit_estado_codigo": None,
        }
        if linha is not None:
            resultado["carro"].update(
                {
                    "posicao": _i(linha.mPlace) or None,
                    "classe": _texto(linha.mVehicleClass) or None,
                    "voltas_completadas": _i(linha.mTotalLaps),
                    "melhor_volta": _tempo_volta(linha.mBestLapTime),
                    "ultima_volta": _tempo_volta(linha.mLastLapTime),
                    # Mesmos tempos em segundos (float) p/ calculo;
                    # setor2 e acumulado (setor1+setor2, como no vendor).
                    "ultima_volta_s": _tempo_positivo_s(
                        getattr(linha, "mLastLapTime", 0.0)),
                    "melhor_volta_s": _tempo_positivo_s(
                        getattr(linha, "mBestLapTime", 0.0)),
                    "melhor_setor1_s": _tempo_positivo_s(
                        getattr(linha, "mBestSector1", 0.0)),
                    "melhor_setor2_acumulado_s": _tempo_positivo_s(
                        getattr(linha, "mBestSector2", 0.0)),
                    "ultimo_setor1_s": _tempo_positivo_s(
                        getattr(linha, "mLastSector1", 0.0)),
                    "ultimo_setor2_acumulado_s": _tempo_positivo_s(
                        getattr(linha, "mLastSector2", 0.0)),
                    # Setores DA melhor volta (nao os melhores setores).
                    "melhor_volta_setor1_s": _tempo_positivo_s(
                        getattr(linha, "mBestLapSector1", 0.0)),
                    "melhor_volta_setor2_acumulado_s": _tempo_positivo_s(
                        getattr(linha, "mBestLapSector2", 0.0)),
                    "setor1_atual_s": _tempo_positivo_s(
                        getattr(linha, "mCurSector1", 0.0)),
                    "setor2_atual_acumulado_s": _tempo_positivo_s(
                        getattr(linha, "mCurSector2", 0.0)),
                    "tempo_na_volta_s": _r(linha.mTimeIntoLap, 3),
                    "volta_estimada": _tempo_volta(linha.mEstimatedLapTime),
                    "nos_boxes": bool(linha.mInPits),
                    "paradas_boxes": _i(linha.mNumPitstops),
                    "penalidades": _i(linha.mNumPenalties),
                    "bandeira_jogador_codigo": _i(getattr(linha, "mFlag", 0)),
                    "pit_estado_codigo": _i(getattr(linha, "mPitState", 0)),
                }
            )
        resultado["pneus"] = rodas
        resultado["temperatura_pneus_carcaca_c"] = [
            roda["temperatura_carcaca_c"] for roda in rodas
        ]
        relativos, motivo_relativos = _posicoes_relativas(
            dados, info, linha, slot)
        resultado["posicoes_relativas"] = relativos
        resultado["posicoes_relativas_motivo"] = motivo_relativos
        return resultado
    except Exception as exc:  # memoria indisponivel nao derruba a coleta REST
        fechar_memoria()
        return {**base, "ok": False, "erro": f"{type(exc).__name__}: {exc}"}


def _segundos_tempo_volta(texto: Any) -> float | None:
    if not isinstance(texto, str) or not texto:
        return None
    try:
        partes = texto.split(":")
        if len(partes) == 2:
            return int(partes[0]) * 60 + float(partes[1])
        return float(texto)
    except ValueError:
        return None


def _registrar_amostra(memoria: dict[str, Any] | None) -> None:
    if not memoria or not memoria.get("ok"):
        return
    carro = memoria.get("carro") or {}
    rodas = memoria.get("pneus") or []
    amostra = {
        "t": time.monotonic(),
        "volta": carro.get("volta_atual"),
        "combustivel_l": carro.get("combustivel_litros"),
        "energia_virtual_fracao": carro.get("energia_virtual_fracao"),
        "condicao_pneus": [r.get("condicao_restante_fracao") for r in rodas],
        "volta_estimada_s": _segundos_tempo_volta(carro.get("volta_estimada")),
        "nos_boxes": bool(carro.get("nos_boxes")),
    }
    if _historico and amostra["volta"] is not None:
        ultima = _historico[-1]
        # Sessao nova / volta zerada: recomeca o historico.
        if ultima["volta"] is not None and amostra["volta"] < ultima["volta"]:
            _historico.clear()
    _historico.append(amostra)
    del _historico[:-3600]  # teto de memoria (~2 h a 2 s/amostra)


def _taxa_por_volta(campo: str, indice: int | None = None) -> float | None:
    """Variacao media por volta entre a amostra mais antiga util e a
    atual. So com >= 1 volta de diferenca; None sem base (nada inventado)."""
    if len(_historico) < 2:
        return None
    atual = _historico[-1]
    volta_atual = atual.get("volta")
    if not isinstance(volta_atual, int):
        return None
    for antiga in _historico:
        volta_antiga = antiga.get("volta")
        if not isinstance(volta_antiga, int) or volta_atual - volta_antiga < 1:
            continue
        def valor(amostra: dict[str, Any]) -> float | None:
            bruto = amostra.get(campo)
            if indice is not None:
                bruto = bruto[indice] if isinstance(bruto, list) and len(bruto) > indice else None
            return _num(bruto)
        inicio, fim = valor(antiga), valor(atual)
        if inicio is None or fim is None:
            return None
        return (fim - inicio) / (volta_atual - volta_antiga)
    return None


def _calculos(memoria: dict[str, Any] | None) -> dict[str, Any]:
    """Calculos derivados dos dados reais (base SectorFlow). Estimativas
    sao marcadas como estimativas e so aparecem com historico suficiente."""
    calculos: dict[str, Any] = {}
    if not memoria or not memoria.get("ok"):
        return calculos
    rodas = memoria.get("pneus") or []
    if rodas:
        diferencas, estados, alertas = [], [], []
        for roda in rodas:
            temp, otima = roda.get("temperatura_carcaca_c"), roda.get("temperatura_otima_c")
            if isinstance(temp, (int, float)) and isinstance(otima, (int, float)):
                diferenca = round(temp - otima, 1)
                diferencas.append(diferenca)
                estados.append(
                    "frio" if diferenca < -5 else "quente" if diferenca > 5 else "na_faixa"
                )
            else:
                diferencas.append(None)
                estados.append(None)
            if roda.get("solto"):
                alertas.append(f"{roda.get('roda')}: pneu solto")
            elif roda.get("furado"):
                alertas.append(f"{roda.get('roda')}: pneu furado")
        temps = [r["temperatura_carcaca_c"] for r in rodas
                 if isinstance(r.get("temperatura_carcaca_c"), (int, float))]
        calculos["pneus"] = {
            "diferenca_para_otima_c": diferencas,
            "estado_termico": estados,
            "temperatura_media_c": round(sum(temps) / len(temps), 1) if temps else None,
            "espalhamento_c": round(max(temps) - min(temps), 1) if temps else None,
            "alertas": alertas,
            "nota": "diferenca = carcaca - otima; frio < -5, quente > +5; "
                    "ordem: dianteiro esquerdo, dianteiro direito, "
                    "traseiro esquerdo, traseiro direito",
        }
        desgaste = []
        for i, roda in enumerate(rodas):
            if roda.get("solto") or roda.get("furado"):
                desgaste.append(None)
                continue
            taxa = _taxa_por_volta("condicao_pneus", i)
            condicao = _num(roda.get("condicao_restante_fracao"))
            if taxa is None or taxa >= 0 or condicao is None:
                desgaste.append(None)
            else:
                desgaste.append({
                    "desgaste_por_volta_fracao": round(-taxa, 5),
                    "voltas_ate_50_por_cento_estimadas": (
                        round((condicao - 0.5) / -taxa, 1) if condicao > 0.5 else 0.0
                    ),
                })
        if any(d is not None for d in desgaste):
            calculos["pneus"]["desgaste_estimado"] = desgaste
    carro = memoria.get("carro") or {}
    combustivel = _num(carro.get("combustivel_litros"))
    capacidade = _num(carro.get("combustivel_capacidade_litros"))
    if combustivel is not None:
        info: dict[str, Any] = {"litros": combustivel}
        if capacidade:
            info["fracao_tanque"] = round(combustivel / capacidade, 3)
        taxa = _taxa_por_volta("combustivel_l")
        if taxa is not None and taxa < 0:
            consumo = -taxa
            info["consumo_l_por_volta_estimado"] = round(consumo, 3)
            info["voltas_restantes_estimadas"] = round(combustivel / consumo, 1)
            volta_s = _historico[-1].get("volta_estimada_s") if _historico else None
            if volta_s:
                info["tempo_restante_combustivel_estimado_s"] = round(
                    combustivel / consumo * volta_s
                )
            info["nota"] = "estimativa pelo consumo medio observado nesta sessao"
        calculos["combustivel"] = info
    energia = _num(carro.get("energia_virtual_fracao"))
    if energia is not None:
        info_e: dict[str, Any] = {"fracao": energia}
        taxa_e = _taxa_por_volta("energia_virtual_fracao")
        if taxa_e is not None and taxa_e < 0:
            info_e["consumo_fracao_por_volta_estimado"] = round(-taxa_e, 4)
            info_e["voltas_restantes_estimadas"] = round(energia / -taxa_e, 1)
            info_e["nota"] = "estimativa pelo consumo medio observado nesta sessao"
        calculos["energia_virtual"] = info_e
    return calculos


def montar_resumo(
    resultados: dict[str, dict[str, Any]],
    memoria: dict[str, Any] | None = None,
) -> dict[str, Any]:
    def dados(nome: str) -> Any:
        item = resultados.get(nome) or {}
        return item.get("dados") if item.get("ok") else None

    game_state = dados("game_state") if isinstance(dados("game_state"), dict) else {}
    session_info = dados("session_info") if isinstance(dados("session_info"), dict) else {}
    standings = dados("standings") if isinstance(dados("standings"), list) else []

    carros = []
    carro_piloto = None
    for carro in sorted(
        (c for c in standings if isinstance(c, dict)),
        key=lambda c: c.get("position") or 999,
    ):
        resumido = {
            "posicao": carro.get("position"),
            "piloto": carro.get("driverName"),
            "jogador": bool(carro.get("player")),
            "classe": carro.get("carClass"),
            "carro": carro.get("vehicleName"),
            "equipe": carro.get("fullTeamName"),
            "voltas_completadas": carro.get("lapsCompleted"),
            "melhor_volta": _tempo_volta(carro.get("bestLapTime")),
            "ultima_volta": _tempo_volta(carro.get("lastLapTime")),
            "estado_boxes": carro.get("pitState"),
            "nos_boxes": bool(carro.get("pitting")),
            "paradas_boxes": carro.get("pitstops"),
            "penalidades": carro.get("penalties"),
            "bandeira": carro.get("flag"),
        }
        carros.append(resumido)
        if carro.get("player"):
            carro_piloto = resumido

    restante = _num(session_info.get("timeRemainingInGamePhase"))
    _registrar_amostra(memoria)
    # nome do piloto capturado da sessão, com reservas (nunca inventado)
    nome_piloto = (session_info.get("playerName")
                   or (carro_piloto.get("piloto") if carro_piloto else None)
                   or (memoria.get("piloto")
                       if isinstance(memoria, dict) else None))
    return {
        "coletado_em": agora_iso(),
        "jogo_acessivel": bool(game_state) or bool(session_info),
        "sessao": session_info.get("session"),
        "pista": session_info.get("trackName"),
        "fase": game_state.get("gamePhase") or session_info.get("gamePhase"),
        "tempo_restante_s": round(restante, 1) if restante is not None else None,
        "tempo_restante": (
            f"{int(restante // 60)}min{int(restante % 60):02d}s"
            if restante is not None and restante >= 0
            else None
        ),
        "numero_de_carros": len(carros) or session_info.get("numberOfVehicles"),
        "numero_de_jogadores": session_info.get("numberOfPlayers"),
        "max_jogadores": session_info.get("maxPlayers"),
        "piloto": nome_piloto,
        "no_carro": bool(game_state.get("inControlOfVehicle")),
        "carro_do_piloto": carro_piloto,
        "clima": _clima(session_info, dados("weather")),
        "pneus": _pneus(
            dados("vehicle_condition"),
            dados("strategy_usage"),
            nome_piloto,
            memoria,
        ),
        "telemetria": memoria,
        "calculos": _calculos(memoria),
        "standings": carros,
        "endpoints_ok": [n for n, r in resultados.items() if r.get("ok")],
        "endpoints_erro": {
            n: r.get("erro") for n, r in resultados.items() if not r.get("ok")
        },
    }


def gravar(
    resultados: dict[str, dict[str, Any]],
    usar_memoria: bool = True,
) -> dict[str, Any]:
    PASTA_DADOS.mkdir(parents=True, exist_ok=True)
    rest_ok = any(r.get("ok") for r in resultados.values())
    memoria = (
        ler_memoria_compartilhada(rest_ok)
        if usar_memoria
        else {
            "fonte": "memoria_compartilhada",
            "coletado_em": agora_iso(),
            "ok": False,
            "erro": "desligada por --sem-memoria",
        }
    )
    bruto = {
        "coletado_em": agora_iso(),
        "base": BASE_URL,
        "endpoints": resultados,
        "memoria_compartilhada": memoria,
    }
    gravar_atomico(ARQUIVO_BRUTO, bruto)
    resumo = montar_resumo(resultados, memoria)
    gravar_atomico(ARQUIVO_RESUMO, resumo)
    _estado["coletas"] += 1
    _estado["ultima_coleta_em"] = resumo["coletado_em"]
    erros = resumo.get("endpoints_erro") or {}
    _estado["ultimo_erro"] = (
        next(iter(erros.values())) if erros and not resumo["jogo_acessivel"] else None
    )
    return resumo


def mostrar(resumo: dict[str, Any]) -> None:
    if sys.stdout is None:  # pythonw sem console: nada a mostrar
        return
    print(f"[{resumo['coletado_em']}] ", end="")
    if not resumo["jogo_acessivel"]:
        print("LMU nao acessivel em", BASE_URL, "(jogo fechado ou fora de sessao?)")
        for nome, erro in resumo["endpoints_erro"].items():
            print(" ", nome, "ERRO:", erro)
        return
    print(
        f"{resumo['sessao']} em {resumo['pista']} | fase {resumo['fase']} | "
        f"restam {resumo['tempo_restante']} | carros: {resumo['numero_de_carros']}"
    )
    carro = resumo["carro_do_piloto"]
    if carro:
        print(
            f"  piloto: P{carro['posicao']} {carro['classe']} {carro['carro']} | "
            f"boxes: {carro['estado_boxes']} | melhor volta: {carro['melhor_volta']}"
        )
    clima = resumo.get("clima") or {}
    if clima:
        print(
            f"  Clima: ar {clima.get('temperatura_ar_c')}C | "
            f"pista {clima.get('temperatura_pista_c')}C | {clima.get('ceu')} | "
            f"chuva {clima.get('chance_chuva')} | umidade {clima.get('umidade')} | "
            f"vento {clima.get('vento')} {clima.get('vento_direcao')}"
        )
    pneus = resumo.get("pneus") or {}
    if pneus.get("condicao_percentual"):
        print(f"  Pneus (condicao %): {pneus['condicao_percentual']}")
    if pneus.get("temperatura_pneus_c"):
        print(
            f"  Pneus (carcaca C): {pneus['temperatura_pneus_c']} | "
            f"pressao kPa: {pneus.get('pressao_kpa')} | "
            f"composto: {pneus.get('composto')}"
        )
    telemetria = resumo.get("telemetria") or {}
    carro_tel = telemetria.get("carro") or {}
    if telemetria.get("ok") and carro_tel:
        print(
            f"  Telemetria: {carro_tel.get('velocidade_kmh')} km/h | "
            f"marcha {carro_tel.get('marcha')} | {carro_tel.get('rpm')} rpm | "
            f"combustivel {carro_tel.get('combustivel_litros')} L | "
            f"bateria {carro_tel.get('bateria_estado_carga_percentual')}%"
        )
    elif telemetria.get("erro"):
        print(f"  Telemetria (memoria): {telemetria['erro']}")
    print("  Resumo:", ARQUIVO_RESUMO)
    print("  Bruto :", ARQUIVO_BRUTO)


def coleta_pontual(usar_memoria: bool = True) -> dict[str, Any]:
    resultados = {
        nome: buscar(caminho, timeout) for nome, caminho, _i, timeout in ENDPOINTS
    }
    resumo = gravar(resultados, usar_memoria)
    mostrar(resumo)
    return resumo


def _ja_rodando() -> bool:
    """Outro coletor vivo? Heartbeat recente em status.json. Evita dois
    coletores brigando pelos mesmos arquivos se iniciar.pyw for clicado
    duas vezes. Heartbeat velho = processo morto, pode assumir."""
    try:
        status = json.loads(ARQUIVO_STATUS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not status.get("rodando") or status.get("pid") == os.getpid():
        return False
    try:
        atualizado = datetime.fromisoformat(status["atualizado_em"])
    except (KeyError, TypeError, ValueError):
        return False
    idade = (datetime.now().astimezone() - atualizado).total_seconds()
    return idade < 15


def coleta_continua(
    intervalo_base: float,
    usar_memoria: bool = True,
    duracao_maxima_s: float = 0,
    silencioso: bool = False,
) -> None:
    """Polling como o do SectorFlow: cada endpoint no seu intervalo,
    com backoff exponencial (ate 30 s) quando falha. Roda em segundo
    plano sem janela (via iniciar.pyw/pythonw), grava resumo/status a
    cada ciclo e para limpo por dados/parar.flag, Ctrl+C ou tempo
    maximo (0 = sem limite)."""
    resultados: dict[str, dict[str, Any]] = {}
    proxima: dict[str, float] = {nome: 0.0 for nome, *_ in ENDPOINTS}
    falhas: dict[str, int] = {}
    if _ja_rodando():
        return  # ja ha um coletor em segundo plano; nao duplicar
    # trava de instancia (mesma de engenheiro/ligacao, em tudo.py):
    # duas copias subindo juntas nao passam as duas
    _tudo = None
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent
                               / "engenheiro-ia"))
        import tudo as _tudo
        if not _tudo.adquirir_trava(ARQUIVO_TRAVA, ARQUIVO_STATUS,
                                    limite_s=15):
            return
    except Exception:
        _tudo = None
    _estado["iniciado_em"] = agora_iso()
    inicio = time.monotonic()
    motivo = "tempo maximo atingido"
    if not silencioso and sys.stdout is not None:
        print("Modo continuo (Ctrl+C ou dados/parar.flag para parar). "
              "Ciclo base:", intervalo_base, "s")
    gravar_status(True, "continuo")
    try:
        while True:
            if ARQUIVO_PARAR.exists():
                motivo = "parar.flag"
                break
            if duracao_maxima_s and time.monotonic() - inicio >= duracao_maxima_s:
                break
            agora = time.monotonic()
            mudou = False
            for nome, caminho, intervalo, timeout in ENDPOINTS:
                if ARQUIVO_PARAR.exists():
                    break  # flag conferida entre endpoints (ciclo curto)
                if agora < proxima[nome]:
                    continue
                resultado = buscar(caminho, timeout)
                resultados[nome] = resultado
                mudou = True
                if resultado["ok"]:
                    falhas.pop(nome, None)
                    proxima[nome] = agora + max(intervalo, intervalo_base)
                else:
                    falhas[nome] = falhas.get(nome, 0) + 1
                    espera = min(
                        30.0, max(intervalo, 2.0) * (2 ** min(falhas[nome] - 1, 4))
                    )
                    proxima[nome] = agora + espera
            if ARQUIVO_PARAR.exists():
                motivo = "parar.flag"
                break
            if mudou:
                resumo = gravar(resultados, usar_memoria)
                gravar_status(True, "continuo")
                if not silencioso:
                    mostrar(resumo)
            # dorme em fatias curtas conferindo a flag
            limite_sono = time.monotonic() + 0.25
            while time.monotonic() < limite_sono \
                    and not ARQUIVO_PARAR.exists():
                time.sleep(min(0.05, limite_sono - time.monotonic()))
    except KeyboardInterrupt:
        motivo = "Ctrl+C"
        if sys.stdout is not None:
            print("\nParado pelo usuario.")
    finally:
        gravar_status(False, "continuo", motivo)
        # NAO apaga a parar.flag: quem desligou apaga depois de
        # confirmar (copia duplicada precisa ver a mesma flag)
        if _tudo is not None:
            try:
                _tudo.liberar_trava(ARQUIVO_TRAVA)
            except Exception:
                pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Acesso da Noelle ao LMU local")
    parser.add_argument(
        "--continuo", action="store_true", help="coleta repetindo ate Ctrl+C"
    )
    parser.add_argument(
        "--intervalo",
        type=float,
        default=1.0,
        help="ciclo base em segundos no modo continuo (padrao: 1)",
    )
    parser.add_argument(
        "--duracao-maxima",
        type=float,
        default=0,
        help="segundos ate parar sozinho no modo continuo (0 = sem limite)",
    )
    parser.add_argument(
        "--silencioso",
        action="store_true",
        help="nao imprimir nada (segundo plano via pythonw)",
    )
    parser.add_argument(
        "--sem-memoria",
        action="store_true",
        help="nao ler a memoria compartilhada (so REST)",
    )
    args = parser.parse_args()
    try:
        if args.continuo:
            coleta_continua(
                max(0.25, args.intervalo),
                not args.sem_memoria,
                max(0.0, args.duracao_maxima),
                args.silencioso,
            )
        else:
            _estado["iniciado_em"] = agora_iso()
            coleta_pontual(not args.sem_memoria)
            gravar_status(False, "pontual", "coleta pontual concluida")
    finally:
        fechar_memoria()


if __name__ == "__main__":
    main()
