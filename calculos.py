"""Cálculos puros do engenheiro de corrida (Le Mans Ultimate).

Só biblioteca padrão. Nenhuma função aqui lê arquivo, rede ou o jogo:
todas recebem dados já coletados e devolvem números/dicionários, para
poderem ser testadas isoladamente (ver teste_engenheiro.py).

Convenções
----------
- Tempos e gaps em segundos (float). ``None`` significa "não dá para saber
  com os dados recebidos" — nunca inventamos um número.
- Gap do jogador marcado com sinal: positivo = marcado À FRENTE do piloto,
  negativo = marcado ATRÁS do piloto.
- Tendência de gap em s/volta: negativo = gap fechando (aproximando),
  positivo = gap abrindo (afastando).
"""

from __future__ import annotations

import math
import re
import statistics
import unicodedata

# Volta de formação consome menos que uma volta lançada (sai dos boxes,
# anda devagar, aquece pneu). Estimativa padrão: 30% de uma volta.
# É só uma estimativa de planejamento, configurável na estratégia.
FORMACAO_EQUIVALENTE_VOLTA = 0.3


# --------------------------------------------------------------------------
# Utilidades de leitura de campos variados
# --------------------------------------------------------------------------

def _primeiro(dicionario, chaves):
    """Devolve o primeiro valor presente (e não None) entre as chaves."""
    if not isinstance(dicionario, dict):
        return None
    for chave in chaves:
        if chave in dicionario and dicionario[chave] is not None:
            return dicionario[chave]
    return None


def para_float(valor):
    """Converte número ou texto ('+1.234', '1,5', '12.3s') para float.

    Devolve None para textos sem número aproveitável, como '1 volta',
    '--', 'DNF' ou vazio — nesses casos o gap em segundos é desconhecido.
    """
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float)):
        numero = float(valor)
        return numero if math.isfinite(numero) else None
    texto = str(valor).strip().lower()
    if not texto or texto in {"--", "-", "dnf", "dns", "dsq"}:
        return None
    if "volta" in texto or "lap" in texto:
        return None  # gap de voltas, não de segundos
    texto = texto.replace("s", "").replace(",", ".").strip()
    if not re.fullmatch(r"[+-]?\d+(\.\d+)?", texto):
        return None
    return float(texto)


def para_int(valor):
    numero = para_float(valor)
    return int(numero) if numero is not None else None


def normalizar_carro(item):
    """Normaliza um item de standings aceitando nomes de campo variados."""
    if not isinstance(item, dict):
        return None
    return {
        "posicao": para_int(_primeiro(item, ("posicao", "position", "pos", "place"))),
        "nome": _primeiro(item, ("nome", "name", "piloto", "driver", "driver_name")),
        "numero": _primeiro(item, ("numero", "number", "car_number", "carro_numero", "#")),
        "classe": _primeiro(item, ("classe", "class", "categoria", "car_class")),
        "voltas": para_int(_primeiro(item, ("voltas", "laps", "volta", "lap", "laps_completed"))),
        # gap = diferença para o líder geral, em segundos
        "gap_lider_s": para_float(_primeiro(item, (
            "gap_lider_s", "gap_para_lider", "gap_to_leader", "gap", "diferenca", "diff"))),
        # intervalo = diferença para o carro imediatamente à frente
        "intervalo_s": para_float(_primeiro(item, (
            "intervalo_s", "intervalo", "interval", "gap_para_frente", "gap_ahead"))),
        "nos_boxes": bool(_primeiro(item, ("nos_boxes", "in_pits", "in_pit", "pit", "boxes"))),
        "melhor_volta_s": para_float(_primeiro(item, (
            "melhor_volta_s", "melhor_volta", "best_lap", "best_lap_time"))),
        "ultima_volta_s": para_float(_primeiro(item, (
            "ultima_volta_s", "ultima_volta", "last_lap", "last_lap_time"))),
        "bruto": item,
    }


# --------------------------------------------------------------------------
# Nome do piloto: capturado da sessão x apelido (como quer ser chamado)
# --------------------------------------------------------------------------
# O nome capturado é o player no jogo (resumo/standings/memória); ele
# identifica o carro nos standings. O apelido (config ``piloto.apelido``,
# opcional, editável no painel) só muda como o engenheiro CHAMA o piloto
# nas falas/painel e tem prioridade sobre o capturado na exibição —
# nunca é usado para procurar o carro. Sem apelido e sem nome capturado,
# nome_exibicao é None e as falas vão sem nome: nunca inventamos um.

_NOMES_PLACEHOLDER = {"seu nome no jogo", "null", "none", "-", "--"}


def limpar_nome_piloto(valor):
    """Nome aproveitável ou None (vazio/placeholder/sem letra = None)."""
    if not isinstance(valor, str):
        return None
    texto = " ".join(valor.split()).strip(" ,.;:!?\"'")
    if not texto or texto.lower() in _NOMES_PLACEHOLDER:
        return None
    if not any(c.isalpha() for c in texto) or len(texto) > 80:
        return None
    return texto


def apelido_do_config(config):
    """``piloto.apelido`` do config (limpo) ou None."""
    piloto_cfg = (config or {}).get("piloto") \
        if isinstance(config, dict) else None
    if isinstance(piloto_cfg, dict):
        return limpar_nome_piloto(piloto_cfg.get("apelido"))
    return None


def resolver_nome_exibicao(apelido=None, capturado=None, config=None):
    """(nome_exibicao, origem): apelido > capturado > (None, None).

    origem é ``"apelido"`` ou ``"jogo"``. ``config`` (opcional) fornece
    o apelido de ``piloto.apelido`` quando ``apelido`` não vem direto.
    """
    apelido_limpo = limpar_nome_piloto(apelido) or apelido_do_config(config)
    if apelido_limpo:
        return apelido_limpo, "apelido"
    capturado_limpo = limpar_nome_piloto(capturado)
    if capturado_limpo:
        return capturado_limpo, "jogo"
    return None, None


def _nome_de_registro(registro):
    """Nome num registro variado (str ou dict com nome/piloto/driver)."""
    if isinstance(registro, str):
        return limpar_nome_piloto(registro)
    if isinstance(registro, dict):
        for chave in ("nome", "piloto", "driverName", "driver_name",
                      "playerName", "name", "driver"):
            nome = limpar_nome_piloto(registro.get(chave))
            if nome:
                return nome
    return None


def _linha_do_jogador(standings):
    """Linha do player nos standings (flag jogador/player/is_player)."""
    for item in standings or []:
        if isinstance(item, dict) and (
                item.get("jogador") or item.get("player")
                or item.get("is_player") or item.get("mIsPlayer")
                or item.get("eh_jogador")):
            return item
    return None


def nome_capturado_da_sessao(resumo, standings=None):
    """(nome, fonte) do player capturado da sessão, ou (None, None).

    Fontes, nesta ordem: ``resumo.piloto`` (playerName da REST),
    carro do piloto no resumo (``carro_do_*``/``carro_piloto``),
    ``telemetria.piloto`` (mPlayerName da memória compartilhada),
    linha do jogador nos standings e em
    ``telemetria.standings_memoria``. Fonte devolvida: ``"resumo"``,
    ``"carro_do_piloto"``, ``"telemetria"``, ``"standings"`` ou
    ``"standings_memoria"``.
    """
    resumo = resumo if isinstance(resumo, dict) else {}
    nome = _nome_de_registro(resumo.get("piloto"))
    if nome:
        return nome, "resumo"
    for chave, valor in resumo.items():
        if isinstance(valor, dict) and (
                chave.startswith("carro_do_") or chave in
                ("carro_piloto", "piloto_carro", "meu_carro")):
            nome = _nome_de_registro(valor)
            if nome:
                return nome, "carro_do_piloto"
    telemetria = resumo.get("telemetria") \
        if isinstance(resumo.get("telemetria"), dict) else {}
    nome = _nome_de_registro(telemetria.get("piloto"))
    if nome:
        return nome, "telemetria"
    nome = _nome_de_registro(_linha_do_jogador(
        standings if standings is not None else resumo.get("standings")))
    if nome:
        return nome, "standings"
    nome = _nome_de_registro(_linha_do_jogador(
        telemetria.get("standings_memoria")))
    if nome:
        return nome, "standings_memoria"
    return None, None


# Alertas que chamam o piloto pelo nome (poucos, onde faz sentido:
# largada, última volta, melhor volta e pit urgente). O resto das
# falas continua sem nome, para não exagerar.
ALERTAS_COM_NOME_PILOTO = ("largada", "ultima_volta_corrida",
                           "melhor_volta", "pit_agora")


def _frase_com_nome(alerta_id, frase, nome):
    """Frase do alerta com o vocativo do piloto, ou a frase intacta."""
    frase = " ".join(str(frase or "").split())
    if not frase or not nome or nome in frase:
        return frase
    if alerta_id == "largada":
        return frase.replace("Largada agora.",
                             f"Largada agora, {nome}.", 1) \
            if frase.startswith("Largada agora.") \
            else f"{frase.rstrip('.!')}, {nome}."
    if alerta_id == "pit_agora":
        resto = frase[0].lower() + frase[1:] if frase else frase
        return f"{nome}, {resto}"
    if alerta_id == "tempo_volta" and frase.startswith("Melhor volta,"):
        return frase.replace("Melhor volta,",
                             f"Melhor volta, {nome}:", 1)
    # ultima_volta_corrida / melhor_volta: vocativo no fim
    if frase.endswith((".", "!")):
        return f"{frase[:-1]}, {nome}{frase[-1]}"
    return f"{frase}, {nome}."


def aplicar_nome_piloto_alertas(alertas, nome_exibicao):
    """Põe o nome do piloto nos alertas de ALERTAS_COM_NOME_PILOTO.

    A frase original (sem nome) vai em ``dados.frase_sem_nome`` e o
    nome em ``dados.nome_piloto``: na voz gravada, se a frase com nome
    não tiver áudio/trechos nessa voz, toca a genérica sem nome na
    MESMA voz (nunca mistura vozes no meio da frase). Sem nome, os
    alertas voltam intactos.
    """
    nome = limpar_nome_piloto(nome_exibicao)
    if not nome:
        return alertas
    for alerta in alertas or []:
        if not isinstance(alerta, dict):
            continue
        id_ = alerta.get("id")
        frase = alerta.get("frase") or alerta.get("mensagem") or ""
        eh_melhor_volta = id_ == "tempo_volta" \
            and str(frase).startswith("Melhor volta,")
        if id_ not in ALERTAS_COM_NOME_PILOTO and not eh_melhor_volta:
            continue
        com_nome = _frase_com_nome(id_, frase, nome)
        if com_nome == frase:
            continue
        dados = alerta.get("dados") \
            if isinstance(alerta.get("dados"), dict) else {}
        dados = dict(dados)
        dados.setdefault("frase_sem_nome", frase)
        dados["nome_piloto"] = nome
        alerta["dados"] = dados
        alerta["frase"] = com_nome
        alerta["mensagem"] = com_nome
    return alertas


def _ordenar(carros):
    com_posicao = [c for c in carros if c and c["posicao"] is not None]
    if com_posicao:
        return sorted(com_posicao, key=lambda c: c["posicao"])
    return [c for c in carros if c]


def _mesmo_carro(carro, nome=None, numero=None, posicao=None):
    if nome and carro.get("nome"):
        if str(nome).strip().lower() in str(carro["nome"]).strip().lower():
            return True
    if numero is not None and carro.get("numero") is not None:
        if str(numero).strip().lstrip("#") == str(carro["numero"]).strip().lstrip("#"):
            return True
    if posicao is not None and carro.get("posicao") == posicao:
        return True
    return False


def encontrar_carro(standings, nome=None, numero=None, posicao=None):
    """Encontra um carro nos standings por nome (parcial), número ou posição."""
    carros = _ordenar([normalizar_carro(i) for i in (standings or [])])
    for carro in carros:
        if _mesmo_carro(carro, nome=nome, numero=numero, posicao=posicao):
            return carro
    return None


def _gap_entre_vizinhos(frente, tras):
    """Gap (s) entre dois carros consecutivos; tras atrás de frente."""
    if frente is None or tras is None:
        return None
    if tras.get("intervalo_s") is not None:
        return abs(tras["intervalo_s"])
    if frente.get("gap_lider_s") is not None and tras.get("gap_lider_s") is not None:
        return abs(tras["gap_lider_s"] - frente["gap_lider_s"])
    return None


# --------------------------------------------------------------------------
# Posição e gaps SEMPRE dentro da categoria (classe) do piloto
# --------------------------------------------------------------------------
# A lista geral só serve para identificar o carro, para o gap de tempo
# real do jogador marcado e para o multiclasse (classe rápida/lenta).
# Posição falada/mostrada e gap frente/trás são da categoria: carro de
# outra classe entre dois da mesma classe não conta como vizinho.

_SINONIMOS_CLASSE = {
    "hypercar": "hypercar", "hyper": "hypercar", "lmh": "hypercar",
    "lmdh": "hypercar", "lmgt3": "lmgt3", "gt3": "lmgt3",
    "lmp2": "lmp2", "lmp3": "lmp3", "gte": "gte",
}
_CLASSE_DESCONHECIDA = {"", "desconhecida", "desconhecido", "unknown",
                        "semclasse", "none", "null", "na", "nd"}


def normalizar_classe(classe):
    """Classe comparável: minúscula, sem acento/espaço/símbolo, com
    sinônimos do LMU (LMH/LMDh = Hypercar, GT3 = LMGT3).

    Devolve None para classe ausente/desconhecida — nesse caso posição
    na categoria é nao_disponivel, nunca a posição geral disfarçada.
    """
    if classe is None:
        return None
    texto = unicodedata.normalize("NFKD", str(classe))
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = re.sub(r"[^a-z0-9]", "", texto.lower())
    if texto in _CLASSE_DESCONHECIDA:
        return None
    return _SINONIMOS_CLASSE.get(texto, texto)


def _carros_ordenados(standings):
    return _ordenar([normalizar_carro(i) for i in (standings or [])])


def _indice_carro(carros, nome=None, numero=None, posicao=None):
    for i, carro in enumerate(carros):
        if _mesmo_carro(carro, nome=nome, numero=numero, posicao=posicao):
            return i
    return None


def _lista_classe(carros, indice_piloto, classe_ref):
    """[(índice geral, carro)] só da classe, na ordem geral.

    O piloto entra mesmo se a linha dele nos standings não trouxer a
    classe (classe conhecida por outra fonte, ex.: telemetria).
    """
    lista = []
    for i, carro in enumerate(carros):
        if i == indice_piloto or normalizar_classe(carro.get("classe")) == classe_ref:
            lista.append((i, carro))
    return lista


def _posicao_na_classe(carros, indice, classe_conhecida=None):
    """(posicao_classe, total_classe, classe_exibida, motivo)."""
    if indice is None or not (0 <= indice < len(carros)):
        return None, None, None, "piloto não encontrado nos standings"
    carro = carros[indice]
    classe_ref = normalizar_classe(classe_conhecida) \
        or normalizar_classe(carro.get("classe"))
    if classe_ref is None:
        return None, None, None, ("classe do piloto desconhecida; "
                                  "posição na categoria não disponível")
    lista = _lista_classe(carros, indice, classe_ref)
    posicao = next(n for n, (i, _c) in enumerate(lista, start=1)
                   if i == indice)
    exibida = carro.get("classe") or classe_conhecida
    return posicao, len(lista), exibida, None


def filtrar_standings_classe(standings, classe):
    """Standings normalizados só da classe pedida, na ordem geral."""
    classe_ref = normalizar_classe(classe)
    if classe_ref is None:
        return []
    return [c for c in _carros_ordenados(standings)
            if normalizar_classe(c.get("classe")) == classe_ref]


def posicao_classe(standings, nome=None, numero=None, posicao=None,
                   classe=None):
    """Posição do carro dentro da categoria dele.

    ``posicao`` (se usada para identificar) é a posição GERAL da fonte;
    o resultado ``posicao_classe`` é só entre carros da mesma classe.
    Classe desconhecida: ``disponivel`` False e posição None — nunca
    devolve a geral como se fosse da categoria.
    """
    carros = _carros_ordenados(standings)
    indice = _indice_carro(carros, nome=nome, numero=numero, posicao=posicao)
    if indice is None:
        return {"disponivel": False, "posicao_classe": None,
                "total_classe": None, "classe": classe,
                "posicao_geral": None, "piloto": None,
                "motivo": "piloto não encontrado nos standings"}
    pos, total, exibida, motivo = _posicao_na_classe(carros, indice, classe)
    piloto = carros[indice]
    return {"disponivel": pos is not None, "posicao_classe": pos,
            "total_classe": total, "classe": exibida,
            "posicao_geral": piloto.get("posicao"), "piloto": piloto,
            "motivo": motivo}


def _gap_entre_indices(carros, idx_frente, idx_tras):
    """Gap de tempo real entre dois carros (não necessariamente
    vizinhos na lista geral): diferença do gap p/ líder, ou soma dos
    intervalos de todos os carros entre eles. Intervalo do carro de
    trás sozinho só vale se forem vizinhos gerais — com outra classe
    no meio, ele mede até o carro da outra classe, não até o da frente
    na categoria."""
    if idx_frente is None or idx_tras is None or idx_frente >= idx_tras:
        return None
    frente, tras = carros[idx_frente], carros[idx_tras]
    if frente.get("gap_lider_s") is not None \
            and tras.get("gap_lider_s") is not None:
        return abs(tras["gap_lider_s"] - frente["gap_lider_s"])
    intervalos = [carros[i].get("intervalo_s")
                  for i in range(idx_frente + 1, idx_tras + 1)]
    if intervalos and all(v is not None for v in intervalos):
        return sum(abs(v) for v in intervalos)
    return None


def gap_frente_tras(standings, piloto_nome=None, piloto_numero=None,
                    piloto_posicao=None, somente_classe=False,
                    piloto_classe=None):
    """Gap para o carro da frente e para o de trás, a partir dos standings.

    Com ``somente_classe=True`` (o uso do coletor/alertas), frente/trás
    são os vizinhos DENTRO da categoria do piloto: carro de outra
    classe entre eles não conta, e o gap é o tempo real até o vizinho
    da classe. Classe desconhecida nesse modo: gaps None com motivo
    (nunca cai para a lista geral). Sem o parâmetro, mantém o
    comportamento antigo (vizinhos da lista geral) por compatibilidade
    com testes/chamadores legados; ``gap_frente_tras_classe`` é o
    atalho do modo categoria.

    Aceita standings com ``gap`` (para o líder) ou ``intervalo`` (para o
    carro da frente), com nomes de campo em português ou inglês.
    ``piloto_posicao``, se usada, é a posição geral da fonte (só para
    identificar o carro).
    """
    carros = _carros_ordenados(standings)
    indice = _indice_carro(carros, nome=piloto_nome, numero=piloto_numero,
                           posicao=piloto_posicao)
    escopo = "classe" if somente_classe else "geral"
    if indice is None:
        return {"piloto": None, "carro_frente": None, "carro_tras": None,
                "gap_frente_s": None, "gap_tras_s": None, "escopo": escopo,
                "classe": piloto_classe, "posicao_classe": None,
                "total_classe": None, "posicao_geral": None,
                "motivo": "piloto não encontrado nos standings"}
    piloto = carros[indice]
    pos_classe, total_classe, classe_exibida, motivo_classe = \
        _posicao_na_classe(carros, indice, piloto_classe)
    base = {"piloto": piloto, "escopo": escopo, "classe": classe_exibida,
            "posicao_classe": pos_classe, "total_classe": total_classe,
            "posicao_geral": piloto.get("posicao")}
    if somente_classe and pos_classe is None:
        return {**base, "carro_frente": None, "carro_tras": None,
                "gap_frente_s": None, "gap_tras_s": None,
                "motivo": motivo_classe}
    if somente_classe:
        classe_ref = normalizar_classe(piloto_classe) \
            or normalizar_classe(piloto.get("classe"))
        lista = _lista_classe(carros, indice, classe_ref)
        lugar = next(n for n, (i, _c) in enumerate(lista) if i == indice)
        idx_frente = lista[lugar - 1][0] if lugar > 0 else None
        idx_tras = lista[lugar + 1][0] if lugar + 1 < len(lista) else None
        # posição na classe de cada vizinho, p/ quem mostra o gap
        for idx_vizinho, pos_vizinho in (
                (idx_frente, pos_classe - 1), (idx_tras, pos_classe + 1)):
            if idx_vizinho is not None:
                carros[idx_vizinho]["posicao_classe"] = pos_vizinho
                carros[idx_vizinho]["total_classe"] = total_classe
    else:
        idx_frente = indice - 1 if indice > 0 else None
        idx_tras = indice + 1 if indice + 1 < len(carros) else None
    piloto["posicao_classe"] = pos_classe
    piloto["total_classe"] = total_classe
    return {
        **base,
        "carro_frente": carros[idx_frente] if idx_frente is not None else None,
        "carro_tras": carros[idx_tras] if idx_tras is not None else None,
        "gap_frente_s": _gap_entre_indices(carros, idx_frente, indice),
        "gap_tras_s": _gap_entre_indices(carros, indice, idx_tras),
        "motivo": None,
    }


def gap_frente_tras_classe(standings, piloto_nome=None, piloto_numero=None,
                           piloto_posicao=None, piloto_classe=None):
    """Gap frente/trás só dentro da categoria do piloto (ver
    ``gap_frente_tras`` com ``somente_classe=True``)."""
    return gap_frente_tras(standings, piloto_nome=piloto_nome,
                           piloto_numero=piloto_numero,
                           piloto_posicao=piloto_posicao,
                           somente_classe=True, piloto_classe=piloto_classe)


def gap_para_marcado(standings, piloto_nome=None, piloto_posicao=None,
                     marcado_nome=None, marcado_numero=None,
                     piloto_classe=None):
    """Gap com sinal para o jogador marcado.

    Positivo = marcado à frente do piloto; negativo = marcado atrás.
    O gap é o tempo real entre os dois carros (mesmo de classes
    diferentes); já a posição do marcado devolvida é a dele DENTRO da
    categoria dele (``posicao_classe_marcado``/``total_classe_marcado``),
    e a do piloto idem. Usa gap para o líder quando existe; senão soma
    os intervalos entre os dois carros.
    """
    carros = _carros_ordenados(standings)
    idx_piloto = _indice_carro(carros, nome=piloto_nome,
                               posicao=piloto_posicao)
    idx_marcado = _indice_carro(carros, nome=marcado_nome,
                                numero=marcado_numero)
    piloto = carros[idx_piloto] if idx_piloto is not None else None
    marcado = carros[idx_marcado] if idx_marcado is not None else None
    pos_piloto, total_piloto, classe_piloto, _m = (
        _posicao_na_classe(carros, idx_piloto, piloto_classe)
        if idx_piloto is not None else (None, None, piloto_classe, None))
    pos_marcado, total_marcado, classe_marcado, _m2 = (
        _posicao_na_classe(carros, idx_marcado)
        if idx_marcado is not None else (None, None, None, None))
    if marcado is not None:
        marcado["posicao_classe"] = pos_marcado
        marcado["total_classe"] = total_marcado
    info_classe = {
        "posicao_classe_marcado": pos_marcado,
        "total_classe_marcado": total_marcado,
        "classe_marcado": classe_marcado,
        "posicao_geral_marcado": marcado.get("posicao") if marcado else None,
        "posicao_classe_piloto": pos_piloto,
        "total_classe_piloto": total_piloto,
        "classe_piloto": classe_piloto,
    }
    if piloto is None or marcado is None or idx_piloto == idx_marcado:
        return {"marcado": marcado, "gap_marcado_s": None,
                "relacao": None, **info_classe,
                "motivo": "piloto ou marcado não encontrado nos standings"}
    relacao = "frente" if idx_marcado < idx_piloto else "tras"
    inicio, fim = sorted((idx_piloto, idx_marcado))
    gap = _gap_entre_indices(carros, inicio, fim)
    if gap is not None and relacao == "tras":
        gap = -gap
    return {"marcado": marcado, "gap_marcado_s": gap, "relacao": relacao,
            **info_classe,
            "motivo": None if gap is not None else "standings sem gap/intervalo em segundos"}


# --------------------------------------------------------------------------
# Tendência, ritmo e consumo
# --------------------------------------------------------------------------

def tendencia_gap(historico):
    """Tendência de um gap a partir do histórico [(volta, gap_s), ...].

    Aceita também lista de dicionários {"volta": x, "gap_s": y}.
    Regressão linear simples: devolve s/volta (negativo = fechando) e,
    se estiver fechando, em quantas voltas o gap zera nesse ritmo.
    """
    pontos = []
    for item in historico or []:
        if isinstance(item, dict):
            volta = para_float(_primeiro(item, ("volta", "lap", "voltas")))
            gap = para_float(_primeiro(item, ("gap_s", "gap", "gap_marcado_s",
                                              "gap_frente_s", "gap_tras_s")))
        else:
            try:
                volta, gap = para_float(item[0]), para_float(item[1])
            except (TypeError, IndexError):
                continue
        if volta is not None and gap is not None:
            pontos.append((volta, gap))
    pontos.sort()
    # uma leitura por volta: fica a última de cada volta
    por_volta = {}
    for volta, gap in pontos:
        por_volta[volta] = gap
    pontos = sorted(por_volta.items())
    if len(pontos) < 2:
        return {"s_por_volta": None, "voltas_para_alcancar": None,
                "classificacao": "sem dados", "amostras": len(pontos),
                "gap_atual_s": pontos[-1][1] if pontos else None}
    n = len(pontos)
    media_x = sum(p[0] for p in pontos) / n
    media_y = sum(p[1] for p in pontos) / n
    denominador = sum((p[0] - media_x) ** 2 for p in pontos)
    if denominador == 0:
        return {"s_por_volta": None, "voltas_para_alcancar": None,
                "classificacao": "sem dados", "amostras": n,
                "gap_atual_s": pontos[-1][1]}
    inclinacao = sum((p[0] - media_x) * (p[1] - media_y) for p in pontos) / denominador
    gap_atual = pontos[-1][1]
    voltas_para_alcancar = None
    # só faz sentido "alcançar" quem está à frente (gap positivo) fechando
    if gap_atual > 0 and inclinacao < -0.01:
        voltas_para_alcancar = gap_atual / abs(inclinacao)
    if inclinacao < -0.05:
        classificacao = "aproximando"
    elif inclinacao > 0.05:
        classificacao = "afastando"
    else:
        classificacao = "estavel"
    return {"s_por_volta": round(inclinacao, 3),
            "voltas_para_alcancar": (round(voltas_para_alcancar, 1)
                                     if voltas_para_alcancar is not None else None),
            "classificacao": classificacao, "amostras": n,
            "gap_atual_s": gap_atual}


def ritmo_voltas(voltas):
    """Ritmo médio/mediano das voltas válidas.

    Aceita lista de segundos ou de dicionários
    {"tempo_s": x, "valida": bool}. Voltas marcadas inválidas, vazias
    ou <= 0 são ignoradas.
    """
    tempos = []
    for item in voltas or []:
        if isinstance(item, dict):
            if item.get("valida") is False or item.get("valid") is False:
                continue
            tempo = para_float(_primeiro(item, ("tempo_s", "tempo", "time", "lap_time")))
        else:
            tempo = para_float(item)
        if tempo is not None and tempo > 0:
            tempos.append(tempo)
    if not tempos:
        return {"media_s": None, "mediana_s": None, "melhor_s": None, "quantidade": 0}
    return {"media_s": round(statistics.fmean(tempos), 3),
            "mediana_s": round(statistics.median(tempos), 3),
            "melhor_s": min(tempos), "quantidade": len(tempos)}


def consumo_por_volta(leituras):
    """Consumo por volta a partir de leituras [(volta, quantidade), ...].

    Serve para combustível (litros) e para energia virtual (% ou fração),
    desde que a unidade seja a mesma em todas as leituras.

    Rejeita, com motivo registrado:
    - reabastecimento/recarga (quantidade sobe entre leituras);
    - reset de sessão (volta volta para trás ou salta de forma absurda);
    - volta atípica (delta muito fora da mediana dos demais: volta de
      entrada/saída de box, safety car, erro de leitura etc.).
    """
    pontos = []
    for item in leituras or []:
        if isinstance(item, dict):
            volta = para_float(_primeiro(item, ("volta", "lap", "voltas")))
            qtd = para_float(_primeiro(item, ("quantidade", "litros", "valor",
                                              "combustivel_l", "energia_pct", "fracao")))
        else:
            try:
                volta, qtd = para_float(item[0]), para_float(item[1])
            except (TypeError, IndexError):
                continue
        if volta is not None and qtd is not None:
            pontos.append((volta, qtd))
    pontos.sort()
    candidatos = []   # (delta_por_volta, volta_final)
    rejeitadas = []
    for (v0, q0), (v1, q1) in zip(pontos, pontos[1:]):
        if v1 <= v0:
            rejeitadas.append({"volta": v1, "motivo": "reset de sessão (volta não avançou)"})
            continue
        if v1 - v0 > 5:
            rejeitadas.append({"volta": v1, "motivo": "salto de voltas sem leitura (reset?)"})
            continue
        delta = (q0 - q1) / (v1 - v0)
        if delta < 0:
            rejeitadas.append({"volta": v1, "motivo": "reabastecimento/recarga"})
            continue
        if delta == 0:
            rejeitadas.append({"volta": v1, "motivo": "sem consumo (leitura repetida?)"})
            continue
        candidatos.append((delta, v1))
    if not candidatos:
        return {"consumo_por_volta": None, "media": None, "amostras_usadas": 0,
                "rejeitadas": rejeitadas}
    mediana = statistics.median(d for d, _ in candidatos)
    usados = []
    for delta, volta in candidatos:
        if mediana > 0 and (delta > 2.5 * mediana or delta < 0.3 * mediana):
            rejeitadas.append({"volta": volta, "motivo": "volta atípica",
                               "delta": round(delta, 4)})
        else:
            usados.append(delta)
    if not usados:
        usados = [d for d, _ in candidatos]
    return {"consumo_por_volta": round(statistics.median(usados), 4),
            "media": round(statistics.fmean(usados), 4),
            "amostras_usadas": len(usados), "rejeitadas": rejeitadas}


def voltas_restantes(quantidade, consumo, reserva_voltas=0):
    """Quantas voltas a quantidade atual rende, já descontada a reserva."""
    quantidade = para_float(quantidade)
    consumo = para_float(consumo)
    if quantidade is None or consumo is None or consumo <= 0:
        return {"voltas": None, "voltas_completas": None}
    voltas = quantidade / consumo - (reserva_voltas or 0)
    return {"voltas": round(voltas, 2),
            "voltas_completas": int(math.floor(max(voltas, 0)))}


def janela_pit(volta_atual, voltas_ate_acabar, voltas_totais=None,
               capacidade_voltas=None, reserva_voltas=1):
    """Janela de parada: volta mais cedo e mais tarde para o pit.

    - Mais tarde: última volta antes de o combustível/energia acabar,
      mantendo ``reserva_voltas`` de margem.
    - Mais cedo: se soubermos o total de voltas e quantas voltas um
      tanque/carga cheia rende, é a volta a partir da qual uma parada
      só já chega ao fim; sem esses dados, é a volta atual.
    - Se o que resta já chega ao fim da corrida, pit não é necessário.
    """
    if volta_atual is None or voltas_ate_acabar is None:
        return {"necessario": None, "volta_mais_cedo": None, "volta_mais_tarde": None,
                "motivo": "faltam volta atual ou autonomia"}
    mais_tarde = int(volta_atual + math.floor(voltas_ate_acabar - (reserva_voltas or 0)))
    if voltas_totais is not None and volta_atual + voltas_ate_acabar >= voltas_totais:
        return {"necessario": False, "volta_mais_cedo": None, "volta_mais_tarde": None,
                "motivo": "autonomia chega ao fim da corrida"}
    mais_cedo = int(volta_atual)
    if voltas_totais is not None and capacidade_voltas:
        mais_cedo = max(int(volta_atual),
                        int(math.ceil(voltas_totais - capacidade_voltas)))
    return {"necessario": True, "volta_mais_cedo": mais_cedo,
            "volta_mais_tarde": max(mais_tarde, mais_cedo), "motivo": None}


# --------------------------------------------------------------------------
# Estratégia por duração de corrida
# --------------------------------------------------------------------------

def estrategia_por_duracao(duracao_min=None, duracao_s=None, pace_s=None,
                           pace_lider_s=None, consumo_l_por_volta=None,
                           ve_por_volta_pct=None, fuel_ratio=None,
                           reserva_voltas=1, volta_formacao=False,
                           formacao_equivalente_volta=FORMACAO_EQUIVALENTE_VOLTA):
    """Combustível e energia virtual para uma corrida por tempo.

    Volta final pelo líder: numa corrida por tempo, quando o relógio
    zera o líder completa a volta em que está e todo mundo termina
    essa volta. Por isso o número de voltas da corrida é estimado pelo
    ritmo do líder (ou pelo seu pace, se o do líder não for conhecido):

        voltas_corrida = ceil(duracao / pace_lider)

    E o planejamento pelo PIOR caso soma uma volta de margem — a volta
    final pode cair "uma a mais" se o líder andar um pouco mais rápido
    que o estimado, ou se você tomar uma volta do líder no fim:

        voltas_planejamento = ceil((duracao + pace_lider) / pace)

    ou ``voltas_corrida + reserva_voltas``, o que for maior. É sobre
    ``voltas_planejamento`` (mais a volta de formação, que consome só
    uma fração de volta) que combustível e VE são calculados. Assim,
    no exemplo de referência — 35 min, pace 1:50.3 (110,3 s),
    3,3 L/volta, VE 4%/volta — saem 20 voltas de corrida, planejamento
    de 21 voltas, ~70 L e ~85% de VE.

    ``fuel_ratio`` (ex.: 0,80) é a relação combustível/VE do carro:
    litros ≈ fuel_ratio × VE%. Se só um dos consumos for conhecido, o
    outro é derivado por essa relação e marcado como estimado.
    """
    if duracao_s is None and duracao_min is not None:
        duracao_s = float(duracao_min) * 60
    if not duracao_s or not pace_s:
        return {"motivo": "faltam duração ou pace para calcular a estratégia"}
    pace_lider = pace_lider_s or pace_s
    voltas_corrida = int(math.ceil(duracao_s / pace_lider))
    pior_caso = int(math.ceil((duracao_s + pace_lider) / pace_s))
    voltas_planejamento = max(pior_caso, voltas_corrida + int(reserva_voltas or 0))
    formacao = formacao_equivalente_volta if volta_formacao else 0.0
    voltas_equivalentes = voltas_planejamento + formacao

    consumo_l = para_float(consumo_l_por_volta)
    ve_pct = para_float(ve_por_volta_pct)
    estimados = []
    if consumo_l is None and ve_pct is not None and fuel_ratio:
        consumo_l = ve_pct * float(fuel_ratio)
        estimados.append("consumo_l_por_volta derivado do fuel_ratio")
    if ve_pct is None and consumo_l is not None and fuel_ratio:
        ve_pct = consumo_l / float(fuel_ratio)
        estimados.append("ve_por_volta_pct derivado do fuel_ratio")

    combustivel_l = (round(voltas_equivalentes * consumo_l, 1)
                     if consumo_l is not None else None)
    ve_total_pct = (round(voltas_equivalentes * ve_pct, 1)
                    if ve_pct is not None else None)
    return {
        "duracao_s": duracao_s,
        "pace_s": pace_s,
        "pace_lider_s": pace_lider,
        "voltas_corrida_estimadas": voltas_corrida,
        "voltas_planejamento_pior_caso": voltas_planejamento,
        "reserva_voltas": reserva_voltas,
        "volta_formacao": bool(volta_formacao),
        "combustivel_recomendado_l": combustivel_l,
        "energia_virtual_recomendada_pct": ve_total_pct,
        "consumo_l_por_volta": consumo_l,
        "ve_por_volta_pct": ve_pct,
        "fuel_ratio": fuel_ratio,
        "estimados": estimados,
        "motivo": None,
    }


# --------------------------------------------------------------------------
# Alertas do jogador marcado
# --------------------------------------------------------------------------

def alertas_marcado(atual, anterior=None, config=None, tendencia_s_por_volta=None):
    """Alertas sobre o jogador marcado, comparando com a leitura anterior.

    ``atual``/``anterior``: {"nome", "gap_s" (com sinal: + à frente,
    - atrás), "nos_boxes"}. ``config``: {"gap_abaixo_s", "gap_acima_s",
    "aproximacao_s_por_volta", "avisar_pit_marcado"}.

    Alertas de limiar (gap abaixo/acima) disparam na TRAVESSIA do
    limiar, para não repetir a cada leitura; sem leitura anterior,
    disparam se a condição já estiver valendo.
    """
    config = config or {}
    alertas = []
    if not atual or atual.get("gap_s") is None and not atual.get("nos_boxes"):
        return alertas
    nome = atual.get("nome") or "jogador marcado"
    gap = atual.get("gap_s")
    gap_ant = anterior.get("gap_s") if anterior else None

    def _cruzou(condicao_agora, condicao_antes):
        return condicao_agora and not condicao_antes

    abaixo = config.get("gap_abaixo_s")
    if abaixo is not None and gap is not None:
        agora = abs(gap) < abaixo
        antes = gap_ant is not None and abs(gap_ant) < abaixo
        if _cruzou(agora, antes):
            lado = "à frente" if gap > 0 else "atrás"
            alertas.append({"tipo": "gap_abaixo", "valor_s": round(abs(gap), 2),
                            "mensagem": f"{nome} a {abs(gap):.1f}s {lado} "
                                        f"(abaixo de {abaixo:.1f}s)"})
    acima = config.get("gap_acima_s")
    if acima is not None and gap is not None:
        agora = abs(gap) > acima
        antes = gap_ant is not None and abs(gap_ant) > acima
        if _cruzou(agora, antes):
            lado = "à frente" if gap > 0 else "atrás"
            alertas.append({"tipo": "gap_acima", "valor_s": round(abs(gap), 2),
                            "mensagem": f"{nome} a {abs(gap):.1f}s {lado} "
                                        f"(acima de {acima:.1f}s)"})
    aproximacao = config.get("aproximacao_s_por_volta")
    if (aproximacao is not None and tendencia_s_por_volta is not None
            and gap is not None and gap != 0):
        # gap fechando: tendência com sinal contrário ao do gap
        fechando = (gap > 0 and tendencia_s_por_volta < 0) or \
                   (gap < 0 and tendencia_s_por_volta > 0)
        if fechando and abs(tendencia_s_por_volta) > aproximacao:
            alertas.append({"tipo": "aproximacao",
                            "valor_s_por_volta": round(abs(tendencia_s_por_volta), 2),
                            "mensagem": f"gap para {nome} fechando "
                                        f"{abs(tendencia_s_por_volta):.2f}s por volta"})
    if config.get("avisar_pit_marcado", True) and atual.get("nos_boxes"):
        if not anterior or not anterior.get("nos_boxes"):
            alertas.append({"tipo": "pit_marcado",
                            "mensagem": f"{nome} entrou nos boxes"})
    if gap is not None and gap_ant is not None and gap != 0 and gap_ant != 0:
        if (gap > 0) != (gap_ant > 0):
            lado = "à frente" if gap > 0 else "atrás"
            alertas.append({"tipo": "troca_relacao", "valor_s": round(abs(gap), 2),
                            "mensagem": f"{nome} agora está {lado} de você "
                                        f"({abs(gap):.1f}s)"})
    return alertas


# --------------------------------------------------------------------------
# Estado do carro (dano, pneus, freios, motor, bateria)
# --------------------------------------------------------------------------

_RODAS = {
    "dianteiro_esquerdo": ("dianteiro_esquerdo", "front_left", "fl", "de", "lf"),
    "dianteiro_direito": ("dianteiro_direito", "front_right", "fr", "dd", "rf"),
    "traseiro_esquerdo": ("traseiro_esquerdo", "rear_left", "rl", "te", "lr"),
    "traseiro_direito": ("traseiro_direito", "rear_right", "rr", "td", "rr_"),
}


def _buscar(dicionario, chaves, profundidade=0):
    """Busca recursiva (rasa) da primeira chave presente num dicionário."""
    if not isinstance(dicionario, dict) or profundidade > 3:
        return None
    valor = _primeiro(dicionario, chaves)
    if valor is not None:
        return valor
    for filho in dicionario.values():
        if isinstance(filho, dict):
            valor = _buscar(filho, chaves, profundidade + 1)
            if valor is not None:
                return valor
    return None


def _para_pct(valor):
    """Normaliza fração 0–1 ou percentual 0–100 para percentual."""
    numero = para_float(valor)
    if numero is None:
        return None
    if 0 <= numero <= 1:
        return round(numero * 100, 1)
    return round(numero, 1)


def _normalizar_roda(dados):
    if not isinstance(dados, dict):
        return None
    desgaste = _para_pct(_primeiro(dados, (
        "desgaste_pct", "desgaste", "wear_pct", "wear")))
    if desgaste is None:
        # condição restante (fração 0–1 ou %): desgaste = 100 − restante
        vida = _para_pct(_primeiro(dados, (
            "condicao_restante_fracao", "condicao_restante_pct",
            "condicao_restante", "condicao_fracao",
            "vida_restante_pct", "vida_restante", "remaining_pct",
            "tread_remaining", "remaining")))
        if vida is not None:
            desgaste = round(100 - vida, 1)
    return {
        "temperatura_c": para_float(_primeiro(dados, (
            "temperatura_c", "temperatura_carcaca_c", "temperatura_carcaca",
            "carcass_temperature_c", "temperatura", "temp_c",
            "temperature", "temp"))),
        "desgaste_pct": desgaste,
        "pressao": para_float(_primeiro(dados, (
            "pressao", "pressao_kpa", "pressure", "pressure_kpa", "psi"))),
        "composto": _primeiro(dados, ("composto", "compound", "tipo")),
        "temperatura_freio_c": para_float(_primeiro(dados, (
            "temperatura_freio_c", "temperatura_freio", "brake_temp_c",
            "brake_temperature_c"))),
    }


def _normalizar_pneus(pneus):
    por_roda = {}
    if isinstance(pneus, dict):
        for roda, aliases in _RODAS.items():
            dados = _primeiro(pneus, aliases)
            normalizada = _normalizar_roda(dados) if isinstance(dados, dict) else None
            if normalizada:
                por_roda[roda] = normalizada
        if not por_roda:
            # dicionário único de temperaturas/desgastes por roda, ex.:
            # {"temperaturas": {"fl": 95, ...}} ou valores soltos
            for campo in ("temperaturas", "temperatura", "desgastes", "desgaste",
                          "pressoes", "pressao"):
                sub = pneus.get(campo)
                if isinstance(sub, dict):
                    for roda, aliases in _RODAS.items():
                        valor = _primeiro(sub, aliases)
                        if valor is not None:
                            entrada = por_roda.setdefault(roda, {
                                "temperatura_c": None, "desgaste_pct": None,
                                "pressao": None, "composto": None,
                                "temperatura_freio_c": None})
                            if campo.startswith("temperatura"):
                                entrada["temperatura_c"] = para_float(valor)
                            elif campo.startswith("desgaste"):
                                entrada["desgaste_pct"] = _para_pct(valor)
                            else:
                                entrada["pressao"] = para_float(valor)
        composto_geral = _primeiro(pneus, ("composto", "compound"))
        if composto_geral:
            for entrada in por_roda.values():
                entrada["composto"] = entrada["composto"] or composto_geral
    elif isinstance(pneus, list):
        rodas = list(_RODAS)
        for i, dados in enumerate(pneus[:4]):
            normalizada = _normalizar_roda(dados)
            if normalizada:
                por_roda[rodas[i]] = normalizada
    return por_roda


def _freios_das_rodas(pneus_brutos):
    """Temperatura de freio por roda, quando vem dentro de cada roda."""
    por_roda = {}
    if isinstance(pneus_brutos, dict):
        itens = []
        for roda, aliases in _RODAS.items():
            dados = _primeiro(pneus_brutos, aliases)
            if isinstance(dados, dict):
                itens.append((roda, dados))
    elif isinstance(pneus_brutos, list):
        itens = [(roda, dados) for roda, dados
                 in zip(_RODAS, pneus_brutos) if isinstance(dados, dict)]
    else:
        itens = []
    for roda, dados in itens:
        valor = para_float(_primeiro(dados, (
            "temperatura_freio_c", "temperatura_freio", "brake_temp_c",
            "brake_temperature_c")))
        if valor is not None:
            por_roda[roda] = valor
    return por_roda


def extrair_estado_carro(resumo):
    """Estado do carro a partir do resumo/telemetria, sem inventar nada.

    Procura dano, pneus, freios, motor e bateria nos campos que a fonte
    expuser (resumo.json, telemetria da memória compartilhada ou API).
    O que a fonte não expõe volta ``None`` com ``motivo`` explicando.
    """
    resumo = resumo if isinstance(resumo, dict) else {}
    telemetria = resumo.get("telemetria") if isinstance(resumo.get("telemetria"), dict) else {}
    calculos = resumo.get("calculos") if isinstance(resumo.get("calculos"), dict) else {}
    fontes = [telemetria, resumo]

    def buscar(chaves):
        for fonte in fontes:
            valor = _buscar(fonte, chaves)
            if valor is not None:
                return valor
        return None

    # --- dano por parte ---
    dano_bruto = buscar(("dano", "damage", "danos", "car_damage"))
    por_parte = {}
    if isinstance(dano_bruto, dict):
        for parte, valor in dano_bruto.items():
            pct = _para_pct(valor)
            if pct is not None:
                por_parte[str(parte)] = pct
    elif dano_bruto is not None:
        pct = _para_pct(dano_bruto)
        if pct is not None:
            por_parte["geral"] = pct
    if not por_parte:
        # dano de carroceria em escala 0–2 por posição (lista da fonte):
        # percentual da parte = valor / 2 × 100
        carroceria = buscar(("danos_carroceria_0_a_2", "danos_carroceria",
                             "body_damage_0_a_2"))
        if isinstance(carroceria, list):
            for i, valor in enumerate(carroceria[:8], start=1):
                numero = para_float(valor)
                if numero is not None:
                    por_parte[f"posicao_{i}"] = round(
                        min(max(numero, 0.0), 2.0) / 2 * 100, 1)
    dano = {
        "disponivel": bool(por_parte),
        "por_parte_pct": por_parte or None,
        "maximo_pct": max(por_parte.values()) if por_parte else None,
        "motivo": None if por_parte else
                  "fonte não expõe dano (ative a telemetria/memória compartilhada)",
    }

    # --- pneus ---
    pneus_brutos = resumo.get("pneus")
    if pneus_brutos is None:
        pneus_brutos = telemetria.get("pneus") or calculos.get("pneus")
    por_roda = _normalizar_pneus(pneus_brutos)
    pneus = {
        "disponivel": bool(por_roda),
        "por_roda": por_roda or None,
        "motivo": None if por_roda else "fonte não expõe pneus por roda",
    }

    # --- freios ---
    freios_brutos = buscar(("freios", "brakes", "temperatura_freios",
                            "brake_temperatures", "brake_temp"))
    freios_por_roda = {}
    if isinstance(freios_brutos, dict):
        for roda, aliases in _RODAS.items():
            valor = _primeiro(freios_brutos, aliases)
            if valor is not None:
                freios_por_roda[roda] = para_float(
                    valor.get("temperatura_c") if isinstance(valor, dict) else valor)
    elif isinstance(freios_brutos, list):
        for roda, valor in zip(_RODAS, freios_brutos):
            freios_por_roda[roda] = para_float(valor)
    elif freios_brutos is not None:
        freios_por_roda["geral"] = para_float(freios_brutos)
    # freio pode vir dentro de cada roda (temperatura_freio_c nos pneus)
    for roda, valor in _freios_das_rodas(pneus_brutos).items():
        freios_por_roda.setdefault(roda, valor)
    temps_freio = [v for v in freios_por_roda.values() if v is not None]
    freios = {
        "disponivel": bool(temps_freio),
        "temperatura_max_c": max(temps_freio) if temps_freio else None,
        "por_roda_c": freios_por_roda or None,
        "motivo": None if temps_freio else "fonte não expõe temperatura de freios",
    }

    # --- motor ---
    agua = para_float(buscar(("temperatura_agua_c", "temperatura_agua",
                              "water_temp", "coolant_temp", "engine_water_temp")))
    oleo = para_float(buscar(("temperatura_oleo_c", "temperatura_oleo",
                              "oil_temp", "engine_oil_temp")))
    motor = {
        "disponivel": agua is not None or oleo is not None,
        "temperatura_agua_c": agua,
        "temperatura_oleo_c": oleo,
        "motivo": None if (agua is not None or oleo is not None)
                  else "fonte não expõe temperaturas do motor",
    }

    # --- bateria ---
    bateria_pct = _para_pct(buscar(("bateria_pct", "bateria", "battery_pct",
                                    "battery_charge", "carga_bateria")))
    bateria = {
        "disponivel": bateria_pct is not None,
        "carga_pct": bateria_pct,
        "motivo": None if bateria_pct is not None
                  else "fonte não expõe bateria (ou o carro não tem sistema híbrido)",
    }

    # --- combustível / energia virtual (vindos dos cálculos do coletor) ---
    comb = calculos.get("combustivel") if isinstance(calculos.get("combustivel"), dict) else {}
    ve = calculos.get("energia_virtual") if isinstance(calculos.get("energia_virtual"), dict) else {}
    combustivel = {
        "litros": para_float(comb.get("litros")),
        "fracao_tanque": para_float(comb.get("fracao_tanque")),
        "consumo_l_por_volta": para_float(comb.get("consumo_l_por_volta")),
        "voltas_restantes": para_float(comb.get("voltas_restantes")),
    }
    energia = {
        "fracao": para_float(ve.get("fracao")),
        "pct": (_para_pct(ve.get("fracao")) if ve.get("fracao") is not None else None),
        "consumo_por_volta": para_float(ve.get("consumo_por_volta")),
        "voltas_restantes": para_float(ve.get("voltas_restantes")),
    }
    return {"dano": dano, "pneus": pneus, "freios": freios, "motor": motor,
            "bateria": bateria, "combustivel": combustivel,
            "energia_virtual": energia}


def alertas_condicao(estado, config=None):
    """Alertas de dano/condição crítica, com severidade.

    ``config`` (alertas_condicao do config.json): dano_acima_pct,
    pneu_temp_min_c, pneu_temp_max_c, desgaste_acima_pct,
    freio_temp_max_c, motor_agua_max_c, motor_oleo_max_c,
    combustivel_voltas_abaixo, energia_voltas_abaixo.
    Só alerta sobre o que a fonte realmente expõe.
    """
    config = config or {}
    estado = estado or {}
    alertas = []

    def adicionar(tipo, severidade, mensagem, valor=None, roda=None,
                  parte=None):
        alerta = {"tipo": tipo, "severidade": severidade, "mensagem": mensagem}
        if valor is not None:
            alerta["valor"] = valor
        if roda is not None:
            alerta["roda"] = roda
        if parte is not None:
            alerta["parte"] = parte
        alertas.append(alerta)

    dano = estado.get("dano") or {}
    limite_dano = config.get("dano_acima_pct")
    if limite_dano is not None and dano.get("maximo_pct") is not None:
        if dano["maximo_pct"] > limite_dano:
            parte = max(dano["por_parte_pct"], key=dano["por_parte_pct"].get)
            severidade = "critico" if dano["maximo_pct"] > 2 * limite_dano else "aviso"
            adicionar("dano", severidade,
                      f"dano de {dano['maximo_pct']:.0f}% em {parte} "
                      f"(limite {limite_dano:.0f}%)", dano["maximo_pct"],
                      parte=parte)

    pneus = (estado.get("pneus") or {}).get("por_roda") or {}
    temp_min = config.get("pneu_temp_min_c")
    temp_max = config.get("pneu_temp_max_c")
    desgaste_max = config.get("desgaste_acima_pct")
    for roda, dados in pneus.items():
        temp = dados.get("temperatura_c")
        if temp is not None and temp_max is not None and temp > temp_max:
            adicionar("pneu_quente", "aviso",
                      f"pneu {roda.replace('_', ' ')} a {temp:.0f}°C "
                      f"(acima de {temp_max:.0f}°C)", temp, roda=roda)
        if temp is not None and temp_min is not None and temp < temp_min:
            adicionar("pneu_frio", "info",
                      f"pneu {roda.replace('_', ' ')} a {temp:.0f}°C "
                      f"(abaixo de {temp_min:.0f}°C)", temp, roda=roda)
        desgaste = dados.get("desgaste_pct")
        if desgaste is not None and desgaste_max is not None and desgaste > desgaste_max:
            severidade = "critico" if desgaste > min(desgaste_max + 15, 95) else "aviso"
            adicionar("desgaste_pneu", severidade,
                      f"pneu {roda.replace('_', ' ')} com {desgaste:.0f}% de desgaste "
                      f"(limite {desgaste_max:.0f}%)", desgaste, roda=roda)

    freios = estado.get("freios") or {}
    limite_freio = config.get("freio_temp_max_c")
    if (limite_freio is not None and freios.get("temperatura_max_c") is not None
            and freios["temperatura_max_c"] > limite_freio):
        adicionar("freio_quente", "aviso",
                  f"freios a {freios['temperatura_max_c']:.0f}°C "
                  f"(acima de {limite_freio:.0f}°C)", freios["temperatura_max_c"])

    motor = estado.get("motor") or {}
    for chave, limite_chave, rotulo in (
            ("temperatura_agua_c", "motor_agua_max_c", "água do motor"),
            ("temperatura_oleo_c", "motor_oleo_max_c", "óleo do motor")):
        limite = config.get(limite_chave)
        valor = motor.get(chave)
        if limite is not None and valor is not None and valor > limite:
            adicionar("motor_quente", "critico",
                      f"{rotulo} a {valor:.0f}°C (acima de {limite:.0f}°C)", valor)

    for chave_estado, chave_config, rotulo in (
            ("combustivel", "combustivel_voltas_abaixo", "combustível"),
            ("energia_virtual", "energia_voltas_abaixo", "energia virtual")):
        limite = config.get(chave_config)
        voltas = (estado.get(chave_estado) or {}).get("voltas_restantes")
        if limite is not None and voltas is not None and voltas < limite:
            severidade = "critico" if voltas < 1.5 else "aviso"
            adicionar(f"{chave_estado}_baixo", severidade,
                      f"{rotulo} para {voltas:.1f} voltas "
                      f"(abaixo de {limite:.0f})", voltas)
    return alertas


# --------------------------------------------------------------------------
# Limites de pista (track limits)
# --------------------------------------------------------------------------
# Fonte (memória compartilhada): mTrackLimitsSteps do carro (passos
# usados; pontos × passos por ponto), mTrackLimitsStepsPerPoint e
# mTrackLimitsStepsPerPenalty do scoring info. O coletor principal
# grava isso já traduzido em telemetria.carro.limites_pista; aqui a
# conta é refeita/conferida a partir de qualquer formato da fonte,
# sem inventar: sem passos usados ou sem limiar de penalidade,
# disponivel=False com o motivo.

def _inteiro_nao_negativo(valor):
    numero = para_int(valor)
    return numero if numero is not None and numero >= 0 else None


def _fonte_limites_pista(fonte):
    """Dict com os campos de limites, de qualquer formato da fonte."""
    if not isinstance(fonte, dict):
        return {}
    candidatos = [fonte]
    for chave in ("limites_pista", "track_limits", "limite_pista"):
        if isinstance(fonte.get(chave), dict):
            candidatos.insert(0, fonte[chave])
    telemetria = fonte.get("telemetria") if isinstance(
        fonte.get("telemetria"), dict) else {}
    for base in (telemetria, fonte):
        carro = base.get("carro") if isinstance(base.get("carro"), dict) else {}
        for chave in ("limites_pista", "track_limits", "limite_pista"):
            if isinstance(carro.get(chave), dict):
                candidatos.insert(0, carro[chave])
        candidatos.append(carro)
    candidatos.append(telemetria)
    chaves = ("passos_usados", "mTrackLimitsSteps", "pontos_usados",
              "passos_por_ponto", "mTrackLimitsStepsPerPoint",
              "passos_por_penalidade", "mTrackLimitsStepsPerPenalty",
              "pontos_para_penalidade")
    for candidato in candidatos:
        if isinstance(candidato, dict) and any(
                candidato.get(c) is not None for c in chaves):
            return candidato
    return {}


def avaliar_limites_pista(fonte, config=None):
    """Limites de pista: pontos usados/restantes até a penalidade.

    ``fonte``: resumo/telemetria inteiros, o dict
    ``telemetria.carro.limites_pista`` ou campos soltos
    (passos_usados/passos_por_ponto/passos_por_penalidade, ou os nomes
    crus mTrackLimitsSteps*). ``config`` é aceito por simetria com as
    outras avaliações (limiar de alerta fica no catálogo).

    Devolve disponivel/usados/restantes/para_penalidade/motivo (em
    pontos) mais o detalhe em passos. Limiar de penalidade 0/ausente
    = limites sem penalidade configurada na sessão: indisponível,
    nunca "restam 0" chutado.
    """
    dados = _fonte_limites_pista(fonte)
    passos_usados = _inteiro_nao_negativo(_primeiro(dados, (
        "passos_usados", "mTrackLimitsSteps", "passos", "steps_used")))
    passos_por_ponto = _inteiro_nao_negativo(_primeiro(dados, (
        "passos_por_ponto", "mTrackLimitsStepsPerPoint",
        "steps_per_point")))
    passos_por_penalidade = _inteiro_nao_negativo(_primeiro(dados, (
        "passos_por_penalidade", "mTrackLimitsStepsPerPenalty",
        "steps_per_penalty")))
    pontos_usados = _inteiro_nao_negativo(_primeiro(dados, (
        "pontos_usados", "pontos", "points_used", "usados")))
    if pontos_usados is None and passos_usados is not None \
            and passos_por_ponto:
        pontos_usados = passos_usados // passos_por_ponto
    pontos_para = _inteiro_nao_negativo(_primeiro(dados, (
        "pontos_para_penalidade", "para_penalidade", "points_per_penalty")))
    if not pontos_para and passos_por_penalidade and passos_por_ponto:
        pontos_para = passos_por_penalidade // passos_por_ponto
    if not pontos_para:
        pontos_para = None
    pontos_restantes = _inteiro_nao_negativo(dados.get("pontos_restantes"))
    if pontos_usados is not None and pontos_para is not None:
        pontos_restantes = max(pontos_para - pontos_usados, 0)
    passos_restantes = None
    if passos_usados is not None and passos_por_penalidade:
        passos_restantes = max(passos_por_penalidade - passos_usados, 0)
    disponivel = pontos_usados is not None and pontos_para is not None
    if disponivel:
        motivo = None
    elif passos_usados is None and pontos_usados is None:
        motivo = ("fonte não expõe limites de pista "
                  "(mTrackLimitsSteps ausente)")
    elif not passos_por_penalidade and pontos_para is None:
        motivo = ("fonte não expõe o limiar de penalidade de limites "
                  "de pista (mTrackLimitsStepsPerPenalty ausente ou 0)")
    else:
        motivo = ("fonte não expõe passos por ponto de limites de "
                  "pista (mTrackLimitsStepsPerPoint ausente ou 0)")
    return {"disponivel": disponivel,
            "usados": pontos_usados, "restantes": pontos_restantes,
            "para_penalidade": pontos_para, "motivo": motivo,
            "passos_usados": passos_usados,
            "passos_por_ponto": passos_por_ponto or None,
            "passos_por_penalidade": passos_por_penalidade,
            "pontos_usados": pontos_usados,
            "pontos_para_penalidade": pontos_para,
            "pontos_restantes": pontos_restantes,
            "passos_restantes": passos_restantes}


# --------------------------------------------------------------------------
# Eventos da sessão (detecção por diferença entre coletas)
# --------------------------------------------------------------------------

def _setores_amarelos(valor):
    """Setores amarelos como lista de ints, de lista ou dict da fonte.

    Aceita [2], ["setor 2"], {"2": "amarela"}, {"setor_3": True} e itens
    dict {"setor": 2, "bandeira": "amarela"}. Sem número legível, o setor
    não entra (não chutamos qual é).
    """
    setores = []

    def registrar(bruto):
        numero = para_int(bruto)
        if numero is None and bruto is not None:
            achado = re.search(r"\d+", str(bruto))
            numero = int(achado.group()) if achado else None
        if numero is not None and numero not in setores:
            setores.append(numero)

    if isinstance(valor, dict):
        for chave, estado in valor.items():
            texto = str(estado).lower()
            if estado is True or "amarel" in texto or "yellow" in texto:
                registrar(chave)
    elif isinstance(valor, list):
        for item in valor:
            if isinstance(item, dict):
                estado = _primeiro(item, ("bandeira", "estado", "flag"))
                if estado is None or estado is True or \
                        "amarel" in str(estado).lower() or \
                        "yellow" in str(estado).lower():
                    registrar(_primeiro(item, ("setor", "sector", "numero")))
            else:
                registrar(item)
    return sorted(setores)


def _fase_sessao(retrato):
    """Fase da sessão normalizada: formacao/contagem/verde/outra/None.

    Aceita ``fase_codigo`` numérico (convenção rF2/LMU: 3 = volta de
    formação, 4 = contagem da largada, 5 = bandeira verde) e texto em
    ``fase``. Código/texto desconhecido devolve "outra"; sem dado, None.
    """
    if not isinstance(retrato, dict):
        return None
    codigo = para_int(retrato.get("fase_codigo"))
    if codigo is not None:
        return {3: "formacao", 4: "contagem", 5: "verde"}.get(codigo, "outra")
    texto = str(retrato.get("fase") or "").strip().lower()
    if not texto:
        return None
    if "formac" in texto or "formation" in texto:
        return "formacao"
    if "contagem" in texto or "countdown" in texto or "largada" in texto:
        return "contagem"
    if "verde" in texto or "green" in texto or "corrida" in texto \
            or "race" in texto:
        return "verde"
    return "outra"


def _chuva_0_a_1(retrato):
    """Intensidade de chuva 0–1 do retrato/clima, ou None sem o dado."""
    if not isinstance(retrato, dict):
        return None
    valor = para_float(_primeiro(retrato, (
        "chuva_0_a_1", "chuva_fracao", "intensidade_chuva",
        "rain_0_a_1", "rain_intensity")))
    if valor is None and isinstance(retrato.get("clima"), dict):
        valor = _chuva_0_a_1(retrato["clima"])
    if valor is None:
        return None
    return min(max(valor, 0.0), 1.0)


def detectar_eventos(anterior, atual):
    """Eventos a partir da diferença entre dois retratos da sessão.

    Cada retrato pode trazer: bandeira, bandeiras_setor (lista/dict),
    safety_car, fcy, nos_boxes, marcado_nos_boxes, marcado_nome,
    penalidades (número ou lista), incidentes (número ou lista), clima
    (texto ou dict), chuva_0_a_1, posicao, volta, ultima_volta_s,
    melhor_volta_s, pit_aberto (bool/None), fase_codigo/fase,
    volta_formacao, largada, ultima_volta_corrida, posicao_classe
    (posição na categoria; ``posicao`` do retrato já é a da classe) e
    limites_pista/limites_pista_passos/limites_pista_pontos.

    Todo evento traz ``dados`` (dict, pode ser vazio) com os números por
    trás do ``detalhe`` — setores amarelos, posição nova, tempos da
    volta etc. — para o alerta falar o número certo sem reler o texto.

    Campo ausente (None) nos dois retratos = fonte não expõe: nenhum
    evento é inventado (o coletor registra isso em nao_disponivel).
    Sem retrato anterior, nenhum evento é gerado (é a primeira coleta).
    Troca de posição gera ``posicao_ganha``/``posicao_perdida`` e mantém
    ``troca_posicao`` por compatibilidade com quem já lê esse tipo.
    """
    if not anterior or not atual:
        return []
    eventos = []

    def adicionar(tipo, detalhe, dados=None):
        eventos.append({"tipo": tipo, "detalhe": detalhe,
                        "dados": dados or {}})

    # bandeira geral / setores
    if atual.get("bandeira") is not None and atual["bandeira"] != anterior.get("bandeira"):
        adicionar("bandeira", f"bandeira: {anterior.get('bandeira')} -> {atual['bandeira']}",
                  {"anterior": anterior.get("bandeira"),
                   "atual": atual["bandeira"]})
    setores_ant = anterior.get("bandeiras_setor")
    setores_atu = atual.get("bandeiras_setor")
    if setores_atu is not None and setores_atu != setores_ant:
        amarelos = _setores_amarelos(setores_atu)
        if amarelos:
            adicionar("bandeira_amarela_setor",
                      f"amarela no(s) setor(es): {', '.join(map(str, amarelos))}",
                      {"setores": amarelos})
        elif setores_ant:
            adicionar("bandeira_amarela_fim", "amarela de setor encerrada",
                      {"setores_anteriores": _setores_amarelos(setores_ant)})

    # safety car / FCY
    for campo, rotulo in (("safety_car", "safety car"), ("fcy", "FCY")):
        if atual.get(campo) is not None and bool(atual[campo]) != bool(anterior.get(campo)):
            adicionar(campo, f"{rotulo} {'acionado' if atual[campo] else 'encerrado'}",
                      {"ativo": bool(atual[campo])})

    # pit aberto/fechado (só com estado anterior conhecido: pit aberto é
    # o estado normal da corrida, não é notícia na primeira leitura)
    if atual.get("pit_aberto") is not None \
            and anterior.get("pit_aberto") is not None \
            and bool(atual["pit_aberto"]) != bool(anterior["pit_aberto"]):
        if atual["pit_aberto"]:
            adicionar("pit_aberto", "boxes abertos", {"pit_aberto": True})
        else:
            adicionar("pit_fechado", "boxes fechados", {"pit_aberto": False})

    # formação / largada: booleanos explícitos ou transição de fase
    fase_ant, fase_atu = _fase_sessao(anterior), _fase_sessao(atual)
    dados_fase = {"fase_codigo_anterior": anterior.get("fase_codigo"),
                  "fase_codigo": atual.get("fase_codigo"),
                  "fase_anterior": fase_ant, "fase": fase_atu}
    formacao_agora = atual.get("volta_formacao") is True or fase_atu == "formacao"
    formacao_antes = anterior.get("volta_formacao") is True \
        or fase_ant == "formacao"
    formacao_conhecida_antes = anterior.get("volta_formacao") is not None \
        or fase_ant is not None
    if formacao_agora and not formacao_antes and formacao_conhecida_antes:
        adicionar("volta_formacao", "volta de formação", dict(dados_fase))
    largada_explicita = atual.get("largada") is True \
        and anterior.get("largada") is False
    largada_por_fase = fase_atu == "verde" and fase_ant in ("formacao",
                                                            "contagem")
    if largada_explicita or largada_por_fase:
        adicionar("largada", "largada", dict(dados_fase))

    # última volta da corrida (transição para True com anterior conhecido)
    if atual.get("ultima_volta_corrida") is True \
            and anterior.get("ultima_volta_corrida") is False:
        adicionar("ultima_volta_corrida", "última volta da corrida", {
            "volta": atual.get("volta"),
            "tempo_restante_s": atual.get("tempo_restante_s"),
            "voltas_restantes": atual.get("voltas_restantes")})

    # pit do piloto e do marcado
    for campo, quem in (("nos_boxes", "piloto"), ("marcado_nos_boxes",
                                                  atual.get("marcado_nome") or "marcado")):
        if atual.get(campo) is not None and bool(atual[campo]) != bool(anterior.get(campo)):
            dados = {"quem": "piloto" if campo == "nos_boxes" else "marcado",
                     "nome": None if campo == "nos_boxes"
                     else atual.get("marcado_nome")}
            if atual[campo]:
                adicionar("entrada_pit", f"{quem} entrou nos boxes", dados)
            else:
                adicionar("saida_pit", f"{quem} saiu dos boxes", dados)

    # penalidades e incidentes
    for campo, rotulo in (("penalidades", "penalidade"), ("incidentes", "incidente")):
        antes, agora = anterior.get(campo), atual.get(campo)
        if agora is None or agora == antes:
            continue
        n_antes = len(antes) if isinstance(antes, list) else para_float(antes) or 0
        n_agora = len(agora) if isinstance(agora, list) else para_float(agora) or 0
        if n_agora > n_antes:
            adicionar(rotulo, f"nova {rotulo} registrada (total {int(n_agora)})",
                      {"total": int(n_agora), "anterior": int(n_antes)})

    # clima (texto e/ou intensidade de chuva)
    chuva_ant, chuva_atu = _chuva_0_a_1(anterior), _chuva_0_a_1(atual)
    clima_mudou = atual.get("clima") is not None \
        and atual["clima"] != anterior.get("clima")
    chuva_mudou = chuva_ant is not None and chuva_atu is not None \
        and abs(chuva_atu - chuva_ant) >= 0.05
    if clima_mudou or chuva_mudou:
        adicionar("clima",
                  f"clima mudou: {anterior.get('clima')} -> {atual.get('clima')}",
                  {"anterior": anterior.get("clima"),
                   "atual": atual.get("clima"),
                   "chuva_anterior_0_a_1": chuva_ant,
                   "chuva_0_a_1": chuva_atu})

    # posição NA CATEGORIA (ganha/perdida + troca_posicao por
    # compatibilidade). posicao_classe manda; o ``posicao`` do retrato
    # do coletor já é o da classe (a geral vai em posicao_geral, só
    # dado técnico, e nunca gera evento/fala de posição).
    pos_ant = para_int(_primeiro(anterior, ("posicao_classe", "posicao")))
    pos_atu = para_int(_primeiro(atual, ("posicao_classe", "posicao")))
    if pos_ant is not None and pos_atu is not None and pos_atu != pos_ant:
        dados_posicao = {"posicao_anterior": pos_ant,
                         "posicao_atual": pos_atu,
                         "posicao": pos_atu,
                         "posicao_classe_anterior": pos_ant,
                         "posicao_classe": pos_atu,
                         "total_classe": atual.get("total_classe"),
                         "classe": atual.get("classe"),
                         "escopo": "classe"}
        adicionar("troca_posicao",
                  f"posição na categoria {pos_ant} -> {pos_atu}",
                  dict(dados_posicao))
        if pos_atu < pos_ant:
            adicionar("posicao_ganha",
                      f"ganhou posição na categoria: {pos_ant} -> {pos_atu}",
                      dict(dados_posicao))
        else:
            adicionar("posicao_perdida",
                      f"perdeu posição na categoria: {pos_ant} -> {pos_atu}",
                      dict(dados_posicao))

    # limites de pista: ponto novo registrado (passo parcial, sem
    # fechar ponto, não é notícia). Sem leitura anterior conhecida,
    # nada é inventado.
    def _limites_retrato(retrato):
        avaliado = avaliar_limites_pista(retrato)
        pontos = avaliado["pontos_usados"]
        if pontos is None:
            pontos = _inteiro_nao_negativo(_primeiro(retrato, (
                "limites_pista_pontos", "limite_pista_pontos",
                "pontos_limites_pista")))
        passos = avaliado["passos_usados"]
        if passos is None:
            passos = _inteiro_nao_negativo(_primeiro(retrato, (
                "limites_pista_passos", "limite_pista_passos",
                "passos_limites_pista")))
        return pontos, passos, avaliado

    pontos_ant, passos_ant, _av_ant = _limites_retrato(anterior)
    pontos_atu, passos_atu, av_atu = _limites_retrato(atual)
    if pontos_ant is not None and pontos_atu is not None \
            and pontos_atu > pontos_ant:
        adicionar("limite_pista",
                  f"limite de pista registrado: {pontos_ant} -> "
                  f"{pontos_atu} pontos",
                  {"usados": pontos_atu,
                   "pontos_usados": pontos_atu,
                   "pontos_usados_anterior": pontos_ant,
                   "restantes": av_atu["pontos_restantes"],
                   "pontos_restantes": av_atu["pontos_restantes"],
                   "para_penalidade": av_atu["pontos_para_penalidade"],
                   "pontos_para_penalidade":
                       av_atu["pontos_para_penalidade"],
                   "passos_usados": passos_atu,
                   "passos_usados_anterior": passos_ant,
                   "passos_restantes": av_atu["passos_restantes"]})

    # volta completada (com os tempos, se o retrato trouxer)
    ultima_volta_s = para_float(_primeiro(atual, ("ultima_volta_s",
                                                  "ultima_volta")))
    melhor_volta_s = para_float(_primeiro(atual, ("melhor_volta_s",
                                                  "melhor_volta")))
    melhor_ant_s = para_float(_primeiro(anterior, ("melhor_volta_s",
                                                   "melhor_volta")))
    foi_melhor = melhor_volta_s is not None and (
        (melhor_ant_s is not None and melhor_volta_s < melhor_ant_s - 0.001)
        or (ultima_volta_s is not None
            and ultima_volta_s <= melhor_volta_s + 0.001))
    if (atual.get("volta") is not None and anterior.get("volta") is not None
            and atual["volta"] > anterior["volta"]):
        dados_volta = {"volta_anterior": anterior["volta"],
                       "volta_atual": atual["volta"],
                       "volta": atual["volta"]}
        if ultima_volta_s is not None:
            dados_volta["ultima_volta_s"] = ultima_volta_s
        if melhor_volta_s is not None:
            dados_volta["melhor_volta_s"] = melhor_volta_s
        if ultima_volta_s is not None and melhor_volta_s is not None:
            dados_volta["delta_melhor_s"] = round(
                ultima_volta_s - melhor_volta_s, 3)
            dados_volta["foi_melhor_volta"] = bool(foi_melhor)
        adicionar("volta_completada", f"volta {atual['volta']} iniciada",
                  dados_volta)
    if (melhor_volta_s is not None and melhor_ant_s is not None
            and melhor_volta_s < melhor_ant_s - 0.001):
        adicionar("melhor_volta",
                  f"nova melhor volta: {melhor_volta_s:.3f}s",
                  {"melhor_volta_s": melhor_volta_s,
                   "melhor_volta_anterior_s": melhor_ant_s,
                   "ultima_volta_s": ultima_volta_s})
    return eventos

# --------------------------------------------------------------------------
# Alertas de voz estilo engenheiro/spotter (catálogo, prioridade, cooldown)
# --------------------------------------------------------------------------
# Ideias de referência: Crew Chief (CrewChiefV4, de Mr Belowski/Jim Britton
# e contribuidores, licença MIT) — engenheiro + spotter por voz. Nenhum
# código, frase ou áudio de lá foi copiado: o código abaixo e todas as
# frases são próprios, curtos e em português. Ver crédito no README.

GRUPOS_ALERTA = ("spotter", "bandeiras", "pneus", "pit",
                 "combustivel_energia", "danos_condicao", "sessao",
                 "tempos_ritmo", "gap_posicao", "penalidades", "clima",
                 "marcado", "multiclasse", "limites_pista")
PRIORIDADES = ("critico", "importante", "info")
_PESO_PRIORIDADE = {"critico": 0, "importante": 1, "info": 2}
_SEVERIDADE_LEGADO = {"critico": "critico", "importante": "aviso", "info": "info"}
# Cooldown padrão (s) por prioridade; por grupo, spotter/bandeira repetem
# mais rápido porque a situação muda em segundos.
COOLDOWN_PADRAO_S = {"critico": 15, "importante": 45, "info": 120}
COOLDOWN_GRUPO_PADRAO_S = {"spotter": 4, "bandeiras": 20, "pneus": 10,
                           "pit": 60, "combustivel_energia": 60,
                           "danos_condicao": 60, "sessao": 30,
                           "tempos_ritmo": 90, "gap_posicao": 60,
                           "penalidades": 30, "clima": 90, "marcado": 45,
                           "multiclasse": 30, "limites_pista": 30}
# Ordem de desempate entre alertas da mesma prioridade.
_ORDEM_GRUPO = {grupo: i for i, grupo in enumerate(GRUPOS_ALERTA)}


def _fmt1(valor):
    """Número com uma casa e vírgula decimal, pronto para voz."""
    return f"{float(valor):.1f}".replace(".", ",")


def _frase_voz(frase):
    """Mensagem legada pronta para voz: maiúscula, vírgula decimal, ponto."""
    texto = str(frase or "").strip()
    texto = re.sub(r"(\d)\.(\d)", r"\1,\2", texto)
    if texto:
        texto = texto[0].upper() + texto[1:]
        if not texto.endswith("."):
            texto += "."
    return texto


def normalizar_config_alertas(config=None):
    """Config de alertas de voz, compatível com config antigo.

    Lê ``alertas_voz`` (ou o apelido ``crew_chief``) do config; chave
    ausente = padrão (tudo ligado). Config antigo, sem essas chaves,
    funciona igual, só com os padrões abaixo.
    """
    config = config if isinstance(config, dict) else {}
    bruto = config.get("alertas_voz") or config.get("crew_chief") or {}
    if not isinstance(bruto, dict):
        bruto = {}
    grupos_brutos = bruto.get("grupos") if isinstance(bruto.get("grupos"), dict) else {}
    grupos = {grupo: bool(grupos_brutos.get(grupo, True)) for grupo in GRUPOS_ALERTA}
    cooldowns_brutos = bruto.get("cooldowns_s") if isinstance(
        bruto.get("cooldowns_s"), dict) else {}
    cooldowns = {}
    for prioridade in PRIORIDADES:
        valor = para_float(cooldowns_brutos.get(prioridade))
        cooldowns[prioridade] = valor if valor is not None and valor >= 0 \
            else COOLDOWN_PADRAO_S[prioridade]
    por_grupo_bruto = cooldowns_brutos.get("por_grupo") \
        if isinstance(cooldowns_brutos.get("por_grupo"), dict) else {}
    por_grupo = {}
    for grupo in GRUPOS_ALERTA:
        valor = para_float(por_grupo_bruto.get(grupo))
        if valor is not None and valor >= 0:
            por_grupo[grupo] = valor
    spotter_bruto = bruto.get("spotter") if isinstance(bruto.get("spotter"), dict) else {}
    limiares_brutos = bruto.get("limiares") if isinstance(bruto.get("limiares"), dict) else {}

    def limiar(chave, padrao):
        valor = para_float(limiares_brutos.get(chave))
        return valor if valor is not None else padrao

    # travamento: limiares planos ou subdict limiares.travamento /
    # alertas_voz.travamento {velocidade_min_kmh, freio_min,
    # escorregamento_min}
    travamento_bruto = limiares_brutos.get("travamento") \
        if isinstance(limiares_brutos.get("travamento"), dict) else {}
    if not travamento_bruto and isinstance(bruto.get("travamento"), dict):
        travamento_bruto = bruto["travamento"]

    def limiar_travamento(chave_plana, chave_curta, padrao):
        valor = para_float(limiares_brutos.get(chave_plana))
        if valor is None:
            valor = para_float(travamento_bruto.get(chave_curta))
        if valor is None:
            valor = para_float(travamento_bruto.get(chave_plana))
        return valor if valor is not None else padrao

    suprimir = para_float(bruto.get("suprimir_info_apos_critico_ou_importante_s"))
    return {
        "habilitado": bool(bruto.get("habilitado", True)),
        "grupos": grupos,
        "cooldowns_s": cooldowns,
        "cooldowns_por_grupo_s": por_grupo,
        "so_criticos_interrompem": bool(bruto.get("so_criticos_interrompem", True)),
        "suprimir_info_apos_s": suprimir if suprimir is not None and suprimir >= 0 else 20,
        "spotter": {
            "habilitado": bool(spotter_bruto.get("habilitado", True)),
            "lateral_min_m": para_float(spotter_bruto.get("lateral_min_m")) or 0.8,
            "lateral_max_m": para_float(spotter_bruto.get("lateral_max_m")) or 4.5,
            "longitudinal_max_m": para_float(
                spotter_bruto.get("longitudinal_max_m")) or 5.5,
        },
        "limiares": {
            "gap_perto_s": limiar("gap_perto_s", 1.0),
            "gap_tras_aproximando_s": limiar("gap_tras_aproximando_s", 2.0),
            "multiclasse_gap_s": limiar("multiclasse_gap_s", 3.0),
            "volta_lenta_acima_s": limiar("volta_lenta_acima_s", 2.0),
            "bateria_abaixo_pct": limiar("bateria_abaixo_pct", 20),
            "setor_lento_acima_s": limiar("setor_lento_acima_s", 0.25),
            "limites_pista_restantes_alerta": limiar(
                "limites_pista_restantes_alerta", 1),
            "travamento_velocidade_min_kmh": limiar_travamento(
                "travamento_velocidade_min_kmh", "velocidade_min_kmh", 40),
            "travamento_freio_min": limiar_travamento(
                "travamento_freio_min", "freio_min", 0.25),
            "travamento_escorregamento_min": limiar_travamento(
                "travamento_escorregamento_min", "escorregamento_min", 0.65),
        },
    }


def _cooldown_alerta(alerta, cfg):
    if alerta.get("cooldown_s") is not None:
        return float(alerta["cooldown_s"])
    por_grupo = cfg["cooldowns_por_grupo_s"].get(alerta.get("grupo"))
    if por_grupo is not None:
        return float(por_grupo)
    # padrão do grupo, sem passar do padrão da prioridade crítica
    padrao_grupo = COOLDOWN_GRUPO_PADRAO_S.get(alerta.get("grupo"))
    padrao_prioridade = cfg["cooldowns_s"].get(alerta.get("prioridade"), 60)
    if alerta.get("prioridade") == "critico" and padrao_grupo is not None:
        return float(min(padrao_grupo, padrao_prioridade))
    return float(padrao_prioridade)


def _novo_alerta(id_, grupo, prioridade, frase, dados=None,
                 severidade_valor=None, cooldown_s=None):
    """Um alerta do catálogo, já com os campos legados tipo/severidade/mensagem."""
    alerta = {"id": id_, "tipo": id_, "grupo": grupo, "prioridade": prioridade,
              "severidade": _SEVERIDADE_LEGADO[prioridade], "frase": frase,
              "mensagem": frase, "dados": dados or {}}
    if severidade_valor is not None:
        # maior = pior; é o que permite furar o cooldown numa piora
        alerta["severidade_valor"] = round(float(severidade_valor), 3)
    if cooldown_s is not None:
        alerta["cooldown_s"] = float(cooldown_s)
    return alerta


# --- Tempos de volta e setores -------------------------------------------

def formatar_tempo_volta(segundos):
    """Tempo de volta pronto para voz: 110,3 s -> "1:50,3"; sem dado, None."""
    valor = para_float(segundos)
    if valor is None or valor <= 0:
        return None
    decimos = int(round(valor * 10))
    minutos, resto = divmod(decimos, 600)
    segundos_inteiros, decimo = divmod(resto, 10)
    return f"{minutos}:{segundos_inteiros:02d},{decimo}"


def frase_tempo_volta(segundos):
    """Tempo falável por trechos gravados: 110,3 -> "1 minuto, 50 segundos e 3 décimos"."""
    valor = para_float(segundos)
    if valor is None or valor <= 0:
        return None
    decimos = int(round(valor * 10))
    minutos, resto = divmod(decimos, 600)
    segundos_inteiros, decimo = divmod(resto, 10)
    partes = []
    if minutos:
        partes.append(f"{minutos} minuto" + ("s" if minutos > 1 else ""))
    partes.append(f"{segundos_inteiros} segundos e {decimo} décimos")
    return ", ".join(partes)


def _duracoes_setores(setor1_s, setor2_acumulado_s, volta_s):
    """Durações S1/S2/S3 a partir dos acumulados; inválido vira None."""
    s1 = para_float(setor1_s)
    acumulado2 = para_float(setor2_acumulado_s)
    volta = para_float(volta_s)
    duracoes = {"setor1_s": None, "setor2_s": None, "setor3_s": None}
    if s1 is not None and s1 > 0:
        duracoes["setor1_s"] = round(s1, 3)
    if s1 is not None and acumulado2 is not None and acumulado2 > s1 > 0:
        duracoes["setor2_s"] = round(acumulado2 - s1, 3)
    if acumulado2 is not None and volta is not None \
            and volta > acumulado2 > 0:
        duracoes["setor3_s"] = round(volta - acumulado2, 3)
    return duracoes


def analisar_setores(tempos):
    """Perda por setor da última volta contra a referência.

    ``tempos``: ultimo_setor1_s, ultimo_setor2_acumulado_s,
    ultima_volta_s e a referência — de preferência os setores da melhor
    volta (melhor_volta_setor1_s/melhor_volta_setor2_acumulado_s +
    melhor_volta_s); sem eles, os melhores setores
    (melhor_setor1_s/melhor_setor2_acumulado_s). Perda positiva = mais
    lento que a referência naquele setor. Sem setores comparáveis,
    ``disponivel`` é False com o motivo — nada é inventado.
    """
    tempos = tempos if isinstance(tempos, dict) else {}
    ultima = _duracoes_setores(tempos.get("ultimo_setor1_s"),
                               tempos.get("ultimo_setor2_acumulado_s"),
                               tempos.get("ultima_volta_s"))
    if tempos.get("melhor_volta_setor1_s") is not None or \
            tempos.get("melhor_volta_setor2_acumulado_s") is not None:
        referencia = "melhor_volta"
        melhor = _duracoes_setores(
            tempos.get("melhor_volta_setor1_s"),
            tempos.get("melhor_volta_setor2_acumulado_s"),
            tempos.get("melhor_volta_s"))
    elif tempos.get("melhor_setor1_s") is not None or \
            tempos.get("melhor_setor2_acumulado_s") is not None:
        referencia = "melhores_setores"
        melhor = _duracoes_setores(tempos.get("melhor_setor1_s"),
                                   tempos.get("melhor_setor2_acumulado_s"),
                                   tempos.get("melhor_volta_s"))
    else:
        referencia = None
        melhor = {"setor1_s": None, "setor2_s": None, "setor3_s": None}
    perdas = {}
    for setor in (1, 2, 3):
        chave = f"setor{setor}_s"
        if ultima[chave] is not None and melhor[chave] is not None:
            perdas[f"setor{setor}"] = round(ultima[chave] - melhor[chave], 3)
    if not perdas:
        if all(v is None for v in ultima.values()):
            motivo = "fonte não expõe setores da última volta"
        else:
            motivo = "fonte não expõe setores de referência (melhor volta)"
        return {"disponivel": False, "ultima": ultima, "melhor": melhor,
                "perdas_s": {}, "setor_mais_lento": None, "perda_s": None,
                "referencia": referencia, "motivo": motivo}
    setor_pior = max(perdas, key=perdas.get)
    perda = perdas[setor_pior]
    return {"disponivel": True, "ultima": ultima, "melhor": melhor,
            "perdas_s": perdas,
            "setor_mais_lento": int(setor_pior[-1]) if perda > 0 else None,
            "perda_s": perda, "referencia": referencia, "motivo": None}


# --- Travamento de pneus ---------------------------------------------------

# Nome legível da roda: "pneu dianteiro esquerdo" (masculino) e
# "dianteira esquerda" (feminino, para "travamento na ...").
_RODA_PNEU = {"dianteiro_esquerdo": "dianteiro esquerdo",
              "dianteiro_direito": "dianteiro direito",
              "traseiro_esquerdo": "traseiro esquerdo",
              "traseiro_direito": "traseiro direito"}
_RODA_FEMININO = {"dianteiro_esquerdo": "dianteira esquerda",
                  "dianteiro_direito": "dianteira direita",
                  "traseiro_esquerdo": "traseira esquerda",
                  "traseiro_direito": "traseira direita"}


def _roda_canonica(valor):
    """Chave canônica da roda a partir de nome/alias, ou None."""
    if valor is None:
        return None
    texto = str(valor).strip().lower().replace(" ", "_").replace("-", "_")
    for roda, aliases in _RODAS.items():
        if texto in aliases or texto == roda:
            return roda
    # "dianteira_esquerda", "front-left" e afins
    texto = texto.replace("dianteira", "dianteiro") \
        .replace("traseira", "traseiro") \
        .replace("esquerda", "esquerdo").replace("direita", "direito")
    return texto if texto in _RODAS else None


def _limiares_travamento(config):
    """Limiares de travamento de qualquer formato de config aceito.

    Aceita o config completo (alertas_voz.limiares), só os limiares, o
    subdict travamento ou as chaves planas travamento_*.
    """
    padroes = {"velocidade_min_kmh": 40.0, "freio_min": 0.25,
               "escorregamento_min": 0.65}
    if not isinstance(config, dict) or not config:
        return padroes
    if "alertas_voz" in config or "crew_chief" in config:
        limiares = normalizar_config_alertas(config)["limiares"]
        return {"velocidade_min_kmh":
                limiares["travamento_velocidade_min_kmh"],
                "freio_min": limiares["travamento_freio_min"],
                "escorregamento_min":
                limiares["travamento_escorregamento_min"]}
    fontes = [config]
    if isinstance(config.get("limiares"), dict):
        fontes.append(config["limiares"])
    for fonte in list(fontes):
        if isinstance(fonte.get("travamento"), dict):
            fontes.append(fonte["travamento"])
    resultado = dict(padroes)
    for chave, nomes in (
            ("velocidade_min_kmh", ("travamento_velocidade_min_kmh",
                                    "velocidade_min_kmh")),
            ("freio_min", ("travamento_freio_min", "freio_min")),
            ("escorregamento_min", ("travamento_escorregamento_min",
                                    "escorregamento_min"))):
        for fonte in fontes:
            valor = para_float(_primeiro(fonte, nomes))
            if valor is not None:
                resultado[chave] = valor
                break
    return resultado


def _rodas_da_fonte(fonte):
    """Rodas brutas como lista [(roda_canonica, dados)] da fonte."""
    pneus = None
    for candidato in (fonte, fonte.get("telemetria")
                      if isinstance(fonte, dict) else None):
        if isinstance(candidato, dict):
            pneus = _primeiro(candidato, ("pneus", "rodas", "wheels",
                                          "tires", "tyres"))
            if pneus is not None:
                break
    if isinstance(pneus, dict) and isinstance(
            _primeiro(pneus, ("rodas", "lista", "wheels")), list):
        pneus = _primeiro(pneus, ("rodas", "lista", "wheels"))
    rodas = []
    if isinstance(pneus, dict):
        for roda, aliases in _RODAS.items():
            dados = _primeiro(pneus, aliases)
            if isinstance(dados, dict):
                rodas.append((roda, dados))
    elif isinstance(pneus, list):
        ordem = list(_RODAS)
        for i, dados in enumerate(pneus[:4]):
            if not isinstance(dados, dict):
                continue
            roda = _roda_canonica(_primeiro(
                dados, ("roda", "nome", "posicao", "wheel", "name"))) \
                or ordem[i]
            rodas.append((roda, dados))
    return rodas


def _velocidade_carro_kmh(fonte, rodas_solo_m_s):
    for candidato in (fonte.get("carro") if isinstance(fonte, dict) else None,
                      fonte.get("telemetria") if isinstance(fonte, dict)
                      else None, fonte):
        if not isinstance(candidato, dict):
            continue
        kmh = para_float(_primeiro(candidato, (
            "velocidade_kmh", "speed_kmh")))
        if kmh is not None:
            return kmh
        m_s = para_float(_primeiro(candidato, ("velocidade_m_s",
                                               "speed_m_s")))
        if m_s is not None:
            return m_s * 3.6
    if rodas_solo_m_s:
        return max(rodas_solo_m_s) * 3.6
    return None


def _freio_fracao(fonte):
    """Pedal de freio 0–1, ou None se a fonte não expõe."""
    candidatos = []
    if isinstance(fonte, dict):
        carro = fonte.get("carro") if isinstance(fonte.get("carro"),
                                                 dict) else {}
        telemetria = fonte.get("telemetria") \
            if isinstance(fonte.get("telemetria"), dict) else {}
        candidatos = [carro.get("pedais"), fonte.get("pedais"),
                      telemetria.get("pedais"), carro, fonte, telemetria]
    for candidato in candidatos:
        if not isinstance(candidato, dict):
            continue
        valor = para_float(_primeiro(candidato, (
            "freio", "freio_fracao", "pedal_freio", "brake", "brake_pedal")))
        if valor is not None:
            return valor / 100 if valor > 1 else valor
    return None


def avaliar_travamento_pneus(fonte, config=None):
    """Roda travada a partir da telemetria, sem inventar dado.

    ``fonte``: resumo/telemetria com ``pneus`` (lista de rodas ou dict
    por roda; cada roda pode trazer rotacao_rad_s,
    velocidade_solo_longitudinal_m_s,
    velocidade_contato_longitudinal_m_s, raio_m/raio_cm e
    escorregamento_fracao) e ``carro`` {velocidade_kmh, pedais{freio}}.

    Trava quando o carro está acima da velocidade mínima, o freio está
    pressionado (se o dado existir) e a roda gira a menos de 25% da
    velocidade do solo com diferença acima de 5 m/s, OU o
    escorregamento longitudinal passa do limiar. Sem rotação/solo nem
    escorregamento em nenhuma roda: ``disponivel`` False com o motivo.
    """
    fonte = fonte if isinstance(fonte, dict) else {}
    lim = _limiares_travamento(config)
    medidas = []
    for roda, dados in _rodas_da_fonte(fonte):
        rotacao = para_float(_primeiro(dados, (
            "rotacao_rad_s", "rotacao", "velocidade_angular_rad_s",
            "angular_velocity_rad_s", "wheel_rotation_rad_s")))
        raio_m = para_float(_primeiro(dados, ("raio_m", "radius_m")))
        if raio_m is None:
            raio_cm = para_float(_primeiro(dados, ("raio_cm", "radius_cm")))
            raio_m = raio_cm / 100 if raio_cm is not None else None
        if raio_m is None:
            raio = para_float(_primeiro(dados, ("raio", "radius")))
            if raio is not None:
                raio_m = raio / 100 if raio > 2 else raio
        velocidade_roda = abs(rotacao * raio_m) \
            if rotacao is not None and raio_m else None
        solo = para_float(_primeiro(dados, (
            "velocidade_solo_longitudinal_m_s", "velocidade_solo_m_s",
            "velocidade_solo", "ground_speed_m_s")))
        if solo is None:
            solo = para_float(_primeiro(dados, (
                "velocidade_contato_longitudinal_m_s",
                "velocidade_contato_m_s", "contact_speed_m_s")))
        velocidade_solo = abs(solo) if solo is not None else None
        escorregamento = para_float(_primeiro(dados, (
            "escorregamento_fracao", "escorregamento", "slip_ratio",
            "longitudinal_slip", "escorregamento_longitudinal")))
        if escorregamento is not None:
            escorregamento = abs(escorregamento)
        elif velocidade_roda is not None and velocidade_solo:
            escorregamento = (velocidade_solo - velocidade_roda) \
                / velocidade_solo
        medidas.append({"roda": roda,
                        "velocidade_roda_m_s": velocidade_roda,
                        "velocidade_solo_m_s": velocidade_solo,
                        "escorregamento": escorregamento})
    utilizaveis = [m for m in medidas
                   if (m["velocidade_roda_m_s"] is not None
                       and m["velocidade_solo_m_s"] is not None)
                   or m["escorregamento"] is not None]
    if not utilizaveis:
        return {"disponivel": False, "travando": False, "rodas": [],
                "motivo": "fonte não expõe rotação/velocidade do solo "
                          "nem escorregamento das rodas"}
    velocidade_kmh = _velocidade_carro_kmh(
        fonte, [m["velocidade_solo_m_s"] for m in medidas
                if m["velocidade_solo_m_s"] is not None])
    if velocidade_kmh is None:
        return {"disponivel": True, "travando": False, "rodas": [],
                "motivo": "fonte não expõe velocidade do carro para "
                          "confirmar travamento"}
    if velocidade_kmh <= lim["velocidade_min_kmh"]:
        return {"disponivel": True, "travando": False, "rodas": [],
                "motivo": f"velocidade {velocidade_kmh:.0f} km/h abaixo "
                          f"do mínimo de travamento "
                          f"({lim['velocidade_min_kmh']:.0f} km/h)"}
    freio = _freio_fracao(fonte)
    if freio is not None and freio < lim["freio_min"]:
        return {"disponivel": True, "travando": False, "rodas": [],
                "motivo": "freio não pressionado o bastante para "
                          "travamento"}
    travadas = []
    for medida in utilizaveis:
        roda_v, solo_v = medida["velocidade_roda_m_s"], \
            medida["velocidade_solo_m_s"]
        por_velocidade = roda_v is not None and solo_v is not None \
            and solo_v > 0 and roda_v < 0.25 * solo_v \
            and solo_v - roda_v > 5
        por_escorregamento = medida["escorregamento"] is not None \
            and medida["escorregamento"] > lim["escorregamento_min"]
        if por_velocidade or por_escorregamento:
            travadas.append({
                "roda": medida["roda"],
                "escorregamento": (round(medida["escorregamento"], 3)
                                   if medida["escorregamento"] is not None
                                   else None),
                "velocidade_roda_m_s": (round(roda_v, 2)
                                        if roda_v is not None else None),
                "velocidade_solo_m_s": (round(solo_v, 2)
                                        if solo_v is not None else None)})
    return {"disponivel": True, "travando": bool(travadas),
            "rodas": travadas,
            "motivo": None if travadas else "nenhuma roda travando"}


# --- Spotter: só afirma lado com posição relativa de verdade -------------

def _relativo_do_carro(carro):
    """(lateral_m, longitudinal_m) de um carro, ou (None, None).

    Convenção: lateral positivo = à DIREITA do piloto, negativo = à
    esquerda; longitudinal positivo = à frente. Aceita campos diretos
    (lateral_m/longitudinal_m e apelidos) ou um subdicionário
    posicao_relativa/relativo. Posição de mundo (x/z) sozinha NÃO serve:
    sem o rumo do piloto não dá para saber o lado, e não chutamos.
    """
    if not isinstance(carro, dict):
        return None, None
    fontes = [carro]
    for chave in ("posicao_relativa", "relativo", "relative_position", "relative"):
        if isinstance(carro.get(chave), dict):
            fontes.append(carro[chave])
    lateral = longitudinal = None
    for fonte in fontes:
        if lateral is None:
            lateral = para_float(_primeiro(fonte, (
                "lateral_m", "lateral", "deslocamento_lateral_m",
                "lateral_offset_m", "relative_lateral_m", "lado_m")))
        if longitudinal is None:
            longitudinal = para_float(_primeiro(fonte, (
                "longitudinal_m", "longitudinal", "deslocamento_longitudinal_m",
                "longitudinal_offset_m", "relative_longitudinal_m",
                "frente_m", "distancia_frente_m")))
    return lateral, longitudinal


def avaliar_spotter(carros_relativos=None, standings=None, piloto_nome=None,
                    piloto_posicao=None, config=None):
    """Carro ao lado a partir de posições relativas, se a fonte expuser.

    ``carros_relativos``: lista de carros com lateral_m/longitudinal_m
    (ver _relativo_do_carro). Sem isso, procura os mesmos campos nos
    standings. Sem nenhum dado relativo, devolve disponivel=False e
    estado "nao_disponivel" — nunca afirma um lado sem dado.
    """
    cfg = normalizar_config_alertas(config)
    lim = cfg["spotter"]
    if not cfg["habilitado"] or not lim["habilitado"] \
            or not cfg["grupos"]["spotter"]:
        return {"disponivel": False, "estado": "nao_disponivel",
                "carros_esquerda": [], "carros_direita": [],
                "motivo": "spotter desligado no config (alertas_voz)"}
    candidatos = []
    for carro in carros_relativos or []:
        lateral, longitudinal = _relativo_do_carro(carro)
        if lateral is not None and longitudinal is not None:
            candidatos.append((carro, lateral, longitudinal))
    if not candidatos:
        for item in standings or []:
            if not isinstance(item, dict):
                continue
            normalizado = normalizar_carro(item)
            if normalizado and _mesmo_carro(normalizado, nome=piloto_nome,
                                            posicao=piloto_posicao):
                continue  # o próprio piloto não é "carro ao lado"
            lateral, longitudinal = _relativo_do_carro(item)
            if lateral is not None and longitudinal is not None:
                candidatos.append((item, lateral, longitudinal))
    if not candidatos:
        return {"disponivel": False, "estado": "nao_disponivel",
                "carros_esquerda": [], "carros_direita": [],
                "motivo": "fonte não expõe posição relativa (lateral/"
                          "longitudinal) dos outros carros"}
    esquerda, direita = [], []
    for carro, lateral, longitudinal in candidatos:
        if abs(longitudinal) > lim["longitudinal_max_m"]:
            continue
        if not lim["lateral_min_m"] <= abs(lateral) <= lim["lateral_max_m"]:
            continue
        nome = _primeiro(carro, ("nome", "name", "piloto", "driver")) \
            if isinstance(carro, dict) else None
        registro = {"nome": nome, "lateral_m": round(lateral, 2),
                    "longitudinal_m": round(longitudinal, 2)}
        (direita if lateral > 0 else esquerda).append(registro)
    if esquerda and direita:
        estado = "dois_lados"
    elif esquerda:
        estado = "esquerda"
    elif direita:
        estado = "direita"
    else:
        estado = "livre"
    return {"disponivel": True, "estado": estado,
            "carros_esquerda": esquerda, "carros_direita": direita,
            "motivo": None}


# --- Multiclasse -----------------------------------------------------------

# Velocidade típica das classes do LMU (maior = mais rápida). Classe fora
# da tabela = desconhecida: não comparamos o que não conhecemos.
_VELOCIDADE_CLASSE = (("hypercar", 4), ("lmh", 4), ("lmdh", 4),
                      ("lmp2", 3), ("lmp3", 2), ("lmgt3", 1), ("gt3", 1),
                      ("gte", 1), ("gt", 1))


def _velocidade_classe(classe):
    if not classe:
        return None
    texto = str(classe).strip().lower()
    for nome, velocidade in _VELOCIDADE_CLASSE:
        if nome in texto:
            return velocidade
    return None


def _alertas_multiclasse(contexto, cfg):
    alertas = []
    standings = contexto.get("standings") or []
    carros = _ordenar([normalizar_carro(i) for i in standings])
    piloto = None
    indice = None
    for i, carro in enumerate(carros):
        if _mesmo_carro(carro, nome=contexto.get("piloto_nome"),
                        posicao=contexto.get("piloto_posicao_geral")
                        or contexto.get("piloto_posicao")):
            piloto, indice = carro, i
            break
    if piloto is not None:
        velocidade_piloto = _velocidade_classe(
            piloto.get("classe") or contexto.get("piloto_classe"))
        limiar = cfg["limiares"]["multiclasse_gap_s"]
        if velocidade_piloto is not None:
            # classe mais rápida colada atrás
            for tras in carros[indice + 1:]:
                velocidade = _velocidade_classe(tras.get("classe"))
                if velocidade is None or velocidade <= velocidade_piloto:
                    continue
                gap = _gap_entre_vizinhos(piloto, tras) \
                    if tras is carros[indice + 1] else None
                if gap is None and piloto["gap_lider_s"] is not None \
                        and tras["gap_lider_s"] is not None:
                    gap = abs(tras["gap_lider_s"] - piloto["gap_lider_s"])
                if gap is not None and gap <= limiar:
                    nome, classe = tras.get("nome"), tras.get("classe")
                    generica = (f"Classe rápida chegando atrás, "
                                f"{_fmt1(gap)} segundos. "
                                "Deixa espaço na próxima reta.")
                    if nome and classe:
                        frase = (f"{classe} de {nome} chegando atrás, "
                                 f"{_fmt1(gap)} segundos. "
                                 "Deixa espaço na próxima reta.")
                    elif nome:
                        frase = (f"{nome} chegando atrás, {_fmt1(gap)} "
                                 "segundos. Deixa espaço na próxima reta.")
                    elif classe:
                        frase = (f"{classe} chegando atrás, {_fmt1(gap)} "
                                 "segundos. Deixa espaço na próxima reta.")
                    else:
                        frase = generica
                    alertas.append(_novo_alerta(
                        "classe_rapida_aproximando", "multiclasse",
                        "importante", frase,
                        {"classe": classe, "gap_s": round(gap, 2),
                         "carro": nome, "nome": nome,
                         "frase_sem_nome": generica},
                        severidade_valor=-gap))
                break
            # carro de classe mais lenta logo à frente
            for frente in reversed(carros[:indice]):
                velocidade = _velocidade_classe(frente.get("classe"))
                if velocidade is None or velocidade >= velocidade_piloto:
                    continue
                gap = _gap_entre_vizinhos(frente, piloto) \
                    if frente is carros[indice - 1] else None
                if gap is None and piloto["gap_lider_s"] is not None \
                        and frente["gap_lider_s"] is not None:
                    gap = abs(piloto["gap_lider_s"] - frente["gap_lider_s"])
                if gap is not None and gap <= limiar:
                    nome, classe = frente.get("nome"), frente.get("classe")
                    generica = (f"Carro lento à frente, {_fmt1(gap)} "
                                "segundos. Prepara a passagem com calma.")
                    if nome and classe:
                        frase = (f"{classe} de {nome} à frente, "
                                 f"{_fmt1(gap)} segundos. "
                                 "Prepara a passagem com calma.")
                    elif nome:
                        frase = (f"{nome} à frente, {_fmt1(gap)} segundos. "
                                 "Prepara a passagem com calma.")
                    elif classe:
                        frase = (f"{classe} à frente, {_fmt1(gap)} "
                                 "segundos. Prepara a passagem com calma.")
                    else:
                        frase = generica
                    alertas.append(_novo_alerta(
                        "carro_lento_frente", "multiclasse", "importante",
                        frase,
                        {"classe": classe, "gap_s": round(gap, 2),
                         "carro": nome, "nome": nome,
                         "frase_sem_nome": generica},
                        severidade_valor=-gap))
                break
    # carros saindo dos boxes: detalhes (nome+classe) têm preferência
    detalhes = [d for d in (contexto.get("carros_saindo_pits_detalhes")
                            or []) if isinstance(d, dict)]
    if detalhes:
        saindo = [(_primeiro(d, ("nome", "name", "piloto", "driver")),
                   _primeiro(d, ("classe", "class", "categoria")))
                  for d in detalhes]
    else:
        saindo = [(nome, None)
                  for nome in contexto.get("carros_saindo_pits") or []]
    for nome, classe in saindo:
        generica = "Carro saindo dos boxes agora. Olho na saída do pit."
        if nome and classe:
            frase = (f"{classe} de {nome} saindo dos boxes agora. "
                     "Olho na saída do pit.")
        elif nome:
            frase = (f"Carro saindo dos boxes agora: {nome}. "
                     "Olho na saída do pit.")
        elif classe:
            frase = f"{classe} saindo dos boxes agora. Olho na saída do pit."
        else:
            frase = generica
        alertas.append(_novo_alerta(
            "carro_saindo_pits", "multiclasse", "importante", frase,
            {"carro": nome, "nome": nome, "classe": classe,
             "frase_sem_nome": generica}))
    return alertas

# --- Catálogo: gera os alertas ativos a partir do contexto ----------------

def _cooldown_desejado(cfg, grupo, padrao_s):
    """Cooldown próprio do alerta, respeitando o por_grupo do config."""
    configurado = cfg["cooldowns_por_grupo_s"].get(grupo)
    return configurado if configurado is not None else padrao_s


def _tendencia_s_por_volta(tendencia):
    if isinstance(tendencia, dict):
        return para_float(tendencia.get("s_por_volta"))
    return para_float(tendencia)


def _frase_amarela_setores(setores):
    if len(setores) == 1:
        return f"Amarela no setor {setores[0]}. Alivia e não ultrapassa."
    lista = ", ".join(map(str, setores[:-1])) + f" e {setores[-1]}"
    return f"Amarela nos setores {lista}. Alivia e não ultrapassa."


def _alerta_limites_pista(usados, restantes, para_penalidade, cfg,
                          evento=False, detalhe=None):
    """Alerta de limites de pista (evento de ponto novo ou estado).

    Restando 0: crítico, frase de esgotado. Restando 1: importante.
    Ponto novo com folga: info. Estado (sem ponto novo) só entra no
    catálogo quando restando <= limiar, com cooldown próprio — quem
    chama decide; aqui só monta frase/prioridade/dados.
    """
    if restantes is not None and restantes <= 0:
        frase = "Limites de pista esgotados. Próximo é penalidade."
        prioridade = "critico"
    elif evento:
        if usados is not None and para_penalidade is not None \
                and restantes is not None:
            resta = ("Resta 1 antes da penalidade." if restantes == 1
                     else f"Restam {restantes} antes da penalidade.")
            frase = (f"Limite de pista registrado. Você usou {usados} "
                     f"de {para_penalidade} pontos. {resta}")
        elif usados is not None:
            frase = (f"Limite de pista registrado. Você usou {usados} "
                     "pontos.")
        else:
            frase = "Limite de pista registrado."
        prioridade = "importante" if restantes is not None \
            and restantes <= 1 else "info"
    else:
        resta = ("resta 1 ponto" if restantes == 1
                 else f"restam {restantes} pontos")
        if usados is not None and para_penalidade is not None:
            frase = (f"Limites de pista: {resta} antes da penalidade. "
                     f"Você usou {usados} de {para_penalidade} pontos.")
        else:
            frase = f"Limites de pista: {resta} antes da penalidade."
        prioridade = "importante"
    dados = {"usados": usados, "pontos_usados": usados,
             "restantes": restantes, "pontos_restantes": restantes,
             "para_penalidade": para_penalidade,
             "pontos_para_penalidade": para_penalidade,
             "evento": bool(evento)}
    if detalhe:
        dados["detalhe"] = detalhe
    # piora (mais pontos usados / menos restantes) fura o cooldown
    severidade = (usados or 0) * 10 - (restantes if restantes is not None
                                        else 0)
    return _novo_alerta(
        "limite_pista", "limites_pista", prioridade, frase, dados,
        severidade_valor=severidade,
        cooldown_s=_cooldown_desejado(cfg, "limites_pista",
                                      10 if evento else 60))


def gerar_alertas(contexto, config=None):
    """Catálogo de alertas ativos (estilo engenheiro/spotter) do contexto.

    ``contexto`` (tudo opcional; campo ausente = sem alerta daquele tipo,
    nunca inventado): spotter (resultado de avaliar_spotter) e
    spotter_anterior, eventos (de detectar_eventos, com dados), bandeira,
    bandeiras_setor, setor_atual, safety_car, fcy, travamento_pneus
    (resultado de avaliar_travamento_pneus), tempos, analise_setores
    (resultado de analisar_setores), estado_carro, alertas_marcado,
    alertas_condicao, estrategia (com janela_pit_combustivel), piloto
    {posicao, volta, nos_boxes, ultima_volta_s, ritmo}, piloto_nome,
    piloto_posicao, piloto_classe, gap_frente_s/nome/classe,
    gap_tras_s/nome/classe, tendencia_frente, tendencia_tras,
    marcado_nome/classe/gap_s, sessao_estado {fase_codigo, fase,
    pit_aberto, volta_formacao, largada, ultima_volta_corrida,
    tempo_restante_s, voltas_restantes}, penalidades, clima (dict pode
    ter chuva_0_a_1), clima_anterior, standings, carros_saindo_pits
    (nomes) e carros_saindo_pits_detalhes [{nome, classe}].
    Posição/gap frente-trás são sempre da categoria: ``piloto_posicao``
    é a posição na classe (a geral, só p/ identificar o carro no
    multiclasse, vai em ``piloto_posicao_geral``) e os gaps do contexto
    já são os vizinhos da classe. ``limites_pista`` é o resultado de
    avaliar_limites_pista (ou a fonte crua dele).

    Frase com nome de jogador traz ``dados.frase_sem_nome`` com a frase
    genérica equivalente (para a voz gravada sem a frase completa).
    Grupo desligado no config não gera alerta. A ordem/prioridade final
    e o cooldown são do motor (aplicar_prioridade_cooldown).

    Nome do piloto nas falas: ``piloto_nome_exibicao`` no contexto (ou
    ``piloto.nome_exibicao``; apelido de ``piloto.apelido`` no config
    tem prioridade) chama o piloto pelo nome só em largada, última
    volta, melhor volta e pit urgente — sem nome, fala sem nome.
    ``piloto_nome`` sozinho é o nome capturado p/ identificar o carro
    e não vira vocativo aqui (quem resolve apelido x capturado é o
    coletor, ver resolver_nome_exibicao).
    """
    contexto = contexto if isinstance(contexto, dict) else {}
    cfg = normalizar_config_alertas(config)
    if not cfg["habilitado"]:
        return []
    grupos = cfg["grupos"]
    alertas = []

    def adicionar(alerta):
        if grupos.get(alerta["grupo"], True):
            alertas.append(alerta)

    eventos = [e for e in (contexto.get("eventos") or [])
               if isinstance(e, dict)]
    tipos_evento = {e.get("tipo") for e in eventos}
    tempos = contexto.get("tempos") if isinstance(
        contexto.get("tempos"), dict) else {}
    sessao = contexto.get("sessao_estado") if isinstance(
        contexto.get("sessao_estado"), dict) else {}
    piloto = contexto.get("piloto") or {}
    marcado_nome = contexto.get("marcado_nome") or "jogador marcado"

    # chuva por intensidade (decide antes dos eventos: com número, o
    # alerta de chuva substitui o genérico clima_mudou)
    clima = contexto.get("clima")
    chuva = _chuva_0_a_1({"clima": clima}) if clima is not None else None
    if chuva is None:
        chuva = para_float(contexto.get("chuva_0_a_1"))
        chuva = min(max(chuva, 0.0), 1.0) if chuva is not None else None
    chuva_anterior = None
    if isinstance(contexto.get("clima_anterior"), dict):
        chuva_anterior = _chuva_0_a_1(
            {"clima": contexto["clima_anterior"]})
    elif contexto.get("clima_anterior") is not None:
        chuva_anterior = para_float(contexto.get("clima_anterior"))
    for evento in eventos:
        dados_evento = evento.get("dados") or {}
        if evento.get("tipo") == "clima":
            if chuva is None:
                chuva = para_float(dados_evento.get("chuva_0_a_1"))
            if chuva_anterior is None:
                chuva_anterior = para_float(
                    dados_evento.get("chuva_anterior_0_a_1"))
    chuva_forte = chuva is not None and chuva > 0.05 and (
        chuva >= 0.5 or (chuva_anterior is not None
                         and chuva - chuva_anterior >= 0.25
                         and chuva >= 0.35))

    # tempo de volta: só no evento de volta completada, com tempos
    evento_volta = next((e for e in eventos
                         if e.get("tipo") == "volta_completada"), None)
    dados_volta = (evento_volta or {}).get("dados") or {}
    ultima_volta_s = para_float(tempos.get("ultima_volta_s"))
    if ultima_volta_s is None:
        ultima_volta_s = para_float(dados_volta.get("ultima_volta_s"))
    if ultima_volta_s is None:
        ultima_volta_s = para_float(piloto.get("ultima_volta_s"))
    melhor_volta_s = para_float(tempos.get("melhor_volta_s"))
    if melhor_volta_s is None:
        melhor_volta_s = para_float(dados_volta.get("melhor_volta_s"))
    delta_melhor_s = para_float(tempos.get("delta_melhor_s"))
    if delta_melhor_s is None:
        delta_melhor_s = para_float(dados_volta.get("delta_melhor_s"))
    if delta_melhor_s is None and ultima_volta_s is not None \
            and melhor_volta_s is not None:
        delta_melhor_s = round(ultima_volta_s - melhor_volta_s, 3)
    foi_melhor_volta = bool(dados_volta.get("foi_melhor_volta")) \
        or "melhor_volta" in tipos_evento \
        or (delta_melhor_s is not None and delta_melhor_s <= 0.001
            and ultima_volta_s is not None)
    tempo_volta_frase = None
    if evento_volta is not None and ultima_volta_s is not None:
        tempo_fmt = frase_tempo_volta(ultima_volta_s)
        if tempo_fmt is not None:
            if foi_melhor_volta:
                tempo_volta_frase = f"Melhor volta, {tempo_fmt}. Bom ritmo."
            elif delta_melhor_s is not None and delta_melhor_s > 0.05:
                tempo_volta_frase = (
                    f"Última volta, {tempo_fmt}. Diferença para a melhor, "
                    f"{_fmt1(delta_melhor_s)} segundos.")
            elif melhor_volta_s is not None:
                tempo_volta_frase = (f"Última volta, {tempo_fmt}. "
                                     "Igual à sua melhor.")
            else:
                tempo_volta_frase = f"Última volta, {tempo_fmt}."

    # spotter (frases fixas rápidas; nomes vão nos dados)
    spotter = contexto.get("spotter") or {}
    if spotter.get("disponivel"):
        estado = spotter.get("estado")
        dados_spotter = {"carros_esquerda": spotter.get("carros_esquerda") or [],
                         "carros_direita": spotter.get("carros_direita") or []}
        if estado == "esquerda":
            adicionar(_novo_alerta("spotter_esquerda", "spotter", "critico",
                                   "Carro do seu lado esquerdo. Segura a linha.",
                                   dados_spotter, severidade_valor=1))
        elif estado == "direita":
            adicionar(_novo_alerta("spotter_direita", "spotter", "critico",
                                   "Carro do seu lado direito. Segura a linha.",
                                   dados_spotter, severidade_valor=1))
        elif estado == "dois_lados":
            adicionar(_novo_alerta("spotter_dois_lados", "spotter", "critico",
                                   "Carro dos dois lados. Fica no meio, sem virar.",
                                   dados_spotter, severidade_valor=2))
        elif estado == "livre" and contexto.get("spotter_anterior") in (
                "esquerda", "direita", "dois_lados"):
            # "livre" só na transição: avisar a pista vazia toda hora é ruído
            adicionar(_novo_alerta("spotter_livre", "spotter", "importante",
                                   "Livre dos dois lados agora.", dados_spotter,
                                   severidade_valor=0))

    # travamento de pneus
    travamento = contexto.get("travamento_pneus") or {}
    rodas_travadas = [r for r in (travamento.get("rodas") or [])
                      if isinstance(r, dict)] \
        if travamento.get("travando") else []
    if rodas_travadas:
        if len(rodas_travadas) == 1:
            roda = _roda_canonica(rodas_travadas[0].get("roda"))
            legivel = _RODA_FEMININO.get(roda)
            frase = (f"Travamento de pneu na {legivel}. Alivia o freio."
                     if legivel else
                     "Travamento de pneu. Alivia o freio.")
        else:
            frase = "Travamento de pneus. Alivia o freio."
        escorregamentos = [para_float(r.get("escorregamento"))
                           for r in rodas_travadas]
        maior = max([e for e in escorregamentos if e is not None],
                    default=0)
        adicionar(_novo_alerta(
            "travamento_pneu", "pneus",
            "critico" if len(rodas_travadas) >= 2 else "importante",
            frase, {"rodas": rodas_travadas,
                    "quantidade": len(rodas_travadas)},
            severidade_valor=len(rodas_travadas) + maior,
            cooldown_s=_cooldown_desejado(cfg, "pneus", 8)))

    # eventos da sessão viram bandeira/pit/sessão/penalidade/clima/tempo
    for evento in eventos:
        tipo = evento.get("tipo")
        detalhe = evento.get("detalhe") or ""
        dados = evento.get("dados") if isinstance(
            evento.get("dados"), dict) else {}
        if tipo == "bandeira_amarela_setor":
            setores = _setores_amarelos(dados.get("setores")) \
                or _setores_amarelos(contexto.get("bandeiras_setor")) \
                or _setores_amarelos([detalhe])
            frase = _frase_amarela_setores(setores) if setores else \
                "Amarela no setor à frente. Alivia e não ultrapassa."
            adicionar(_novo_alerta(
                "bandeira_amarela_setor", "bandeiras", "critico", frase,
                {"detalhe": detalhe, "setores": setores,
                 "setor_atual": contexto.get("setor_atual")},
                severidade_valor=1 + len(setores)))
        elif tipo == "bandeira_amarela_fim":
            adicionar(_novo_alerta("bandeira_verde", "bandeiras", "importante",
                                   "Setor liberado, bandeira verde.", {"detalhe": detalhe}))
        elif tipo == "bandeira":
            texto = detalhe.lower()
            if "vermelh" in texto or "red" in texto:
                adicionar(_novo_alerta("bandeira_vermelha", "bandeiras", "critico",
                                       "Bandeira vermelha. Reduz e volta pros boxes.",
                                       {"detalhe": detalhe}))
            elif "amarel" in texto or "yellow" in texto:
                adicionar(_novo_alerta("bandeira_amarela", "bandeiras", "critico",
                                       "Bandeira amarela. Alivia o ritmo.",
                                       {"detalhe": detalhe}))
            elif "azul" in texto or "blue" in texto:
                adicionar(_novo_alerta("bandeira_azul", "bandeiras", "importante",
                                       "Bandeira azul pra você. Deixa o mais rápido passar.",
                                       {"detalhe": detalhe}))
            elif "verde" in texto or "green" in texto:
                adicionar(_novo_alerta("bandeira_verde", "bandeiras", "importante",
                                       "Bandeira verde, pista liberada.",
                                       {"detalhe": detalhe}))
        elif tipo in ("safety_car", "fcy"):
            rotulo = "Safety car" if tipo == "safety_car" else "Amarela geral"
            if "encerrado" in detalhe:
                adicionar(_novo_alerta(f"{tipo}_fim", "bandeiras", "importante",
                                       f"{rotulo} encerrado. Prepara a relargada.",
                                       {"detalhe": detalhe}))
            else:
                adicionar(_novo_alerta(tipo, "bandeiras", "critico",
                                       f"{rotulo} acionado. Segura o ritmo e o gap.",
                                       {"detalhe": detalhe}))
        elif tipo == "pit_aberto":
            adicionar(_novo_alerta("pit_aberto", "pit", "info",
                                   "Boxes abertos. Pit liberado.",
                                   {"detalhe": detalhe, **dados}))
        elif tipo == "pit_fechado":
            adicionar(_novo_alerta("pit_fechado", "pit", "importante",
                                   "Boxes fechados. Não entra no pit agora.",
                                   {"detalhe": detalhe, **dados}))
        elif tipo == "volta_formacao":
            adicionar(_novo_alerta(
                "volta_formacao", "sessao", "importante",
                "Volta de formação. Aquece os pneus e mantém a posição.",
                {"detalhe": detalhe, **dados},
                cooldown_s=_cooldown_desejado(cfg, "sessao", 300)))
        elif tipo == "largada":
            adicionar(_novo_alerta(
                "largada", "sessao", "importante",
                "Largada agora. Boa corrida!",
                {"detalhe": detalhe, **dados},
                cooldown_s=_cooldown_desejado(cfg, "sessao", 600)))
        elif tipo == "ultima_volta_corrida":
            adicionar(_novo_alerta(
                "ultima_volta_corrida", "sessao", "importante",
                "Última volta da corrida.",
                {"detalhe": detalhe, **dados,
                 "tempo_restante_s": dados.get(
                     "tempo_restante_s", sessao.get("tempo_restante_s")),
                 "voltas_restantes": dados.get(
                     "voltas_restantes", sessao.get("voltas_restantes"))},
                cooldown_s=_cooldown_desejado(cfg, "sessao", 600)))
        elif tipo == "entrada_pit":
            if detalhe.startswith("piloto") or dados.get("quem") == "piloto":
                adicionar(_novo_alerta("pit_entrada", "pit", "info",
                                       "Você entrou nos boxes. Segue o limitador.",
                                       {"detalhe": detalhe}))
            elif not any(a["id"] == "pit_marcado" for a in alertas):
                nome = dados.get("nome") or marcado_nome
                adicionar(_novo_alerta(
                    "pit_marcado", "marcado", "importante",
                    f"{nome} entrou nos boxes.",
                    {"detalhe": detalhe, "nome": nome,
                     "classe": contexto.get("marcado_classe"),
                     "frase_sem_nome":
                     "O jogador marcado entrou nos boxes."}))
        elif tipo == "saida_pit":
            if detalhe.startswith("piloto") or dados.get("quem") == "piloto":
                adicionar(_novo_alerta("pit_saida", "pit", "info",
                                       "Saindo dos boxes. Pneu frio, primeira volta com calma.",
                                       {"detalhe": detalhe}))
            else:
                nome = dados.get("nome") or marcado_nome
                adicionar(_novo_alerta(
                    "pit_marcado_saida", "marcado", "info",
                    f"{nome} saiu dos boxes.",
                    {"detalhe": detalhe, "nome": nome,
                     "classe": contexto.get("marcado_classe"),
                     "frase_sem_nome":
                     "O jogador marcado saiu dos boxes."}))
        elif tipo == "penalidade":
            adicionar(_novo_alerta("penalidade_nova", "penalidades", "critico",
                                   "Penalidade nova pra você. Confere o tipo antes de cumprir.",
                                   {"detalhe": detalhe, **dados}))
        elif tipo == "incidente":
            adicionar(_novo_alerta("incidente_novo", "penalidades", "importante",
                                   "Incidente registrado. Mantém a corrida limpa daqui pra frente.",
                                   {"detalhe": detalhe, **dados}))
        elif tipo == "clima":
            # com intensidade numérica, clima_chuva/chuva_forte falam
            if chuva is None or chuva <= 0.05:
                adicionar(_novo_alerta("clima_mudou", "clima", "importante",
                                       "O clima mudou. Fica de olho na aderência.",
                                       {"detalhe": detalhe, **dados}))
        elif tipo == "melhor_volta":
            # se o tempo_volta já fala a melhor volta com o tempo, não duplica
            if tempo_volta_frase is None:
                tempo_melhor = frase_tempo_volta(
                    dados.get("melhor_volta_s"))
                frase = (f"Sua melhor volta até aqui, {tempo_melhor}. "
                         "Bom ritmo." if tempo_melhor else
                         "Sua melhor volta até aqui. Bom ritmo.")
                adicionar(_novo_alerta("melhor_volta", "tempos_ritmo",
                                       "info", frase,
                                       {"detalhe": detalhe, **dados}))
        elif tipo == "limite_pista":
            adicionar(_alerta_limites_pista(
                para_int(_primeiro(dados, ("pontos_usados", "usados"))),
                para_int(_primeiro(dados, ("pontos_restantes",
                                           "restantes"))),
                para_int(_primeiro(dados, ("pontos_para_penalidade",
                                           "para_penalidade"))),
                cfg, evento=True, detalhe=detalhe))
        elif tipo in ("posicao_ganha", "posicao_perdida"):
            # posição falada é SEMPRE a da categoria
            posicao = para_int(_primeiro(dados, (
                "posicao_classe", "posicao_atual", "posicao")))
            if posicao is None:
                posicao = para_int(
                    contexto.get("piloto_posicao_classe")
                    or piloto.get("posicao_classe")
                    or contexto.get("piloto_posicao")
                    or piloto.get("posicao"))
            if tipo == "posicao_ganha":
                frase = (f"Você subiu para a posição {posicao} "
                         "na sua categoria."
                         if posicao is not None else
                         "Você ganhou posição na sua categoria.")
            else:
                frase = (f"Você caiu para a posição {posicao} "
                         "na sua categoria."
                         if posicao is not None else
                         "Você perdeu posição na sua categoria.")
            adicionar(_novo_alerta(
                tipo, "gap_posicao", "info", frase,
                {"detalhe": detalhe, **dados, "posicao": posicao,
                 "posicao_classe": posicao, "escopo": "classe"},
                cooldown_s=_cooldown_desejado(cfg, "gap_posicao", 20)))
        elif tipo == "troca_posicao":
            # ganha/perdida já falam a troca; troca_posicao é o legado
            if not tipos_evento & {"posicao_ganha", "posicao_perdida"}:
                adicionar(_novo_alerta(
                    "troca_posicao", "gap_posicao", "info",
                    f"Posição na sua categoria mudou: {detalhe}.",
                    {"detalhe": detalhe, **dados, "escopo": "classe"}))

    # sessão pelo estado (sem evento): formação/largada/última volta são
    # estados curtos; pit aberto é estado normal e só fala na transição
    if sessao.get("volta_formacao") is True \
            or _fase_sessao(sessao) == "formacao":
        if not any(a["id"] == "volta_formacao" for a in alertas):
            adicionar(_novo_alerta(
                "volta_formacao", "sessao", "importante",
                "Volta de formação. Aquece os pneus e mantém a posição.",
                {"fase_codigo": sessao.get("fase_codigo"),
                 "fase": sessao.get("fase")},
                cooldown_s=_cooldown_desejado(cfg, "sessao", 300)))
    if sessao.get("largada") is True \
            and not any(a["id"] == "largada" for a in alertas):
        adicionar(_novo_alerta(
            "largada", "sessao", "importante",
            "Largada agora. Boa corrida!",
            {"fase_codigo": sessao.get("fase_codigo"),
             "fase": sessao.get("fase")},
            cooldown_s=_cooldown_desejado(cfg, "sessao", 600)))
    if sessao.get("ultima_volta_corrida") is True \
            and not any(a["id"] == "ultima_volta_corrida" for a in alertas):
        adicionar(_novo_alerta(
            "ultima_volta_corrida", "sessao", "importante",
            "Última volta da corrida.",
            {"tempo_restante_s": sessao.get("tempo_restante_s"),
             "voltas_restantes": sessao.get("voltas_restantes")},
            cooldown_s=_cooldown_desejado(cfg, "sessao", 600)))

    # amarela de setor valendo agora (estado, sem evento)
    setores_estado = _setores_amarelos(contexto.get("bandeiras_setor"))
    if setores_estado and not any(a["grupo"] == "bandeiras"
                                  for a in alertas):
        adicionar(_novo_alerta(
            "bandeira_amarela_setor", "bandeiras", "critico",
            _frase_amarela_setores(setores_estado),
            {"setores": setores_estado,
             "setor_atual": contexto.get("setor_atual")},
            severidade_valor=1 + len(setores_estado)))

    # bandeira atual (sem evento): amarela/vermelha valendo agora
    bandeira = str(contexto.get("bandeira") or "").lower()
    if bandeira and not any(a["grupo"] == "bandeiras" for a in alertas):
        if "vermelh" in bandeira or bandeira == "red":
            adicionar(_novo_alerta("bandeira_vermelha", "bandeiras", "critico",
                                   "Bandeira vermelha. Reduz e volta pros boxes.",
                                   {"bandeira": contexto.get("bandeira")}))
        elif "amarel" in bandeira or bandeira == "yellow":
            adicionar(_novo_alerta("bandeira_amarela", "bandeiras", "critico",
                                   "Bandeira amarela. Alivia o ritmo.",
                                   {"bandeira": contexto.get("bandeira")}))

    # pit: janela pela estratégia/autonomia
    estrategia = contexto.get("estrategia") or {}
    janela = estrategia.get("janela_pit_combustivel") or \
        estrategia.get("janela_pit") or {}
    volta_atual = para_int(piloto.get("volta"))
    if janela.get("necessario") and volta_atual is not None \
            and not piloto.get("nos_boxes"):
        mais_cedo = para_int(janela.get("volta_mais_cedo"))
        mais_tarde = para_int(janela.get("volta_mais_tarde"))
        if mais_tarde is not None and volta_atual >= mais_tarde:
            adicionar(_novo_alerta(
                "pit_agora", "pit", "critico",
                "Pit nesta volta, é o limite da autonomia.",
                {"volta_atual": volta_atual, "volta_mais_tarde": mais_tarde},
                severidade_valor=volta_atual - mais_tarde + 1))
        elif mais_tarde is not None and volta_atual == mais_tarde - 1:
            adicionar(_novo_alerta(
                "pit_proxima_volta", "pit", "importante",
                "Pit na próxima volta, prepara a entrada.",
                {"volta_atual": volta_atual, "volta_mais_tarde": mais_tarde}))
        elif mais_cedo is not None and volta_atual == mais_cedo:
            adicionar(_novo_alerta(
                "pit_janela_abriu", "pit", "info",
                f"Janela de pit aberta, dá pra parar até a volta {mais_tarde}.",
                {"volta_atual": volta_atual, "volta_mais_cedo": mais_cedo,
                 "volta_mais_tarde": mais_tarde}))

    # combustível/energia e condição: reaproveita os alertas já calculados,
    # traduzindo severidade legada para prioridade do catálogo; pneu
    # frio/quente/desgaste vai para o grupo pneus com frase curta própria
    for legado in contexto.get("alertas_condicao") or []:
        tipo = legado.get("tipo") or "condicao"
        prioridade = {"critico": "critico", "aviso": "importante",
                      "info": "info"}.get(legado.get("severidade"), "importante")
        valor = para_float(legado.get("valor"))
        if tipo in ("combustivel_baixo", "energia_virtual_baixo"):
            grupo = "combustivel_energia"
            rotulo = "Combustível" if tipo.startswith("combustivel") else "Energia"
            frase = (f"{rotulo} pra {_fmt1(valor)} voltas. Planeja o pit."
                     if valor is not None else f"{rotulo} baixo. Planeja o pit.")
            severidade = -valor if valor is not None else None
            adicionar(_novo_alerta(tipo, grupo, prioridade, frase,
                                   {"valor": legado.get("valor")},
                                   severidade_valor=severidade))
        elif tipo in ("pneu_frio", "pneu_quente", "desgaste_pneu"):
            roda = _roda_canonica(legado.get("roda"))
            if roda is None:
                # legado sem campo roda: lê da mensagem ("pneu dianteiro
                # esquerdo a 50°C ...")
                texto = str(legado.get("mensagem") or "").lower()
                roda = next((r for r, legivel in _RODA_PNEU.items()
                             if legivel in texto), None)
            legivel = _RODA_PNEU.get(roda)
            if tipo == "pneu_frio":
                frase = (f"Pneu {legivel} frio, {valor:.0f} graus. "
                         "Aquece com calma." if legivel and valor is not None
                         else f"Pneu frio, {valor:.0f} graus. Aquece com calma."
                         if valor is not None else
                         "Pneu frio. Aquece com calma.")
                cooldown = _cooldown_desejado(cfg, "pneus", 120)
                severidade = -valor if valor is not None else None
            elif tipo == "pneu_quente":
                frase = (f"Pneu {legivel} quente, {valor:.0f} graus. "
                         "Alivia nas curvas." if legivel and valor is not None
                         else f"Pneu quente, {valor:.0f} graus. Alivia nas curvas."
                         if valor is not None else
                         "Pneu quente. Alivia nas curvas.")
                cooldown = _cooldown_desejado(cfg, "pneus", 90)
                severidade = valor
            else:
                frase = (f"Pneu {legivel} desgastado, {valor:.0f} por cento. "
                         "Prepara a troca." if legivel and valor is not None
                         else f"Pneu desgastado, {valor:.0f} por cento. "
                         "Prepara a troca." if valor is not None else
                         "Pneu desgastado. Prepara a troca.")
                cooldown = _cooldown_desejado(cfg, "pneus", 120)
                severidade = valor
            adicionar(_novo_alerta(
                tipo, "pneus", prioridade, frase,
                {"roda": roda, "valor": legado.get("valor")},
                severidade_valor=severidade, cooldown_s=cooldown))
        else:
            frase = _frase_voz(legado.get("mensagem") or tipo)
            adicionar(_novo_alerta(tipo, "danos_condicao", prioridade, frase,
                                   {"valor": legado.get("valor"),
                                    "parte": legado.get("parte")},
                                   severidade_valor=valor))
    estado = contexto.get("estado_carro") or {}
    bateria = (estado.get("bateria") or {}).get("carga_pct")
    if bateria is not None and bateria < cfg["limiares"]["bateria_abaixo_pct"]:
        adicionar(_novo_alerta("bateria_baixa", "danos_condicao", "importante",
                               f"Bateria em {bateria:.0f} por cento. Gerencia a energia.",
                               {"carga_pct": bateria}, severidade_valor=-bateria))

    # tempos/ritmo: tempo da volta, setor lento e volta lenta
    if tempo_volta_frase is not None:
        adicionar(_novo_alerta(
            "tempo_volta", "tempos_ritmo", "info", tempo_volta_frase,
            {"ultima_volta_s": ultima_volta_s,
             "melhor_volta_s": melhor_volta_s,
             "delta_melhor_s": delta_melhor_s,
             "foi_melhor_volta": foi_melhor_volta},
            cooldown_s=_cooldown_desejado(cfg, "tempos_ritmo", 30)))
    analise = contexto.get("analise_setores") \
        if isinstance(contexto.get("analise_setores"), dict) else None
    if analise is None and tempos:
        analise = analisar_setores(tempos)
    if analise:
        setor_lento = para_int(analise.get("setor_mais_lento"))
        perda = para_float(analise.get("perda_s"))
        perdas = analise.get("perdas_s") \
            if isinstance(analise.get("perdas_s"), dict) else {}
        if (setor_lento is None or perda is None) and perdas:
            pior = max(perdas, key=lambda k: para_float(perdas[k])
                       if para_float(perdas[k]) is not None else -1e9)
            numero = re.search(r"\d+", str(pior))
            setor_lento = int(numero.group()) if numero else None
            perda = para_float(perdas[pior])
        if setor_lento is not None and perda is not None \
                and perda > cfg["limiares"]["setor_lento_acima_s"]:
            adicionar(_novo_alerta(
                "setor_lento", "tempos_ritmo", "info",
                f"Você está perdendo tempo no setor {setor_lento}, "
                f"{_fmt1(perda)} segundos.",
                {"setor": setor_lento, "perda_s": round(perda, 3),
                 "perdas_s": perdas},
                severidade_valor=perda,
                cooldown_s=_cooldown_desejado(cfg, "tempos_ritmo", 45)))
    ultima = para_float(piloto.get("ultima_volta_s"))
    ritmo = piloto.get("ritmo") or {}
    mediana = para_float(ritmo.get("mediana_s"))
    if ultima is not None and mediana is not None \
            and ultima - mediana > cfg["limiares"]["volta_lenta_acima_s"]:
        adicionar(_novo_alerta(
            "volta_lenta", "tempos_ritmo", "info",
            f"Última volta {_fmt1(ultima - mediana)} segundos acima do seu ritmo.",
            {"ultima_volta_s": ultima, "mediana_s": mediana},
            severidade_valor=ultima - mediana))

    # gap/posição NA CATEGORIA, com nome quando houver
    # (frase_sem_nome = genérica). Reserva pelos standings também é só
    # da classe: carro de outra classe entre não vira vizinho de gap.
    nome_frente = contexto.get("gap_frente_nome")
    classe_frente = contexto.get("gap_frente_classe")
    nome_tras = contexto.get("gap_tras_nome")
    classe_tras = contexto.get("gap_tras_classe")
    gap_frente_reserva = gap_tras_reserva = None
    if contexto.get("standings") and (
            nome_frente is None or nome_tras is None
            or contexto.get("gap_frente_s") is None
            or contexto.get("gap_tras_s") is None):
        vizinhos = gap_frente_tras_classe(
            contexto["standings"], piloto_nome=contexto.get("piloto_nome"),
            piloto_posicao=contexto.get("piloto_posicao_geral")
            or contexto.get("piloto_posicao"),
            piloto_classe=contexto.get("piloto_classe")
            or piloto.get("classe"))
        frente = vizinhos.get("carro_frente") or {}
        tras = vizinhos.get("carro_tras") or {}
        nome_frente = nome_frente or frente.get("nome")
        classe_frente = classe_frente or frente.get("classe")
        nome_tras = nome_tras or tras.get("nome")
        classe_tras = classe_tras or tras.get("classe")
        gap_frente_reserva = vizinhos.get("gap_frente_s")
        gap_tras_reserva = vizinhos.get("gap_tras_s")
    gap_frente = para_float(contexto.get("gap_frente_s"))
    if gap_frente is None:
        gap_frente = para_float(gap_frente_reserva)
    tendencia_frente = _tendencia_s_por_volta(
        contexto.get("tendencia_frente"))
    if gap_frente is not None and 0 < gap_frente <= cfg["limiares"]["gap_perto_s"]:
        generica = f"Você colou no da frente: {_fmt1(gap_frente)} segundos."
        frase = (f"Você colou em {nome_frente}: {_fmt1(gap_frente)} segundos."
                 if nome_frente else generica)
        adicionar(_novo_alerta(
            "gap_frente_perto", "gap_posicao", "importante", frase,
            {"gap_s": round(gap_frente, 2), "nome": nome_frente,
             "classe": classe_frente, "escopo": "classe",
             "frase_sem_nome": generica},
            severidade_valor=-gap_frente))
    elif gap_frente is not None \
            and gap_frente <= cfg["limiares"]["gap_tras_aproximando_s"] \
            and tendencia_frente is not None and tendencia_frente < -0.05:
        generica = (f"Você vem chegando no da frente: "
                    f"{_fmt1(gap_frente)} segundos e fechando.")
        frase = (f"Você vem chegando em {nome_frente}: "
                 f"{_fmt1(gap_frente)} segundos e fechando."
                 if nome_frente else generica)
        adicionar(_novo_alerta(
            "carro_frente_aproximando", "gap_posicao", "info", frase,
            {"gap_s": round(gap_frente, 2), "nome": nome_frente,
             "classe": classe_frente, "escopo": "classe",
             "s_por_volta": tendencia_frente,
             "frase_sem_nome": generica},
            severidade_valor=-gap_frente))
    gap_tras = para_float(contexto.get("gap_tras_s"))
    if gap_tras is None:
        gap_tras = para_float(gap_tras_reserva)
    tendencia_tras = _tendencia_s_por_volta(contexto.get("tendencia_tras"))
    if gap_tras is not None and 0 < gap_tras <= cfg["limiares"]["gap_perto_s"]:
        generica = (f"Carro colado atrás: {_fmt1(gap_tras)} segundos. "
                    "Defende a posição.")
        frase = (f"{nome_tras} colou atrás: {_fmt1(gap_tras)} segundos. "
                 "Defende a posição." if nome_tras else generica)
        adicionar(_novo_alerta(
            "gap_tras_perto", "gap_posicao", "importante", frase,
            {"gap_s": round(gap_tras, 2), "nome": nome_tras,
             "classe": classe_tras, "escopo": "classe",
             "frase_sem_nome": generica},
            severidade_valor=-gap_tras))
    elif gap_tras is not None \
            and gap_tras <= cfg["limiares"]["gap_tras_aproximando_s"] \
            and tendencia_tras is not None and tendencia_tras < -0.05:
        generica = (f"O de trás vem chegando: {_fmt1(gap_tras)} segundos "
                    "e fechando.")
        frase = (f"{nome_tras} vem chegando atrás: {_fmt1(gap_tras)} "
                 "segundos e fechando." if nome_tras else generica)
        adicionar(_novo_alerta(
            "carro_tras_aproximando", "gap_posicao", "info", frase,
            {"gap_s": round(gap_tras, 2), "nome": nome_tras,
             "classe": classe_tras, "escopo": "classe",
             "s_por_volta": tendencia_tras,
             "frase_sem_nome": generica},
            severidade_valor=-gap_tras))

    # limites de pista pelo estado: restando pouco, avisa mesmo sem
    # ponto novo (cooldown do alerta segura a repetição; o evento de
    # ponto novo, se houve, já falou e não duplica)
    if not any(a["id"] == "limite_pista" for a in alertas):
        limites = contexto.get("limites_pista")
        if limites is not None:
            avaliado = limites if isinstance(limites, dict) \
                and "disponivel" in limites \
                else avaliar_limites_pista(limites)
            restantes = para_int(_primeiro(avaliado, (
                "pontos_restantes", "restantes")))
            limiar_restantes = cfg["limiares"][
                "limites_pista_restantes_alerta"]
            if avaliado.get("disponivel") and restantes is not None \
                    and restantes <= limiar_restantes:
                adicionar(_alerta_limites_pista(
                    para_int(_primeiro(avaliado, ("pontos_usados",
                                                  "usados"))),
                    restantes,
                    para_int(_primeiro(avaliado, (
                        "pontos_para_penalidade", "para_penalidade"))),
                    cfg, evento=False))

    # clima: intensidade de chuva e, sem número, o texto da condição
    if chuva is not None and chuva > 0.05:
        if chuva_forte:
            adicionar(_novo_alerta(
                "chuva_forte", "clima", "importante",
                "Chuva forte agora. Freia bem mais cedo e evita a zebra.",
                {"chuva_0_a_1": round(chuva, 3),
                 "chuva_anterior_0_a_1": chuva_anterior},
                severidade_valor=chuva))
        else:
            adicionar(_novo_alerta(
                "clima_chuva", "clima", "importante",
                "Pista com chuva. Freia mais cedo e evita a zebra.",
                {"chuva_0_a_1": round(chuva, 3),
                 "chuva_anterior_0_a_1": chuva_anterior},
                severidade_valor=chuva))
    else:
        clima_texto = ""
        if isinstance(clima, dict):
            clima_texto = str(_primeiro(clima, ("condicao", "descricao",
                                                "chuva")) or "")
        elif clima is not None:
            clima_texto = str(clima)
        if any(p in clima_texto.lower()
               for p in ("chuva", "rain", "molhad", "wet")) \
                and not any(a["id"] == "clima_mudou" for a in alertas):
            adicionar(_novo_alerta("clima_chuva", "clima", "importante",
                                   "Pista com chuva. Freia mais cedo e evita a zebra.",
                                   {"clima": clima_texto}))

    # jogador marcado (alertas já calculados por alertas_marcado)
    for legado in contexto.get("alertas_marcado") or []:
        tipo = legado.get("tipo") or "marcado"
        if any(a["id"] == tipo for a in alertas):
            continue
        prioridade = "importante" if tipo in ("pit_marcado", "gap_abaixo",
                                              "aproximacao", "troca_relacao") \
            else "info"
        frase = _frase_voz(legado.get("mensagem") or tipo)
        dados_marcado = {k: v for k, v in legado.items()
                         if k not in ("tipo", "mensagem")}
        dados_marcado.setdefault("nome", contexto.get("marcado_nome"))
        dados_marcado.setdefault("classe", contexto.get("marcado_classe"))
        marcado_ctx = contexto.get("marcado") \
            if isinstance(contexto.get("marcado"), dict) else {}
        dados_marcado.setdefault(
            "posicao_classe",
            contexto.get("marcado_posicao_classe")
            or marcado_ctx.get("posicao_classe"))
        dados_marcado.setdefault(
            "total_classe",
            contexto.get("marcado_total_classe")
            or marcado_ctx.get("total_classe"))
        if contexto.get("marcado_nome") \
                and str(contexto["marcado_nome"]) in frase:
            nome_marcado = str(contexto["marcado_nome"])
            substituto = "O jogador marcado" \
                if frase.startswith(nome_marcado) else "o jogador marcado"
            dados_marcado["frase_sem_nome"] = frase.replace(
                nome_marcado, substituto)
        adicionar(_novo_alerta(tipo, "marcado", prioridade, frase,
                               dados_marcado))

    if grupos.get("multiclasse", True):
        alertas.extend(_alertas_multiclasse(contexto, cfg))

    # nome do piloto (apelido > capturado) só nos alertas previstos;
    # frase_sem_nome guarda a genérica p/ a voz gravada sem o nome
    nome_exibicao, _origem = resolver_nome_exibicao(
        apelido=apelido_do_config(config),
        capturado=contexto.get("piloto_nome_exibicao")
        or (piloto.get("nome_exibicao")
            if isinstance(piloto, dict) else None))
    return aplicar_nome_piloto_alertas(alertas, nome_exibicao)

# --- Motor de prioridade + cooldown (estado persistido pelo coletor) -----

def aplicar_prioridade_cooldown(alertas, estado_anterior=None, agora_s=None,
                                config=None):
    """Ordena alertas, aplica cooldown e escolhe a próxima fala.

    ``estado_anterior`` é o conteúdo de ``alertas_estado.json`` (o coletor
    lê/grava; aqui é função pura). ``agora_s`` é o relógio em segundos
    (epoch), injetável nos testes.

    Regras:
    - crítico passa na frente de importante, que passa na frente de info;
    - repetição do mesmo alerta só depois do cooldown dele, ou antes se
      a severidade piorou (``severidade_valor`` maior, ou prioridade
      subiu) — piora fura o cooldown;
    - info é suprimido se um crítico/importante foi falado há pouco
      (``suprimir_info_apos_s``) ou se há crítico/importante para falar
      agora;
    - só UM alerta vira ``proxima_fala`` por coleta (o mais prioritário
      elegível); os outros ficam em ``alertas_ativos`` com
      ``falar_agora: false`` e o motivo, e podem falar na coleta seguinte.

    Devolve (alertas_ordenados, proxima_fala_ou_None, novo_estado).
    ``proxima_fala`` traz ``frase`` e ``interromper`` (com
    ``so_criticos_interrompem``, só crítico interrompe; importante/info
    esperam uma brecha). Quem fala é a IA/voz que lê o engenheiro.json.
    """
    import time as _time
    agora = float(agora_s) if agora_s is not None else _time.time()
    cfg = normalizar_config_alertas(config)
    estado_anterior = estado_anterior if isinstance(estado_anterior, dict) else {}
    ultimas = estado_anterior.get("ultimas_falas") \
        if isinstance(estado_anterior.get("ultimas_falas"), dict) else {}
    ultima_fala_em = para_float(estado_anterior.get("ultima_fala_em_s"))
    ultima_prioridade = estado_anterior.get("ultima_prioridade")

    candidatos = []
    for alerta in alertas or []:
        if not isinstance(alerta, dict) or not alerta.get("id"):
            continue
        if not cfg["habilitado"] or not cfg["grupos"].get(alerta.get("grupo"), True):
            continue
        item = dict(alerta)
        item.setdefault("prioridade", "info")
        item["cooldown_s"] = _cooldown_alerta(item, cfg)
        candidatos.append(item)
    candidatos.sort(key=lambda a: (_PESO_PRIORIDADE.get(a["prioridade"], 2),
                                   _ORDEM_GRUPO.get(a.get("grupo"), 99),
                                   a["id"]))

    # primeiro decide elegibilidade (cooldown/piora), sem escolher a fala
    for item in candidatos:
        anterior = ultimas.get(item["id"]) if isinstance(
            ultimas.get(item["id"]), dict) else None
        item["falar_agora"] = False
        item["motivo_supressao"] = None
        if anterior is None:
            item["_elegivel"] = True
            continue
        falado_em = para_float(anterior.get("em_s"))
        decorrido = agora - falado_em if falado_em is not None else None
        piorou = False
        sev_agora = para_float(item.get("severidade_valor"))
        sev_antes = para_float(anterior.get("severidade_valor"))
        if sev_agora is not None and sev_antes is not None and sev_agora > sev_antes:
            piorou = True
        if _PESO_PRIORIDADE.get(item["prioridade"], 2) < \
                _PESO_PRIORIDADE.get(anterior.get("prioridade"), 2):
            piorou = True
        if piorou:
            item["_elegivel"] = True
            item["motivo_supressao"] = None
        elif decorrido is not None and decorrido >= item["cooldown_s"]:
            item["_elegivel"] = True
        else:
            item["_elegivel"] = False
            item["motivo_supressao"] = "cooldown"

    tem_prioritario_elegivel = any(
        a["_elegivel"] and a["prioridade"] in ("critico", "importante")
        for a in candidatos)
    info_recente_suprime = (
        ultima_prioridade in ("critico", "importante")
        and ultima_fala_em is not None
        and agora - ultima_fala_em < cfg["suprimir_info_apos_s"])

    if tem_prioritario_elegivel or info_recente_suprime:
        for item in candidatos:
            if item["prioridade"] == "info" and item["_elegivel"]:
                item["motivo_supressao"] = "info_suprimido_por_prioritario"
    proxima = None
    for item in candidatos:  # já ordenado: crítico primeiro
        if not item["_elegivel"]:
            continue
        if item["prioridade"] == "info" and (tem_prioritario_elegivel
                                             or info_recente_suprime):
            item["motivo_supressao"] = "info_suprimido_por_prioritario"
            continue
        proxima = item
        break
    if proxima is not None:
        proxima["falar_agora"] = True
        proxima["motivo_supressao"] = None
    for item in candidatos:
        if item is not proxima and item["_elegivel"] \
                and item["motivo_supressao"] is None:
            item["motivo_supressao"] = "aguardando_vez"
        item.pop("_elegivel", None)

    novo_estado = {
        "versao": 1,
        "ultimas_falas": {k: dict(v) for k, v in ultimas.items()
                          if isinstance(v, dict)},
        "ultima_fala_em_s": ultima_fala_em,
        "ultima_prioridade": ultima_prioridade,
        "ultimo_spotter": estado_anterior.get("ultimo_spotter"),
    }
    proxima_fala = None
    if proxima is not None:
        interromper = proxima["prioridade"] == "critico" or \
            not cfg["so_criticos_interrompem"]
        proxima_fala = {"id": proxima["id"], "grupo": proxima["grupo"],
                        "prioridade": proxima["prioridade"],
                        "frase": proxima["frase"], "interromper": interromper,
                        "dados": proxima.get("dados") or {}}
        novo_estado["ultimas_falas"][proxima["id"]] = {
            "em_s": agora, "prioridade": proxima["prioridade"],
            "severidade_valor": proxima.get("severidade_valor"),
            "frase": proxima["frase"]}
        novo_estado["ultima_fala_em_s"] = agora
        novo_estado["ultima_prioridade"] = proxima["prioridade"]
    return candidatos, proxima_fala, novo_estado
