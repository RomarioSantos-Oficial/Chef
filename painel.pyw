"""PitWall LMU — painel visual do engenheiro de corrida com IA.

Janela que o usuário abre clicando em ../iniciar.pyw (que liga tudo e
abre o painel) ou com dois cliques neste arquivo, de preferência ANTES
da sessão e no segundo monitor. Nunca fica por cima do jogo (sem
"sempre no topo") e fechar o painel NÃO desliga coletor, engenheiro
nem ligação — eles rodam em segundo plano e só param pelos botões
Desligar ou pelo ../parar.pyw. Não clique em iniciar durante a
corrida: o painel abriria na frente do jogo (dá para desligar a
abertura automática em Configurações).

Só biblioteca padrão (tkinter). A lógica de leitura/status fica em
funções puras testáveis sem display (ver teste_engenheiro.py); o
tkinter só é importado quando a janela é criada.

O painel lê engenheiro.json (desta pasta) e ../dados/resumo.json +
status. Os botões Ligar/Desligar chamam tudo.py direto (mesmo caminho
do ../iniciar.pyw e do ../parar.pyw): ligar só a parte pedida, sem
duplicar; desligar cria a flag, ESPERA a confirmação de cada parte
(status parado ou PID morto, encerrando pelo PID registrado quem
ignorar a flag) e só então mostra o resultado — a bolinha apaga com
prova, não com promessa. Antes o painel disparava três scripts em
paralelo, "Ligar coletor" ligava tudo e ninguém confirmava nada.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

PASTA = Path(__file__).resolve().parent
NOME_PRODUTO = "PitWall LMU"
SUBTITULO = "Engenheiro de corrida com IA para Le Mans Ultimate"
INTERVALO_ATUALIZACAO_MS = 1000

# Tema visual de overlay de transmissão: azul-marinho/preto com ciano,
# cartões escuros com borda e faixa de destaque, números grandes.
# (Inspiração visual genérica de overlay; código e valores próprios.)
CORES = {
    "fundo": "#050b14",          # quase preto azulado
    "fundo2": "#081222",         # faixa do cabeçalho / abas
    "cartao": "#0d1a2e",         # azul-marinho escuro
    "cartao2": "#0a1526",        # interior das áreas de texto
    "cartao_borda": "#1e3a5c",
    "texto": "#f2f7fc",
    "texto_fraco": "#93aec9",
    "destaque": "#00c2ff",       # ciano de overlay
    "destaque_fraco": "#0e4d6e",
    "verde": "#2ee6a8",
    "vermelho": "#ff5e6b",
    "ambar": "#ffd21f",
    "botao": "#12263f",
    "botao_ativo": "#1a3657",
    "botao_texto": "#eaf4ff",
    "entrada": "#0a1828",
}


# --------------------------------------------------------------------------
# Caminhos e leitura (lógica pura, testável sem display)
# --------------------------------------------------------------------------

def caminhos_painel(base=None):
    """Caminhos que o painel lê/usa, a partir da pasta engenheiro-ia."""
    pasta = Path(base) if base else PASTA
    raiz = pasta.parent  # pasta noelle-lmu (nome mantido por compatibilidade)
    return {
        "pasta": pasta,
        "raiz": raiz,
        "engenheiro_json": pasta / "engenheiro.json",
        "resumo_json": raiz / "dados" / "resumo.json",
        "status_coletor": raiz / "dados" / "status.json",
        "status_engenheiro": pasta / "engenheiro_status.json",
        "eventos": pasta / "eventos.jsonl",
        "config": pasta / "config.json",
        "config_exemplo": pasta / "config_exemplo.json",
        "iniciar_coletor": raiz / "iniciar.pyw",
        "parar_coletor": raiz / "parar.pyw",
        "iniciar_engenheiro": pasta / "iniciar_engenheiro.pyw",
        "parar_engenheiro": pasta / "parar_engenheiro.pyw",
        "iniciar_ligacao": pasta / "iniciar_ligacao.pyw",
        "parar_ligacao": pasta / "parar_ligacao.pyw",
        "status_ligacao": pasta / "ligacao_status.json",
        "status_tudo": pasta / "status_tudo.txt",
        "status_painel": pasta / "painel_status.json",
    }


def ler_json_seguro(caminho):
    """JSON do arquivo ou None (ausente/ilegível nunca quebra o painel)."""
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


def idade_s(texto_iso, agora=None):
    """Idade em segundos de um horário ISO, ou None se não der para saber."""
    momento = _parse_iso(texto_iso)
    if momento is None:
        return None
    agora = agora or datetime.now(timezone.utc)
    if agora.tzinfo is None:
        agora = agora.replace(tzinfo=timezone.utc)
    return (agora - momento).total_seconds()


def _status(ok, detalhe):
    return {"ok": bool(ok), "cor": "verde" if ok else "vermelha",
            "rotulo": "ligado" if ok else "desligado", "detalhe": detalhe}


def avaliar_status(engenheiro=None, resumo=None, status_coletor=None,
                   status_engenheiro=None, status_ligacao=None, agora=None):
    """Bolinhas de status: jogo, coletor principal e engenheiro.

    Verde só com prova fresca (heartbeat/idade), nunca com arquivo
    velho fingindo que algo roda.
    """
    engenheiro = engenheiro or {}
    resumo = resumo or {}
    status_coletor = status_coletor or {}
    status_engenheiro = status_engenheiro or {}

    idade_resumo = idade_s(resumo.get("coletado_em"), agora)
    idade_engenheiro = idade_s(engenheiro.get("coletado_em"), agora)

    def vivo(status, campo, limite):
        if not status or status.get("estado") in (
                "parado", "desabilitada", "fechado") \
                or status.get("rodando") is False:
            return False  # parado gravado apaga a bolinha na hora
        idade = idade_s(status.get(campo), agora)
        if idade is None or idade < -5 or idade >= limite:
            return False
        valido_ate = _parse_iso(status.get("valido_ate"))
        if valido_ate is not None and agora is not None:
            referencia = agora if agora.tzinfo else \
                agora.replace(tzinfo=timezone.utc)
            if referencia > valido_ate:
                return False
        return True

    def detalhe_parado(status, padrao):
        parado_em = str(status.get("parado_em") or "")
        if parado_em[11:19]:
            return f"desligado às {parado_em[11:19]}"
        return padrao

    heartbeat_coletor = idade_s(status_coletor.get("atualizado_em"), agora)
    coletor_ok = bool(status_coletor.get("rodando")) and \
        vivo(status_coletor, "atualizado_em", 15)
    if not status_coletor and idade_resumo is not None \
            and idade_resumo < 15:
        coletor_ok = True  # sem status, resumo fresco prova o coletor
    # status parado NÃO é ressuscitado por resumo fresco (era o que
    # mantinha a bolinha verde por 15 s depois de desligar)
    detalhe_coletor = ("gravando resumo.json" if coletor_ok else
                       detalhe_parado(status_coletor,
                                      "sem heartbeat fresco"))

    engenheiro_ok = status_engenheiro.get("estado") == "rodando" and \
        vivo(status_engenheiro, "heartbeat_em", 10)
    detalhe_eng = ("gerando engenheiro.json" if engenheiro_ok else
                   detalhe_parado(status_engenheiro,
                                  "sem heartbeat fresco"))

    status_ligacao = status_ligacao or {}
    ligacao_ok = status_ligacao.get("estado") == "rodando" and \
        vivo(status_ligacao, "heartbeat_em", 10)
    if ligacao_ok:
        detalhe_lig = f"modo {status_ligacao.get('modo_ia') or 'ponte'}"
        if status_ligacao.get("modelo_ia"):
            detalhe_lig += f" · modelo {status_ligacao['modelo_ia']}"
        voz_status = status_ligacao.get("voz_alertas")
        if voz_status in ("noelle", "masculina", "externo"):
            detalhe_lig += " · voz " + {
                "noelle": "Noelle", "masculina": "masculina",
                "externo": "banco externo"}[voz_status]
        elif status_ligacao.get("voz_alertas_aviso"):
            # banco escolhido faltando: fallback p/ local declarado
            detalhe_lig += " · voz do PC (banco escolhido ausente)"
        if status_ligacao.get("microfone_aberto"):
            detalhe_lig += " · MICROFONE ABERTO"
    else:
        detalhe_lig = detalhe_parado(status_ligacao,
                                     "sem heartbeat fresco")

    # jogo só está "ligado" com coleta viva: resumo velho de antes de
    # desligar não mantém a bolinha verde
    coleta_viva = coletor_ok or engenheiro_ok
    jogo_ok = coleta_viva and bool(
        resumo.get("jogo_acessivel") or engenheiro.get("jogo_acessivel"))
    if jogo_ok and idade_resumo is not None and idade_resumo > 15:
        jogo_ok = False
    if jogo_ok:
        detalhe_jogo = "sessão acessível"
        if engenheiro.get("pista"):
            detalhe_jogo = str(engenheiro["pista"])
    elif not coleta_viva:
        detalhe_jogo = "sem coleta (desligado)"
    else:
        detalhe_jogo = (engenheiro.get("motivo") or resumo.get("motivo")
                        or "jogo fechado ou sem sessão")

    return {
        "jogo": _status(jogo_ok, detalhe_jogo),
        "coletor": _status(coletor_ok, detalhe_coletor),
        "engenheiro": _status(engenheiro_ok, detalhe_eng),
        "ligacao": _status(ligacao_ok, detalhe_lig),
        "idade_resumo_s": idade_resumo,
        "idade_engenheiro_s": idade_engenheiro,
    }


def _fmt(valor, casas=1, sufixo=""):
    if valor is None:
        return "—"
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return str(valor)
    texto = f"{numero:.{casas}f}".replace(".", ",")
    return texto + sufixo


def formatar_resumo(engenheiro=None):
    """Textos prontos para os cartões do painel (null vira '—')."""
    dados = engenheiro or {}
    piloto = dados.get("piloto") or {}
    gap_frente = dados.get("gap_frente") or {}
    gap_tras = dados.get("gap_tras") or {}
    combustivel = dados.get("combustivel") or {}
    energia = dados.get("energia_virtual") or {}
    marcado = dados.get("jogador_marcado") or {}
    estado = dados.get("estado_carro") or {}
    proxima = dados.get("proxima_fala") or {}

    posicao = piloto.get("posicao")
    linhas_estado = []
    dano = estado.get("dano") or {}
    if dano.get("disponivel"):
        linhas_estado.append(f"Dano máximo: {_fmt(dano.get('maximo_pct'), 0, '%')}")
    else:
        linhas_estado.append("Dano: não disponível")
    pneus = (estado.get("pneus") or {}).get("por_roda") or {}
    if pneus:
        for roda, info in pneus.items():
            linhas_estado.append(
                f"Pneu {roda.replace('_', ' ')}: "
                f"{_fmt(info.get('temperatura_c'), 0, '°C')}, "
                f"desgaste {_fmt(info.get('desgaste_pct'), 0, '%')}")
    else:
        linhas_estado.append("Pneus: não disponível")
    freios = estado.get("freios") or {}
    linhas_estado.append(
        f"Freios (máx): {_fmt(freios.get('temperatura_max_c'), 0, '°C')}"
        if freios.get("disponivel") else "Freios: não disponível")
    motor = estado.get("motor") or {}
    linhas_estado.append(
        f"Motor: água {_fmt(motor.get('temperatura_agua_c'), 0, '°C')}, "
        f"óleo {_fmt(motor.get('temperatura_oleo_c'), 0, '°C')}"
        if motor.get("disponivel") else "Motor: não disponível")
    bateria = estado.get("bateria") or {}
    if bateria.get("disponivel"):
        linhas_estado.append(f"Bateria: {_fmt(bateria.get('carga_pct'), 0, '%')}")

    alertas = []
    for alerta in dados.get("alertas_ativos") or []:
        prioridade = str(alerta.get("prioridade") or alerta.get("severidade") or "")
        frase = alerta.get("frase") or alerta.get("mensagem") or alerta.get("id")
        alertas.append(f"[{prioridade}] {frase}" if prioridade else str(frase))

    eventos = []
    for evento in reversed(dados.get("ultimos_eventos") or []):
        horario = str(evento.get("horario") or "")[11:19]
        eventos.append(f"{horario}  {evento.get('tipo')}: {evento.get('detalhe')}")

    gap_marcado = marcado.get("gap_s")
    if gap_marcado is None:
        texto_marcado = marcado.get("nome") or "—"
    else:
        lado = "à frente" if gap_marcado > 0 else "atrás"
        texto_marcado = (f"{marcado.get('nome') or 'marcado'}: "
                         f"{_fmt(abs(gap_marcado), 1, 's')} {lado}")

    # nome do piloto: apelido (Configurações) > nome capturado do
    # player no jogo; sem nenhum, "—" (nunca inventado)
    nome_piloto = piloto.get("nome_exibicao") or piloto.get("nome")
    origem_piloto = piloto.get("origem")
    rotulo_origem = {"apelido": "apelido (Configurações)",
                     "jogo": "nome capturado do jogo",
                     "config": "nome do config (legado)"}.get(origem_piloto)
    texto_piloto = (f"Piloto: {nome_piloto}"
                    + (f"\n({rotulo_origem})" if rotulo_origem else "")
                    if nome_piloto else "Piloto: — (sem nome capturado)")

    return {
        "piloto_nome": texto_piloto,
        "posicao": f"P{posicao}" if posicao else "—",
        "volta": f"Volta {piloto['volta']}" if piloto.get("volta") else "—",
        "gap_frente": (f"{_fmt(gap_frente.get('gap_s'), 1, 's')}"
                       + (f"  ({gap_frente['carro']})" if gap_frente.get("carro") else "")),
        "gap_tras": (f"{_fmt(gap_tras.get('gap_s'), 1, 's')}"
                     + (f"  ({gap_tras['carro']})" if gap_tras.get("carro") else "")),
        "combustivel": (f"{_fmt(combustivel.get('litros'), 1, ' L')} · "
                        f"{_fmt(combustivel.get('voltas_restantes'), 1)} voltas"),
        "energia": (f"{_fmt(energia.get('pct'), 0, '%')} · "
                    f"{_fmt(energia.get('voltas_restantes'), 1)} voltas"),
        "marcado": texto_marcado,
        "proxima_fala": proxima.get("frase") or "— (nada para falar agora)",
        "estado_carro": linhas_estado,
        "alertas": alertas or ["Nenhum alerta ativo."],
        "eventos": eventos or ["Nenhum evento registrado."],
        "motivo": dados.get("motivo"),
    }


def salvar_marcado(caminhos, nome, numero=None):
    """Grava o jogador marcado no config.json (cria a partir do exemplo).

    Preserva o resto do config. Devolve o dicionário gravado.
    """
    config = ler_json_seguro(caminhos["config"]) or \
        ler_json_seguro(caminhos["config_exemplo"]) or {}
    numero_int = None
    if numero not in (None, ""):
        try:
            numero_int = int(str(numero).strip().lstrip("#"))
        except ValueError:
            numero_int = None
    config["jogador_marcado"] = {"nome": (nome or "").strip() or None,
                                 "numero": numero_int}
    caminho = Path(caminhos["config"])
    temporario = caminho.with_suffix(".json.tmp")
    temporario.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n",
                          encoding="utf-8")
    os.replace(temporario, caminho)
    return config


def _mesclar_config(atual, alteracoes):
    resultado = dict(atual or {})
    for chave, valor in (alteracoes or {}).items():
        if isinstance(valor, dict) and isinstance(resultado.get(chave), dict):
            resultado[chave] = _mesclar_config(resultado[chave], valor)
        else:
            resultado[chave] = valor
    return resultado


# Grupos de alerta falados, na ordem de exibição, com rótulo amigável.
# TODOS aparecem sempre nas Configurações, mesmo se o config.json do
# piloto for antigo e não tiver os grupos novos (pneus, sessao...):
# grupo ausente no config vale ligado (padrão), e salvar grava todos.
GRUPOS_ALERTA_ROTULOS = {
    "spotter": "Carro ao lado (spotter)",
    "bandeiras": "Bandeiras",
    "pit": "Boxes (pit)",
    "combustivel_energia": "Combustível e energia",
    "danos_condicao": "Danos e condição",
    "pneus": "Pneus",
    "tempos_ritmo": "Tempos e ritmo",
    "gap_posicao": "Gap e posição",
    "penalidades": "Penalidades",
    "clima": "Clima",
    "marcado": "Jogador marcado",
    "multiclasse": "Multiclasse",
    "sessao": "Sessão (formação/largada)",
    "limites_pista": "Limites de pista",
}


def grupos_alerta_configurados(grupos_cfg=None):
    """Grupos p/ exibir/salvar: padrões mesclados com o config do piloto.

    Grupo conhecido ausente no config (config antigo) entra ligado;
    valor do piloto é respeitado; grupo desconhecido que já estiver
    no config é preservado no fim, para salvar não apagar nada.
    """
    grupos_cfg = grupos_cfg if isinstance(grupos_cfg, dict) else {}
    grupos = {grupo: bool(grupos_cfg.get(grupo, True))
              for grupo in GRUPOS_ALERTA_ROTULOS}
    for grupo, valor in grupos_cfg.items():
        if grupo not in grupos and not str(grupo).startswith("_"):
            grupos[grupo] = bool(valor)
    return grupos


# Voz dos alertas no painel: rótulo amigável <-> voz.alertas_voz.
# Trocar troca o banco gravado inteiro (noelle=audios/noelle/,
# masculina=audios/masculina/, local=voz do PC), sem misturar.
VOZES_ALERTAS_PAINEL = {
    "noelle": "Noelle (feminina) — audios/noelle",
    "masculina": "Masculina — audios/masculina",
    "local": "Voz do PC (local)",
}


def rotulo_voz_alertas(valor):
    """voz.alertas_voz -> rótulo do combo (desconhecido = local)."""
    texto = str(valor or "").strip().lower()
    if texto in ("feminina", "fem"):
        texto = "noelle"
    elif texto in ("masculino", "masc"):
        texto = "masculina"
    elif texto in ("pc", "sapi", "windows", ""):
        texto = "local" if texto else "noelle"
    return VOZES_ALERTAS_PAINEL.get(texto, VOZES_ALERTAS_PAINEL["local"])


def valor_voz_alertas(rotulo):
    """Rótulo do combo -> voz.alertas_voz (noelle|masculina|local)."""
    for valor, texto in VOZES_ALERTAS_PAINEL.items():
        if rotulo == texto:
            return valor
    texto = str(rotulo or "").strip().lower()
    return texto if texto in VOZES_ALERTAS_PAINEL else "local"


def salvar_configuracoes(caminhos, alteracoes):
    """Grava a aba Configurações no config.json preservando o resto."""
    config = ler_json_seguro(caminhos["config"]) or \
        ler_json_seguro(caminhos["config_exemplo"]) or {}
    novo = _mesclar_config(config, alteracoes)
    caminho = Path(caminhos["config"])
    temporario = caminho.with_suffix(".json.tmp")
    temporario.write_text(json.dumps(novo, ensure_ascii=False, indent=2) + "\n",
                          encoding="utf-8")
    os.replace(temporario, caminho)
    return novo


# Ações dos botões: tudo.py é o caminho único (o mesmo do iniciar.pyw/
# parar.pyw da pasta acima). Ligar parte liga SÓ aquela parte; desligar
# espera a confirmação de cada parte antes de responder.
ACOES = {
    "ligar_tudo": ("ligar", ("coletor", "engenheiro", "ligacao")),
    "desligar_tudo": ("desligar", ("ligacao", "engenheiro", "coletor")),
    "ligar_ligacao": ("ligar", ("ligacao",)),
    "desligar_ligacao": ("desligar", ("ligacao",)),
    "ligar_coletor": ("ligar", ("coletor",)),
    "desligar_coletor": ("desligar", ("coletor",)),
    "ligar_engenheiro": ("ligar", ("engenheiro",)),
    "desligar_engenheiro": ("desligar", ("engenheiro",)),
}

_ROTULOS_ACAO = {"coletor": "Coletor", "engenheiro": "Engenheiro",
                 "ligacao": "Ligação", "painel": "Painel"}
_RESULTADOS_ACAO = {
    "ligado": "ligado", "ja_rodando": "já estava ligado",
    "desligado": "desligado ✓", "ja_desligado": "já estava desligado",
    "forcado": "desligado à força ✓", "falha": "NÃO confirmou ✗",
}


def _modulo_tudo(caminhos):
    pasta = str(caminhos["pasta"])
    if pasta not in sys.path:
        sys.path.insert(0, pasta)
    import tudo
    return tudo


def executar_acao(acao, caminhos, executor=None, **opcoes):
    """Executa a ação do botão via tudo.py e devolve {parte: resultado}.

    Desligar pode levar alguns segundos (espera a confirmação): quem
    chama na janela roda isto numa thread. ``executor`` é injetável
    para teste (comandos de ligar); ``opcoes`` vão para o desligar
    (espera/pid falsos em teste).
    """
    if acao not in ACOES:
        raise ValueError(f"ação desconhecida: {acao}")
    tudo = _modulo_tudo(caminhos)
    base = caminhos["pasta"]
    if acao == "ligar_tudo":
        return tudo.ligar_tudo(base=base, executor=executor,
                               origem="painel: Ligar tudo", **opcoes)
    if acao == "desligar_tudo":
        return tudo.desligar_tudo(base=base,
                                  origem="painel: Desligar tudo", **opcoes)
    tipo, partes = ACOES[acao]
    if tipo == "ligar":
        return tudo.ligar_partes(list(partes), base=base,
                                 executor=executor,
                                 origem=f"painel: {acao}", **opcoes)
    return tudo.desligar_partes(list(partes), base=base,
                                origem=f"painel: {acao}", **opcoes)


def texto_resultado(acao, resultado):
    """Mensagem final do botão, com o que foi confirmado de verdade."""
    partes = [f"{_ROTULOS_ACAO.get(nome, nome)}: "
              f"{_RESULTADOS_ACAO.get(valor, valor)}"
              for nome, valor in (resultado or {}).items()]
    texto = " · ".join(partes)
    if acao.startswith("desligar") and \
            (resultado or {}).get("ligacao") == "desligado":
        texto += " (contexto da sessão salvo)"
    return texto


def gravar_heartbeat_painel(caminhos, agora=None, estado="aberto"):
    """Marca painel aberto (heartbeat+validade) p/ o iniciar não duplicar."""
    from datetime import timedelta
    agora = agora or datetime.now(timezone.utc)
    caminho = Path(caminhos["status_painel"])
    iso = agora.astimezone().isoformat(timespec="seconds")
    dados = {"estado": estado, "pid": os.getpid(), "heartbeat_em": iso,
             "valido_ate": (agora + timedelta(seconds=5)).astimezone()
             .isoformat(timespec="seconds") if estado == "aberto" else iso}
    if estado == "fechado":
        dados["parado_em"] = iso
    try:
        temporario = caminho.with_suffix(".json.tmp")
        temporario.write_text(json.dumps(dados, ensure_ascii=False) + "\n",
                              encoding="utf-8")
        os.replace(temporario, caminho)
    except OSError:
        pass  # heartbeat é só anti-duplicação; nunca quebra o painel


def ler_status_tudo(caminhos, max_linhas=4):
    """Últimas linhas do status_tudo.txt (o que o iniciar/parar fez)."""
    try:
        linhas = Path(caminhos["status_tudo"]).read_text(
            encoding="utf-8").splitlines()
    except OSError:
        return []
    return [linha for linha in linhas if linha.strip()][-max_linhas:]


def ler_estado_painel(caminhos, agora=None):
    """Uma leitura completa para atualizar a janela."""
    engenheiro = ler_json_seguro(caminhos["engenheiro_json"])
    resumo = ler_json_seguro(caminhos["resumo_json"])
    status = avaliar_status(
        engenheiro=engenheiro, resumo=resumo,
        status_coletor=ler_json_seguro(caminhos["status_coletor"]),
        status_engenheiro=ler_json_seguro(caminhos["status_engenheiro"]),
        status_ligacao=ler_json_seguro(caminhos.get("status_ligacao")),
        agora=agora)
    return {"status": status, "resumo_texto": formatar_resumo(engenheiro),
            "engenheiro": engenheiro, "resumo": resumo}


def _fracao(valor):
    """Fração 0..1 a partir de número (aceita % > 1), ou None."""
    if valor is None:
        return None
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return None
    if numero > 1:  # veio em porcentagem
        numero /= 100.0
    return max(0.0, min(1.0, numero))


def fracoes_barras(engenheiro=None):
    """Frações (0..1 ou None) das barrinhas de combustível e VE.

    Combustível usa fracao_tanque; sem ela, estima pelas voltas
    restantes (satura em 20 voltas) só para a barra não ficar vazia.
    Energia virtual usa fracao/pct.
    """
    dados = engenheiro or {}
    combustivel = dados.get("combustivel") or {}
    energia = dados.get("energia_virtual") or {}
    fracao_comb = _fracao(combustivel.get("fracao_tanque"))
    if fracao_comb is None and combustivel.get("voltas_restantes") is not None:
        try:
            fracao_comb = max(0.0, min(
                1.0, float(combustivel["voltas_restantes"]) / 20.0))
        except (TypeError, ValueError):
            fracao_comb = None
    fracao_ve = _fracao(energia.get("fracao"))
    if fracao_ve is None:
        fracao_ve = _fracao(energia.get("pct"))
    return {"combustivel": fracao_comb, "energia": fracao_ve}


def cor_da_barra(fracao):
    """Chave de cor da barrinha conforme o nível (None = sem dado)."""
    if fracao is None:
        return "cartao_borda"
    if fracao <= 0.12:
        return "vermelho"
    if fracao <= 0.28:
        return "ambar"
    return "destaque"


# --------------------------------------------------------------------------
# Janela (tkinter importado só aqui: teste sem display importa o módulo)
#
# Visual de overlay: fundo azul-marinho/preto, ciano de destaque,
# cartões com borda e faixa superior, números grandes, barrinhas de
# combustível/energia virtual e bolinhas de status com anel. Só
# tkinter da biblioteca padrão, código próprio.
# --------------------------------------------------------------------------

def criar_janela(caminhos=None):
    import tkinter as tk
    from tkinter import ttk

    caminhos = caminhos or caminhos_painel()
    raiz = tk.Tk()
    raiz.title(f"{NOME_PRODUTO} — {SUBTITULO}")
    raiz.configure(bg=CORES["fundo"])
    raiz.geometry("1060x845")
    raiz.minsize(900, 640)
    # Sem attributes("-topmost"): o painel nunca fica por cima do jogo.

    estilo = ttk.Style(raiz)
    try:
        estilo.theme_use("clam")
    except tk.TclError:
        pass
    estilo.configure("TFrame", background=CORES["fundo"])
    estilo.configure("TLabel", background=CORES["fundo"],
                     foreground=CORES["texto"], font=("Segoe UI", 10))
    estilo.configure("Subtitulo.TLabel", foreground=CORES["texto_fraco"],
                     font=("Segoe UI", 9))
    estilo.configure("TButton", background=CORES["botao"],
                     foreground=CORES["botao_texto"],
                     font=("Segoe UI", 10, "bold"), padding=(10, 6),
                     borderwidth=1, bordercolor=CORES["cartao_borda"],
                     relief="solid", focuscolor=CORES["destaque"])
    estilo.map("TButton",
               background=[("active", CORES["botao_ativo"]),
                           ("pressed", CORES["destaque_fraco"])],
               foreground=[("active", "#ffffff")])
    estilo.configure("Primario.TButton", background=CORES["destaque"],
                     foreground="#02131f", bordercolor=CORES["destaque"])
    estilo.map("Primario.TButton",
               background=[("active", "#4dd2ff"),
                           ("pressed", CORES["destaque_fraco"])],
               foreground=[("active", "#02131f")])
    estilo.configure("Perigo.TButton", background="#2a1220",
                     foreground=CORES["vermelho"],
                     bordercolor="#5c2436")
    estilo.map("Perigo.TButton", background=[("active", "#3d1830")],
               foreground=[("active", "#ff8a94")])
    estilo.configure("TNotebook", background=CORES["fundo"],
                     borderwidth=0, tabmargins=(14, 6, 14, 0),
                     lightcolor=CORES["fundo"], darkcolor=CORES["fundo"],
                     bordercolor=CORES["cartao_borda"])
    estilo.configure("TNotebook.Tab", background=CORES["fundo2"],
                     foreground=CORES["texto_fraco"],
                     font=("Segoe UI", 11, "bold"), padding=(18, 7),
                     borderwidth=1, bordercolor=CORES["cartao_borda"])
    estilo.map("TNotebook.Tab",
               background=[("selected", CORES["cartao"])],
               foreground=[("selected", CORES["destaque"])])
    for nome in ("TEntry", "TCombobox", "TSpinbox"):
        estilo.configure(nome, fieldbackground=CORES["entrada"],
                         background=CORES["botao"],
                         foreground=CORES["texto"],
                         insertcolor=CORES["destaque"],
                         bordercolor=CORES["cartao_borda"],
                         arrowcolor=CORES["destaque"], padding=(6, 4))
        estilo.map(nome, fieldbackground=[("readonly", CORES["entrada"])],
                   foreground=[("readonly", CORES["texto"])])
    estilo.configure("TCheckbutton", background=CORES["fundo"],
                     foreground=CORES["texto"], font=("Segoe UI", 10),
                     indicatorbackground=CORES["entrada"],
                     indicatorforeground=CORES["destaque"],
                     bordercolor=CORES["cartao_borda"])
    estilo.map("TCheckbutton", background=[("active", CORES["fundo"])],
               indicatorbackground=[("selected", CORES["destaque_fraco"])])

    def rotulo(pai, texto, tamanho=10, cor="texto", negrito=False, **kw):
        fonte = ("Segoe UI", tamanho, "bold") if negrito else ("Segoe UI", tamanho)
        return tk.Label(pai, text=texto, bg=kw.pop("bg", CORES["cartao"]),
                        fg=CORES[cor], font=fonte, **kw)

    def cartao(pai, titulo=None, destaque=True):
        """Cartão de overlay: borda, faixa ciano no topo e título pequeno.

        Devolve o quadro interno onde o conteúdo entra.
        """
        externo = tk.Frame(pai, bg=CORES["cartao"],
                           highlightbackground=CORES["cartao_borda"],
                           highlightthickness=1, bd=0)
        faixa = tk.Frame(externo, height=3,
                         bg=CORES["destaque"] if destaque
                         else CORES["destaque_fraco"])
        faixa.pack(fill="x")
        interno = tk.Frame(externo, bg=CORES["cartao"])
        interno.pack(fill="both", expand=True, padx=12, pady=(6, 8))
        if titulo:
            rotulo(interno, titulo, 9, "texto_fraco", True).pack(anchor="w")
        externo.interno = interno
        return externo

    # ---- cabeçalho -------------------------------------------------------
    cabecalho = tk.Frame(raiz, bg=CORES["fundo2"])
    cabecalho.pack(fill="x")
    tk.Frame(cabecalho, width=5, bg=CORES["destaque"]).pack(
        side="left", fill="y")
    bloco_titulo = tk.Frame(cabecalho, bg=CORES["fundo2"])
    bloco_titulo.pack(side="left", padx=(14, 0), pady=7)
    tk.Label(bloco_titulo, text=NOME_PRODUTO, bg=CORES["fundo2"],
             fg="#ffffff", font=("Segoe UI", 20, "bold")).pack(anchor="w")
    tk.Label(bloco_titulo, text=SUBTITULO.upper(), bg=CORES["fundo2"],
             fg=CORES["destaque"], font=("Segoe UI", 9, "bold")).pack(
                 anchor="w")
    tk.Label(cabecalho, text="  PIT WALL  ", bg=CORES["destaque"],
             fg="#02131f", font=("Segoe UI", 10, "bold")).pack(
                 side="right", padx=16)
    tk.Frame(raiz, height=1, bg=CORES["cartao_borda"]).pack(fill="x")

    abas = ttk.Notebook(raiz)
    abas.pack(fill="both", expand=True)
    aba_status = ttk.Frame(abas)
    aba_config = ttk.Frame(abas)
    abas.add(aba_status, text="Status")
    abas.add(aba_config, text="Configurações")

    # ---- bolinhas de status (um cartão por parte) ------------------------
    barra_status = tk.Frame(aba_status, bg=CORES["fundo"])
    barra_status.pack(fill="x", padx=16, pady=(8, 2))
    bolinhas = {}
    detalhes = {}
    for coluna, (chave, rotulo_txt) in enumerate((
            ("jogo", "JOGO"), ("coletor", "COLETOR"),
            ("engenheiro", "ENGENHEIRO"), ("ligacao", "LIGAÇÃO"))):
        quadro = cartao(barra_status, destaque=False)
        quadro.grid(row=0, column=coluna, sticky="nsew",
                    padx=(0, 8 if coluna < 3 else 0))
        barra_status.columnconfigure(coluna, weight=1)
        linha_status = tk.Frame(quadro.interno, bg=CORES["cartao"])
        linha_status.pack(anchor="w")
        tela = tk.Canvas(linha_status, width=18, height=18,
                         bg=CORES["cartao"], highlightthickness=0)
        anel = tela.create_oval(1, 1, 17, 17, outline=CORES["vermelho"],
                                width=1)
        circulo = tela.create_oval(5, 5, 13, 13, fill=CORES["vermelho"],
                                   outline="")
        tela.pack(side="left")
        rotulo(linha_status, f"  {rotulo_txt}", 11, "texto", True).pack(
            side="left")
        detalhe = rotulo(quadro.interno, "—", 9, "texto_fraco",
                         wraplength=210, justify="left")
        detalhe.pack(anchor="w", pady=(3, 0))
        bolinhas[chave] = (tela, circulo, anel)
        detalhes[chave] = detalhe

    # ---- botões ------------------------------------------------------------
    botoes = tk.Frame(aba_status, bg=CORES["fundo"])
    botoes.pack(fill="x", padx=16, pady=(6, 0))
    mensagem = tk.Label(botoes, text="", bg=CORES["fundo"],
                        fg=CORES["destaque"], font=("Segoe UI", 10, "bold"),
                        wraplength=420, justify="left")

    botoes_acao = []

    def acao(nome, texto):
        # desligar espera a confirmação (segundos): fora da thread da
        # janela, botões travados até o resultado, mensagem final com
        # o que foi confirmado — nunca só "Desligando…" para sempre
        for botao in botoes_acao:
            botao.configure(state="disabled")
        mensagem.configure(text=texto)

        def trabalho():
            try:
                resultado = executar_acao(nome, caminhos)
                final = texto_resultado(nome, resultado)
            except Exception as erro:  # painel nunca quebra por um botão
                final = f"Não consegui: {erro}"

            def mostrar():
                mensagem.configure(text=final)
                for botao in botoes_acao:
                    botao.configure(state="normal")
            raiz.after(0, mostrar)
        threading.Thread(target=trabalho, daemon=True).start()

    linha_tudo = tk.Frame(botoes, bg=CORES["fundo"])
    linha_tudo.pack(fill="x")
    botao_ligar = ttk.Button(
        linha_tudo, text="▶  Ligar tudo", style="Primario.TButton",
        command=lambda: acao(
            "ligar_tudo", "Ligando coletor, engenheiro e ligação…"))
    botao_ligar.pack(side="left", padx=(0, 8))
    botao_desligar = ttk.Button(
        linha_tudo, text="■  Desligar tudo", style="Perigo.TButton",
        command=lambda: acao(
            "desligar_tudo",
            "Desligando tudo… aguardando confirmação de cada parte"))
    botao_desligar.pack(side="left", padx=(0, 14))
    botoes_acao += [botao_ligar, botao_desligar]
    mensagem.pack(in_=linha_tudo, side="left")
    linha_partes = tk.Frame(botoes, bg=CORES["fundo"])
    linha_partes.pack(fill="x", pady=(8, 0))
    for texto, nome, aviso in (
            ("Ligar coletor", "ligar_coletor", "Ligando coletor…"),
            ("Desligar coletor", "desligar_coletor", "Desligando coletor…"),
            ("Ligar engenheiro", "ligar_engenheiro", "Ligando engenheiro…"),
            ("Desligar engenheiro", "desligar_engenheiro",
             "Desligando engenheiro…"),
            ("Ligar ligação", "ligar_ligacao", "Ligando ligação por voz…"),
            ("Desligar ligação", "desligar_ligacao",
             "Desligando ligação (contexto salvo)…")):
        botao_parte = ttk.Button(
            linha_partes, text=texto,
            command=lambda n=nome, a=aviso: acao(n, a))
        botao_parte.pack(side="left", padx=(0, 8))
        botoes_acao.append(botao_parte)

    # ---- cartões de números grandes + barrinhas ---------------------------
    grade = tk.Frame(aba_status, bg=CORES["fundo"])
    grade.pack(fill="x", padx=16, pady=(6, 2))
    valores = {}
    barras = {}
    cartoes = (("posicao", "POSIÇÃO"), ("volta", "VOLTA"),
               ("gap_frente", "GAP FRENTE"), ("gap_tras", "GAP TRÁS"),
               ("combustivel", "COMBUSTÍVEL"), ("energia", "ENERGIA VIRTUAL"))
    for indice, (chave, rotulo_txt) in enumerate(cartoes):
        # 1ª fileira: posição/volta/gaps; 2ª: combustível e VE largos,
        # com espaço para número grande + barrinha sem cortar o texto.
        if indice < 4:
            linha_grade, coluna, espaco = 0, indice, 1
        else:
            linha_grade, coluna, espaco = 1, (indice - 4) * 2, 2
        quadro = cartao(grade)
        quadro.grid(row=linha_grade, column=coluna, columnspan=espaco,
                    sticky="nsew", padx=(0, 8 if coluna < 3 else 0),
                    pady=(0, 8 if linha_grade == 0 else 0))
        grade.columnconfigure(coluna, weight=1)
        rotulo(quadro.interno, rotulo_txt, 9, "texto_fraco", True).pack(
            anchor="w")
        cor_valor = "destaque" if chave in ("posicao", "combustivel",
                                            "energia") else "texto"
        tamanho = 18 if chave.startswith("gap") else 21
        valor = rotulo(quadro.interno, "—", tamanho, cor_valor, True)
        valor.pack(anchor="w", pady=(2, 0))
        valores[chave] = valor
        if chave == "posicao":
            # quem é o piloto (apelido ou nome capturado do jogo)
            valores["piloto_nome"] = rotulo(
                quadro.interno, "Piloto: —", 10, "texto_fraco", False,
                wraplength=220, justify="left")
            valores["piloto_nome"].pack(anchor="w", pady=(3, 0))
        if chave in ("combustivel", "energia"):
            tela = tk.Canvas(quadro.interno, height=9, bg=CORES["cartao"],
                             highlightthickness=0)
            tela.pack(fill="x", pady=(7, 1))
            estado_barra = {"fracao": None}
            barras[chave] = (tela, estado_barra)

            def desenhar(evento=None, tela=tela, estado=estado_barra):
                largura = max(tela.winfo_width(), 10)
                tela.delete("all")
                tela.create_rectangle(0, 1, largura, 8,
                                      fill=CORES["entrada"], outline="")
                fracao = estado["fracao"]
                if fracao:
                    tela.create_rectangle(
                        0, 1, max(3, largura * fracao), 8,
                        fill=CORES[cor_da_barra(fracao)], outline="")
                for marca in (0.25, 0.5, 0.75):
                    x = largura * marca
                    tela.create_line(x, 1, x, 8, fill=CORES["fundo"],
                                     width=1)

            tela.bind("<Configure>", desenhar)
            estado_barra["desenhar"] = desenhar

    # ---- próxima fala + jogador marcado ------------------------------------
    meio = tk.Frame(aba_status, bg=CORES["fundo"])
    meio.pack(fill="x", padx=16, pady=(4, 2))
    quadro_fala = cartao(meio, "PRÓXIMA FALA DO ENGENHEIRO")
    quadro_fala.pack(side="left", fill="both", expand=True, padx=(0, 8))
    valores["proxima_fala"] = rotulo(
        quadro_fala.interno, "—", 14, "texto", True,
        wraplength=560, justify="left")
    valores["proxima_fala"].pack(anchor="w", pady=(4, 0))

    quadro_marcado = cartao(meio, "JOGADOR MARCADO")
    quadro_marcado.pack(side="left", fill="both", expand=True)
    valores["marcado"] = rotulo(quadro_marcado.interno, "—", 14, "destaque",
                                True, wraplength=380, justify="left")
    valores["marcado"].pack(anchor="w", pady=(4, 0))
    linha_marcado = tk.Frame(quadro_marcado.interno, bg=CORES["cartao"])
    linha_marcado.pack(anchor="w", pady=(8, 0))
    rotulo(linha_marcado, "Nome", 9, "texto_fraco", True).pack(side="left")
    entrada_nome = ttk.Entry(linha_marcado, width=18)
    entrada_nome.pack(side="left", padx=(5, 10))
    rotulo(linha_marcado, "Nº", 9, "texto_fraco", True).pack(side="left")
    entrada_numero = ttk.Entry(linha_marcado, width=6)
    entrada_numero.pack(side="left", padx=(5, 10))

    def salvar():
        try:
            salvar_marcado(caminhos, entrada_nome.get(), entrada_numero.get())
            mensagem.configure(
                text="Marcado salvo no config.json (vale na próxima coleta).")
        except Exception as erro:
            mensagem.configure(text=f"Não consegui salvar: {erro}")

    ttk.Button(linha_marcado, text="Salvar marcado",
               command=salvar).pack(side="left")
    config_atual = ler_json_seguro(caminhos["config"]) or {}
    marcado_atual = config_atual.get("jogador_marcado") or {}
    if marcado_atual.get("nome"):
        entrada_nome.insert(0, str(marcado_atual["nome"]))
    if marcado_atual.get("numero") is not None:
        entrada_numero.insert(0, str(marcado_atual["numero"]))

    # ---- estado do carro, alertas e eventos --------------------------------
    baixo = tk.Frame(aba_status, bg=CORES["fundo"])
    baixo.pack(fill="both", expand=True, padx=16, pady=(4, 4))
    textos = {}
    for coluna, (chave, rotulo_txt) in enumerate((
            ("estado_carro", "ESTADO DO CARRO"),
            ("alertas", "ALERTAS ATIVOS"),
            ("eventos", "EVENTOS"))):
        quadro = cartao(baixo, rotulo_txt,
                        destaque=(chave == "alertas"))
        quadro.grid(row=0, column=coluna, sticky="nsew",
                    padx=(0, 8 if coluna < 2 else 0))
        baixo.columnconfigure(coluna, weight=1)
        baixo.rowconfigure(0, weight=1)
        texto = tk.Text(quadro.interno, height=5, wrap="word", bd=0,
                        bg=CORES["cartao2"], fg=CORES["texto"],
                        font=("Segoe UI", 10), state="disabled",
                        padx=8, pady=6, highlightthickness=1,
                        highlightbackground=CORES["cartao_borda"],
                        insertbackground=CORES["destaque"])
        texto.pack(fill="both", expand=True, pady=(6, 0))
        textos[chave] = texto

    rodape = tk.Label(
        aba_status, bg=CORES["fundo"], fg=CORES["texto_fraco"],
        font=("Segoe UI", 9), justify="left", wraplength=1020,
        text="Um clique em iniciar.pyw (pasta acima) liga tudo e abre "
             "este painel — antes da sessão, nunca durante a corrida. "
             "Fechar o painel não desliga nada; parar.pyw desliga tudo.")
    rodape.pack(fill="x", padx=16)
    ultima_ligacao = tk.Label(aba_status, bg=CORES["fundo"],
                              fg=CORES["texto_fraco"],
                              font=("Segoe UI", 9), justify="left",
                              wraplength=1020, text="")
    ultima_ligacao.pack(fill="x", padx=16, pady=(2, 10))

    # ---- aba Configurações (salva no config.json, preservando o resto) ----
    cfg_atual = _mesclar_config(
        ler_json_seguro(caminhos["config_exemplo"]) or {},
        ler_json_seguro(caminhos["config"]) or {})
    lig_cfg = cfg_atual.get("ligacao") or {}
    botao_cfg = lig_cfg.get("botao") or {}
    ollama_cfg = lig_cfg.get("ollama") or {}
    voz_cfg = cfg_atual.get("voz") or {}
    grupos_cfg = ((cfg_atual.get("alertas_voz") or {}).get("grupos") or {})
    cooldowns_cfg = ((cfg_atual.get("alertas_voz") or {})
                     .get("cooldowns_s") or {})

    # rolagem própria: a lista de configurações é longa
    tela_cfg = tk.Canvas(aba_config, bg=CORES["fundo"],
                         highlightthickness=0)
    rolagem = ttk.Scrollbar(aba_config, orient="vertical",
                            command=tela_cfg.yview)
    tela_cfg.configure(yscrollcommand=rolagem.set)
    rolagem.pack(side="right", fill="y")
    tela_cfg.pack(side="left", fill="both", expand=True)
    formulario = ttk.Frame(tela_cfg, padding=(20, 14))
    janela_form = tela_cfg.create_window((0, 0), window=formulario,
                                         anchor="nw")
    formulario.bind(
        "<Configure>",
        lambda e: tela_cfg.configure(scrollregion=tela_cfg.bbox("all")))
    tela_cfg.bind(
        "<Configure>",
        lambda e: tela_cfg.itemconfigure(janela_form, width=e.width))

    def rolar_cfg(evento):
        tela_cfg.yview_scroll(int(-evento.delta / 120), "units")

    tela_cfg.bind_all("<MouseWheel>", rolar_cfg)

    tk.Label(formulario, text="CONFIGURAÇÕES", bg=CORES["fundo"],
             fg=CORES["destaque"], font=("Segoe UI", 13, "bold")).grid(
                 row=0, column=0, columnspan=2, sticky="w", pady=(0, 4))
    tk.Label(formulario, bg=CORES["fundo"], fg=CORES["texto_fraco"],
             font=("Segoe UI", 9), justify="left",
             text="Salva no config.json preservando o resto. Botão e voz "
                  "valem na próxima ligação.").grid(
                      row=1, column=0, columnspan=2, sticky="w",
                      pady=(0, 10))

    campos = {}

    def secao(titulo, linha_i):
        tk.Label(formulario, text=titulo, bg=CORES["fundo"],
                 fg=CORES["destaque"], font=("Segoe UI", 10, "bold")).grid(
                     row=linha_i, column=0, columnspan=2, sticky="w",
                     pady=(14, 4))
        return linha_i + 1

    def linha(rotulo_txt, widget, linha_i):
        ttk.Label(formulario, text=rotulo_txt).grid(
            row=linha_i, column=0, sticky="w", pady=3, padx=(0, 14))
        widget.grid(row=linha_i, column=1, sticky="w", pady=3)
        return widget

    def combo(valores, atual):
        caixa = ttk.Combobox(formulario, values=valores, state="readonly",
                             width=22)
        caixa.set(atual if atual in valores else valores[0])
        return caixa

    def entrada(atual, largura=22):
        caixa = ttk.Entry(formulario, width=largura)
        if atual is not None:
            caixa.insert(0, str(atual))
        return caixa

    def inteiro(atual, minimo, maximo):
        caixa = ttk.Spinbox(formulario, from_=minimo, to=maximo, width=8)
        caixa.set(atual if atual is not None else minimo)
        return caixa

    def marcado_bool(atual):
        variavel = tk.BooleanVar(value=bool(atual))
        return variavel, ttk.Checkbutton(formulario, variable=variavel)

    i = 2
    i = secao("PILOTO", i)
    campos["piloto_apelido"] = linha(
        "Como quer ser chamado (apelido, opcional)\n"
        "(vazio = nome capturado do player no jogo;\n"
        "o apelido tem prioridade nas falas e no painel)",
        entrada((cfg_atual.get("piloto") or {}).get("apelido") or "", 34),
        i); i += 1
    i = secao("LIGAÇÃO POR VOZ", i)
    campos["modo_ia"] = linha(
        "Modo de IA\n(ponte = sua IA/agente externo,\n"
        "ollama = modelo local, alertas = só alertas)",
        combo(["ponte", "ollama", "alertas"],
              lig_cfg.get("modo_ia")), i); i += 1
    campos["ollama_modelo"] = linha(
        "Modelo Ollama (o que você baixou/escolheu)",
        entrada(ollama_cfg.get("modelo") or "qwen3:8b", 34), i); i += 1
    campos["ollama_url"] = linha(
        "URL Ollama",
        entrada(ollama_cfg.get("url") or "http://127.0.0.1:11434", 34),
        i); i += 1
    campos["modo_botao"] = linha(
        "Botão push-to-talk\n"
        "(segurar: segura p/ falar, solta envia;\n"
        "alternar: aperta abre, aperta de novo\n"
        "envia e encerra a pergunta)",
        combo(["segurar", "alternar"],
              lig_cfg.get("modo_botao")), i); i += 1
    campos["botao_tipo"] = linha("Tipo de botão",
                                 combo(["teclado", "controle"],
                                       botao_cfg.get("tipo")), i); i += 1
    campos["tecla"] = linha("Tecla (ex.: F9, V, CTRL_DIREITO)",
                            entrada(botao_cfg.get("tecla") or "F9"), i); i += 1
    campos["controle_id"] = linha("Controle/volante nº (0-15)",
                                  inteiro(botao_cfg.get("controle_id", 0),
                                          0, 15), i); i += 1
    campos["controle_botao"] = linha("Botão do controle (1-32)",
                                     inteiro(botao_cfg.get("controle_botao", 1),
                                             1, 32), i); i += 1
    # Captura do botão: clica, aperta a tecla/botão desejado e salva
    # sozinho no config.json (campos manuais acima continuam valendo).
    # A espera roda em thread; a janela acompanha com after e o botão
    # Cancelar (ou Esc) interrompe. Captura só existe com o painel
    # aberto e depois do clique — nada escuta em segundo plano.
    captura = {"evento": None, "resultado": None}

    def _fim_captura(resultado):
        captura["evento"] = None
        botao_escolher.configure(state="normal",
                                 text="Escolher botão da ligação")
        botao_cancelar_captura.configure(state="disabled")
        if resultado.get("estado") == "capturado":
            botao = resultado["botao"]
            campos["botao_tipo"].set(botao["tipo"])
            if botao["tipo"] == "teclado":
                campos["tecla"].delete(0, "end")
                campos["tecla"].insert(0, botao["tecla"])
            else:
                campos["controle_id"].set(botao["controle_id"])
                campos["controle_botao"].set(botao["controle_botao"])
            try:
                sys.path.insert(0, str(caminhos["pasta"]))
                import captura_botao as modulo_captura
                modulo_captura.salvar_botao_config(
                    caminhos["config"], botao,
                    caminho_exemplo=caminhos["config_exemplo"])
                mensagem_config.configure(
                    text=f"Botão salvo no config.json: "
                         f"{resultado['descricao']}. Vale na próxima "
                         "ligação (desligue e ligue a ligação).")
            except Exception as erro:
                mensagem_config.configure(
                    text=f"Capturei {resultado['descricao']}, mas não "
                         f"consegui salvar: {erro}")
        else:
            mensagem_config.configure(
                text=resultado.get("descricao")
                or "Captura encerrada — nada foi salvo.")

    def _acompanhar_captura():
        if captura["resultado"] is not None:
            resultado, captura["resultado"] = captura["resultado"], None
            _fim_captura(resultado)
        elif captura["evento"] is not None:
            formulario.after(100, _acompanhar_captura)

    def escolher_botao():
        if captura["evento"] is not None:
            return  # já esperando um aperto
        evento = threading.Event()
        captura["evento"] = evento
        captura["resultado"] = None
        botao_escolher.configure(state="disabled",
                                 text="Aperte a tecla ou o botão… (15 s)")
        botao_cancelar_captura.configure(state="normal")
        mensagem_config.configure(
            text="Esperando: aperte a tecla do teclado OU o botão do "
                 "volante/controle/PS5. Esc ou Cancelar desiste; "
                 "nada é salvo se desistir.")

        def trabalho():
            try:
                sys.path.insert(0, str(caminhos["pasta"]))
                import captura_botao as modulo_captura
                captura["resultado"] = modulo_captura.capturar_botao(
                    timeout_s=15, cancelar=evento)
            except Exception as erro:
                captura["resultado"] = {
                    "estado": "indisponivel", "botao": None,
                    "descricao": f"Captura indisponível: {erro}"}

        threading.Thread(target=trabalho, daemon=True).start()
        formulario.after(100, _acompanhar_captura)

    def cancelar_captura():
        if captura["evento"] is not None:
            captura["evento"].set()

    # fechar o painel cancela a espera (thread daemon não segura nada)
    formulario.bind("<Destroy>",
                    lambda _e: cancelar_captura(), add="+")
    quadro_captura = ttk.Frame(formulario)
    botao_escolher = ttk.Button(
        quadro_captura, text="Escolher botão da ligação",
        command=escolher_botao)
    botao_escolher.pack(side="left", padx=(0, 8))
    botao_cancelar_captura = ttk.Button(
        quadro_captura, text="Cancelar captura", state="disabled",
        command=cancelar_captura)
    botao_cancelar_captura.pack(side="left")
    linha("Botão da ligação (capturar apertando)", quadro_captura, i)
    i += 1
    var_som, chk_som = marcado_bool(lig_cfg.get("som_confirmacao", True))
    linha("Som curto (bip) ao abrir/enviar", chk_som, i); i += 1
    var_ok, chk_ok = marcado_bool(lig_cfg.get("confirmacao_ok", True))
    linha('Falar "OK" ao abrir e ao enviar/encerrar', chk_ok, i); i += 1
    var_auto, chk_auto = marcado_bool(lig_cfg.get("alertas_automaticos", True))
    linha("Alertas automáticos falados", chk_auto, i); i += 1
    var_boas, chk_boas = marcado_bool(lig_cfg.get("boas_vindas", True))
    linha("Falar boas-vindas ao ligar (\"Seja bem-vindo ao PitWall…\")",
          chk_boas, i); i += 1
    i = secao("VOZ", i)
    campos["voz_motor"] = linha("Motor de voz",
                                combo(["sapi", "piper", "nenhum"],
                                      voz_cfg.get("motor")), i); i += 1
    campos["voz_nome"] = linha("Voz (vazio = padrão do Windows)",
                               entrada(voz_cfg.get("voz_nome") or "", 34), i)
    i += 1

    def listar_vozes():
        try:
            sys.path.insert(0, str(caminhos["pasta"]))
            import ligacao as modulo_ligacao
            vozes = modulo_ligacao.listar_vozes_sapi()
        except Exception:
            vozes = []
        if vozes:
            campos["voz_nome"].delete(0, "end")
            campos["voz_nome"].insert(
                0, vozes[0]["nome"])
            mensagem_config.configure(
                text="Vozes instaladas: " + ", ".join(
                    f"{v['nome']} ({v['idioma']})" for v in vozes))
        else:
            mensagem_config.configure(
                text="Nenhuma voz SAPI listada (só no Windows).")

    ttk.Button(formulario, text="Listar vozes do Windows",
               command=listar_vozes).grid(row=i, column=1, sticky="w",
                                          pady=3); i += 1
    campos["velocidade"] = linha("Velocidade da voz (-10 a 10)",
                                 inteiro(voz_cfg.get("velocidade", 2),
                                         -10, 10), i); i += 1
    campos["alertas_voz"] = linha(
        "Voz dos alertas pré-gravados\n"
        "(trocar troca o banco inteiro, sem misturar;\n"
        "banco faltando cai para a voz do PC)",
        combo(list(VOZES_ALERTAS_PAINEL.values()),
              rotulo_voz_alertas(voz_cfg.get("alertas_voz"))),
        i); i += 1
    campos["alertas_voz"].configure(width=38)
    campos["banco_externo_pasta"] = linha(
        "Banco externo de vozes: pasta local (vazio = não usar; "
        "baixe/extraia do Drive e aponte a pasta dos áudios)",
        entrada(voz_cfg.get("banco_externo_pasta") or "", 52), i); i += 1
    campos["banco_externo_prioridade"] = linha(
        "Banco externo na ordem (antes = externo, voz escolhida, "
        "local; depois = voz escolhida, externo, local)",
        combo(["antes", "depois"],
              voz_cfg.get("banco_externo_prioridade") or "antes"),
        i); i += 1
    campos["volume"] = linha("Volume da voz (0-100)",
                             inteiro(voz_cfg.get("volume", 100),
                                     0, 100), i); i += 1
    var_pre, chk_pre = marcado_bool(voz_cfg.get("alertas_pre_gravados", True))
    linha("Alertas com voz pré-gravada (instantâneo)", chk_pre, i); i += 1
    i = secao("PAINEL E ÁUDIOS", i)
    var_painel, chk_painel = marcado_bool(
        (cfg_atual.get("iniciar") or {}).get("abrir_painel", True))
    linha("Abrir o painel ao clicar em iniciar.pyw", chk_painel, i); i += 1

    def gerar_audios():
        """Gera uma vez os áudios dos alertas na voz configurada."""
        def trabalho():
            try:
                sys.path.insert(0, str(caminhos["pasta"]))
                import voz_alertas
                cfg = _mesclar_config(
                    ler_json_seguro(caminhos["config_exemplo"]) or {},
                    ler_json_seguro(caminhos["config"]) or {})
                banco = voz_alertas.selecionar_banco(
                    pasta=caminhos["pasta"],
                    config_voz=cfg.get("voz") or {})
                resultado = banco.gerar_catalogo()
                if resultado.get("origem") == "externo":
                    texto = ("Banco externo de vozes encontrado em "
                             f"{resultado.get('pasta') or 'pasta configurada'}"
                             f": {resultado['ja_existiam']} alertas do "
                             "catálogo já têm áudio lá, nada a gerar. "
                             "Frase que faltar cai para a voz "
                             "escolhida/local, na ordem da prioridade "
                             "configurada.")
                elif resultado.get("origem") in ("noelle", "masculina"):
                    origem = resultado["origem"]
                    rotulo = ("Noelle (feminina)" if origem == "noelle"
                              else "Masculina")
                    texto = (f"Voz {rotulo} pré-gravada encontrada em "
                             f"audios/{origem}/: "
                             f"{resultado['ja_existiam']} alertas do "
                             "catálogo já têm áudio nessa voz, nada a "
                             "gerar. Frase que faltar cai para a voz "
                             "do PC (nunca para a outra voz gravada).")
                    if resultado.get("banco_externo"):
                        texto += (" O banco externo configurado entra "
                                  "depois da voz escolhida "
                                  "(prioridade depois).")
                else:
                    texto = (f"Áudios dos alertas (voz local): "
                             f"{resultado['gerados']} gerados, "
                             f"{resultado['ja_existiam']} já existiam, "
                             f"{resultado['falhas']} falhas. Alerta agora "
                             "é instantâneo.")
                    if resultado.get("aviso_fallback"):
                        texto = resultado["aviso_fallback"] + " " + texto
            except Exception as erro:
                texto = f"Não consegui gerar os áudios: {erro}"
            formulario.after(0, lambda: mensagem_config.configure(
                text=texto))
        mensagem_config.configure(
            text="Gerando áudios dos alertas na voz configurada…")
        threading.Thread(target=trabalho, daemon=True).start()

    ttk.Button(formulario, text="Gerar áudios dos alertas",
               command=gerar_audios).grid(row=i, column=1, sticky="w",
                                          pady=3); i += 1
    i = secao("JOGADOR MARCADO E ALERTAS", i)
    campos["marcado_nome"] = linha(
        "Jogador marcado (nome)",
        entrada((cfg_atual.get("jogador_marcado") or {}).get("nome") or ""),
        i); i += 1
    campos["marcado_numero"] = linha(
        "Jogador marcado (número)",
        entrada((cfg_atual.get("jogador_marcado") or {}).get("numero") or "",
                8), i); i += 1
    for prioridade in ("critico", "importante", "info"):
        campos[f"cooldown_{prioridade}"] = linha(
            f"Cooldown alerta {prioridade} (s)",
            inteiro(cooldowns_cfg.get(prioridade, 45), 0, 600), i); i += 1

    ttk.Label(formulario, text="Grupos de alerta falados:").grid(
        row=i, column=0, sticky="w", pady=(10, 3)); i += 1
    vars_grupos = {}
    quadro_grupos = ttk.Frame(formulario)
    quadro_grupos.grid(row=i, column=0, columnspan=2, sticky="w"); i += 1
    # todos os grupos sempre visíveis (config antigo sem pneus/sessao
    # não esconde os novos); salvar grava todos, preservando os novos
    for indice, (grupo, ligado) in enumerate(
            grupos_alerta_configurados(grupos_cfg).items()):
        variavel = tk.BooleanVar(value=ligado)
        vars_grupos[grupo] = variavel
        ttk.Checkbutton(
            quadro_grupos,
            text=GRUPOS_ALERTA_ROTULOS.get(grupo, grupo),
            variable=variavel).grid(
                row=indice // 3, column=indice % 3, sticky="w",
                padx=(0, 16), pady=2)

    mensagem_config = tk.Label(formulario, text="", bg=CORES["fundo"],
                               fg=CORES["destaque"],
                               font=("Segoe UI", 10, "bold"),
                               wraplength=820, justify="left")

    def salvar_tudo():
        def num(chave, padrao=0):
            try:
                return int(float(campos[chave].get()))
            except (ValueError, tk.TclError):
                return padrao
        numero = campos["marcado_numero"].get().strip().lstrip("#")
        alteracoes = {
            "piloto": {
                "apelido": campos["piloto_apelido"].get().strip() or None},
            "iniciar": {"abrir_painel": bool(var_painel.get())},
            "ligacao": {
                "modo_ia": campos["modo_ia"].get(),
                "modo_botao": campos["modo_botao"].get(),
                "botao": {"tipo": campos["botao_tipo"].get(),
                          "tecla": campos["tecla"].get().strip() or "F9",
                          "controle_id": num("controle_id"),
                          "controle_botao": num("controle_botao", 1)},
                "som_confirmacao": bool(var_som.get()),
                "confirmacao_ok": bool(var_ok.get()),
                "ollama": {
                    "modelo": campos["ollama_modelo"].get().strip()
                    or "qwen3:8b",
                    "url": campos["ollama_url"].get().strip()
                    or "http://127.0.0.1:11434"},
                "alertas_automaticos": bool(var_auto.get()),
                "boas_vindas": bool(var_boas.get()),
            },
            "voz": {"motor": campos["voz_motor"].get(),
                    "voz_nome": campos["voz_nome"].get().strip() or None,
                    "velocidade": num("velocidade"),
                    "volume": num("volume", 100),
                    "alertas_pre_gravados": bool(var_pre.get()),
                    "alertas_voz": valor_voz_alertas(campos["alertas_voz"].get()),
                    "banco_externo_pasta":
                        campos["banco_externo_pasta"].get().strip() or None,
                    "banco_externo_prioridade":
                        campos["banco_externo_prioridade"].get()},
            "jogador_marcado": {
                "nome": campos["marcado_nome"].get().strip() or None,
                "numero": int(numero) if numero.isdigit() else None},
            "alertas_voz": {
                "grupos": {g: bool(v.get()) for g, v in vars_grupos.items()},
                "cooldowns_s": {
                    "critico": num("cooldown_critico", 15),
                    "importante": num("cooldown_importante", 45),
                    "info": num("cooldown_info", 120)}},
        }
        try:
            salvar_configuracoes(caminhos, alteracoes)
            mensagem_config.configure(
                text="Configurações salvas no config.json. Botão/voz valem "
                     "na próxima ligação (desligue e ligue a ligação).")
        except Exception as erro:
            mensagem_config.configure(text=f"Não consegui salvar: {erro}")

    ttk.Button(formulario, text="Salvar configurações",
               style="Primario.TButton",
               command=salvar_tudo).grid(row=i, column=1, sticky="w",
                                         pady=(14, 4)); i += 1
    mensagem_config.grid(row=i, column=0, columnspan=2, sticky="w",
                         pady=(0, 16))

    ultimos_textos = {}

    def definir_texto(chave, linhas):
        conteudo = "\n".join(linhas)
        if ultimos_textos.get(chave) == conteudo:
            return
        ultimos_textos[chave] = conteudo
        widget = textos[chave]
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", conteudo)
        widget.configure(state="disabled")

    def atualizar():
        try:
            leitura = ler_estado_painel(caminhos)
            status = leitura["status"]
            for chave, (tela, circulo, anel) in bolinhas.items():
                cor = CORES["verde"] if status[chave]["ok"] \
                    else CORES["vermelho"]
                tela.itemconfigure(circulo, fill=cor)
                tela.itemconfigure(anel, outline=cor)
                detalhes[chave].configure(
                    text=status[chave]["detalhe"])
            resumo_texto = leitura["resumo_texto"]
            for chave, valor in valores.items():
                valor.configure(text=resumo_texto.get(chave, "—"))
            for chave, fracao in fracoes_barras(
                    leitura.get("engenheiro")).items():
                if chave in barras:
                    barras[chave][1]["fracao"] = fracao
                    barras[chave][1]["desenhar"]()
            definir_texto("estado_carro", resumo_texto["estado_carro"])
            definir_texto("alertas", resumo_texto["alertas"])
            definir_texto("eventos", resumo_texto["eventos"])
            gravar_heartbeat_painel(caminhos)
            linhas_tudo = ler_status_tudo(caminhos)
            ultima_ligacao.configure(
                text="Última ligação:  " + "  ·  ".join(linhas_tudo)
                if linhas_tudo else "")
        except Exception as erro:  # leitura ruim não fecha o painel
            mensagem.configure(text=f"Erro ao ler os arquivos: {erro}")
        raiz.after(INTERVALO_ATUALIZACAO_MS, atualizar)

    atualizar()
    return raiz


def main():
    caminhos = caminhos_painel()
    janela = criar_janela(caminhos)

    def ao_fechar():
        gravar_heartbeat_painel(caminhos, estado="fechado")
        janela.destroy()
    janela.protocol("WM_DELETE_WINDOW", ao_fechar)
    janela.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
