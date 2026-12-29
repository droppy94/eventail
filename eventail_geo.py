#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
eventail_geo.py : éventail d'ascendance coloré selon les lieux de vie des ancêtres.

Programme distinct d'eventail.py (qui reste inchangé) : il réutilise son moteur de dessin et
ajoute une coloration géographique des cases, au choix :

  --mode berceau       distance entre le lieu de l'ancêtre et un lieu de référence
                       (par défaut le lieu de naissance du de cujus ; sinon --reference "Commune, dept")
  --mode deplacement   distance entre le lieu de l'ancêtre et celui de son enfant (Sosa / 2) :
                       met en évidence les migrants
  --mode terroir       une couleur par département (ou pays)

Le lieu retenu pour un ancêtre est, dans l'ordre : naissance, baptême, mariage, décès, inhumation.
Les lieux non géocodés sont en gris. Palette graduelle de type viridis éclaircie, échelle
logarithmique de 0 à 2 000 km. Tous les autres arguments sont ceux d'eventail.py.

    python eventail_geo.py base.ged --sosa1 @I61@ -g 20 --mode deplacement -o arbre.pdf
"""

import argparse
import colorsys
import math
import re
import sys
from collections import defaultdict

from reportlab.lib.colors import Color

import eventail
import geoloc

VERSION = "0.1"

_VIRIDIS = [(0.267, 0.005, 0.329), (0.283, 0.141, 0.458), (0.254, 0.265, 0.530), (0.207, 0.372, 0.553),
            (0.164, 0.471, 0.558), (0.128, 0.567, 0.551), (0.135, 0.659, 0.518), (0.267, 0.749, 0.441),
            (0.478, 0.821, 0.318), (0.741, 0.873, 0.150), (0.993, 0.906, 0.144)]
_VIRIDIS = _VIRIDIS[::-1]            # proche = jaune clair, lointain = violet
D_MAX = 2000.0
GRIS = Color(0.86, 0.86, 0.86)
GRIS_APPROX_MELANGE = 0.0


def palette_distance(d_km, d_max=D_MAX, eclaircir=0.5):
    """Couleur graduelle (viridis inversé, éclairci) pour une distance en km, échelle log de 0 à d_max."""
    t = math.log10(1.0 + max(0.0, d_km)) / math.log10(1.0 + d_max)
    t = min(1.0, max(0.0, t))
    pos = t * (len(_VIRIDIS) - 1)
    i = min(int(pos), len(_VIRIDIS) - 2)
    f = pos - i
    r, g, b = [(1 - f) * _VIRIDIS[i][j] + f * _VIRIDIS[i + 1][j] for j in range(3)]
    return Color(r + (1 - r) * eclaircir, g + (1 - g) * eclaircir, b + (1 - b) * eclaircir)


def palette_categorie(i):
    h = (i * 0.618033988749895) % 1.0
    r, g, b = colorsys.hls_to_rgb(h, 0.80, 0.55)
    return Color(r, g, b)


class ColorationGeo:
    def __init__(self, geocodeur, lieux, mode, reference=None, racine=None):
        self.g = geocodeur
        self.lieux = lieux            # id individu -> (texte lieu, type d'événement)
        self.mode = mode
        self.coords = {}              # id -> (lat, lon, qualite, libelle) ou None
        self.nb = defaultdict(int)
        self.categories = defaultdict(int)
        self.reference = None
        self.reference_libelle = ""
        if mode == "berceau":
            if reference:
                r = geocodeur.geocoder(reference)
                if r is None:
                    sys.exit(f"Lieu de référence introuvable : {reference}")
                self.reference, self.reference_libelle = (r[0], r[1]), r[3]
            elif racine is not None and racine.id in lieux:
                r = self.coord(racine.id)
                if r is None:
                    sys.exit("Le lieu du de cujus n'a pas pu être géocodé ; indiquez --reference.")
                self.reference, self.reference_libelle = (r[0], r[1]), r[3]
            else:
                sys.exit("Aucun lieu connu pour le de cujus ; indiquez --reference \"Commune, département\".")
        self.d_max = D_MAX
        self.cat_index = {}
        self.cat_libelle = {}
        self.dept_noms = {}
        for e in geocodeur.par_insee.values():
            if e[3] and e[3] not in self.dept_noms:
                self.dept_noms[e[3]] = e[4]
        self.pays_noms = {}
        for nom, code in geoloc.PAYS.items():
            self.pays_noms.setdefault(code, nom.capitalize())
        self.pays_noms.update({"BE": "Belgique", "CH": "Suisse", "DE": "Allemagne", "IT": "Italie", "ES": "Espagne",
                               "GB": "Royaume-Uni", "NL": "Pays-Bas", "PL": "Pologne", "AT": "Autriche", "US": "États-Unis",
                               "GP": "Guadeloupe", "MQ": "Martinique", "RE": "La Réunion", "GF": "Guyane"})

    def coord(self, id_):
        if id_ in self.coords:
            return self.coords[id_]
        l = self.lieux.get(id_)
        r = self.g.geocoder(l[0]) if l else None
        self.coords[id_] = r
        return r

    def categorie(self, r):
        """Clé de terroir : code département français ou code pays."""
        m = re.search(r"\((\d{2,3}|2A|2B|[A-Z]{2})\)", r[3])
        if m:
            return m.group(1)
        m = re.search(r"département (\w+)", r[3])
        return m.group(1) if m else "?"

    def distance_case(self, k, index_sosa):
        r = self.coord(k.ind.id)
        if r is None:
            return None
        if self.mode == "berceau":
            return geoloc.distance_km((r[0], r[1]), self.reference)
        if k.gen == 0:
            return None
        enfant = index_sosa.get(k.sosa // 2)
        re_ = self.coord(enfant.id) if enfant else None
        return geoloc.distance_km((r[0], r[1]), (re_[0], re_[1])) if re_ else None

    def preparer_echelle(self, cases, d_max=None):
        """Borne supérieure de l'échelle : valeur imposée, sinon le 98e centile des distances arrondi vers le haut."""
        if d_max:
            self.d_max = float(d_max)
            return
        index_sosa = {k.sosa: k.ind for k in cases}
        ds = [d for d in (self.distance_case(k, index_sosa) for k in cases) if d is not None]
        # 98e centile : quelques ancêtres très lointains (croisades, émigration) n'écrasent pas l'échelle,
        # ils prennent simplement la teinte extrême
        ds.sort()
        m = ds[min(len(ds) - 1, int(0.98 * len(ds)))] if ds else D_MAX
        for borne in (20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000):
            if m <= borne:
                self.d_max = float(borne)
                return
        self.d_max = float(m)

    def preparer_categories(self, cases):
        """Attribue les couleurs de terroir par ordre de fréquence décroissante."""
        for k in cases:
            r = self.coord(k.ind.id)
            if r:
                self.categories[self.categorie(r)] += 1
        for i, (cat, n) in enumerate(sorted(self.categories.items(), key=lambda x: -x[1])):
            self.cat_index[cat] = i
            if cat in self.dept_noms:
                self.cat_libelle[cat] = f"{cat} {self.dept_noms[cat]}"
            else:
                self.cat_libelle[cat] = self.pays_noms.get(cat, cat)

    # ---- point d'accroche appelé par eventail.main pour chaque case -------------------------
    def couleur_case(self, k, ctx):
        r = self.coord(k.ind.id)
        if r is None:
            self.nb["inconnu"] += 1
            return GRIS
        if self.mode == "berceau":
            d = geoloc.distance_km((r[0], r[1]), self.reference)
            self.nb["colore"] += 1
            return palette_distance(d, self.d_max)
        if self.mode == "deplacement":
            if k.gen == 0:
                return None
            enfant = ctx["index_sosa"].get(k.sosa // 2)
            re_ = self.coord(enfant.id) if enfant else None
            if re_ is None:
                self.nb["inconnu"] += 1
                return GRIS
            d = geoloc.distance_km((r[0], r[1]), (re_[0], re_[1]))
            self.nb["colore"] += 1
            return palette_distance(d, self.d_max)
        # terroir
        self.nb["colore"] += 1
        return palette_categorie(self.cat_index.get(self.categorie(r), 0))

    # ---- légende dans le cartouche ----------------------------------------------------------
    def legende(self, c, x, y, w, h, police):
        c.saveState()
        fs = max(6.0, min(10.0, h / 6.0))
        c.setFont(police, fs)
        c.setFillColor(Color(0, 0, 0))
        if self.mode in ("berceau", "deplacement"):
            titre = ("Distance au lieu de référence : " + self.reference_libelle) if self.mode == "berceau" \
                else "Déplacement : distance entre le lieu de l'ancêtre et celui de son enfant"
            c.drawString(x, y + h * 0.78, titre)
            bx, by, bw, bh = x, y + h * 0.42, min(w * 0.6, 140 * eventail.MM), h * 0.22
            n = 60
            for i in range(n):
                t = i / (n - 1)
                d = (1 + self.d_max) ** t - 1
                c.setFillColor(palette_distance(d, self.d_max))
                c.rect(bx + bw * i / n, by, bw / n + 0.5, bh, stroke=0, fill=1)
            c.setStrokeColor(Color(0.3, 0.3, 0.3))
            c.setLineWidth(0.4)
            c.rect(bx, by, bw, bh, stroke=1, fill=0)
            c.setFillColor(Color(0, 0, 0))
            graduations = [d for d in (0, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000) if d <= self.d_max]
            while len(graduations) > 7:
                graduations = [graduations[0]] + graduations[1:-1:2] + [graduations[-1]]
            if graduations[-1] != self.d_max:
                graduations.append(int(self.d_max))
            for d in graduations:
                t = math.log10(1 + d) / math.log10(1 + self.d_max)
                xx = bx + bw * t
                c.line(xx, by, xx, by - 2)
                c.drawCentredString(xx, by - 2.5 - fs, f"{d} km")
            c.setFillColor(GRIS)
            c.rect(bx + bw + 10, by, bh, bh, stroke=1, fill=1)
            c.setFillColor(Color(0, 0, 0))
            c.drawString(bx + bw + 10 + bh + 4, by + bh * 0.3, "lieu inconnu")
            c.drawString(x, y + h * 0.05, f"Lieu retenu : naissance, sinon baptême, mariage, décès. {self.nb['colore']} cases colorées, {self.nb['inconnu']} sans lieu.")
        else:
            c.drawString(x, y + h * 0.82, "Terroirs (lieu de naissance, sinon baptême, mariage, décès) :")
            cats = sorted(self.categories.items(), key=lambda x: -x[1])[:18]
            col_w = min(w / 3.0, 90 * eventail.MM)
            lh = h * 0.78 / 6.2
            fs = min(fs, lh * 0.72)
            c.setFont(police, fs)
            for i, (cat, n) in enumerate(cats):
                col, row = divmod(i, 6)
                xx = x + col * col_w
                yy = y + h * 0.72 - row * lh
                c.setFillColor(palette_categorie(self.cat_index[cat]))
                c.rect(xx, yy - lh * 0.15, lh * 0.8, lh * 0.8, stroke=0, fill=1)
                c.setFillColor(Color(0, 0, 0))
                c.drawString(xx + lh, yy, f"{self.cat_libelle.get(cat, cat)} ({n})")
            if len(self.categories) > 18:
                c.drawString(x, y + h * 0.02, f"... et {len(self.categories) - 18} autres départements ou pays ; gris = lieu inconnu")
        c.restoreState()


def generer(argv, individus=None, racines=None, journal=print):
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--mode", choices=["berceau", "deplacement", "terroir"], default="berceau")
    ap.add_argument("--reference", help="lieu de référence pour le mode berceau (ex. \"Siaugues-Sainte-Marie, 43\")")
    ap.add_argument("--data", help="dossier des référentiels géographiques (défaut : data/ à côté du programme)")
    ap.add_argument("--dmax", type=float, help="borne supérieure de l'échelle de distance en km (défaut : adaptée à l'arbre)")
    mes_args, reste = ap.parse_known_args(argv)
    # arguments d'eventail pour retrouver le fichier et le de cujus
    ap2 = argparse.ArgumentParser(add_help=False)
    ap2.add_argument("gedcom")
    ap2.add_argument("--sosa1")
    a2, _ = ap2.parse_known_args(reste)
    if not a2.sosa1:
        sys.exit("Indiquez le de cujus avec --sosa1.")
    if individus is None:
        individus = eventail.charger_base(a2.gedcom)
        journal(f"{len(individus)} individus lus dans {a2.gedcom}")
    if racines is None:
        racines = eventail.analyser_gedcom(eventail.lire_gedcom_texte(a2.gedcom))
    racine = eventail.choisir_racine(individus, a2.sosa1)
    lieux = geoloc.lieux_individus(racines)
    g = geoloc.Geocodeur(mes_args.data)
    g.apprendre({l for (l, t) in lieux.values()})
    col = ColorationGeo(g, lieux, mes_args.mode, mes_args.reference, racine)
    # pré-calcul des catégories (terroir) sur l'arbre
    max_gen = 20
    for i, a in enumerate(reste):
        if a in ("-g", "--generations") and i + 1 < len(reste):
            max_gen = int(reste[i + 1])
    _, cases = eventail.construire_arbre(racine, max_gen)
    if mes_args.mode == "terroir":
        col.preparer_categories(cases)
    else:
        col.preparer_echelle(cases, mes_args.dmax)
        journal(f"Échelle de distance : 0 à {col.d_max:.0f} km (logarithmique).")
    n_lieu = sum(1 for k in cases if k.ind.id in lieux)
    n_geo = sum(1 for k in cases if col.coord(k.ind.id))
    n_ex = sum(1 for k in cases if col.coord(k.ind.id) and col.coord(k.ind.id)[2] == "exact")
    journal(f"Géocodage : {len(cases)} cases, {n_lieu} avec un lieu, {n_geo} placées ({n_ex} exactement, {n_geo - n_ex} approximativement), {len(cases) - n_geo} en gris.")
    echecs = defaultdict(int)
    for k in cases:
        l = lieux.get(k.ind.id)
        if l and col.coord(k.ind.id) is None:
            echecs[l[0]] += 1
    if echecs:
        journal("Lieux non reconnus les plus fréquents :")
        for l, n in sorted(echecs.items(), key=lambda x: -x[1])[:10]:
            journal(f"   {n:4d}  {l}")
    if mes_args.mode == "berceau":
        journal(f"Référence : {col.reference_libelle}")
    eventail.main(reste, individus=individus, couleur_case=col.couleur_case, legende=col.legende)


if __name__ == "__main__":
    generer(sys.argv[1:])
