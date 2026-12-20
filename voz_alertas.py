"""PitWall LMU — alertas com voz PRÉ-GRAVADA (instantâneos).

Gerar voz na hora do alerta custa tempo (abrir o sintetizador, montar a
frase). Aqui as frases de alerta são gravadas UMA vez, em arquivos .wav
na pasta ``audios/``, e na hora do alerta o arquivo pronto só TOCA —
sem esperar gerar nada. É o mesmo princípio dos rádios pré-gravados dos
engenheiros/spotter profissionais.

Como funciona:

- Frases fixas (bandeiras, spotter, pit, dano crítico, combustível...)
  têm áudio próprio no catálogo ``FRASES_FIXAS``.
- Frases com números (gap, voltas, litros) são montadas com trechos
  pré-gravados: o texto antes/depois do número e o próprio número
  (``"Gap pra frente,"`` + ``"3,5"`` + ``"segundos."``). Trecho que
  ainda não existe é gerado uma vez e guardado (cache); nas próximas,
  toca do cache.
- O cache é por voz + velocidade configuradas: cada combinação mora
  numa subpasta própria de ``audios/`` com ``manifesto.json``. Trocar
  a voz ou a velocidade invalida o cache antigo (ele é ignorado e os
  áudios são gerados de novo na voz nova, na primeira vez que o piloto
  ligar ou clicar em "Gerar áudios dos alertas" no painel).
- Geração local e gratuita: SAPI do Windows (voz já instalada, grava
  direto em .wav) ou Piper, se configurado. Nada é baixado.
- Os áudios gerados ficam fora do zip compartilhável: cada piloto gera
  os seus, na voz dele, no PC dele.

Vozes pré-gravadas (escolha em ``voz.alertas_voz`` / painel →
Configurações → Voz dos alertas): ``"noelle"`` (feminina, padrão,
``audios/noelle/``), ``"masculina"`` (``audios/masculina/``) ou
``"local"`` (voz do PC, SAPI/Piper). Trocar a escolha troca o banco
gravado INTEIRO: só o banco escolhido toca — masculina escolhida
nunca toca áudio da Noelle e vice-versa, nem frase a frase. Se o
banco escolhido não existir/estiver vazio (sem ``manifesto.json``
válido com áudios), o fallback é honesto e declarado
(``BancoAlertas.aviso_fallback``/``origem``): cai para a voz local,
nunca para a outra voz gravada. Frase que faltar no banco escolhido
cai para o banco local (SAPI/Piper gravado) e, sem ele, para a fala
gerada na hora. Os áudios gravados são pessoais: ficam fora do zip
compartilhável.

Banco externo de vozes: ``voz.banco_externo_pasta`` aponta uma pasta
local já baixada/extraída pelo piloto (ex.: banco de áudios vindo do
Google Drive; este programa não acessa link nenhum nem baixa nada) e
``voz.banco_externo_prioridade`` diz onde ela entra na ordem:
``"antes"`` (padrão quando a pasta está configurada) = externo,
voz escolhida, local; ``"depois"`` = voz escolhida, externo, local.
A pasta é lida por ``manifesto.json`` opcional (mesmos formatos dos
bancos gravados:
id/texto -> arquivo), por arquivos nomeados pelo id do alerta
(``spotter_esquerda.wav``/``.mp3``) ou pelo slug da frase
(``carro-do-seu-lado-esquerdo-segura-a-linha.mp3``). Pasta ausente,
inexistente ou sem áudio utilizável é ignorada e o alerta cai para
voz escolhida/local, como antes.

Frase dinâmica com nome de jogador/número (ex.: carro colado em
alguém, amarela no setor 2, travamento numa roda) traz
``frase_sem_nome``: a versão genérica, sem o nome. Se a frase completa
não tiver áudio na voz gravada escolhida, toca a genérica NESSA voz antes de cair
para o banco local/SAPI. A frase fixa do id nunca substitui uma frase
dinâmica omitindo nome/número que ela não diz — exceto quando a
``frase_sem_nome`` é justamente essa frase fixa (a genérica prevista).

Só biblioteca padrão. Reprodução no Windows sem janela e sem roubar
foco: .wav via winsound, .mp3 via winmm/MCI (ctypes); interromper
para o áudio e mata geração em andamento.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import threading
import time
import unicodedata
from pathlib import Path

PASTA = Path(__file__).resolve().parent

# --------------------------------------------------------------------------
# Catálogo de frases fixas (mesmos textos que calculos.py emite)
# --------------------------------------------------------------------------

FRASES_FIXAS = {
    # boas-vindas ao ligar (uma vez por ligação; ver ligacao.py)
    "boas_vindas": "Seja bem-vindo ao PitWall, seu melhor engenheiro do automobilismo virtual.",
    # spotter
    "spotter_esquerda": "Carro do seu lado esquerdo. Segura a linha.",
    "spotter_direita": "Carro do seu lado direito. Segura a linha.",
    "spotter_dois_lados": "Carro dos dois lados. Fica no meio, sem virar.",
    "spotter_livre": "Livre dos dois lados agora.",
    # bandeiras / safety car
    "bandeira_amarela_setor": "Amarela no setor à frente. Alivia e não ultrapassa.",
    "bandeira_amarela": "Bandeira amarela. Alivia o ritmo.",
    "bandeira_vermelha": "Bandeira vermelha. Reduz e volta pros boxes.",
    "bandeira_azul": "Bandeira azul pra você. Deixa o mais rápido passar.",
    "bandeira_verde": "Bandeira verde, pista liberada.",
    "safety_car": "Safety car acionado. Segura o ritmo e o gap.",
    "safety_car_fim": "Safety car encerrado. Prepara a relargada.",
    "fcy": "Full course yellow acionado. Segura o ritmo e o gap.",
    "fcy_fim": "Full course yellow encerrado. Prepara a relargada.",
    # pit
    "pit_agora": "Pit nesta volta, é o limite da autonomia.",
    "pit_proxima_volta": "Pit na próxima volta, prepara a entrada.",
    "pit_entrada": "Você entrou nos boxes. Segue o limitador.",
    "pit_saida": "Saindo dos boxes. Pneu frio, primeira volta com calma.",
    "pit_aberto": "Boxes abertos. Pit liberado.",
    "pit_fechado": "Boxes fechados. Não entra no pit agora.",
    # sessão: formação, largada, última volta
    "volta_formacao": "Volta de formação. Aquece os pneus e mantém a posição.",
    "largada": "Largada agora. Boa corrida!",
    "ultima_volta_corrida": "Última volta da corrida.",
    # combustível / energia
    "combustivel_critico": "Combustível crítico. Pit agora.",
    "energia_critica": "Energia virtual crítica. Pit agora.",
    "combustivel_baixo": "Combustível baixo. Planeja o pit.",
    "energia_baixa": "Energia virtual baixa. Planeja o pit.",
    # danos / condição
    "dano_critico": "Dano crítico no carro. Avalia voltar pros boxes.",
    "dano_alto": "Dano alto no carro. Fica de olho no comportamento.",
    "pneu_critico": "Pneu no limite. Prepara a troca.",
    "freio_quente": "Freio muito quente. Alivia nas frenagens.",
    "motor_quente": "Motor quente demais. Alivia e confere o radiador.",
    # pneus (a frase com a roda travada é dinâmica; esta é a genérica,
    # também usada como frase_sem_nome dela)
    "travamento_pneu": "Travamento de pneu. Alivia o freio.",
    "pneu_frio": "Pneu frio. Aquece com calma.",
    "pneu_quente": "Pneu quente. Alivia nas curvas.",
    "desgaste_pneu": "Pneu desgastado. Prepara a troca.",
    # penalidades / clima / ritmo
    "penalidade_nova": "Penalidade nova pra você. Confere o tipo antes de cumprir.",
    "incidente_novo": "Incidente registrado. Mantém a corrida limpa daqui pra frente.",
    "clima_mudou": "O clima mudou. Fica de olho na aderência.",
    "chuva_chegando": "Chuva chegando. Prepara pneu de chuva.",
    "chuva_forte": "Chuva forte agora. Freia bem mais cedo e evita a zebra.",
    "melhor_volta": "Sua melhor volta até aqui. Bom ritmo.",
    # multiclasse
    "limite_pista": "Limite de pista registrado.",
    "limites_pista_esgotados": "Limites de pista esgotados. Próximo é penalidade.",
    "carro_saindo_pits": "Carro saindo dos boxes agora. Olho na saída do pit.",
}

# Trechos recorrentes das frases com número: gerar junto com as fixas
# deixa gap/voltas/litros instantâneos já na primeira corrida.
TRECHOS_RECORRENTES = (
    "Gap pra frente,", "Gap pra trás,", "segundos.", "segundo.",
    "voltas.", "volta.", "litros.", "litro.", "por cento.",
    "Janela de pit aberta, dá pra parar até a volta",
    "Classe rápida chegando atrás,", "Carro lento à frente,",
    "Combustível pra", "Energia pra", "Planeja o pit.",
    "Você está ganhando", "Você está perdendo", "por volta.",
    "Posição", "entrou nos boxes.", "saiu dos boxes.",
    # bandeira amarela com o número do setor falado
    "Amarela no setor", "Alivia e não ultrapassa.",
    # tempo de volta / setor lento (frases com número)
    "Última volta,", "Melhor volta,", "Diferença para a melhor,",
    "segundos acima da melhor.", "Você está perdendo tempo no setor",
    # travamento com a roda falada
    "Travamento de pneu na", "dianteira esquerda.", "dianteira direita.",
    "traseira esquerda.", "traseira direita.", "Alivia o freio.",
    # posição ganha/perdida e carro colado (nome é dinâmico: sem áudio
    # do nome, vale a frase_sem_nome genérica na voz gravada)
    "Você subiu para a posição", "Você caiu para a posição",
    "Você colou em", "colado atrás:", "chegando atrás,",
    "Deixa espaço na próxima reta.", "Prepara a passagem com calma.",
    # multiclasse: classes faladas pelo nome
    "Hypercar", "LMP2", "LMGT3", "GT3",
    "minuto,", "minutos,", "segundos e", "décimos.", "Bom ritmo.",
    "Igual à sua melhor.", "Sua melhor volta até aqui,",
    "Travamento de pneu na dianteira esquerda. Alivia o freio.",
    "Travamento de pneu na dianteira direita. Alivia o freio.",
    "Travamento de pneu na traseira esquerda. Alivia o freio.",
    "Travamento de pneu na traseira direita. Alivia o freio.",
    "Travamento de pneus. Alivia o freio.",
    "Pneu frio,", "Pneu quente,", "Pneu desgastado,", "graus.",
    "Aquece com calma.", "Alivia nas curvas.", "Prepara a troca.",
    "Pneu dianteira esquerda frio,", "Pneu dianteira direita frio,",
    "Pneu traseira esquerda frio,", "Pneu traseira direita frio,",
    "Pneu dianteira esquerda quente,", "Pneu dianteira direita quente,",
    "Pneu traseira esquerda quente,", "Pneu traseira direita quente,",
    "Pneu dianteira esquerda desgastado,",
    "Pneu dianteira direita desgastado,",
    "Pneu traseira esquerda desgastado,",
    "Pneu traseira direita desgastado,",
    "colou atrás:", "Defende a posição.", "Carro colado atrás:",
    "Você vem chegando no da frente:", "segundos e fechando.",
    "O de trás vem chegando:",
    "Limite de pista registrado. Você usou", "de", "pontos.",
    "Resta 1 antes da penalidade.", "Restam", "antes da penalidade.",
    "Limites de pista: resta 1 ponto antes da penalidade.",
    "Limites de pista: restam", "pontos antes da penalidade.",
    "Você usou", "Você subiu para a posição", "na sua categoria.",
    "Você caiu para a posição",
    # vocativo do piloto (nome é dinâmico: trecho do nome é gerado/
    # gravado à parte; sem ele na voz gravada, vale a frase_sem_nome)
    "Seja bem-vindo ao PitWall,",
    "seu melhor engenheiro do automobilismo virtual.",
    "Largada agora,", "Boa corrida!", "Última volta da corrida,",
    "Bom ritmo,", "Pit nesta volta, é o limite da autonomia.",
)

_NUMERO = re.compile(r"\d+(?:[.,]\d+)?")


def _dinamica_com_detalhe(frase, texto_fixo, frase_sem_nome=None):
    """A frase pedida diz nome/número que a frase fixa do id omite?

    True quando a frase difere da fixa E (traz número que a fixa não
    traz, ou vem com ``frase_sem_nome`` diferente dela — sinal de que
    há um nome de jogador no meio). Nesse caso a fixa NÃO pode
    substituir a frase pedida, salvo se a ``frase_sem_nome`` for a
    própria fixa (genérica prevista, ex.: travamento sem a roda).
    """
    frase = " ".join(str(frase or "").split())
    if not frase or not texto_fixo:
        return False
    if normalizar_texto(frase) == normalizar_texto(texto_fixo):
        return False
    if frase_sem_nome and normalizar_texto(frase_sem_nome) \
            != normalizar_texto(frase):
        return True
    numeros_frase = _NUMERO.findall(frase)
    return bool(numeros_frase) and numeros_frase != _NUMERO.findall(
        texto_fixo)


def dividir_em_trechos(frase):
    """Frase -> trechos faláveis: texto, número, texto, número...

    "Gap pra frente, 3,5 segundos." -> ["Gap pra frente,", "3,5",
    "segundos."]. Sem número, devolve a frase inteira como um trecho.
    Pontuação solta depois do número não vira trecho: "Amarela no
    setor 2. Alivia e não ultrapassa." -> ["Amarela no setor", "2",
    "Alivia e não ultrapassa."], casando com os trechos recorrentes.
    """
    frase = " ".join(str(frase or "").split())
    if not frase:
        return []

    def texto_falavel(trecho):
        trecho = trecho.strip().lstrip(".,;:!? ").strip()
        return trecho if any(c.isalnum() for c in trecho) else ""

    trechos, posicao = [], 0
    for achado in _NUMERO.finditer(frase):
        antes = frase[posicao:achado.start()].strip()
        if trechos:  # texto entre/depois de número: sem pontuação inicial
            antes = texto_falavel(antes)
        if antes:
            trechos.append(antes)
        trechos.append(achado.group(0))
        posicao = achado.end()
    resto = texto_falavel(frase[posicao:]) if trechos \
        else frase[posicao:].strip()
    if resto:
        trechos.append(resto)
    return trechos or [frase]


def dividir_em_trechos_com_nome(frase, nome):
    """Frase com vocativo -> trechos com o nome isolado, ou [].

    "Seja bem-vindo ao PitWall, Ana, seu melhor engenheiro..." com
    nome "Ana" -> ["Seja bem-vindo ao PitWall,", "Ana,",
    "seu melhor engenheiro..."]. Cada trecho ainda é dividido por
    números (dividir_em_trechos). Serve para o banco gravado montar a
    frase com nome só com trechos DA MESMA voz; faltando o trecho do
    nome (ou qualquer outro), quem chama toca a frase_sem_nome.
    """
    frase = " ".join(str(frase or "").split())
    nome = " ".join(str(nome or "").split())
    if not frase or not nome or nome not in frase:
        return []
    antes, _sep, depois = frase.partition(nome)
    trechos = []
    if antes.strip():
        trechos.extend(dividir_em_trechos(antes.strip()))
    # o nome leva a pontuação que o segue (",", ".", ":", "!")
    pontuacao = ""
    resto = depois
    if resto[:1] in (",", ".", ":", "!", ";"):
        pontuacao, resto = resto[0], resto[1:]
    trechos.append(nome + pontuacao)
    if resto.strip():
        trechos.extend(dividir_em_trechos(resto.strip()))
    return trechos


def assinatura_voz(config_voz):
    """Identidade do cache: motor + voz + velocidade (volume não grava)."""
    cfg = config_voz or {}
    motor = str(cfg.get("motor") or "sapi").lower()
    if motor == "piper":
        voz = Path(str(cfg.get("piper_modelo") or "piper")).stem
    else:
        voz = str(cfg.get("voz_nome") or "padrao")
    velocidade = cfg.get("velocidade")
    velocidade = 2 if velocidade is None else int(velocidade)
    velocidade = max(-10, min(10, velocidade))
    return {"motor": motor, "voz": voz, "velocidade": velocidade}


def _slug(texto):
    slug = re.sub(r"[^a-z0-9]+", "-", str(texto).lower()).strip("-")
    return slug[:40] or "voz"


class BancoAudios:
    """Cache de áudios pré-gravados em audios/<voz-velocidade>/.

    ``gerador(texto, caminho_wav, config_voz) -> bool`` e
    ``tocador(caminho_wav, volume) -> bool`` são injetáveis p/ teste;
    sem eles, usa SAPI/Piper para gerar e winsound para tocar.
    """

    def __init__(self, pasta=None, config_voz=None, gerador=None,
                 tocador=None):
        self.pasta = Path(pasta) if pasta else PASTA
        self.config_voz = dict(config_voz or {})
        self.assinatura = assinatura_voz(self.config_voz)
        nome_pasta = (f"{_slug(self.assinatura['motor'])}-"
                      f"{_slug(self.assinatura['voz'])}-"
                      f"vel{self.assinatura['velocidade']:+d}")
        self.pasta_audios = self.pasta / "audios" / nome_pasta
        self._gerador = gerador
        self._tocador = tocador
        self._trava = threading.Lock()
        self._interromper = threading.Event()

    # -- cache ----------------------------------------------------------
    def caminho_trecho(self, texto):
        chave = hashlib.sha1(
            f"{self.assinatura}|{texto}".encode("utf-8")).hexdigest()[:16]
        return self.pasta_audios / f"{chave}.wav"

    def _manifesto_ok(self):
        manifesto = self.pasta_audios / "manifesto.json"
        try:
            dados = json.loads(manifesto.read_text(encoding="utf-8"))
        except Exception:
            return False
        return dados.get("assinatura") == self.assinatura

    def _gravar_manifesto(self):
        self.pasta_audios.mkdir(parents=True, exist_ok=True)
        (self.pasta_audios / "manifesto.json").write_text(
            json.dumps({"assinatura": self.assinatura,
                        "frases": FRASES_FIXAS},
                       ensure_ascii=False, indent=2), encoding="utf-8")

    def tem_audio(self, texto):
        caminho = self.caminho_trecho(texto)
        return (self._manifesto_ok() and caminho.is_file()
                and caminho.stat().st_size > 44)

    def garantir_audio(self, texto):
        """Caminho do .wav do trecho, gerando e guardando se faltar.

        Devolve None se não deu para gerar (sem Windows/Piper); quem
        chama cai para a fala gerada na hora, como antes.
        """
        texto = " ".join(str(texto or "").split())
        if not texto:
            return None
        caminho = self.caminho_trecho(texto)
        with self._trava:
            if self.tem_audio(texto):
                return caminho
            self._gravar_manifesto()
            gerador = self._gerador or gerar_audio_local
            try:
                ok = gerador(texto, caminho, self.config_voz)
            except Exception:
                ok = False
            if ok and caminho.is_file() and caminho.stat().st_size > 44:
                return caminho
            return None

    def gerar_catalogo(self, progresso=None):
        """Gera de uma vez frases fixas + trechos recorrentes.

        É o botão "Gerar áudios dos alertas" do painel: gerar uma vez,
        antes da corrida, deixa todo alerta instantâneo. Devolve
        {gerados, ja_existiam, falhas}.
        """
        textos = list(dict.fromkeys(
            list(FRASES_FIXAS.values()) + list(TRECHOS_RECORRENTES)))
        resultado = {"gerados": 0, "ja_existiam": 0, "falhas": 0}
        for indice, texto in enumerate(textos, 1):
            if self.tem_audio(texto):
                resultado["ja_existiam"] += 1
            elif self.garantir_audio(texto) is not None:
                resultado["gerados"] += 1
            else:
                resultado["falhas"] += 1
            if progresso:
                progresso(indice, len(textos), texto)
        return resultado

    # -- reprodução -------------------------------------------------------
    def tocar_frase(self, frase, alerta_id=None, frase_sem_nome=None,
                    nome_piloto=None):
        """Toca a frase montando os trechos pré-gravados, na hora.

        ``nome_piloto`` é aceito por compatibilidade: a voz local gera
        o trecho do nome nela mesma, sem misturar vozes.

        Frase fixa do catálogo toca o áudio dela; frase com número toca
        trecho + número + unidade em sequência. Frase dinâmica com
        nome/número que a fixa do id omite NUNCA é substituída pela
        fixa: monta a frase pedida (a voz local sabe falar o nome); só
        se algum trecho não puder ser gerado e a ``frase_sem_nome``
        for a própria fixa, a genérica entra como último recurso.
        True se tocou tudo do banco; False se algum trecho não pôde
        ser gerado (quem chama fala gerando na hora, como antes).
        """
        texto_fixo = FRASES_FIXAS.get(alerta_id) if alerta_id else None
        dinamica = _dinamica_com_detalhe(frase, texto_fixo, frase_sem_nome)
        if texto_fixo and not dinamica:
            trechos = [texto_fixo]
        else:
            trechos = dividir_em_trechos(frase)
        if not trechos:
            return False
        caminhos = []
        for trecho in trechos:
            caminho = self.garantir_audio(trecho)
            if caminho is None:
                if dinamica and texto_fixo and frase_sem_nome and \
                        normalizar_texto(frase_sem_nome) == \
                        normalizar_texto(texto_fixo):
                    caminho_fixo = self.garantir_audio(texto_fixo)
                    if caminho_fixo is not None:
                        caminhos = [caminho_fixo]
                        break
                return False
            caminhos.append(caminho)
        self._interromper.clear()
        volume = max(0, min(100, int(self.config_voz.get("volume", 100))))
        tocador = self._tocador or tocar_wav
        for caminho in caminhos:
            if self._interromper.is_set():
                return True  # interrompido por alerta mais importante
            try:
                tocador(caminho, volume)
            except Exception:
                return False
        return True

    def interromper(self):
        """Para o áudio que está tocando (alerta crítico furando a fila
        ou desligar): purge do wav, fecha o mp3 e mata a geração SAPI/
        Piper em andamento, para a voz não continuar depois de desligar."""
        self._interromper.set()
        interromper_reproducao()
        interromper_geracao()


# --------------------------------------------------------------------------
# Geração local gratuita (SAPI grava .wav; Piper opcional) e reprodução
# --------------------------------------------------------------------------

_SCRIPT_GERAR_SAPI = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$sintetizador = New-Object System.Speech.Synthesis.SpeechSynthesizer
if ($env:PITWALL_VOZ) {
  try { $sintetizador.SelectVoice($env:PITWALL_VOZ) } catch {}
}
$sintetizador.Rate = [int]$env:PITWALL_VELOCIDADE
$sintetizador.Volume = 100
$texto = [Console]::In.ReadToEnd()
$sintetizador.SetOutputToWaveFile($env:PITWALL_SAIDA)
$sintetizador.Speak($texto)
$sintetizador.SetOutputToNull()
$sintetizador.Dispose()
"""


def gerar_audio_local(texto, caminho_wav, config_voz):
    """Grava o trecho em .wav com a voz local. False se não der."""
    cfg = config_voz or {}
    motor = str(cfg.get("motor") or "sapi").lower()
    caminho_wav = Path(caminho_wav)
    caminho_wav.parent.mkdir(parents=True, exist_ok=True)
    if motor == "piper" and cfg.get("piper_executavel") \
            and cfg.get("piper_modelo"):
        return _rodar_gerador(
            [str(cfg["piper_executavel"]), "--model",
             str(cfg["piper_modelo"]), "--output_file", str(caminho_wav)],
            entrada=str(texto).encode("utf-8")) and caminho_wav.is_file()
    if os.name != "nt":
        return False  # SAPI só no Windows; fora dele, fala gerada na hora
    velocidade = cfg.get("velocidade")
    velocidade = 2 if velocidade is None else int(velocidade)
    velocidade = max(-10, min(10, velocidade))
    ambiente = dict(os.environ)
    ambiente.update({"PITWALL_VOZ": str(cfg.get("voz_nome") or ""),
                     "PITWALL_VELOCIDADE": str(velocidade),
                     "PITWALL_SAIDA": str(caminho_wav)})
    return _rodar_gerador(
        ["powershell", "-NoProfile", "-NonInteractive",
         "-WindowStyle", "Hidden", "-Command", _SCRIPT_GERAR_SAPI],
        entrada=str(texto).encode("utf-8"), ambiente=ambiente) \
        and caminho_wav.is_file()


def tocar_wav(caminho_wav, volume=100):
    """Toca o áudio pronto (.wav ou .mp3), sem janela."""
    return tocar_audio(caminho_wav, volume)


def _wav_com_volume(caminho, volume):
    """Cópia temporária do .wav com volume reduzido (cache intacto)."""
    import array
    import tempfile
    import wave
    try:
        with wave.open(str(caminho), "rb") as entrada:
            parametros = entrada.getparams()
            quadros = entrada.readframes(entrada.getnframes())
        if parametros.sampwidth != 2:
            return None
        amostras = array.array("h")
        amostras.frombytes(quadros)
        fator = max(0, min(100, volume)) / 100.0
        for i in range(len(amostras)):
            amostras[i] = int(amostras[i] * fator)
        temporario = tempfile.NamedTemporaryFile(
            suffix=".wav", delete=False)
        temporario.close()
        with wave.open(temporario.name, "wb") as saida:
            saida.setparams(parametros)
            saida.writeframes(amostras.tobytes())
        return Path(temporario.name)
    except Exception:
        return None


# --------------------------------------------------------------------------
# Reprodução .wav/.mp3 sem janela e geração interruptível
# --------------------------------------------------------------------------

_processos_geracao = set()
_trava_processos = threading.Lock()
_alias_mci_atual = [None]


def _rodar_gerador(comando, entrada=None, ambiente=None, timeout=60):
    """Subprocesso de geração registrado: interromper_geracao mata."""
    opcoes = {"stdin": subprocess.PIPE, "stdout": subprocess.DEVNULL,
              "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        opcoes["creationflags"] = subprocess.CREATE_NO_WINDOW
    if ambiente is not None:
        opcoes["env"] = ambiente
    try:
        processo = subprocess.Popen(comando, **opcoes)
    except Exception:
        return False
    with _trava_processos:
        _processos_geracao.add(processo)
    try:
        processo.communicate(input=entrada, timeout=timeout)
        return processo.returncode == 0
    except Exception:
        try:
            processo.kill()
        except Exception:
            pass
        return False
    finally:
        with _trava_processos:
            _processos_geracao.discard(processo)


def interromper_geracao():
    with _trava_processos:
        processos = list(_processos_geracao)
    for processo in processos:
        try:
            processo.terminate()
        except Exception:
            pass


def _mci(comando):
    import ctypes
    buffer = ctypes.create_unicode_buffer(512)
    erro = ctypes.windll.winmm.mciSendStringW(
        comando, buffer, 512, None)
    return erro, buffer.value


def interromper_reproducao():
    """Para wav (purge) e mp3 (fecha o alias MCI) que estejam tocando."""
    if os.name != "nt":
        return
    try:
        import winsound
        winsound.PlaySound(None, winsound.SND_PURGE)
    except Exception:
        pass
    alias = _alias_mci_atual[0]
    if alias:
        try:
            _mci(f"close {alias}")
        except Exception:
            pass
        _alias_mci_atual[0] = None


def tocar_audio(caminho, volume=100, interromper=None):
    """Toca .wav (winsound) ou .mp3 (winmm MCI), sem janela/foco.

    ``interromper`` é um threading.Event opcional conferido em ciclos
    de 0,05 s durante o mp3. Volume 0..100. False fora do Windows ou
    se o arquivo não tocar (quem chama cai para a fala na hora).
    """
    if os.name != "nt":
        return False
    caminho = Path(caminho)
    volume = max(0, min(100, int(volume)))
    if caminho.suffix.lower() == ".wav":
        import winsound
        alvo = caminho
        if volume < 100:
            alvo = _wav_com_volume(caminho, volume) or caminho
        winsound.PlaySound(str(alvo),
                           winsound.SND_FILENAME | winsound.SND_NODEFAULT)
        return True
    if caminho.suffix.lower() not in (".mp3", ".m4a", ".wma"):
        return False
    alias = f"pitwall_{os.getpid()}_{threading.get_ident()}"
    try:
        erro, _ = _mci(f'open "{caminho}" type mpegvideo alias {alias}')
        if erro:
            return False
        _alias_mci_atual[0] = alias
        _mci(f"setaudio {alias} volume to {volume * 10}")
        erro, _ = _mci(f"play {alias}")
        if erro:
            return False
        while True:
            if interromper is not None and interromper.is_set():
                return True
            erro, modo = _mci(f"status {alias} mode")
            if erro or modo.strip().lower() != "playing":
                return True
            time.sleep(0.05)
    except Exception:
        return False
    finally:
        try:
            _mci(f"close {alias}")
        except Exception:
            pass
        if _alias_mci_atual[0] == alias:
            _alias_mci_atual[0] = None


# --------------------------------------------------------------------------
# Vozes pré-gravadas (audios/noelle/ e audios/masculina/ + manifesto.json)
# --------------------------------------------------------------------------

# Escolhas de voz.alertas_voz -> subpasta do banco gravado (local = PC).
VOZES_ALERTAS = ("noelle", "masculina", "local")
PASTAS_VOZES_GRAVADAS = {"noelle": "noelle", "masculina": "masculina"}
ROTULOS_VOZES_ALERTAS = {"noelle": "Noelle (feminina)",
                         "masculina": "Masculina",
                         "local": "voz do PC (local)"}
_ALIASES_VOZ = {"feminina": "noelle", "fem": "noelle",
                "masculino": "masculina", "masc": "masculina",
                "pc": "local", "sapi": "local", "windows": "local"}


def normalizar_voz_alertas(valor):
    """voz.alertas_voz -> 'noelle' | 'masculina' | 'local'.

    Ausente/vazio = padrão 'noelle'. Valor desconhecido NÃO vira a
    Noelle em silêncio: vale 'local' (quem chama declara o fallback
    em BancoAlertas.aviso_fallback).
    """
    texto = str(valor or "").strip().lower()
    if not texto:
        return "noelle"
    texto = _ALIASES_VOZ.get(texto, texto)
    return texto if texto in VOZES_ALERTAS else "local"

def normalizar_texto(texto):
    """Minúsculas, sem acento/pontuação: casa frase com o manifesto."""
    texto = unicodedata.normalize("NFKD", str(texto or "").lower())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9,]+", " ", texto).split())


def _entradas_manifesto(dados):
    """Aceita os formatos razoáveis de manifesto -> [(id, texto, arquivo)].

    {"frases": {"boas_vindas": "boas_vindas.mp3"}},
    {"frases": {"boas_vindas": {"arquivo": "...", "texto": "..."}}},
    {"frases": [{"id": ..., "texto": ..., "arquivo": ...}]},
    {"audios"|"arquivos": {...}} ou o dict direto id -> arquivo.
    """
    if not isinstance(dados, dict):
        return []
    # manifesto real: {"arquivos": {texto_exato: arquivo},
    # "frases_fixas": {id: {texto, arquivo}}} — mescla todas as seções
    secoes = [dados[chave] for chave in
              ("frases", "frases_fixas", "audios", "arquivos", "alertas",
               "trechos", "numeros") if chave in dados]
    if not secoes:
        secoes = [{k: v for k, v in dados.items()
                   if not k.startswith("_") and k not in
                   ("voz", "assinatura", "gerado_em", "versao",
                    "formato", "idioma", "descricao")}]
    entradas = []
    for bruto in secoes:
        if isinstance(bruto, list):
            for item in bruto:
                if isinstance(item, dict):
                    entradas.append((item.get("id") or item.get("chave"),
                                     item.get("texto") or item.get("frase"),
                                     item.get("arquivo")
                                     or item.get("caminho")
                                     or item.get("audio")))
        elif isinstance(bruto, dict):
            for chave, valor in bruto.items():
                if isinstance(valor, dict):
                    entradas.append((chave,
                                     valor.get("texto")
                                     or valor.get("frase"),
                                     valor.get("arquivo")
                                     or valor.get("caminho")
                                     or valor.get("audio")))
                elif isinstance(valor, str):
                    entradas.append((chave, None, valor))
    return [(i, t, a) for i, t, a in entradas if a]


class BancoGravado:
    """Áudios pré-gravados de UMA voz em audios/<voz>/ (+ manifesto).

    ``nome_voz`` é 'noelle' (audios/noelle/) ou 'masculina'
    (audios/masculina/); cada instância lê SÓ a sua pasta — trocar a
    voz troca o banco inteiro, sem misturar. Só toca o que existe e
    está no manifesto (ou arquivo com o nome do id do alerta). Frase
    com número só toca se TODOS os trechos existirem nessa voz —
    nunca mistura vozes no meio da frase; quem chama cai para o
    banco local/SAPI da frase inteira.
    """

    def __init__(self, pasta=None, config_voz=None, tocador=None,
                 nome_voz="noelle"):
        self.nome_voz = normalizar_voz_alertas(nome_voz)
        if self.nome_voz == "local":
            self.nome_voz = "noelle"
        self.pasta = Path(pasta) if pasta else PASTA
        self.config_voz = dict(config_voz or {})
        self.pasta_audios = (self.pasta / "audios"
                             / PASTAS_VOZES_GRAVADAS[self.nome_voz])
        self._tocador = tocador
        self._interromper = threading.Event()
        self._por_id = {}
        self._por_texto = {}
        self._carregar()

    def _carregar(self):
        manifesto = self.pasta_audios / "manifesto.json"
        try:
            dados = json.loads(manifesto.read_text(encoding="utf-8-sig"))
        except Exception:
            return
        for id_, texto, arquivo in _entradas_manifesto(dados):
            caminho = Path(str(arquivo))
            if not caminho.is_absolute():
                caminho = self.pasta_audios / caminho
            if caminho.suffix.lower() not in (".wav", ".mp3", ".m4a", ".wma"):
                continue
            if not caminho.is_file() or caminho.stat().st_size <= 44:
                continue
            if id_:
                self._por_id[str(id_)] = caminho
                # id pode ser o próprio texto da frase/trecho
                self._por_texto.setdefault(normalizar_texto(id_), caminho)
            if texto:
                self._por_texto[normalizar_texto(texto)] = caminho
            # texto conhecido do catálogo pelo id
            if id_ in FRASES_FIXAS:
                self._por_texto.setdefault(
                    normalizar_texto(FRASES_FIXAS[id_]), caminho)

    def disponivel(self):
        return bool(self._por_id or self._por_texto)

    def arquivo_para(self, texto=None, alerta_id=None):
        if alerta_id and str(alerta_id) in self._por_id:
            return self._por_id[str(alerta_id)]
        if alerta_id:
            for extensao in (".mp3", ".wav", ".m4a"):
                caminho = self.pasta_audios / f"{alerta_id}{extensao}"
                if caminho.is_file() and caminho.stat().st_size > 44:
                    return caminho
        if texto:
            return self._por_texto.get(normalizar_texto(texto))
        return None

    def _caminhos_para(self, texto, alerta_id=None, nome_piloto=None):
        """Áudios da frase inteira ou de todos os trechos, ou None.

        Sem ``alerta_id``, só casa pelo texto/trechos: é assim que a
        frase dinâmica não é substituída pelo áudio fixo do id. Com
        ``nome_piloto`` (vocativo do piloto), tenta também os trechos
        com o nome isolado — tudo nesta voz; faltando qualquer trecho,
        None e quem chama toca a frase_sem_nome nesta mesma voz.
        """
        texto = " ".join(str(texto or "").split())
        if not texto:
            return None
        caminho = self.arquivo_para(texto, alerta_id)
        if caminho:
            return [caminho]
        for trechos in (dividir_em_trechos(texto),
                        dividir_em_trechos_com_nome(texto, nome_piloto)):
            if not trechos:
                continue
            caminhos = []
            for trecho in trechos:
                caminho = self.arquivo_para(trecho)
                if caminho is None:
                    caminhos = None
                    break  # falta trecho: frase inteira no fallback
                caminhos.append(caminho)
            if caminhos:
                return caminhos
        return None

    def tocar_frase(self, frase, alerta_id=None, frase_sem_nome=None,
                    nome_piloto=None):
        """Frase completa nessa voz; faltando, a genérica sem nome.

        Dinâmica com nome/número que a fixa do id omite nunca toca a
        fixa no lugar: tenta a frase pedida (inteira/trechos, incl. o
        trecho do nome do piloto quando ``nome_piloto`` vem), depois
        a ``frase_sem_nome`` nessa voz — que pode ser a própria fixa,
        quando ela é a genérica prevista — e só então devolve False
        para quem chama cair no banco local/SAPI com a frase inteira.
        Nunca mistura vozes no meio da frase.
        """
        texto_fixo = FRASES_FIXAS.get(alerta_id) if alerta_id else None
        dinamica = _dinamica_com_detalhe(frase, texto_fixo, frase_sem_nome)
        caminhos = None
        if frase:
            # id só entra quando a fixa não omite nada da frase pedida
            caminhos = self._caminhos_para(
                frase, alerta_id=None if dinamica else alerta_id,
                nome_piloto=nome_piloto)
        if caminhos is None and frase_sem_nome and \
                normalizar_texto(frase_sem_nome) != normalizar_texto(frase):
            generica_eh_fixa = bool(texto_fixo) and \
                normalizar_texto(frase_sem_nome) == \
                normalizar_texto(texto_fixo)
            caminhos = self._caminhos_para(
                frase_sem_nome,
                alerta_id=alerta_id if generica_eh_fixa else None)
        if caminhos is None and not dinamica and (texto_fixo or alerta_id):
            caminhos = self._caminhos_para(texto_fixo, alerta_id=alerta_id)
            if caminhos is None:
                caminho_id = self.arquivo_para(None, alerta_id)
                caminhos = [caminho_id] if caminho_id else None
        if not caminhos:
            return False
        self._interromper.clear()
        volume = max(0, min(100, int(self.config_voz.get("volume", 100))))
        for caminho in caminhos:
            if self._interromper.is_set():
                return True
            try:
                if self._tocador is not None:
                    ok = self._tocador(caminho, volume)
                else:
                    ok = tocar_audio(caminho, volume,
                                     interromper=self._interromper)
            except Exception:
                return False
            if ok is False:
                return False
        return True

    def interromper(self):
        self._interromper.set()
        interromper_reproducao()


class BancoNoelle(BancoGravado):
    """Banco da Noelle (audios/noelle/) — nome mantido por compat."""

    def __init__(self, pasta=None, config_voz=None, tocador=None):
        super().__init__(pasta=pasta, config_voz=config_voz,
                         tocador=tocador, nome_voz="noelle")


class BancoMasculina(BancoGravado):
    """Banco da voz masculina (audios/masculina/)."""

    def __init__(self, pasta=None, config_voz=None, tocador=None):
        super().__init__(pasta=pasta, config_voz=config_voz,
                         tocador=tocador, nome_voz="masculina")


def slug_frase(texto):
    """Slug da frase p/ nomear arquivo: sem acento, hífens, minúsculas.

    "Carro do seu lado esquerdo. Segura a linha." ->
    "carro-do-seu-lado-esquerdo-segura-a-linha" (o arquivo seria
    ``carro-do-seu-lado-esquerdo-segura-a-linha.wav`` ou ``.mp3``).
    A variante com ``_`` no lugar do hífen também é aceita na leitura.
    """
    texto = unicodedata.normalize("NFKD", str(texto or "").lower())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", texto).strip("-")


def _prioridade_banco_externo(config_voz):
    prioridade = str((config_voz or {}).get("banco_externo_prioridade")
                     or "antes").strip().lower()
    return prioridade if prioridade in ("antes", "depois") else "antes"


def _pasta_banco_externo(config_voz, pasta_base=None):
    """Pasta local do banco externo (``voz.banco_externo_pasta``) ou None.

    Caminho relativo é resolvido a partir da pasta do pacote (ou de
    ``pasta_base``); aspas em volta do caminho colado são toleradas.
    Nada é acessado pela rede: é só uma pasta já existente no PC.
    """
    bruto = (config_voz or {}).get("banco_externo_pasta")
    if bruto is None:
        return None
    texto = str(bruto).strip().strip('"').strip("'").strip()
    if not texto:
        return None
    caminho = Path(texto).expanduser()
    if not caminho.is_absolute():
        caminho = (Path(pasta_base) if pasta_base else PASTA) / caminho
    return caminho


_EXTENSOES_AUDIO = (".wav", ".mp3", ".m4a", ".wma")


class BancoExterno(BancoGravado):
    """Banco de áudios externo numa pasta local apontada pelo piloto.

    Mesma reprodução do ``BancoGravado`` (``tocar_frase(frase,
    alerta_id, frase_sem_nome)`` herdado: frase completa nessa voz,
    faltando ela a ``frase_sem_nome`` genérica NESSA voz, nunca a fixa
    omitindo nome/número e nunca misturando vozes no meio da frase).
    O que muda é onde os áudios moram e como são achados, nesta ordem:

    1. ``manifesto.json`` opcional na pasta, nos mesmos formatos do
       bancos gravados (id/texto -> arquivo; ver ``_entradas_manifesto``);
    2. arquivo nomeado pelo id do alerta (``spotter_esquerda.wav``,
       ``.mp3``, ``.m4a`` ou ``.wma``), na pasta ou numa subpasta
       dela (zip extraído costuma vir com uma pasta dentro da outra);
    3. arquivo nomeado pelo slug da frase/trecho (``slug_frase``,
       hífen ou ``_``).

    Pasta não configurada, inexistente ou sem áudio utilizável:
    ``disponivel()`` é False e quem chama cai para a voz escolhida/local.
    """

    def __init__(self, pasta=None, config_voz=None, tocador=None,
                 pasta_base=None):
        # ``pasta`` aqui é a pasta DO BANCO externo; sem ela, vale
        # voz.banco_externo_pasta (relativa a pasta_base/pacote).
        self.config_voz = dict(config_voz or {})
        if pasta:
            texto = str(pasta).strip().strip('"').strip("'").strip()
            caminho = Path(texto).expanduser() if texto else None
            if caminho is not None and not caminho.is_absolute():
                caminho = (Path(pasta_base) if pasta_base else PASTA) \
                    / caminho
        else:
            caminho = _pasta_banco_externo(self.config_voz, pasta_base)
        self.nome_voz = "externo"
        self.pasta = caminho
        self.pasta_externa = caminho
        self.pasta_audios = caminho
        self.prioridade = _prioridade_banco_externo(self.config_voz)
        self._tocador = tocador
        self._interromper = threading.Event()
        self._por_id = {}
        self._por_texto = {}
        self._por_arquivo = {}  # stem minúsculo (id/slug) -> caminho
        self._carregar()

    def _carregar(self):
        if self.pasta_audios is None or not self.pasta_audios.is_dir():
            return
        super()._carregar()  # manifesto.json, se existir
        # slug conhecido -> texto, para arquivo slug casar pelo texto
        textos_por_slug = {}
        for texto in list(FRASES_FIXAS.values()) \
                + list(TRECHOS_RECORRENTES):
            textos_por_slug.setdefault(slug_frase(texto), texto)
        # varre a pasta e subpastas (profundidade limitada: apontar a
        # pasta errada não vira varredura do disco inteiro)
        base = self.pasta_audios
        for raiz, subpastas, arquivos in os.walk(base):
            profundidade = len(Path(raiz).relative_to(base).parts)
            if profundidade >= 3:
                subpastas[:] = []
            subpastas.sort()
            for nome in sorted(arquivos):
                caminho = Path(raiz) / nome
                if caminho.suffix.lower() not in _EXTENSOES_AUDIO:
                    continue
                try:
                    if caminho.stat().st_size <= 44:
                        continue
                except OSError:
                    continue
                stem = caminho.stem
                self._por_arquivo.setdefault(stem.lower(), caminho)
                if stem in FRASES_FIXAS:
                    self._por_id.setdefault(stem, caminho)
                    self._por_texto.setdefault(
                        normalizar_texto(FRASES_FIXAS[stem]), caminho)
                texto_slug = textos_por_slug.get(
                    stem.lower().replace("_", "-"))
                if texto_slug:
                    self._por_texto.setdefault(
                        normalizar_texto(texto_slug), caminho)

    def disponivel(self):
        return bool(self.pasta_audios is not None
                    and self.pasta_audios.is_dir()
                    and (self._por_id or self._por_texto
                         or self._por_arquivo))

    def arquivo_para(self, texto=None, alerta_id=None):
        caminho = super().arquivo_para(texto, alerta_id)
        if caminho is not None:
            return caminho
        if alerta_id:
            caminho = self._por_arquivo.get(str(alerta_id).lower())
            if caminho is not None:
                return caminho
        if texto:
            slug = slug_frase(texto)
            if slug:
                return self._por_arquivo.get(slug) or \
                    self._por_arquivo.get(slug.replace("-", "_"))
        return None

    def gerar_catalogo(self, progresso=None):
        """Banco externo já vem gravado: informa a origem, gera nada."""
        presentes = sum(
            1 for alerta_id, texto in FRASES_FIXAS.items()
            if self.arquivo_para(texto, alerta_id) is not None)
        return {"gerados": 0, "ja_existiam": presentes, "falhas": 0,
                "origem": "externo", "banco_externo": True,
                "pasta": str(self.pasta_audios) if self.pasta_audios
                else None}


class BancoAlertas:
    """Banco de alertas conforme a voz escolhida (sem misturar).

    ``voz.alertas_voz`` escolhe UM banco gravado: ``"noelle"``
    (audios/noelle/, padrão), ``"masculina"`` (audios/masculina/) ou
    ``"local"`` (só a voz do PC). Só o banco escolhido entra na
    ordem — a outra voz gravada nunca toca, nem para frase que
    faltar. Banco escolhido ausente/vazio (ou valor desconhecido no
    config): fallback honesto para a voz local, declarado em
    ``aviso_fallback`` e em ``origem == "local"``.

    Banco externo (``voz.banco_externo_pasta``) é uma configuração
    separada e explícita do piloto: se apontado e com áudios, entra
    na ordem conforme ``voz.banco_externo_prioridade`` (``"antes"`` =
    externo, voz escolhida, local; ``"depois"`` = voz escolhida,
    externo, local). Sem banco externo configurado, é só a voz
    escolhida + local por último (o local gera o que faltar).
    Pasta externa inexistente/vazia é ignorada.
    """

    def __init__(self, pasta=None, config_voz=None, gerador=None,
                 tocador=None):
        self.config_voz = dict(config_voz or {})
        bruto = self.config_voz.get("alertas_voz")
        self.escolha_voz = normalizar_voz_alertas(bruto)
        self.aviso_fallback = None
        if bruto not in (None, "") and str(bruto).strip().lower() \
                not in VOZES_ALERTAS + tuple(_ALIASES_VOZ):
            self.aviso_fallback = (
                f"voz.alertas_voz={bruto!r} não é noelle/masculina/"
                "local; usando a voz do PC (local).")
        self.banco_gravado = None
        if self.escolha_voz in PASTAS_VOZES_GRAVADAS:
            candidata = BancoGravado(pasta=pasta,
                                     config_voz=self.config_voz,
                                     tocador=tocador,
                                     nome_voz=self.escolha_voz)
            if candidata.disponivel():
                self.banco_gravado = candidata
            elif self.aviso_fallback is None:
                rotulo = ROTULOS_VOZES_ALERTAS[self.escolha_voz]
                self.aviso_fallback = (
                    f"Banco da voz {rotulo} não encontrado em "
                    f"audios/{PASTAS_VOZES_GRAVADAS[self.escolha_voz]}/ "
                    "(manifesto.json com áudios); usando a voz do PC "
                    "(local) — a outra voz gravada não é usada.")
        # compatibilidade: .noelle/.masculina só quando é a escolhida
        self.noelle = self.banco_gravado \
            if self.escolha_voz == "noelle" else None
        self.masculina = self.banco_gravado \
            if self.escolha_voz == "masculina" else None
        self.externo = None
        if _pasta_banco_externo(self.config_voz, pasta) is not None:
            candidato = BancoExterno(config_voz=self.config_voz,
                                     tocador=tocador, pasta_base=pasta)
            if candidato.disponivel():
                self.externo = candidato
        self.banco_externo = self.externo
        self.prioridade_externo = _prioridade_banco_externo(
            self.config_voz)
        self.local = BancoAudios(pasta=pasta, config_voz=self.config_voz,
                                 gerador=gerador, tocador=tocador)
        gravados = [("externo", self.externo),
                    (self.escolha_voz, self.banco_gravado)]
        if self.prioridade_externo == "depois":
            gravados.reverse()
        self._ordem = [(nome, banco) for nome, banco in gravados
                       if banco is not None] + [("local", self.local)]
        self.origem = self._ordem[0][0]

    def tocar_frase(self, frase, alerta_id=None, frase_sem_nome=None,
                    nome_piloto=None):
        # Cada banco gravado tenta a frase completa (trechos, incl. o
        # do nome do piloto) e, faltando ela,
        # a genérica sem nome NAQUELA voz; só então o próximo banco
        # entra, e o local por último monta a frase inteira (com
        # nome/número) em vez de tocar a fixa omitindo o detalhe.
        for nome, banco in self._ordem:
            if nome == "local":
                return banco.tocar_frase(
                    frase, alerta_id=alerta_id,
                    frase_sem_nome=frase_sem_nome,
                    nome_piloto=nome_piloto)
            try:
                if banco.tocar_frase(frase, alerta_id=alerta_id,
                                     frase_sem_nome=frase_sem_nome,
                                     nome_piloto=nome_piloto):
                    return True
            except Exception:
                pass
        return False

    def gerar_catalogo(self, progresso=None):
        """Botão do painel: banco gravado pronto, nada a gerar.

        Com o externo disponível e na frente da ordem, informa
        ``origem: "externo"``; com a voz gravada escolhida
        (noelle/masculina) disponível, informa essa origem e quantos
        alertas do catálogo realmente têm áudio nela. Banco
        escolhido faltando: gera o catálogo LOCAL e declara o
        fallback em ``aviso_fallback`` (nunca gera nem usa a outra
        voz gravada)."""
        if self.origem == "externo":
            resultado = self.externo.gerar_catalogo(progresso=progresso)
            resultado["escolha_voz"] = self.escolha_voz
            resultado["aviso_fallback"] = self.aviso_fallback
            return resultado
        if self.banco_gravado is not None:
            presentes = sum(
                1 for alerta_id, texto in FRASES_FIXAS.items()
                if self.banco_gravado.arquivo_para(texto, alerta_id)
                is not None)
            return {"gerados": 0, "ja_existiam": presentes,
                    "falhas": 0, "origem": self.escolha_voz,
                    "escolha_voz": self.escolha_voz,
                    "aviso_fallback": None,
                    "banco_externo": self.externo is not None}
        resultado = self.local.gerar_catalogo(progresso=progresso)
        resultado["origem"] = "local"
        resultado["escolha_voz"] = self.escolha_voz
        resultado["aviso_fallback"] = self.aviso_fallback
        resultado["banco_externo"] = False
        return resultado

    def interromper(self):
        for _nome, banco in self._ordem:
            banco.interromper()


def selecionar_banco(pasta=None, config_voz=None, gerador=None,
                     tocador=None):
    """Banco de alertas conforme a voz configurada.

    ``voz.alertas_voz``: noelle (padrão) | masculina | local — só o
    banco escolhido toca, sem misturar; banco faltando cai para a
    voz local com ``aviso_fallback`` declarado. Banco externo
    opcional à parte (``voz.banco_externo_pasta``)."""
    return BancoAlertas(pasta=pasta, config_voz=config_voz,
                        gerador=gerador, tocador=tocador)


def voz_noelle_disponivel(pasta=None):
    return BancoNoelle(pasta=pasta).disponivel()


def voz_masculina_disponivel(pasta=None):
    return BancoMasculina(pasta=pasta).disponivel()


def voz_gravada_disponivel(nome_voz, pasta=None):
    """True se o banco gravado da voz (noelle/masculina) tem áudios."""
    if normalizar_voz_alertas(nome_voz) not in PASTAS_VOZES_GRAVADAS:
        return False
    return BancoGravado(pasta=pasta, nome_voz=nome_voz).disponivel()


def banco_externo_disponivel(config_voz=None, pasta=None):
    """True se voz.banco_externo_pasta aponta pasta com áudios."""
    if _pasta_banco_externo(config_voz, pasta) is None:
        return False
    return BancoExterno(config_voz=config_voz,
                        pasta_base=pasta).disponivel()
