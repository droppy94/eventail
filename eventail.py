#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
eventail.py  --  Arbre d'ascendance en éventail, PDF vectoriel, à partir d'un fichier GEDCOM.

Principe : « secteurs proportionnels ». Seuls les ancêtres connus occupent de la place ;
l'angle attribué à chaque branche est calculé pour que la case la plus étroite de l'arbre
garde une hauteur de texte minimale. Tout tient dans une seule page vectorielle, zoomable
sans perte jusqu'à la 20e génération (et au-delà).

Usage minimal :
    python eventail.py base.ged --sosa1 @I8770@ -o arbre.pdf
    python eventail.py base.ged --sosa1 "Thierry OLIVIER" --generations 20 -o arbre.pdf
    python eventail.py base.ged --liste "OLIVIER"          (chercher l'identifiant d'une personne)

Dépendance : reportlab  (pip install reportlab). Optionnel : pypdf (pages > 5,08 m).
"""

import argparse
import datetime
import math
import os
import re
import sys
import unicodedata
from collections import defaultdict

try:
    from reportlab.pdfgen import canvas as rl_canvas
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.lib.colors import Color
except ImportError:
    sys.exit("Le module reportlab est requis :  pip install reportlab")

MM = 72.0 / 25.4          # points par millimètre
VERSION = "0.8"

# ----------------------------------------------------------------------------------------
# 1. Décodage ANSEL (jeu de caractères des anciens GEDCOM : Heredis, PAF, etc.)
# ----------------------------------------------------------------------------------------

_ANSEL_SIMPLE = {
    0xA1: "\u0141", 0xA2: "\u00D8", 0xA3: "\u0110", 0xA4: "\u00DE", 0xA5: "\u00C6",
    0xA6: "\u0152", 0xA7: "\u02B9", 0xA8: "\u00B7", 0xA9: "\u266D", 0xAA: "\u00AE",
    0xAB: "\u00B1", 0xAC: "\u01A0", 0xAD: "\u01AF", 0xAE: "\u02BC", 0xB0: "\u02BB",
    0xB1: "\u0142", 0xB2: "\u00F8", 0xB3: "\u0111", 0xB4: "\u00FE", 0xB5: "\u00E6",
    0xB6: "\u0153", 0xB7: "\u02BA", 0xB8: "\u0131", 0xB9: "\u00A3", 0xBA: "\u00F0",
    0xBC: "\u01A1", 0xBD: "\u01B0", 0xC0: "\u00B0", 0xC1: "\u2113", 0xC2: "\u2117",
    0xC3: "\u00A9", 0xC4: "\u266F", 0xC5: "\u00BF", 0xC6: "\u00A1", 0xC7: "\u00DF",
    0xC8: "\u20AC",
}
_ANSEL_COMBINING = {
    0xE0: "\u0309", 0xE1: "\u0300", 0xE2: "\u0301", 0xE3: "\u0302", 0xE4: "\u0303",
    0xE5: "\u0304", 0xE6: "\u0306", 0xE7: "\u0307", 0xE8: "\u0308", 0xE9: "\u030C",
    0xEA: "\u030A", 0xEB: "\uFE20", 0xEC: "\uFE21", 0xED: "\u0315", 0xEE: "\u030B",
    0xEF: "\u0310", 0xF0: "\u0327", 0xF1: "\u0328", 0xF2: "\u0323", 0xF3: "\u0324",
    0xF4: "\u0325", 0xF5: "\u0333", 0xF6: "\u0332", 0xF7: "\u0326", 0xF8: "\u031C",
    0xF9: "\u032E", 0xFA: "\uFE22", 0xFB: "\uFE23", 0xFE: "\u0313",
}


def decode_ansel(data: bytes) -> str:
    out = []
    pending = []
    for b in data:
        if b < 0x80:
            out.append(chr(b))
            if pending:
                out.extend(pending)
                pending = []
        elif b in _ANSEL_COMBINING:
            pending.append(_ANSEL_COMBINING[b])
        elif b in _ANSEL_SIMPLE:
            out.append(_ANSEL_SIMPLE[b])
            if pending:
                out.extend(pending)
                pending = []
        else:
            out.append("\ufffd")
    return unicodedata.normalize("NFC", "".join(out))


def lire_gedcom_texte(chemin: str) -> str:
    """Lit le fichier en détectant l'encodage (BOM, puis champ HEAD.CHAR)."""
    with open(chemin, "rb") as f:
        data = f.read()
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="replace")
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    m = re.search(rb"^\s*1 CHAR\s+(\S+)", data[:4000], re.M)
    char = m.group(1).decode("ascii", "ignore").upper() if m else ""
    if char.startswith("UTF"):
        return data.decode("utf-8", errors="replace")
    if char == "ANSEL":
        return decode_ansel(data)
    if char in ("ANSI", "IBMPC", "IBM", "MSDOS"):
        return data.decode("cp1252" if char == "ANSI" else "cp850", errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


# ----------------------------------------------------------------------------------------
# 2. Analyse GEDCOM : individus et familles
# ----------------------------------------------------------------------------------------

_LIGNE = re.compile(r"^\s*(\d+)\s+(?:(@[^@]+@)\s+)?(\S+)(?:\s(.*))?$")


class Noeud:
    __slots__ = ("tag", "xref", "valeur", "enfants")

    def __init__(self, tag, xref, valeur):
        self.tag, self.xref, self.valeur, self.enfants = tag, xref, valeur, []

    def premier(self, tag):
        for e in self.enfants:
            if e.tag == tag:
                return e
        return None

    def tous(self, tag):
        return [e for e in self.enfants if e.tag == tag]

    def val(self, tag, defaut=""):
        e = self.premier(tag)
        return e.valeur if e else defaut


def analyser_gedcom(texte: str):
    racines = []
    pile = []
    for brute in texte.splitlines():
        if not brute.strip():
            continue
        m = _LIGNE.match(brute)
        if not m:
            continue
        niveau = int(m.group(1))
        xref, tag, valeur = m.group(2), m.group(3), m.group(4) or ""
        if tag in ("CONT", "CONC") and pile:
            parent = pile[-1][1]
            parent.valeur += ("\n" if tag == "CONT" else "") + valeur
            continue
        n = Noeud(tag, xref, valeur)
        while pile and pile[-1][0] >= niveau:
            pile.pop()
        if pile:
            pile[-1][1].enfants.append(n)
        else:
            racines.append(n)
        pile.append((niveau, n))
    return racines


class Individu:
    __slots__ = ("id", "prenoms", "nom", "sexe", "naissance", "deces", "famc", "pere", "mere", "mariage_parents", "lieu_naissance", "lieu_deces", "lieu_mariage_parents")

    def __init__(self, id_):
        self.id = id_
        self.prenoms = ""
        self.nom = ""
        self.sexe = ""
        self.naissance = None   # (texte complet, année ou None, est_approx)
        self.deces = None
        self.famc = None
        self.mariage_parents = None   # date du mariage des parents (famille FAMC)
        self.lieu_naissance = ""
        self.lieu_deces = ""
        self.lieu_mariage_parents = ""
        self.pere = None
        self.mere = None


_MOIS = {"JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6, "JUL": 7, "AUG": 8,
         "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12}
_MOIS_REP = {"VEND": "vend.", "BRUM": "brum.", "FRIM": "frim.", "NIVO": "niv.", "PLUV": "pluv.",
             "VENT": "vent.", "GERM": "germ.", "FLOR": "flor.", "PRAI": "prai.", "MESS": "mess.",
             "THER": "therm.", "FRUC": "fruct.", "COMP": "compl."}
_PREFIXES = {"ABT": "v.", "EST": "v.", "CAL": "v.", "BEF": "av.", "AFT": "ap.", "FROM": "de",
             "TO": "à", "INT": "v."}


def _romain(n: int) -> str:
    if n <= 0 or n > 3999:
        return str(n)
    table = ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
             (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"))
    out = ""
    for v, s in table:
        while n >= v:
            out += s
            n -= v
    return out


def _formater_date_simple(s: str) -> str:
    """'12 JAN 1850' -> '12/01/1850' ; 'JAN 1850' -> '01/1850' ; '1850' -> '1850'."""
    s = s.strip()
    rep = False
    m = re.match(r"@#D([^@]+)@\s*(.*)", s)
    if m:
        rep = "FRENCH" in m.group(1).upper()
        s = m.group(2)
    parts = s.split()
    if rep:
        # calendrier républicain : "12 VEND 3"
        txt = []
        for p in parts:
            txt.append(_MOIS_REP.get(p.upper(), p))
        if txt and txt[-1].isdigit():
            txt[-1] = "an " + _romain(int(txt[-1]))
        return " ".join(txt)
    j = mo = an = None
    for p in parts:
        pu = p.upper()
        if pu in _MOIS:
            mo = _MOIS[pu]
        elif p.isdigit():
            if an is None and (len(p) >= 3 or j is not None or mo is not None):
                an = p
            elif j is None and len(p) <= 2:
                j = int(p)
            else:
                an = p
        elif re.match(r"^\d+B\.?C\.?$", pu):
            an = p
    if an is None:
        return s
    if j is not None and mo is not None:
        return f"{j:02d}/{mo:02d}/{an}"
    if mo is not None:
        return f"{mo:02d}/{an}"
    return an


def formater_date(valeur: str):
    """Renvoie (texte court, année entière ou None, approximatif?)"""
    if not valeur:
        return None
    v = valeur.strip()
    approx = False
    m = re.match(r"^(BET|FROM)\s+(.*?)\s+(AND|TO)\s+(.*)$", v, re.I)
    if m:
        a, b = _formater_date_simple(m.group(2)), _formater_date_simple(m.group(4))
        texte = f"{a}/{b}" if m.group(1).upper() == "BET" else f"{a} - {b}"
        annee = _annee(a)
        return (texte, annee, True)
    m = re.match(r"^(ABT|EST|CAL|BEF|AFT|INT)\s+(.*)$", v, re.I)
    if m:
        approx = True
        texte = _PREFIXES[m.group(1).upper()] + " " + _formater_date_simple(m.group(2))
    else:
        texte = _formater_date_simple(v)
    return (texte, _annee(texte), approx)


def _annee(texte):
    m = re.search(r"(\d{3,4})(?!\d)", texte)
    if m:
        return int(m.group(1))
    m = re.search(r"\ban ([IVXL]+)\b", texte)
    if m:   # calendrier républicain : an I = 1792-1793
        val, prev = 0, 0
        for ch in reversed(m.group(1)):
            v = {"I": 1, "V": 5, "X": 10, "L": 50}[ch]
            val = val - v if v < prev else val + v
            prev = max(prev, v)
        return 1791 + val
    return None


def commune_courte(plac):
    """« [Le Roure] - Saint-Bonnet-le-Courreau, 42, Loire, ... » -> « Saint-Bonnet-le-Courreau »."""
    if not plac:
        return ""
    p = plac.split(",")[0].strip()
    p = re.sub(r"^\[[^\]]*\]\s*-?\s*", "", p).strip()
    if " - " in p:
        p = p.split(" - ")[-1].strip()
    return p


def charger_base(chemin):
    racines = analyser_gedcom(lire_gedcom_texte(chemin))
    individus = {}
    familles = {}
    for n in racines:
        if n.tag == "INDI" and n.xref:
            ind = Individu(n.xref)
            nom_n = n.premier("NAME")
            if nom_n:
                m = re.match(r"^(.*?)\s*/([^/]*)/\s*(.*)$", nom_n.valeur)
                if m:
                    ind.prenoms = m.group(1).strip()
                    ind.nom = m.group(2).strip()
                else:
                    ind.prenoms = nom_n.valeur.strip()
                if not ind.prenoms:
                    ind.prenoms = nom_n.val("GIVN")
                if not ind.nom:
                    ind.nom = nom_n.val("SURN")
            ind.sexe = n.val("SEX")
            for tag_ev, tags in (("naissance", ("BIRT", "BAPM", "CHR")), ("deces", ("DEAT", "BURI"))):
                for t in tags:
                    ev = n.premier(t)
                    if ev is not None:
                        d = formater_date(ev.val("DATE"))
                        if d is None and ev.valeur.strip().upper() == "Y":
                            d = ("", None, False)
                        if d is not None:
                            if t in ("BAPM", "CHR", "BURI") and d[0]:
                                d = (("b. " if t != "BURI" else "inh. ") + d[0], d[1], True)
                            setattr(ind, tag_ev, d)
                            setattr(ind, "lieu_" + tag_ev, commune_courte(ev.val("PLAC")))
                            break
            fc = n.premier("FAMC")
            ind.famc = fc.valeur if fc else None
            individus[ind.id] = ind
        elif n.tag == "FAM" and n.xref:
            mar = None
            mar_lieu = ""
            for t in ("MARR", "MARC", "MARB"):
                ev = n.premier(t)
                if ev is not None and (ev.val("DATE") or ev.val("PLAC")):
                    mar = formater_date(ev.val("DATE")) if ev.val("DATE") else ("", None, False)
                    if t != "MARR" and mar and mar[0]:
                        mar = ("c. " + mar[0], mar[1], True)   # contrat ou bans
                    mar_lieu = commune_courte(ev.val("PLAC"))
                    break
            familles[n.xref] = (n.val("HUSB") or None, n.val("WIFE") or None, mar, mar_lieu)
    for ind in individus.values():
        if ind.famc and ind.famc in familles:
            p, m, mar, mar_lieu = familles[ind.famc]
            ind.pere = individus.get(p) if p else None
            ind.mere = individus.get(m) if m else None
            ind.mariage_parents = mar
            ind.lieu_mariage_parents = mar_lieu
    return individus


# ----------------------------------------------------------------------------------------
# 3. Arbre d'ascendance (Sosa) et mise en page à secteurs proportionnels
# ----------------------------------------------------------------------------------------

class Case:
    __slots__ = ("ind", "sosa", "gen", "pere", "mere", "besoin", "a0", "a1", "n_desc")

    def __init__(self, ind, sosa, gen):
        self.ind, self.sosa, self.gen = ind, sosa, gen
        self.pere = self.mere = None
        self.besoin = 0.0
        self.a0 = self.a1 = 0.0
        self.n_desc = 1


def construire_arbre(racine, max_gen):
    """Construit l'arbre Sosa jusqu'à max_gen (0 = de cujus). Renvoie la case racine et la liste des cases."""
    cases = []

    def rec(ind, sosa, gen):
        c = Case(ind, sosa, gen)
        cases.append(c)
        if gen < max_gen:
            if ind.pere is not None:
                c.pere = rec(ind.pere, 2 * sosa, gen + 1)
            if ind.mere is not None:
                c.mere = rec(ind.mere, 2 * sosa + 1, gen + 1)
        c.n_desc = 1 + (c.pere.n_desc if c.pere else 0) + (c.mere.n_desc if c.mere else 0)
        return c

    sys.setrecursionlimit(max(1000, 10 * max_gen + 100))
    return rec(racine, 1, 0), cases


class Geometrie:
    """Rayons des couronnes, en unités abstraites (1 unité = arc minimal d'une case).

    Les couronnes n'ont pas toutes la même largeur : le rayon intérieur d'une génération est
    poussé assez loin pour que toutes ses cases tiennent côte à côte (N_g cases d'arc >= 1),
    et la largeur de chaque couronne s'adapte à l'arc moyen de ses cases (entre w_min et w_max).
    """

    def __init__(self, par_gen, ouverture, w_min, w_max, max_gen):
        self.max_gen = max_gen
        self.w_min, self.w_max = w_min, w_max
        self.ouverture = ouverture
        self.par_gen = par_gen
        self._ri = [0.0] * (max_gen + 2)
        self._re = [0.0] * (max_gen + 2)
        self._re[0] = 3.0 * w_min
        self._base = [0.0] * (max_gen + 2)      # rayon intérieur minimal demandé pour chaque génération
        for g in range(1, max_gen + 1):
            self._base[g] = max(1, par_gen.get(g, 0)) / ouverture
        self._recalculer()

    def _recalculer(self):
        G = self.max_gen
        # largeur de couronne « uniforme » suffisante pour atteindre chaque rayon demandé sans trou
        W = max(self.w_max, max(self._base[g] / g for g in range(1, G + 1)))
        # passe arrière : rayons intérieurs minimaux, écart entre couronnes voisines <= W
        ri = [0.0] * (G + 2)
        ri[G] = self._base[G]
        for g in range(G - 1, 0, -1):
            ri[g] = max(self._base[g], ri[g + 1] - W)
        self._re[0] = max(self._re[0], ri[1])
        # passe avant : rayons définitifs et largeurs (on comble les écarts, largeur >= w_min)
        prev_ext = self._re[0]
        for g in range(1, G + 1):
            n = max(1, self.par_gen.get(g, 0))
            r = max(prev_ext, ri[g])
            arc_moyen = self.ouverture * r / n
            w_nat = min(self.w_max, max(self.w_min, 0.45 * arc_moyen))
            ecart = (ri[g + 1] - r) if g < G else 0.0
            w = max(w_nat, min(ecart, W)) if ecart > 0 else w_nat
            self._ri[g] = r
            self._re[g] = r + w
            prev_ext = r + w

    def pousser(self, facteurs):
        """Augmente le rayon demandé de chaque génération (facteurs[g] >= 1) puis recalcule."""
        for g, f in facteurs.items():
            if f > 1.0:
                self._base[g] = self._ri[g] * f
        self._recalculer()

    def dilater(self, f):
        self._re[0] *= f
        for g in range(1, self.max_gen + 1):
            self._base[g] = self._ri[g] * f
        self._recalculer()

    def r_int(self, gen):
        return self._ri[gen]

    def r_ext(self, gen):
        return self._re[gen]


def calculer_besoins(case, geo, arc_min=1.0):
    """Angle minimal nécessaire à chaque sous-arbre (récursif, postfixe)."""
    pile = [(case, False)]
    while pile:
        c, vu = pile.pop()
        if not vu:
            pile.append((c, True))
            if c.pere:
                pile.append((c.pere, False))
            if c.mere:
                pile.append((c.mere, False))
        else:
            propre = arc_min / geo.r_int(c.gen) if c.gen > 0 else 0.0
            somme = (c.pere.besoin if c.pere else 0.0) + (c.mere.besoin if c.mere else 0.0)
            c.besoin = max(propre, somme)


def attribuer_angles(racine, a_debut, a_fin):
    """Répartit l'angle disponible proportionnellement aux besoins. Père du côté des grands angles (à gauche)."""
    racine.a0, racine.a1 = a_debut, a_fin
    pile = [racine]
    while pile:
        c = pile.pop()
        parents = [p for p in (c.pere, c.mere) if p]
        if not parents:
            continue
        total = sum(p.besoin for p in parents)
        if total <= 0:
            total = len(parents)
            parts = [1.0] * len(parents)
        else:
            parts = [p.besoin for p in parents]
        span = c.a1 - c.a0
        a = c.a1            # on part du grand angle : le père d'abord (gauche)
        for p, part in zip(parents, parts):
            da = span * part / total
            p.a1 = a
            p.a0 = a - da
            a = p.a0
            pile.append(p)


# ----------------------------------------------------------------------------------------
# 4. Rendu PDF
# ----------------------------------------------------------------------------------------

def trouver_police(explicite=None):
    """Enregistre une police TrueType Unicode si possible ; sinon Helvetica (latin-1)."""
    candidats = []
    if explicite:
        candidats.append(explicite)
    candidats += [
        "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "C:/Windows/Fonts/arialn.ttf", "C:/Windows/Fonts/ARIALN.TTF",
        "C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/calibri.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "/Library/Fonts/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf",
    ]
    for ch in candidats:
        if os.path.isfile(ch):
            try:
                pdfmetrics.registerFont(TTFont("Eventail", ch))
                return "Eventail"
            except Exception:
                continue
    return "Helvetica"


def palette(gen, max_gen):
    """Teinte pastel par génération (roue chromatique douce)."""
    import colorsys
    h = (0.58 + gen * 0.071) % 1.0
    s = 0.22 if gen % 2 else 0.30
    l_ = 0.90 if gen % 2 else 0.86
    r, g, b = colorsys.hls_to_rgb(h, l_, s)
    return Color(r, g, b)


class Rendu:
    def __init__(self, c, police, fs_max, echelle):
        self.c = c
        self.police = police
        self.fs_max = fs_max
        self.echelle = echelle   # points par unité
        self._cache_largeur = {}

    def largeur(self, texte):
        v = self._cache_largeur.get(texte)
        if v is None:
            v = pdfmetrics.stringWidth(texte, self.police, 1.0)
            self._cache_largeur[texte] = v
        return v

    # ---- textes candidats pour une case -------------------------------------------------
    @staticmethod
    def candidats(ind, mariage=None, implexe=0, implexe_ref=None, lieux=False, mariage_lieu=None):
        """Variantes de texte, de la plus complète à la plus courte : liste de (poids, lignes).
        Une ligne est un texte, ou (texte, échelle) pour une ligne en plus petit (les lieux).
        mariage : date du mariage de cet ancêtre avec son conjoint Sosa (case du père).
        implexe : nombre d'occurrences de l'individu (0 ou 1 = pas d'implexe) ;
        implexe_ref : plus petit numéro Sosa de cet ancêtre, s'il diffère de la case courante.
        lieux : ajouter la commune de naissance, de mariage et de décès, en demi-corps."""
        nom = (ind.nom or "?").upper()
        prenoms = ind.prenoms or ""
        premier = prenoms.split()[0] if prenoms.split() else ""
        complet = f"{prenoms} {nom}".strip()
        court = f"{premier} {nom}".strip()
        nais = ind.naissance[0] if ind.naissance else ""
        dec = ind.deces[0] if ind.deces else ""
        an_n = str(ind.naissance[1]) if ind.naissance and ind.naissance[1] else ""
        an_d = str(ind.deces[1]) if ind.deces and ind.deces[1] else ""
        if ind.naissance and ind.naissance[2] and an_n:
            an_n = "v." + an_n
        if ind.deces and ind.deces[2] and an_d:
            an_d = "v." + an_d
        annees = ""
        if an_n or an_d:
            annees = f"{an_n} - {an_d}".strip(" -") if (an_n and an_d) else (an_n + " -" if an_n else "- " + an_d)
        suffixe = f" ×{implexe}" if implexe and implexe > 1 else ""
        if suffixe and implexe_ref:
            suffixe += f" (Sosa {implexe_ref})"
        complet += suffixe
        court += suffixe
        PETIT = 0.62
        cands = []
        # variante complète avec lieux en demi-corps
        if lieux:
            l4 = [complet]
            if nais or ind.lieu_naissance:
                l4.append("° " + nais if nais else "° ?")
                if ind.lieu_naissance:
                    l4.append((ind.lieu_naissance, PETIT))
            if mariage or mariage_lieu:
                l4.append("x " + mariage if mariage else "x ?")
                if mariage_lieu:
                    l4.append((mariage_lieu, PETIT))
            if dec or ind.lieu_deces:
                l4.append("† " + dec if dec else "† ?")
                if ind.lieu_deces:
                    l4.append((ind.lieu_deces, PETIT))
            if len(l4) > 1:
                cands.append((1.08, l4))
                # même chose sans le mariage
                sans_mar = [l for l in l4 if not (isinstance(l, str) and l.startswith("x ")) and l != (mariage_lieu, PETIT)]
                if len(sans_mar) < len(l4):
                    cands.append((1.02, sans_mar))
        l3 = [complet]
        if nais:
            l3.append("° " + nais)
        if mariage:
            l3.append("x " + mariage)
        if dec:
            l3.append("† " + dec)
        if len(l3) > 1:
            cands.append((1.0, l3))
            if mariage and len(l3) > 2:
                cands.append((0.95, [l for l in l3 if not l.startswith("x ")]))
        if annees:
            cands.append((0.92, [complet, annees]))
            cands.append((0.88, [court, annees]))
            cands.append((0.86, [f"{court} ({annees})"]))
        cands.append((0.50, [complet]))
        if court != complet:
            cands.append((0.46, [court]))
        cands.append((0.25, [nom + suffixe]))
        return cands

    @staticmethod
    def lignes_normalisees(lignes):
        return [(l, 1.0) if isinstance(l, str) else (l[0], l[1]) for l in lignes]

    # ---- dessin d'une case ----------------------------------------------------------------
    def case(self, k, geo, cx, cy, couleur, lw, mariage=None, implexe=0, implexe_ref=None, lieux=False, mariage_lieu=None):
        c = self.c
        e = self.echelle
        self._mariage, self._implexe, self._implexe_ref, self._lieux, self._mariage_lieu = mariage, implexe, implexe_ref, lieux, mariage_lieu
        if k.gen == 0:
            r = geo.r_ext(0) * e
            c.setFillColor(couleur)
            c.setLineWidth(lw)
            p = c.beginPath()
            if k.a1 - k.a0 >= 2 * math.pi - 1e-9:
                p.circle(cx, cy, r)
            else:
                p.moveTo(cx, cy)
                p.arcTo(cx - r, cy - r, cx + r, cy + r, math.degrees(k.a0), math.degrees(k.a1 - k.a0))
                p.close()
            c.drawPath(p, stroke=1, fill=1)
            self.texte_racine(k, r, cx, cy)
            return
        ri, re_ = geo.r_int(k.gen) * e, geo.r_ext(k.gen) * e
        d0, dext = math.degrees(k.a0), math.degrees(k.a1 - k.a0)
        p = c.beginPath()
        p.arc(cx - ri, cy - ri, cx + ri, cy + ri, d0, dext)
        p.arcTo(cx - re_, cy - re_, cx + re_, cy + re_, d0 + dext, -dext)
        p.close()
        c.setFillColor(couleur)
        c.setLineWidth(lw)
        c.drawPath(p, stroke=1, fill=1)
        self.texte_case(k, ri, re_, cx, cy)

    def texte_racine(self, k, r, cx, cy):
        c = self.c
        for poids, lignes in self.candidats(k.ind, self._mariage, self._implexe, self._implexe_ref, self._lieux, self._mariage_lieu):
            L = self.lignes_normalisees(lignes)
            som = sum(e for _, e in L)
            largeur_dispo = 1.6 * r
            fs = min(self.fs_max, (r * 0.9) / (som * 1.25))
            for t, e in L:
                fs = min(fs, largeur_dispo / max(self.largeur(t) * e, 1e-6))
            if fs >= 0.6 * self.fs_max or poids <= 0.4:
                break
        c.setFillColor(Color(0, 0, 0))
        y_centre = cy + (0.45 * r if (k.a1 - k.a0) < 2 * math.pi - 1e-9 else 0)
        H = som * fs * 1.25
        y = y_centre + H / 2
        for t, e in L:
            h = e * fs * 1.25
            c.setFont(self.police, fs * e)
            c.drawCentredString(cx, y - h + 0.3 * fs * e, t)
            y -= h

    def texte_courbe(self, texte, fs, r, am, cx, cy, retourne=False):
        """Écrit un texte lettre par lettre le long de l'arc de rayon r, centré sur l'angle am.
        Sens de lecture : horaire (haut des lettres vers l'extérieur) ; si retourne, anti-horaire
        avec le haut des lettres vers le centre, pour rester lisible dans la moitié basse."""
        c = self.c
        if r <= 0:
            return
        largeur_tot = self.largeur(texte) * fs
        acc = 0.0
        for ch in texte:
            lc = self.largeur(ch) * fs
            d = acc + lc / 2 - largeur_tot / 2          # abscisse curviligne du centre de la lettre
            if not retourne:
                a = am - d / r
                rot = math.degrees(a) - 90.0
            else:
                a = am + d / r
                rot = math.degrees(a) + 90.0
            x = cx + r * math.cos(a)
            y = cy + r * math.sin(a)
            c.saveState()
            c.translate(x, y)
            c.rotate(rot)
            c.drawCentredString(0, -0.35 * fs, ch)
            c.restoreState()
            acc += lc

    def texte_case(self, k, ri, re_, cx, cy):
        c = self.c
        da = k.a1 - k.a0
        am = 0.5 * (k.a0 + k.a1)
        w = re_ - ri
        rm = 0.5 * (ri + re_)
        arc_int = da * ri
        marge = 0.88
        # Deux dispositions possibles : tangentielle (lignes empilées le long du rayon, texte le long
        # de l'arc si la case est large) ou radiale (lignes empilées en travers de l'arc). On essaie
        # les deux pour chaque variante de texte et on garde la plus lisible.
        meilleur = None
        for poids, lignes in self.candidats(k.ind, self._mariage, self._implexe, self._implexe_ref, self._lieux, self._mariage_lieu):
            L = self.lignes_normalisees(lignes)
            som = sum(e for _, e in L)
            for mode in ("tangentiel", "radial"):
                if mode == "tangentiel":
                    if arc_int < 0.8 * w:
                        continue
                    courbe = da > math.radians(18)
                    fs = (w * marge) / (som * 1.22)
                    if courbe:
                        r_min = rm - 0.5 * w * marge + 0.5 * fs * 1.22 if som > 1 else rm
                        r_min = max(r_min, ri + 0.1 * w)
                        dispo = da * r_min * marge
                    else:
                        dispo = 2 * rm * math.tan(min(da, math.radians(160)) / 2) * marge
                    for t, e in L:
                        fs = min(fs, dispo / max(self.largeur(t) * e, 1e-6))
                else:
                    fs = (da * rm * marge) / (som * 1.22)
                    for t, e in L:
                        fs = min(fs, (w * marge) / max(self.largeur(t) * e, 1e-6))
                fs = min(fs, self.fs_max)
                # au-delà de 9 pt, on préfère l'information à la taille ; à lisibilité voisine,
                # le texte le long de l'arc est préféré (lecture plus naturelle dans une case large)
                score = min(fs, 9.0) * poids * (1.15 if mode == "tangentiel" else 1.0)
                if meilleur is None or score > meilleur[0]:
                    meilleur = (score, fs, L, mode)
        _, fs, L, mode = meilleur
        if fs <= 0:
            return
        tangentiel = mode == "tangentiel"
        courbe = tangentiel and da > math.radians(18)
        c.setFillColor(Color(0, 0, 0))
        # décalages des lignes par rapport au milieu (positif = vers la première ligne)
        H = sum(e for _, e in L) * fs * 1.22
        decs = []
        cum = 0.0
        for t, e in L:
            h = e * fs * 1.22
            decs.append(H / 2 - cum - h / 2)
            cum += h
        if tangentiel:
            retourne = math.sin(am) < -1e-9      # moitié basse : le haut des lettres pointe vers le centre
            for (t, e), dec in zip(L, decs):
                c.setFont(self.police, fs * e)
                r_l = rm + (dec if not retourne else -dec)
                if courbe:
                    self.texte_courbe(t, fs * e, r_l, am, cx, cy, retourne)
                else:
                    rot = math.degrees(am) - 90.0 + (180.0 if retourne else 0.0)
                    x = cx + r_l * math.cos(am)
                    y = cy + r_l * math.sin(am)
                    c.saveState()
                    c.translate(x, y)
                    c.rotate(rot)
                    c.drawCentredString(0, -0.35 * fs * e, t)
                    c.restoreState()
        else:
            rot = math.degrees(am)
            retourne = math.cos(am) < -1e-9
            if retourne:
                rot += 180.0
            x_dep = -0.5 * w * marge
            for (t, e), dec in zip(L, decs):
                c.setFont(self.police, fs * e)
                a_l = am + (dec / rm if not retourne else -dec / rm)
                x = cx + rm * math.cos(a_l)
                y = cy + rm * math.sin(a_l)
                c.saveState()
                c.translate(x, y)
                c.rotate(rot)
                c.drawString(x_dep, -0.35 * fs * e, t)
                c.restoreState()


# ----------------------------------------------------------------------------------------
# 5. Programme principal
# ----------------------------------------------------------------------------------------

def choisir_racine(individus, cle):
    if cle in individus:
        return individus[cle]
    cle2 = "@" + cle.strip("@") + "@"
    if cle2 in individus:
        return individus[cle2]
    # recherche par nom "Prénom NOM" (insensible à la casse et aux accents)
    def norm(s):
        s = unicodedata.normalize("NFD", s or "").lower()
        return "".join(ch for ch in s if not unicodedata.combining(ch))
    mots = norm(cle).split()
    cands = []
    for ind in individus.values():
        chaine = norm(ind.prenoms + " " + ind.nom)
        if all(m in chaine.split() or m in chaine for m in mots):
            cands.append(ind)
    if len(cands) == 1:
        return cands[0]
    if not cands:
        sys.exit(f"Aucun individu ne correspond à « {cle} ».")
    print(f"Plusieurs individus correspondent à « {cle} » ; précisez l'identifiant avec --sosa1 :")
    lister(cands)
    sys.exit(1)


def lister(inds, limite=60):
    for ind in sorted(inds, key=lambda i: (i.nom, i.prenoms))[:limite]:
        n = ind.naissance[0] if ind.naissance else ""
        d = ind.deces[0] if ind.deces else ""
        print(f"  {ind.id:10s} {ind.prenoms} {ind.nom.upper()}   ° {n}   † {d}")
    if len(inds) > limite:
        print(f"  ... ({len(inds)} au total)")


def main(argv=None, individus=None, couleur_case=None, legende=None):
    """argv : arguments de la ligne de commande ; individus : base déjà chargée (facultatif).
    couleur_case(case, contexte) -> Color ou None : point d'accroche facultatif pour colorer les cases
    autrement que par génération (utilisé par eventail_geo). legende(canvas, x, y, largeur, hauteur) :
    dessin facultatif d'une légende dans le cartouche."""
    ap = argparse.ArgumentParser(description="Arbre d'ascendance en éventail (PDF vectoriel) depuis un GEDCOM.")
    ap.add_argument("gedcom", help="fichier .ged")
    ap.add_argument("--sosa1", help="identifiant (@I123@) ou nom « Prénom NOM » du de cujus")
    ap.add_argument("--liste", metavar="TEXTE", help="liste les individus dont le nom contient TEXTE, puis quitte")
    ap.add_argument("-g", "--generations", type=int, default=20, help="nombre de générations au-dessus du de cujus (défaut 20)")
    ap.add_argument("-o", "--sortie", help="fichier PDF de sortie")
    ap.add_argument("--ouverture", type=float, default=180.0, help="ouverture de l'éventail en degrés (180 = demi-cercle, 360 = cercle complet)")
    ap.add_argument("--police-min", type=float, default=1.0, help="taille minimale visée du texte, en points (défaut 1,0 pt)")
    ap.add_argument("--police-max", type=float, default=24.0, help="taille maximale du texte, en points (défaut 24)")
    ap.add_argument("--page-max", type=float, default=5000.0, help="côté maximal de la page en mm (défaut 5000 ; au-delà de 5080 mm un facteur UserUnit est requis)")
    ap.add_argument("--couronne", type=float, default=7.0, help="largeur radiale d'une couronne, en multiples de l'arc minimal (défaut 7)")
    ap.add_argument("--police", help="fichier .ttf à utiliser (défaut : DejaVu/Arial si trouvées)")
    ap.add_argument("--titre", help="titre imprimé sous l'arbre")
    ap.add_argument("--mariages", action="store_true", help="afficher la date de mariage du couple dans la case du père (x date)")
    ap.add_argument("--implexes", action="store_true", help="colorer les ancêtres présents plusieurs fois dans l'arbre et indiquer ×n (Sosa de référence)")
    ap.add_argument("--lieux", action="store_true", help="ajouter la commune de naissance et de décès dans les cases")
    args = ap.parse_args(argv)
    if sys.stdout is not None and hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(errors="replace")
        except Exception:
            pass

    t0 = datetime.datetime.now()
    if individus is None:
        individus = charger_base(args.gedcom)
        print(f"{len(individus)} individus lus dans {args.gedcom}")

    if args.liste:
        def norm(s):
            s = unicodedata.normalize("NFD", s or "").lower()
            return "".join(ch for ch in s if not unicodedata.combining(ch))
        q = norm(args.liste)
        lister([i for i in individus.values() if q in norm(i.prenoms + " " + i.nom)], limite=200)
        return
    if not args.sosa1:
        sys.exit("Indiquez le de cujus avec --sosa1 (ou cherchez-le avec --liste).")
    racine_ind = choisir_racine(individus, args.sosa1)
    print(f"De cujus : {racine_ind.id} {racine_ind.prenoms} {racine_ind.nom.upper()}")

    # --- arbre
    max_gen = args.generations
    racine, cases = construire_arbre(racine_ind, max_gen)
    par_gen = defaultdict(int)
    distincts = defaultdict(set)
    for k in cases:
        par_gen[k.gen] += 1
        distincts[k.gen].add(k.ind.id)
    print("Génération : cases (individus distincts) / théorique")
    for g in range(max_gen + 1):
        if par_gen[g]:
            print(f"  G{g:2d} : {par_gen[g]:7d} ({len(distincts[g]):6d}) / {2**g}")
    print(f"Total : {len(cases)} cases, {len({k.ind.id for k in cases})} individus distincts")

    # --- mise en page en unités (1 unité = arc minimal d'une case)
    ouverture = math.radians(min(max(args.ouverture, 30.0), 360.0))
    geo = Geometrie(par_gen, ouverture, w_min=args.couronne, w_max=4.0 * args.couronne, max_gen=max_gen)
    # Ajustement couronne par couronne : la somme des besoins des cases d'une génération doit
    # tenir dans l'ouverture ; on pousse le rayon des générations saturées, quelques itérations.
    for _ in range(12):
        calculer_besoins(racine, geo, arc_min=1.0)
        somme = defaultdict(float)
        for k in cases:
            somme[k.gen] += k.besoin
        facteurs = {g: somme[g] / ouverture for g in somme if g > 0 and somme[g] > ouverture * 1.002}
        if not facteurs:
            break
        geo.pousser(facteurs)
    calculer_besoins(racine, geo, arc_min=1.0)
    if racine.besoin > ouverture:
        facteur = racine.besoin / ouverture
        geo.dilater(facteur)
        calculer_besoins(racine, geo, arc_min=1.0)
        print(f"Dilatation finale des rayons d'un facteur {facteur:.3f}.")
    a_centre = math.pi / 2
    a0, a1 = a_centre - ouverture / 2, a_centre + ouverture / 2
    attribuer_angles(racine, a0, a1)

    # --- boîte englobante (unités)
    R = geo.r_ext(max(k.gen for k in cases))
    angles = [a0, a1] + [a for a in (0, math.pi / 2, math.pi, 3 * math.pi / 2, 2 * math.pi) if a0 <= a <= a1]
    xs = [R * math.cos(a) for a in angles] + [0.0]
    ys = [R * math.sin(a) for a in angles] + [0.0]
    xmin, xmax, ymin, ymax = min(xs), max(xs), min(ys), max(ys)

    # --- échelle : l'arc minimal (1 unité) doit valoir police_min * 1,22 * 2 lignes environ
    arc_min_pt = args.police_min * 1.22 * 2.0
    echelle = arc_min_pt                         # points par unité
    marge_pt = 12 * MM
    titre_pt = 28 * MM
    legende_pt = 22 * MM if legende is not None else 0.0   # bande supplémentaire sous le cartouche
    largeur_pt = (xmax - xmin) * echelle + 2 * marge_pt
    hauteur_pt = (ymax - ymin) * echelle + 2 * marge_pt + titre_pt + legende_pt
    page_max_pt = args.page_max * MM
    if max(largeur_pt, hauteur_pt) > page_max_pt:
        f = (page_max_pt - 2 * marge_pt - titre_pt - legende_pt) / max((xmax - xmin) * echelle, (ymax - ymin) * echelle)
        echelle *= f
        largeur_pt = (xmax - xmin) * echelle + 2 * marge_pt
        hauteur_pt = (ymax - ymin) * echelle + 2 * marge_pt + titre_pt + legende_pt
    police_min_reelle = echelle / (1.22 * 2.0)
    print(f"Page : {largeur_pt / MM:.0f} x {hauteur_pt / MM:.0f} mm ; texte minimal env. {police_min_reelle:.2f} pt "
          f"(lisible à l'écran vers {max(1, round(8 / police_min_reelle)) * 100} % de zoom)")

    user_unit = 1.0
    if max(largeur_pt, hauteur_pt) > 14400:
        user_unit = max(largeur_pt, hauteur_pt) / 14400.0
        print(f"Page supérieure à 5,08 m : UserUnit = {user_unit:.3f} sera inscrit (pypdf requis).")

    index_sosa = {k.sosa: k.ind for k in cases}
    contexte = {"index_sosa": index_sosa, "racine": racine_ind, "args": args, "occurrences": None}

    # --- dessin
    sortie = args.sortie or (os.path.splitext(os.path.basename(args.gedcom))[0] + "_eventail.pdf")
    police = trouver_police(args.police)
    c = rl_canvas.Canvas(sortie, pagesize=(largeur_pt / user_unit, hauteur_pt / user_unit), pageCompression=1)
    if user_unit != 1.0:
        c.scale(1 / user_unit, 1 / user_unit)
    c.setTitle(f"Ascendance de {racine_ind.prenoms} {racine_ind.nom.upper()} sur {max_gen} générations")
    c.setAuthor("eventail.py")
    cx = marge_pt - xmin * echelle
    cy = marge_pt + titre_pt + legende_pt - ymin * echelle
    lw = max(0.04, 0.06 * echelle)
    c.setStrokeColor(Color(0.25, 0.25, 0.3))
    rendu = Rendu(c, police, fs_max=args.police_max, echelle=echelle)
    couleurs = {g: palette(g, max_gen) for g in range(max_gen + 1)}
    # du centre vers l'extérieur, pour que les grandes cases ne recouvrent rien
    cases.sort(key=lambda k: k.gen)
    occurrences = defaultdict(int)
    sosa_min = {}
    for k in cases:
        occurrences[k.ind.id] += 1
        sosa_min[k.ind.id] = min(k.sosa, sosa_min.get(k.ind.id, k.sosa))
    nb_implexes = sum(1 for v in occurrences.values() if v > 1)
    couleur_implexe = Color(1.0, 0.86, 0.62)   # orangé clair
    contexte["occurrences"] = occurrences
    for i, k in enumerate(cases):
        mariage = None
        mariage_lieu = None
        if args.mariages and k.sosa % 2 == 0 and k.gen > 0:
            # la case du père porte la date de son mariage avec la mère (Sosa + 1) : c'est la
            # date de mariage des parents de l'enfant (Sosa / 2)
            enfant = k.sosa // 2
            # l'individu enfant est retrouvé par son numéro Sosa
            e_ind = index_sosa.get(enfant)
            if e_ind is not None and e_ind.mariage_parents:
                mariage = e_ind.mariage_parents[0]
            if e_ind is not None and args.lieux:
                mariage_lieu = e_ind.lieu_mariage_parents or None
        implexe = occurrences[k.ind.id] if args.implexes else 0
        couleur = couleur_implexe if (args.implexes and implexe > 1) else couleurs[k.gen]
        if couleur_case is not None:
            cc = couleur_case(k, contexte)
            if cc is not None:
                couleur = cc
        ref = sosa_min[k.ind.id] if (args.implexes and implexe > 1 and sosa_min[k.ind.id] != k.sosa) else None
        rendu.case(k, geo, cx, cy, couleur, lw, mariage=mariage, implexe=implexe, implexe_ref=ref, lieux=args.lieux, mariage_lieu=mariage_lieu)
        if i and i % 20000 == 0:
            print(f"  ... {i} cases dessinées")

    # numéros de génération le long du bord droit (angle a0) et gauche (angle a1)
    c.setFillColor(Color(0.3, 0.3, 0.3))
    fs_g = min(10.0, max(1.0, 0.6 * geo.w_min * echelle))
    c.setFont(police, fs_g)
    for g in range(1, max_gen + 1):
        if not par_gen[g]:
            break
        rm = 0.5 * (geo.r_int(g) + geo.r_ext(g)) * echelle
        for a in (a0, a1):
            # légèrement à l'extérieur du bord, perpendiculairement au rayon
            nx, ny = math.sin(a), -math.cos(a)          # normale « vers l'extérieur » du bord a0
            if a == a1:
                nx, ny = -nx, -ny
            x = cx + rm * math.cos(a) + nx * 1.2 * fs_g
            y = cy + rm * math.sin(a) + ny * 1.2 * fs_g
            c.drawCentredString(x, y - 0.35 * fs_g, f"G{g}")

    # cartouche
    c.setFillColor(Color(0, 0, 0))
    titre = args.titre or f"Ascendance de {racine_ind.prenoms} {racine_ind.nom.upper()}"
    fs_t = min(36.0, max(8.0, largeur_pt / 60))
    c.setFont(police, fs_t)
    c.drawString(marge_pt, marge_pt + legende_pt + titre_pt * 0.55, titre)
    c.setFont(police, fs_t * 0.45)
    nb_ind = len({k.ind.id for k in cases})
    info = (f"{max_gen} générations, {len(cases)} positions Sosa occupées, {nb_ind} ancêtres distincts"
            + (f", {nb_implexes} implexes (cases orangées, ×n = nombre de positions occupées, Sosa de référence entre parenthèses)" if args.implexes else "") + ". "
            + ("Dates de mariage (x) dans la case du père. " if args.mariages else "")
            + f"Éventail à secteurs proportionnels : l'angle de chaque branche est proportionnel à sa taille. "
            f"Père à gauche, mère à droite. Généré le {datetime.date.today():%d/%m/%Y} par eventail.py {VERSION}.")
    c.drawString(marge_pt, marge_pt + legende_pt + titre_pt * 0.25, info)
    if legende is not None:
        legende(c, marge_pt, marge_pt, largeur_pt - 2 * marge_pt, legende_pt, police)
    c.showPage()
    c.save()

    if user_unit != 1.0:
        try:
            from pypdf import PdfReader, PdfWriter
            from pypdf.generic import FloatObject, NameObject
            r = PdfReader(sortie)
            w = PdfWriter()
            for p in r.pages:
                p[NameObject("/UserUnit")] = FloatObject(round(user_unit, 4))
                w.add_page(p)
            with open(sortie, "wb") as f:
                w.write(f)
        except ImportError:
            print("ATTENTION : pypdf absent, le facteur UserUnit n'a pas pu être inscrit (pip install pypdf).")

    dt = (datetime.datetime.now() - t0).total_seconds()
    taille = os.path.getsize(sortie) / 1e6
    print(f"PDF écrit : {sortie} ({taille:.1f} Mo) en {dt:.1f} s")


if __name__ == "__main__":
    main()
