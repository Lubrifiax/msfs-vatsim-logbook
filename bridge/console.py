"""Affichage de la fenêtre Windows : en-tête, étapes numérotées, barre de progression générale en bas,
puis un encadré « En marche » et une ligne d'état en direct.

Lancé par installer.ps1, le programme reprend la numérotation des étapes et la barre générale
là où la préparation s'est arrêtée (variables CDV_UI_OFFSET et CDV_UI_TOTAL)."""
import os
import shutil
import sys
import threading
import time

if os.name == "nt":
    os.system("")                       # active les couleurs et le retour chariot de la console Windows
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

# ------------------------------------------------------------------ langue
# Les messages sont écrits en français ; avec CDV_LANG=en (lanceurs anglais), ils sont traduits à l'affichage
# grâce à i18n_en.json (phrases exactes et modèles avec {0}, {1}… pour les valeurs).
import json as _json
import re as _re

LANG = "en" if (os.environ.get("CDV_LANG") or "").lower().startswith("en") else "fr"
_EXACT, _BUCKETS, _STAR, _CACHE = {}, {}, [], {}


def _load_lang():
    if LANG != "en":
        return
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "i18n_en.json"), encoding="utf-8") as f:
            pairs = _json.load(f)
    except (OSError, ValueError):
        return
    for fr, en in pairs.items():
        key = fr.strip()
        if not _re.search(r"\{\d+\}", key):
            _EXACT[key] = en.strip() if fr.strip() != fr else en
            continue
        parts = _re.split(r"\{(\d+)\}", key)
        rx, order = "", []
        for i, p in enumerate(parts):
            if i % 2 == 0:
                rx += _re.escape(p)
            else:
                rx += "(.*?)"
                order.append(int(p))
        lit = sum(len(p) for i, p in enumerate(parts) if i % 2 == 0)
        pat = (_re.compile(rx, _re.S), order, en.strip(), lit)
        if len(parts[0]) >= 2:
            _BUCKETS.setdefault(parts[0][:2].lower(), []).append(pat)
        else:
            _STAR.append(pat)
    for lst in list(_BUCKETS.values()) + [_STAR]:
        lst.sort(key=lambda p: -p[3])


def _tr_core(s, depth=0):
    if s in _EXACT:
        return _EXACT[s]
    for lst in (_BUCKETS.get(s[:2].lower(), []), _STAR):
        for rx, order, en, _lit in lst:
            m = rx.fullmatch(s)
            if not m:
                continue
            vals = {}
            for i, k in enumerate(order):
                vals[k] = m.group(i + 1)

            def sub(mm):
                v = vals.get(int(mm.group(1)), "")
                if depth < 3 and _re.search(r"[a-zàâçéèêëîïôûùü]{2}", v, _re.I):
                    t = _tr_core(v.strip(), depth + 1)
                    if t is not None:
                        return v.replace(v.strip(), t)
                return v
            return _re.sub(r"\{(\d+)\}", sub, en)
    return None


def tr(s):
    """Traduit un message affiché (anglais si les lanceurs sont en anglais) ; sinon le renvoie tel quel."""
    if LANG != "en" or not isinstance(s, str) or not s.strip():
        return s
    core = s.strip()
    if core not in _CACHE:
        if len(_CACHE) > 3000:
            _CACHE.clear()
        _CACHE[core] = _tr_core(core)
    out = _CACHE[core]
    if out is None:
        return s
    lead, trail = s[:len(s) - len(s.lstrip())], s[len(s.rstrip()):]
    return lead + out + trail


_load_lang()

GREEN, RED, YELLOW, CYAN, DIM, BOLD, RESET = "\033[32m", "\033[31m", "\033[33m", "\033[36m", "\033[90m", "\033[1m", "\033[0m"
WHITE, DCYAN = "\033[97m", "\033[36m"
_lock = threading.Lock()
_status = ""                            # ligne du bas, réécrite sur place

OFFSET = int(os.environ.get("CDV_UI_OFFSET") or 0)
TOTAL_ENV = int(os.environ.get("CDV_UI_TOTAL") or 0)
SHOW_HEADER = os.environ.get("CDV_UI_HEADER") != "0"
_plan = {"done": OFFSET, "total": TOTAL_ENV or 1, "label": "", "ready": False}


def _width():
    return max(60, min(110, shutil.get_terminal_size((90, 20)).columns - 1))


def _visible(s):
    out, skip = [], False
    for ch in s:
        if ch == "\033":
            skip = True
        elif skip and ch == "m":
            skip = False
        elif not skip:
            out.append(ch)
    return "".join(out)


def _clear_status():
    if _status:
        sys.stdout.write("\r" + " " * _width() + "\r")


def _restore_status():
    if _status:
        line = _status
        if len(_visible(line)) > _width():          # coupe sans casser les couleurs
            vis = 0
            for k, ch in enumerate(line):
                if ch == "\033":
                    continue
                vis += 1
                if vis >= _width() - 1:
                    line = line[:k] + "…" + RESET
                    break
        sys.stdout.write(line)
    sys.stdout.flush()


def say(msg="", color="", _raw=False):
    """Ligne normale : la ligne du bas est effacée, la ligne écrite, puis la ligne du bas réaffichée."""
    if not _raw:
        msg = tr(msg)
    with _lock:
        _clear_status()
        sys.stdout.write(f"{color}{msg}{RESET if color else ''}\n")
        _restore_status()


def bar_text(frac, width=28):
    frac = max(0.0, min(1.0, frac))
    full = round(frac * width)
    return "█" * full + "░" * (width - full)


def _overall(extra=""):
    frac = _plan["done"] / max(1, _plan["total"])
    txt = f"  {CYAN}{bar_text(frac)}  {int(frac * 100):3d} %{RESET}  {tr(_plan['label'])}"
    return txt + (f"  {DIM}·{RESET} {extra}" if extra else "")


def status(line):
    """Ligne d'état en bas de la fenêtre, réécrite sur place (position, niveau sonore…)."""
    global _status
    line = tr(line)
    with _lock:
        _clear_status()
        _status = line
        _restore_status()


def _live(extra=""):
    extra = tr(extra)
    if _plan["ready"]:
        status(f"   {extra}" if extra else "")
    else:
        status(_overall(extra))


def done():
    """Fige la ligne du bas actuelle et passe à la ligne."""
    global _status
    with _lock:
        if _status:
            sys.stdout.write("\n")
            _status = ""
        sys.stdout.flush()


def _box(title_left, title_right="", lines=(), color=DCYAN):
    w = 68
    title_left = tr(title_left)
    lines = [tr(x) for x in lines]
    say()
    say(f"  {color}┌{'─' * w}┐{RESET}")
    pad = max(1, w - len(title_left) - len(title_right))
    say(f"  {color}│{RESET}{WHITE}{BOLD}{title_left}{RESET}{' ' * pad}{DIM}{title_right}{RESET}{color}│{RESET}")
    import textwrap
    wrapped = []
    for ln in lines:
        ln = ln.replace("« ", "«\u00a0").replace(" »", "\u00a0»")
        lead = len(ln) - len(ln.lstrip(" "))
        wrapped += [" " * lead + x for x in textwrap.wrap(ln.strip(), w - lead - 2)] if len(_visible(ln)) > w - 1 else [ln]
    for ln in wrapped:
        vis = len(_visible(ln))
        say(f"  {color}│{RESET}{ln}{' ' * max(1, w - vis)}{color}│{RESET}")
    say(f"  {color}└{'─' * w}┘{RESET}")
    say()


def title(text, about=(), hosts="", version=""):
    """En-tête du programme (sauté quand installer.ps1 l'a déjà affiché)."""
    if not SHOW_HEADER:
        return
    _box(f"  {tr('CARNET DE VOL')}  ·  {tr(text)}", f"v{version}  " if version else "")
    for ln in about:
        say(f"   {tr(ln)}", _raw=True)
    if hosts:
        say()
        say(f"   {DIM}{tr('Contacte uniquement :')} {RESET}{tr(hosts)}", _raw=True)
    say(f"   {DIM}{tr('Code lisible        :')} {RESET}{tr('fichiers .py de ce dossier')}", _raw=True)
    say(f"   {DIM}{tr('Pour arrêter        :')} {RESET}{tr('Ctrl+C, ou ferme cette fenêtre')}", _raw=True)


def step(i, n, label):
    """Étape i sur n du programme ; la numérotation suit celle de la préparation."""
    if not TOTAL_ENV:
        _plan["total"] = OFFSET + n
    gi = OFFSET + i
    _plan["done"], _plan["label"] = gi - 1, label
    say()
    say(f"  {CYAN}{gi}/{_plan['total']}{RESET}  {WHITE}{tr(label)}{RESET}", _raw=True)
    _live()


def ok(msg):
    say(f"        {GREEN}√{RESET}  {tr(msg)}", _raw=True)


def warn(msg):
    say(f"        {YELLOW}!{RESET}  {tr(msg)}", _raw=True)


def fail(msg):
    say(f"        {RED}×{RESET}  {WHITE}{tr(msg)}{RESET}", _raw=True)


def info(msg):
    say(f"           {DIM}{tr(msg)}{RESET}", _raw=True)


def progress(frac, label=""):
    """Avancement d'une tâche de l'étape en cours, affiché sur la ligne de progression générale."""
    _live(f"{label} {int(max(0, min(1, frac)) * 100)} %".strip())


def ready(headline, lines=()):
    """Toutes les étapes sont faites : barre à 100 %, puis encadré « En marche »."""
    global _status
    if _plan["ready"]:                  # déjà en marche (reconnexion…) : une simple ligne suffit
        ok(headline)
        return
    _plan["done"], _plan["label"] = _plan["total"], "Prêt"
    with _lock:
        _clear_status()
        _status = _overall()
        _restore_status()
        sys.stdout.write("\n")
        _status = ""
    _plan["ready"] = True
    _box(f"  {tr('EN MARCHE')}  ·  {tr(headline)}", "", [f"  {tr(ln)}" for ln in lines], color=GREEN)


class Spinner:
    """Animation pendant une attente sans durée connue, sur la ligne de progression."""
    FRAMES = "|/-\\"

    def __init__(self, label):
        self.label, self.stop_ = label, threading.Event()
        self.t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        i, t0 = 0, time.time()
        while not self.stop_.wait(0.15):
            _live(f"{self.FRAMES[i % len(self.FRAMES)]} {self.label} {DIM}{int(time.time() - t0)} s{RESET}")
            i += 1

    def __enter__(self):
        self.t.start()
        return self

    def __exit__(self, *exc):
        self.stop_.set()
        self.t.join()
        _live()
