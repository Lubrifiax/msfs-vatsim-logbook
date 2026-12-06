"""Écoute ATC -> Carnet de vol.

À lancer sur le PC où tourne vPilot. Le script écoute ce que vPilot joue dans ton casque,
le transcrit sur place avec Whisper (reconnaissance vocale hors ligne, rien ne part sur Internet)
et envoie le texte au Carnet de vol, qui l'explique en français et te propose la collation.

Il n'émet jamais rien sur VATSIM : c'est toi qui parles, comme d'habitude.

    py ecouter_atc.py http://192.168.1.20:8080
    py ecouter_atc.py http://192.168.1.20:8080 --list-devices
    py ecouter_atc.py http://192.168.1.20:8080 --device "CABLE Output"
    py ecouter_atc.py http://192.168.1.20:8080 --demo          (messages d'exemple, sans son ni Whisper)
    py ecouter_atc.py http://192.168.1.20:8080 --file essai.wav (transcrit un enregistrement)

Prérequis : py -m pip install faster-whisper soundcard numpy
"""
import argparse
import json
import math
import os
import queue
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
import console as ui  # noqa: E402

RATE = 16000
FRAME = 480                     # 30 ms


# ------------------------------------------------------------------ échanges avec le Carnet
def _http(base, path, payload=None, method=None, timeout=6):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(base.rstrip("/") + path, data=data, method=method or ("POST" if data else "GET"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"null")


class Carnet:
    def __init__(self, base, info):
        self.base, self.info = base, info
        self.context = {}
        self.down = False
        self.lock = threading.Lock()

    def heartbeat_loop(self):
        while True:
            try:
                r = _http(self.base, "/api/atc/heartbeat", self.info)
                with self.lock:
                    self.context = (r or {}).get("context") or {}
                if self.down:
                    ui.ok("Carnet de vol à nouveau joignable.")
                self.down = False
            except (urllib.error.URLError, OSError, ValueError) as e:
                if not self.down:
                    ui.warn(f"Carnet de vol injoignable ({e}). Nouvel essai en continu…")
                self.down = True
            time.sleep(15)

    def send(self, item):
        for attempt in range(3):
            try:
                _http(self.base, "/api/atc/transcript", item)
                return True
            except (urllib.error.URLError, OSError) as e:
                if attempt == 2:
                    ui.warn(f"Message non envoyé au carnet : {e}")
                time.sleep(1)
        return False

    def ctx(self):
        with self.lock:
            return dict(self.context)


# ------------------------------------------------------------------ vocabulaire donné à Whisper
BASE_PROMPT = ("ATC radio, VATSIM. Cleared to, climb, descend, maintain, flight level, heading, squawk, QNH, "
               "contact, runway, line up and wait, cleared for takeoff, cleared to land, hold short, taxi via, "
               "direct, report, roger, wilco, niner, tree, fife.")


def build_prompt(ctx):
    parts = [BASE_PROMPT]
    cs = ctx.get("say") or ctx.get("callsign")
    if cs:
        parts.append(f"Callsign {cs}.")
    if ctx.get("say_short") and ctx.get("say_short") != cs:
        parts.append(f"{ctx['say_short']}.")
    names = (ctx.get("cities") or []) + (ctx.get("stations") or [])
    if names:
        parts.append(", ".join(names[:8]) + ".")
    if ctx.get("procedures"):
        parts.append(", ".join(ctx["procedures"][:8]) + ".")
    if ctx.get("waypoints"):
        parts.append(", ".join(ctx["waypoints"][:12]) + ".")
    if ctx.get("runways"):
        parts.append("Runway " + ", ".join(ctx["runways"][:4]) + ".")
    return " ".join(parts)[:700]


def hotwords(ctx):
    words = [ctx.get("say") or ctx.get("callsign") or ""] + (ctx.get("procedures") or [])[:6] + (ctx.get("waypoints") or [])[:10]
    return " ".join(w for w in words if w)[:300] or None


# ------------------------------------------------------------------ Whisper
def ensure_model(model):
    """Télécharge le modèle une seule fois, avec une barre de progression, puis le garde sur le PC."""
    if os.path.isdir(model):
        return model
    from faster_whisper.utils import _MODELS
    from huggingface_hub import snapshot_download
    repo = _MODELS.get(model, model)
    patterns = ["config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*"]
    try:
        path = snapshot_download(repo, allow_patterns=patterns, local_files_only=True)
        ui.ok(f"Modèle « {model} » déjà présent sur ce PC.")
        return path
    except Exception:
        pass
    ui.info(f"Premier lancement : téléchargement du modèle « {model} » (une seule fois, de 150 Mo à 1,5 Go selon le modèle).")
    path = snapshot_download(repo, allow_patterns=patterns)          # affiche ses propres barres de progression
    ui.ok(f"Modèle « {model} » téléchargé.")
    return path


class Transcriber:
    def __init__(self, model, gpu, lang):
        try:
            from faster_whisper import WhisperModel
        except ImportError:
            sys.exit("faster-whisper manque : py -m pip install faster-whisper")
        dev, ctype = ("cuda", "float16") if gpu else ("cpu", "int8")
        path = ensure_model(model)
        with ui.Spinner(f"Chargement du modèle « {model} » en mémoire ({'carte graphique' if gpu else 'processeur'})…"):
            try:
                self.m = WhisperModel(path, device=dev, compute_type=ctype)
                err = None
            except Exception as e:
                if not gpu:
                    raise
                err = e
                self.m = WhisperModel(path, device="cpu", compute_type="int8")
        if err:
            ui.warn(f"Carte graphique indisponible ({err}) : Whisper tourne sur le processeur.")
        ui.ok(f"Whisper « {model} » prêt.")
        self.lang = None if lang == "auto" else lang
        self.multilingual = not model.endswith(".en")

    def dictation(self, audio, ctx, lang="en"):
        """Collation dictée par le pilote : anglais (ou français), vocabulaire radio, sans souffler les valeurs."""
        cs = ctx.get("say") or ctx.get("callsign") or ""
        prompt = ("Pilot readback on VATSIM radio. Climb flight level 340, descend 5000 feet, turn left heading 230, "
                  "squawk 4621, QNH 1013, contact Paris Control 128.105, cleared for takeoff runway 27L, holding short, "
                  "wilco, roger, niner, tree, fife." + (f" Callsign {cs}." if cs else ""))
        with LOCK:
            segs, _ = self.m.transcribe(audio, language=lang if self.multilingual else "en", beam_size=5,
                                        vad_filter=True, initial_prompt=prompt, condition_on_previous_text=False,
                                        temperature=0.0)
            segs = list(segs)
        text = " ".join(x.text.strip() for x in segs).strip()
        conf = (sum(math.exp(x.avg_logprob) for x in segs) / len(segs)) if segs else 0
        return text, round(conf, 2)

    def __call__(self, audio, ctx):
        kw = dict(beam_size=5, vad_filter=True, vad_parameters={"min_silence_duration_ms": 400},
                  initial_prompt=build_prompt(ctx), condition_on_previous_text=False, temperature=0.0,
                  no_speech_threshold=0.5)
        # self.lang None = détection automatique (le contrôleur peut parler français sur un terrain français)
        kw["language"] = self.lang if self.multilingual else "en"
        hw = hotwords(ctx)
        if hw:
            kw["hotwords"] = hw
        with LOCK:
            try:
                segs, info = self.m.transcribe(audio, **kw)
            except TypeError:                       # ancienne version sans « hotwords »
                kw.pop("hotwords", None)
                segs, info = self.m.transcribe(audio, **kw)
            segs = list(segs)
        text = " ".join(s.text.strip() for s in segs).strip()
        if not segs or not text:
            return None
        conf = sum(math.exp(s.avg_logprob) for s in segs) / len(segs)
        nospeech = max(s.no_speech_prob for s in segs)
        if nospeech > 0.8 and conf < 0.4:
            return None
        return {"text": text, "conf": round(conf, 2), "lang": getattr(info, "language", None)}


# Phrases que Whisper « invente » parfois sur du bruit : on les jette.
HALLUCINATIONS = ("thank you for watching", "thanks for watching", "subscribe", "sous-titres", "amara.org",
                  "merci d'avoir regardé", "you", "bye", ".")


def plausible(text):
    t = text.lower().strip(" .!?")
    if len(t) < 2 or t in HALLUCINATIONS:
        return False
    return not any(h in t for h in HALLUCINATIONS[:6])


# ------------------------------------------------------------------ capture du son
def list_devices():
    import soundcard as sc
    ui.say("Sorties (écoute de ce que tu entends, mode « loopback ») :", ui.BOLD)
    for s in sc.all_speakers():
        ui.say(f"  - {s.name}")
    ui.say("\nEntrées (micros, câbles virtuels) :", ui.BOLD)
    for m in sc.all_microphones(include_loopback=False):
        ui.say(f"  - {m.name}")
    ui.say("\nPar défaut, le script écoute seulement le son de vPilot (Windows 10 version 2004 ou plus récent).")
    ui.say("Tout le son du PC : --source sortie · une sortie ou entrée précise : --device \"nom\"")


PILOT_CLIENTS = ["vPilot.exe", "xPilot.exe", "swiftguistd.exe", "swiftcore.exe"]


def find_process(names):
    """(nom, PID) du premier programme de la liste qui tourne, via tasklist (fourni avec Windows)."""
    try:
        # tasklist écrit dans la page de code de la console (pas en UTF-8) : on lit les octets bruts.
        # Seuls le nom du programme et son numéro nous servent, et ils sont en ASCII.
        raw = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, timeout=15,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout or b""
    except (OSError, subprocess.SubprocessError):
        return None
    out = raw.decode("ascii", errors="replace")
    wanted = {n.lower(): n for n in names}
    for line in out.splitlines():
        parts = [p.strip().strip('"') for p in line.split('","')]
        if len(parts) > 1 and parts[0].lower() in wanted and parts[1].isdigit():
            return parts[0], int(parts[1])
    return None


class AppSource:
    """Capture du son d'UN programme (vPilot) et de lui seul, grâce à la capture par application de
    Windows 10 2004+ (bibliothèque proc-tap). Les autres sons du PC (moteurs, musique, Discord…)
    ne sont pas entendus. Même interface que soundcard : recorder(...) puis record(numframes)."""

    def __init__(self, names):
        import numpy as np
        self.np, self.names = np, names
        self.buf, self.lock = np.zeros(0, dtype=np.float32), threading.Lock()
        self.rest = np.zeros(0, dtype=np.float32)
        self.tap = self.pid = None
        self.name = names[0].replace(".exe", "")
        self.checked = 0

    def recorder(self, samplerate, channels, blocksize):
        return self

    def __enter__(self):
        if not self.tap:
            self._attach(wait=True)
        return self

    def __exit__(self, *exc):
        self._detach()

    def _attach(self, wait):
        found = find_process(self.names)
        if not found and wait:
            with ui.Spinner(f"En attente de {self.name} (lance-le ; ou relance avec --source sortie pour tout le son du PC)…"):
                while not found:
                    time.sleep(3)
                    found = find_process(self.names)
        if not found:
            return False
        import proctap
        Tap = getattr(proctap, "ProcessAudioCapture", None) or getattr(proctap, "ProcTap")   # le nom dépend de la version
        exe, self.pid = found
        self.name = exe.replace(".exe", "")
        self.rate_in, self.channels, self.fmt = 48000, 2, "float32"
        self.tap = Tap(self.pid, on_data=self._on_data)
        try:
            f = self.tap.get_format() or {}
            self.rate_in = int(f.get("sample_rate") or 48000)
            self.channels = int(f.get("channels") or 2)
            self.fmt = str(f.get("sample_format") or "float32")
        except Exception:
            pass
        self.tap.start()
        return True

    def _detach(self):
        if self.tap:
            try:
                self.tap.stop()
                self.tap.close()
            except Exception:
                pass
        self.tap = None

    def _on_data(self, pcm, frames):
        np = self.np
        if not pcm:
            return
        # proc-tap livre du 48 kHz stéréo float32 (certaines versions ne donnent pas le nombre d'images : -1)
        if "int16" in self.fmt:
            a = np.frombuffer(pcm[:len(pcm) // 2 * 2], dtype=np.int16).astype(np.float32) / 32768
        else:
            a = np.frombuffer(pcm[:len(pcm) // 4 * 4], dtype=np.float32)
        ch = max(1, self.channels)
        if ch > 1:
            a = a[:len(a) // ch * ch].reshape(-1, ch).mean(axis=1)
        a = np.concatenate([self.rest, a.astype(np.float32)])
        if self.rate_in == 48000:                       # 48 kHz -> 16 kHz : moyenne de 3 échantillons
            k = len(a) // 3 * 3
            out, self.rest = a[:k].reshape(-1, 3).mean(axis=1), a[k:]
        else:
            out = np.interp(np.arange(0, len(a), self.rate_in / RATE), np.arange(len(a)), a).astype(np.float32)
            self.rest = np.zeros(0, dtype=np.float32)
        with self.lock:
            self.buf = np.concatenate([self.buf, out])[-RATE * 5:]

    def record(self, numframes):
        """Renvoie numframes échantillons ; complète par du silence quand le programme se tait."""
        np = self.np
        now = time.time()
        if not hasattr(self, "t_next") or now - self.t_next > 0.5:
            self.t_next = now                           # horloge du flux, en temps réel
        self.t_next += numframes / RATE
        while True:
            with self.lock:
                if len(self.buf) >= numframes:
                    out, self.buf = self.buf[:numframes], self.buf[numframes:]
                    return out.reshape(-1, 1)
            if time.time() >= self.t_next + 0.02:
                with self.lock:
                    out = np.concatenate([self.buf, np.zeros(numframes - len(self.buf), dtype=np.float32)])
                    self.buf = np.zeros(0, dtype=np.float32)
                self._watch()
                return out.reshape(-1, 1)
            time.sleep(0.005)

    def _watch(self):
        """vPilot fermé puis rouvert : on se raccroche au nouveau processus."""
        if time.time() - self.checked < 5:
            return
        self.checked = time.time()
        found = find_process(self.names)
        if found and found[1] == self.pid:
            return
        self._detach()
        if not found:
            ui.status(f"   {ui.YELLOW}{self.name} est fermé : en attente de sa réouverture…{ui.RESET}")
            return
        if self._attach(wait=False):
            ui.say(f"   {ui.GREEN}√{ui.RESET} {self.name} rouvert : écoute reprise.")


def open_source(device, source="auto", app=None):
    """Choisit ce qu'on écoute : le son de vPilot seul (par défaut), une sortie ou une entrée précise."""
    if not device and source != "sortie":
        names = [app if app.lower().endswith(".exe") else app + ".exe"] if app else PILOT_CLIENTS
        try:
            import proctap  # noqa: F401
            if sys.platform != "win32":
                raise ImportError("Windows seulement")
            src = AppSource(names)
            ui.ok("Capture du son de " + (names[0].replace(".exe", "") if app else "vPilot (ou xPilot, swift)")
                  + " uniquement : les autres sons du PC sont ignorés.")
            return src
        except ImportError as e:
            ui.warn(f"Capture par application indisponible ({e}) : écoute de toute la sortie son.")
            ui.info("Elle demande Windows 10 version 2004 ou plus récent et la bibliothèque proc-tap.")
    import soundcard as sc
    if not device:
        spk = sc.default_speaker()
        ui.ok(f"Écoute de la sortie son : {spk.name}")
        return sc.get_microphone(id=str(spk.name), include_loopback=True)
    for m in sc.all_microphones(include_loopback=False):
        if device.lower() in m.name.lower():
            ui.ok(f"Écoute de l'entrée : {m.name}")
            return m
    for s in sc.all_speakers():
        if device.lower() in s.name.lower():
            ui.ok(f"Écoute de la sortie son : {s.name}")
            return sc.get_microphone(id=str(s.name), include_loopback=True)
    sys.exit(f"Périphérique « {device} » introuvable. Lance avec --list-devices pour voir la liste.")


def _biquad(kind, f0, q=0.707):
    w = 2 * math.pi * f0 / RATE
    al, c = math.sin(w) / (2 * q), math.cos(w)
    if kind == "hp":
        b = [(1 + c) / 2, -(1 + c), (1 + c) / 2]
    else:
        b = [(1 - c) / 2, 1 - c, (1 - c) / 2]
    a0 = 1 + al
    return [x / a0 for x in b] + [-2 * c / a0, (1 - al) / a0]


FILTERS = [_biquad("hp", 350), _biquad("hp", 350), _biquad("lp", 3200)]


class VoiceBand:
    """Garde la bande de la voix radio (~350-3200 Hz) : le grondement des moteurs et le vent comptent peu."""

    def __init__(self):
        self.z = [[0.0, 0.0] for _ in FILTERS]

    def energy(self, frame):
        acc = 0.0
        flt, zs = FILTERS, self.z
        for x in frame.tolist():
            for (b0, b1, b2, a1, a2), z in zip(flt, zs):
                y = b0 * x + z[0]
                z[0] = b1 * x - a1 * y + z[1]
                z[1] = b2 * x - a2 * y
                x = y
            acc += x * x
        return math.sqrt(acc / len(frame)) + 1e-9


class Segmenter:
    """Découpe le son en messages : début quand la voix dépasse le bruit de fond, fin après un silence.
    Le bruit de fond (moteurs, vent) est suivi en continu : il baisse vite, monte lentement."""

    def __init__(self, np, sensitivity=2.2, silence=0.8, min_len=0.6, max_len=28.0):
        self.np = np
        self.band = VoiceBand()
        self.floor = None
        self.k = sensitivity
        self.silence_frames = int(silence * RATE / FRAME)
        self.min_frames = int(min_len * RATE / FRAME)
        self.max_frames = int(max_len * RATE / FRAME)
        self.pre = []
        self.cur = None
        self.quiet = 0
        self.peak = 0.0
        self.n = 0
        self.run = 0
        self.last_e = 0.0
        self.warm = 15                   # trames d'apprentissage du bruit de fond (30 ms chacune)

    def push(self, frame):
        np = self.np
        e = self.band.energy(frame)
        self.last_e = e
        self.n += 1
        if self.floor is None:
            self.floor = e
        if e < self.floor:
            self.floor = 0.8 * self.floor + 0.2 * e
        else:
            self.floor = min(self.floor * 1.003, e)          # ~ +10 %/s : un bruit continu finit par être ignoré
        loud = e > max(self.floor * self.k, 0.002) and self.n > self.warm
        if self.cur is None:
            self.pre = (self.pre + [frame])[-10:]             # 300 ms avant le début
            self.run = self.run + 1 if loud else 0
            if self.run >= 3:                                 # 90 ms de suite : pas un simple clic
                self.cur, self.quiet, self.peak = list(self.pre), 0, e
            return None
        self.cur.append(frame)
        self.peak = max(self.peak, e)
        self.quiet = 0 if loud else self.quiet + 1
        if self.quiet >= self.silence_frames or len(self.cur) >= self.max_frames:
            if len(self.cur) >= self.max_frames:              # bruit continu (moteurs) : on le prend comme fond
                self.floor = max(self.floor, e / self.k)
            seg, self.cur, self.pre, self.run = self.cur, None, [], 0
            if len(seg) - self.quiet < self.min_frames:
                return None
            audio = np.concatenate(seg).astype("float32")
            peak = float(np.max(np.abs(audio)) + 1e-9)
            return audio * min(0.9 / peak, 30.0), self.peak    # normalisation : micro faible du contrôleur
        return None


STATE = {"busy": 0, "dictating": False}
LOCK = threading.Lock()          # un seul passage dans Whisper à la fois (écoute + dictée)


def meter(seg, energy):
    """Ligne d'état : niveau sonore (bande de la voix), seuil de déclenchement, ce que fait le script."""
    lvl = min(1.0, energy / 0.05) ** 0.5
    thr = min(1.0, max(seg.floor or 0, 0.0001) * seg.k / 0.05) ** 0.5
    w = 20
    cells = "".join("█" if i < int(lvl * w) else ("│" if i == int(thr * w) else "░") for i in range(w))
    what = (f"{ui.YELLOW}message en cours {len(seg.cur) * FRAME / RATE:.1f} s{ui.RESET}" if seg.cur is not None
            else f"{ui.CYAN}transcription…{ui.RESET}" if STATE["busy"] else f"{ui.YELLOW}dictée au micro…{ui.RESET}" if STATE["dictating"]
            else f"{ui.DIM}en attente de voix{ui.RESET}")
    ui.status(f"   Son {cells} · {what}")


def capture_loop(device, out_q, sensitivity, source="auto", app=None):
    import numpy as np
    src = open_source(device, source, app)
    seg = Segmenter(np, sensitivity=sensitivity)
    if isinstance(src, AppSource):
        try:
            src.__enter__()                                  # accroche vPilot dès maintenant
        except Exception as e:                               # capture par application refusée : plan B
            ui.warn(f"Capture du son de vPilot impossible ({e}) : écoute de toute la sortie son.")
            src = open_source(device, "sortie")
    with src.recorder(samplerate=RATE, channels=1, blocksize=FRAME) as rec:
        who = getattr(src, "name", None)
        ui.ready(f"À l'écoute de {who}" if who else "À l'écoute du son du PC", [
            "Les messages des contrôleurs s'affichent ici et dans le carnet (bouton « ATC » en haut).",
            "En bas : le niveau du son reçu ; le trait │ est le seuil de déclenchement.",
            "Ctrl+C pour arrêter."])
        last = 0
        while True:
            data = rec.record(numframes=FRAME)
            mono = data.mean(axis=1) if data.ndim > 1 else data
            for i in range(0, len(mono) - FRAME + 1, FRAME):
                r = seg.push(mono[i:i + FRAME])
                if r is not None:
                    out_q.put((time.time() - len(r[0]) / RATE, r[0], r[1]))
            if time.time() - last > 0.15:
                meter(seg, seg.last_e)
                last = time.time()


def open_mic(name):
    import soundcard as sc
    if name:
        for m in sc.all_microphones(include_loopback=False):
            if name.lower() in m.name.lower():
                return m
        ui.warn(f"Micro « {name} » introuvable : micro par défaut de Windows.")
    return sc.default_microphone()


def record_phrase(mic, max_wait=7.0, max_len=14.0):
    """Enregistre une phrase au micro : démarre à la voix, s'arrête après 0,9 s de silence."""
    import numpy as np
    seg = Segmenter(np, sensitivity=2.0, silence=0.9, min_len=0.4, max_len=max_len)
    seg.warm = 5
    t0 = time.time()
    with mic.recorder(samplerate=RATE, channels=1, blocksize=FRAME) as rec:
        rec.record(numframes=RATE // 5)                       # vide le tampon (200 ms)
        while True:
            data = rec.record(numframes=FRAME)
            mono = data.mean(axis=1) if data.ndim > 1 else data
            r = seg.push(mono[:FRAME].astype("float32"))
            if seg.cur is None and r is None and time.time() - t0 > max_wait:
                return None
            if r is not None:
                return r[0]
            if seg.cur is not None:
                ui.status(f"   Micro {ui.YELLOW}dictée en cours {len(seg.cur) * FRAME / RATE:.1f} s{ui.RESET}")


def dictation_loop(carnet, tr, mic_name):
    """Répond aux demandes de dictée de la page « Apprendre » avec le micro du PC et Whisper."""
    try:
        mic = open_mic(mic_name)
        ui.ok(f"Dictée prête : micro « {mic.name} » (bouton micro de l'entraînement radio).")
    except Exception as e:
        ui.warn(f"Dictée indisponible : pas de micro ({e}).")
        return
    while True:
        try:
            req = (_http(carnet.base, "/api/atc/dictate/next", timeout=5) or {}).get("request")
        except (urllib.error.URLError, OSError, ValueError):
            time.sleep(2)
            continue
        if not req:
            time.sleep(0.35)
            continue
        rid = req["id"]
        try:
            _http(carnet.base, f"/api/atc/dictate/{rid}", {"status": "listening"})
            STATE["dictating"] = True
            audio = record_phrase(mic)
            if audio is None:
                _http(carnet.base, f"/api/atc/dictate/{rid}", {"status": "error", "error": "Aucune voix entendue au micro du PC."})
                continue
            _http(carnet.base, f"/api/atc/dictate/{rid}", {"status": "transcribing"})
            t0 = time.time()
            text, conf = tr.dictation(audio, carnet.ctx(), req.get("lang") or "en")
            ui.done()
            ui.say(f"   Dictée « {text} »  {ui.DIM}dictée transcrite en {time.time() - t0:.1f} s{ui.RESET}")
            _http(carnet.base, f"/api/atc/dictate/{rid}", {"status": "done", "text": text, "conf": conf})
        except Exception as e:
            ui.warn(f"Dictée : {e}")
            try:
                _http(carnet.base, f"/api/atc/dictate/{rid}", {"status": "error", "error": str(e)})
            except Exception:
                pass
        finally:
            STATE["dictating"] = False


def worker(out_q, transcribe, carnet):
    while True:
        ts, audio, level = out_q.get()
        dur = len(audio) / RATE
        t0 = time.time()
        STATE["busy"] += 1
        try:
            r = transcribe(audio, carnet.ctx())
        finally:
            STATE["busy"] -= 1
        if not r or not plausible(r["text"]):
            continue
        ui.say(f"   {ui.CYAN}{time.strftime('%H:%M:%S', time.localtime(ts))}{ui.RESET} « {r['text']} »  "
               f"{ui.DIM}fiabilité {int(r['conf'] * 100)} % · {dur:.1f} s de son · transcrit en {time.time() - t0:.1f} s{ui.RESET}")
        carnet.send({"ts": int(ts), "text": r["text"], "duration": round(dur, 1), "conf": r["conf"],
                     "level": round(level, 4), "source": "whisper"})


def read_wav(path):
    import wave
    import numpy as np
    with wave.open(path, "rb") as w:
        n, ch, sw, sr = w.getnframes(), w.getnchannels(), w.getsampwidth(), w.getframerate()
        raw = w.readframes(n)
    dt = {1: np.uint8, 2: np.int16, 4: np.int32}[sw]
    a = np.frombuffer(raw, dtype=dt).astype("float32")
    a = (a - 128) / 128 if sw == 1 else a / float(2 ** (8 * sw - 1))
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    if sr != RATE:
        x = np.linspace(0, len(a) - 1, int(len(a) * RATE / sr))
        a = np.interp(x, np.arange(len(a)), a).astype("float32")
    return a


# ------------------------------------------------------------------ démonstration (sans son)
def demo_messages(ctx):
    cs = ctx.get("say") or "Air France 1 2 3"
    short = ctx.get("say_short") or cs
    rw = (ctx.get("runways") or ["27L"])[0]
    rw_said = " ".join({"L": "left", "R": "right", "C": "center"}.get(c, c) for c in rw)
    proc = (ctx.get("procedures") or ["OPALE 1A"])[0]
    return [
        "Paris Control, Lufthansa 4 5 6, climb flight level 3 4 0.",
        f"{cs}, cleared to destination via {proc} departure, initial climb 5000 feet, squawk 4 6 2 1.",
        f"{short}, taxi to holding point runway {rw_said} via alpha, bravo, hold short runway {rw_said}.",
        f"{short}, wind 2 7 0 degrees 8 knots, runway {rw_said}, cleared for takeoff.",
        f"{short}, contact departure 1 2 4 decimal 9 5, good bye.",
        f"{short}, radar contact, climb flight level 1 4 0, turn left heading 2 3 0.",
        f"{short}, proceed direct to {(ctx.get('waypoints') or ['MOKIP'])[0]}, climb flight level 3 6 0.",
        f"{short}, descend to altitude 6000 feet, QNH 1 0 1 3, reduce speed 2 5 0 knots.",
        f"{short}, expect ILS approach runway {rw_said}, report established.",
        f"{short}, wind 3 1 0 degrees 12 knots, runway {rw_said}, cleared to land.",
    ]


def run_demo(carnet, pause):
    ui.ready("Démonstration", [
        "Envoi de messages de contrôleurs d'exemple (aucun son n'est écouté).",
        "Ouvre le bouton « ATC » en haut du carnet pour les voir. Ctrl+C pour arrêter."])
    time.sleep(1)
    msgs = demo_messages(carnet.ctx())
    for k, text in enumerate(msgs):
        ui.say(f"   → {text}")
        ui.progress((k + 1) / len(msgs), f"message {k + 1}/{len(msgs)}")
        carnet.send({"ts": int(time.time()), "text": text, "duration": 4.0, "conf": 0.9, "source": "demo"})
        time.sleep(pause)
    ui.ok("Démonstration terminée.")


def main():
    ap = argparse.ArgumentParser(description="Transcrit ce que disent les contrôleurs (vPilot) et l'envoie au Carnet de vol.")
    ap.add_argument("url", help="adresse du Carnet de vol, ex. http://192.168.1.20:8080")
    ap.add_argument("--model", default="small", help="modèle Whisper : base, small (défaut), medium, large-v3, small.en…")
    ap.add_argument("--lang", default="auto", choices=["auto", "en", "fr"], help="langue des contrôleurs (défaut : auto)")
    ap.add_argument("--gpu", action="store_true", help="utiliser la carte graphique NVIDIA (déconseillé pendant le vol)")
    ap.add_argument("--device", help="sortie ou entrée à écouter (voir --list-devices)")
    ap.add_argument("--source", default="auto", choices=["auto", "sortie"],
                    help="auto (défaut) : le son de vPilot seulement ; sortie : tout le son du PC")
    ap.add_argument("--appli", help="programme à écouter à la place de vPilot, ex. xPilot.exe")
    ap.add_argument("--list-devices", action="store_true", help="affiche les périphériques audio")
    ap.add_argument("--sensitivity", type=float, default=2.2, help="seuil de déclenchement (plus bas = plus sensible)")
    ap.add_argument("--demo", action="store_true", help="envoie des messages d'exemple, sans son ni Whisper")
    ap.add_argument("--pause", type=float, default=8, help="secondes entre deux messages de démonstration")
    ap.add_argument("--file", help="transcrit un fichier .wav au lieu d'écouter")
    ap.add_argument("--mic", help="micro pour la dictée de l'entraînement radio (défaut : celui de Windows)")
    ap.add_argument("--no-dictee", action="store_true", help="désactive la dictée par le micro du PC")
    ap.add_argument("--dictee-seulement", action="store_true", help="seulement la dictée, sans écouter les contrôleurs")
    for act in ap._actions:              # aide en anglais avec les lanceurs anglais
        if act.help and act.help != "==SUPPRESS==":
            act.help = ui.tr(act.help)
    ap.description = ui.tr(ap.description)
    a = ap.parse_args()

    if a.list_devices:
        list_devices()
        return
    n = 2 if a.demo else 4
    ui.title("Écoute ATC", about=[
        "Écoute le son de vPilot, et seulement lui, et le transcrit en texte sur ce PC avec Whisper,",
        "puis envoie le texte à ton Carnet de vol. Rien n'est émis sur VATSIM."],
        hosts=f"ton carnet ({a.url}), huggingface.co pour télécharger le modèle Whisper")
    ui.step(1, n, "Connexion au carnet")
    carnet = Carnet(a.url, {"model": a.model, "device": a.device or "sortie par défaut", "gpu": a.gpu, "demo": a.demo})
    wait_carnet(carnet)
    threading.Thread(target=carnet.heartbeat_loop, daemon=True).start()
    try:
        if a.demo:
            ui.step(2, n, "Messages d'exemple")
            run_demo(carnet, a.pause)
            return
        ui.step(2, n, "Reconnaissance vocale (Whisper)")
        tr = Transcriber(a.model, a.gpu, a.lang)
        if a.file:
            audio = read_wav(a.file)
            r = tr(audio, carnet.ctx())
            ui.say(r["text"] if r else "(rien compris)")
            if r:
                carnet.send({"ts": int(time.time()), "text": r["text"], "duration": round(len(audio) / RATE, 1),
                             "conf": r["conf"], "source": "fichier"})
            return
        if not a.no_dictee:
            threading.Thread(target=dictation_loop, args=(carnet, tr, a.mic), daemon=True).start()
        if a.dictee_seulement:
            ui.step(3, n, "Dictée (entraînement radio)")
            ui.ready("Dictée prête", ["Ouvre « Apprendre » dans le carnet et appuie sur le micro pour dicter ta collation.",
                                      "Ctrl+C pour arrêter."])
            while True:
                time.sleep(3600)
        ui.step(3, n, "Son de vPilot")
        q = queue.Queue(maxsize=20)
        threading.Thread(target=worker, args=(q, tr, carnet), daemon=True).start()
        ctx = carnet.ctx()
        if ctx.get("callsign"):
            ui.ok(f"Indicatif écouté : {ctx.get('say') or ctx['callsign']} (vocabulaire du vol transmis à Whisper)")
        else:
            ui.info("Astuce : ouvre la fiche radio dans le carnet pour transmettre ton indicatif et le vocabulaire du vol.")
        ui.step(4, n, "Écoute")
        capture_loop(a.device, q, a.sensitivity, a.source, a.appli)
    except KeyboardInterrupt:
        ui.done()
        ui.say("Arrêt de l'écoute.")


def wait_carnet(carnet):
    shown = False
    with ui.Spinner(f"Recherche du carnet à {carnet.base}…"):
        while True:
            try:
                r = _http(carnet.base, "/api/atc/heartbeat", carnet.info)
                carnet.context = (r or {}).get("context") or {}
                break
            except (urllib.error.URLError, OSError, ValueError) as e:
                if not shown:
                    ui.fail(f"Pas de réponse de {carnet.base} ({getattr(e, 'reason', e)}).")
                    ui.info("Vérifie : le serveur du carnet est allumé, le PC est sur le même réseau, l'adresse et le port (8080) sont les bons.")
                    shown = True
                time.sleep(10)
    ui.ok(f"Carnet joignable : {carnet.base}")


if __name__ == "__main__":
    main()
