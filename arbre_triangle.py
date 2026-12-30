#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
arbre_triangle.py : livret d'ascendance en triangles pliables, à imprimer, depuis un GEDCOM.

Principe. Chaque page porte un carré, découpé en deux triangles rectangles isocèles le long de
la diagonale. Dans un triangle, la personne de départ occupe l'angle droit et ses ancêtres se
déploient par générations en bandes parallèles à l'hypoténuse (N générations par triangle, 4 ou 5).
Chaque triangle se plie sur sa hauteur ; les triangles pliés, classés par numéro Sosa de départ,
se collent dos à dos (moitié droite du n° k contre moitié gauche du n° k+1) et forment un livret
en accordéon. Les ancêtres de la dernière bande renvoient chacun au triangle qui les prolonge.

Ce que produit le programme : un PDF vectoriel, marges réduites, avec une page de notice et
d'index puis les pages de triangles (deux par page), prêtes à découper. Dates de mariage dans la
case de l'homme, implexes repérés, numéros Sosa absolus (ceux du de cujus) ; livret commençant au
Sosa de son choix ; triangles vierges, avec ou sans numéros, pour compléter à la main.

    python arbre_triangle.py base.ged --sosa1 @I61@ -o livret.pdf
    python arbre_triangle.py base.ged --sosa1 @I61@ --depart 20 --par-triangle 4 -o livret_sosa20.pdf
    python arbre_triangle.py base.ged --sosa1 @I61@ --tous -o livret_complet.pdf     (triangles vides inclus)
    python arbre_triangle.py --vierge --par-triangle 5 -o livret_vierge.pdf            (à remplir à la main)
"""

import argparse
import datetime
import math
import os
import sys
from collections import defaultdict

from reportlab.lib.colors import Color
from reportlab.lib.pagesizes import A4, A3
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.lib.utils import simpleSplit

import eventail

VERSION = "0.8"
MM = eventail.MM


# ----------------------------------------------------------------------------------------
# Géométrie d'un triangle (repère local : angle droit en (0,0), hypoténuse horizontale en y = h)
# ----------------------------------------------------------------------------------------

class Triangle:
    """Un triangle du livret : personne de départ (Sosa s, génération g0 par rapport au de cujus),
    N générations. Repère local : origine à l'angle droit, axe y vers l'hypoténuse (y = h),
    bords latéraux x = ±y."""

    def __init__(self, numero, sosa_depart, gen_depart, n_gen, h):
        self.numero = numero
        self.sosa = sosa_depart
        self.gen0 = gen_depart
        self.n = n_gen
        self.h = h
        # hauteurs des bandes : la bande de départ (pointe) un peu plus haute, les autres égales
        poids = [1.35] + [1.0] * (n_gen - 1)
        tot = sum(poids)
        self.y = [0.0]
        for p in poids:
            self.y.append(self.y[-1] + h * p / tot)
        self.y[-1] = h

    def cellules(self):
        """Génère (g local 0..n-1, i, sosa, x0, x1, y0, y1) pour chaque case.
        Les séparations d'une bande sont réparties à mi-hauteur de la bande (et non sur
        l'hypoténuse), et les cases d'extrémité s'étendent jusqu'aux côtés du triangle : les
        cases rognées par les côtés gardent ainsi une surface utile comparable aux autres."""
        for g in range(self.n):
            nb = 2 ** g
            y0, y1 = self.y[g], self.y[g + 1]
            y_ref = 0.5 * (y0 + y1)
            cw = 2 * y_ref / nb
            for i in range(nb):
                x0 = -y_ref + i * cw
                x1 = x0 + cw
                if i == 0:
                    x0 = -y1
                if i == nb - 1:
                    x1 = y1
                yield g, i, self.sosa * nb + i, x0, x1, y0, y1

    def boites_texte(self, g, x0, x1, y0, y1):
        """Rectangles candidats pour le texte, à l'intérieur du triangle (|x| <= y) ; le rendu
        essaie chacun et garde le plus lisible."""
        if g == 0:
            return [(-0.62 * y1, 0.62 * y1, 0.40 * y1, 0.97 * y1)]
        b = y1 - y0
        boites = []
        y_plein = max(y0, -x0, x1)          # hauteur à partir de laquelle la case a toute sa largeur
        if y1 - y_plein >= 0.3 * b:
            boites.append((x0, x1, y_plein, y1))
        for f in (0.45, 0.6, 0.75):
            y_lo = y0 + f * b
            xa, xb = max(x0, -y_lo), min(x1, y_lo)
            if xb - xa > 0.25 * (x1 - x0) and (not boites or (xa, xb, y_lo, y1) != boites[-1]):
                boites.append((xa, xb, y_lo, y1))
        xa, xb = max(x0, -y0), min(x1, y0)   # boîte haute et étroite sur toute la bande
        if xb - xa > 0.25 * (x1 - x0):
            boites.append((xa, xb, y0, y1))
        return boites or [(max(x0, -y1 + 1), min(x1, y1 - 1), y0 + 0.8 * b, y1)]


# ----------------------------------------------------------------------------------------
# Rendu
# ----------------------------------------------------------------------------------------

GRIS_TRAIT = Color(0.25, 0.25, 0.3)
ORANGE_IMPLEXE = Color(1.0, 0.86, 0.62)
BLANC = Color(1, 1, 1)


class RenduTriangle:
    def __init__(self, c, police, options):
        self.c = c
        self.police = police
        self.o = options
        self._lw = {}

    def largeur(self, t, fs=1.0):
        v = self._lw.get(t)
        if v is None:
            v = pdfmetrics.stringWidth(t, self.police, 1.0)
            self._lw[t] = v
        return v * fs

    # ---- texte adaptatif dans une boîte (deux orientations possibles) ------------------------
    def texte_boite(self, lignes_cands, boites, fs_max, marge=0.9):
        """lignes_cands : liste de (poids, lignes) ; une ligne est un texte ou (texte, échelle).
        boites : rectangles candidats. Choisit variante, boîte et orientation, puis dessine."""
        c = self.c
        meilleur = None
        for (xa, xb, ya, yb) in boites:
            W, H = xb - xa, yb - ya
            if W <= 0 or H <= 0:
                continue
            for poids, lignes in lignes_cands:
                L = eventail.Rendu.lignes_normalisees(lignes)
                som = sum(e for _, e in L)
                for orient in ("h", "v"):
                    lw, lh = (W, H) if orient == "h" else (H, W)
                    fs = (lh * marge) / (som * 1.22)
                    for t, e in L:
                        fs = min(fs, (lw * marge) / max(self.largeur(t) * e, 1e-6))
                    fs = min(fs, fs_max)
                    score = min(fs, 8.5) * poids * (1.25 if orient == "h" else 1.0)
                    if meilleur is None or score > meilleur[0]:
                        meilleur = (score, fs, L, orient, (xa, xb, ya, yb))
        if meilleur is None:
            return 0
        _, fs, L, orient, (xa, xb, ya, yb) = meilleur
        if fs < 1.5:
            return 0
        c.setFillColor(Color(0, 0, 0))
        cx, cy = 0.5 * (xa + xb), 0.5 * (ya + yb)
        Htot = sum(e for _, e in L) * fs * 1.22
        c.saveState()
        c.translate(cx, cy)
        if orient == "v":
            c.rotate(90)
        y = Htot / 2
        for t, e in L:
            h = e * fs * 1.22
            c.setFont(self.police, fs * e)
            c.drawCentredString(0, y - h + 0.32 * fs * e, t)
            y -= h
        c.restoreState()
        return fs

    # ---- un triangle complet ------------------------------------------------------------------
    def dessiner(self, tri, contenu, suites, couleurs, titre_livret):
        """contenu : sosa -> (Individu|None, mariage_txt|None, implexe_n) ; suites : sosa -> numéro de triangle."""
        c = self.c
        o = self.o
        h = tri.h
        # fond des cases
        for g, i, sosa, x0, x1, y0, y1 in tri.cellules():
            ind, mariage, implexe, _ref, _ml, redondant = contenu.get(sosa, (None, None, 0, None, None, False))
            if o.couleur:
                coul = ORANGE_IMPLEXE if (o.implexes and implexe > 1) else couleurs[tri.gen0 + g]
            else:
                coul = BLANC
            p = c.beginPath()
            # polygone de la case coupé par le triangle
            pts = self._polygone_case(x0, x1, y0, y1)
            p.moveTo(*pts[0])
            for pt in pts[1:]:
                p.lineTo(*pt)
            p.close()
            if redondant:
                coul = Color(0.93, 0.93, 0.93)
            c.setFillColor(coul)
            c.setStrokeColor(GRIS_TRAIT)
            c.setLineWidth(0.5 if g == 0 else 0.35)
            c.drawPath(p, stroke=1, fill=1)
            if redondant:
                # hachures : ascendance déjà imprimée ailleurs
                c.saveState()
                c.clipPath(p, stroke=0, fill=0)
                c.setStrokeColor(Color(0.72, 0.72, 0.75)); c.setLineWidth(0.3)
                xs = [q[0] for q in pts]; ys = [q[1] for q in pts]
                k0 = int((min(xs) - max(ys)) / 4) - 1
                k1 = int((max(xs) - min(ys)) / 4) + 1
                for kk in range(k0, k1 + 1):
                    b = 4 * kk
                    c.line(b + min(ys), min(ys), b + max(ys), max(ys))
                c.restoreState()
        # séparations de générations plus marquées
        c.setLineWidth(0.8)
        for g in range(1, tri.n):
            yg = tri.y[g]
            c.line(-yg, yg, yg, yg)
        # contour
        c.setLineWidth(0.8)
        c.line(-h, h, 0, 0)
        c.line(0, 0, h, h)
        # trait de pliure (hauteur) en pointillé fin
        c.saveState()
        c.setDash(2, 2)
        c.setLineWidth(0.3)
        c.setStrokeColor(Color(0.5, 0.5, 0.5))
        c.line(0, 0, 0, h)
        c.restoreState()
        # textes
        for g, i, sosa, x0, x1, y0, y1 in tri.cellules():
            boites = tri.boites_texte(g, x0, x1, y0, y1)
            xa, xb, ya, yb = boites[0]
            ind, mariage, implexe, implexe_ref, mariage_lieu, redondant = contenu.get(sosa, (None, None, 0, None, None, False))
            haut = 0.0
            bas = 0.0
            # numéro Sosa en haut de la case (à gauche, ou à droite si le bord gauche est coupé)
            if not o.sans_sosa:
                fs_n = max(4.0, min(6.5, (y1 - y0) * 0.16))
                c.setFont(self.police, fs_n)
                c.setFillColor(Color(0.35, 0.35, 0.4))
                x_num = max(x0, -y1) + 1.5 if g else -0.3 * y1
                if x0 < -y1 + 1e-6:
                    x_num = -y1 + (y1 - y0) * 0.0 + 2.0 + (y1 - (y1 - fs_n - 1.2))   # juste à droite du côté
                c.drawString(x_num, y1 - fs_n - 1.2, str(sosa))
                haut = fs_n + 1.5
            # renvoi vers le triangle suivant (dernière bande), en bas de la boîte
            if redondant:
                continue                      # case hachurée : numéro Sosa seulement
            if sosa in suites and (g == tri.n - 1 or (implexe_ref is not None and o.implexes)):
                fs_r = max(4.0, min(6.0, (y1 - y0) * 0.14))
                c.setFont(self.police, fs_r)
                c.setFillColor(Color(0.2, 0.2, 0.5))
                c.drawRightString(xb - 1.5, ya + 1.5, suites[sosa])
                bas = fs_r + 2.0
            if ind is None or o.vierge:
                continue
            boites_txt = [(bx0, bx1, by0 + (bas if by0 <= ya + 1e-6 else 0.0), by1 - haut) for (bx0, bx1, by0, by1) in boites]
            cands = eventail.Rendu.candidats(ind, mariage if o.mariages else None, implexe if o.implexes else 0,
                                             implexe_ref if o.implexes else None, o.lieux, mariage_lieu if o.mariages else None)
            self.texte_boite(cands, boites_txt, fs_max=o.police_max)
        # étiquette du triangle le long du côté gauche, à l'extérieur du texte des cases : on
        # l'écrit dans la pointe, sous la case de départ, et le numéro d'ordre près de l'angle droit
        c.setFillColor(Color(0.2, 0.2, 0.5))
        fs_e = 7.0
        c.setFont(self.police, fs_e)
        c.saveState()
        c.translate(0.0, 0.17 * tri.y[1])
        c.drawCentredString(0, 0, f"n° {tri.numero}")
        c.restoreState()
        c.setFont(self.police, 5.0)
        c.setFillColor(Color(0.4, 0.4, 0.45))
        # titre le long du côté droit (lisible une fois le triangle plié)
        c.saveState()
        c.translate(0.55 * h, 0.55 * h)
        c.rotate(45)
        c.drawCentredString(0, 2.5, titre_livret)
        c.restoreState()

    def _polygone_case(self, x0, x1, y0, y1):
        """Polygone de la case [x0,x1]×[y0,y1] coupé par les côtés |x| <= y du triangle."""
        pts = []
        # on parcourt le rectangle et on coupe avec le triangle (convexe) : clipping Sutherland-Hodgman
        poly = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        for (a, b, cte) in ((1, -1, 0.0), (-1, -1, 0.0)):   # x - y <= 0 ; -x - y <= 0
            out = []
            for i in range(len(poly)):
                P, Q = poly[i], poly[(i + 1) % len(poly)]
                fp = a * P[0] + b * P[1] - cte
                fq = a * Q[0] + b * Q[1] - cte
                if fp <= 0:
                    out.append(P)
                if (fp < 0 < fq) or (fq < 0 < fp):
                    t = fp / (fp - fq)
                    out.append((P[0] + t * (Q[0] - P[0]), P[1] + t * (Q[1] - P[1])))
            poly = out
            if not poly:
                break
        return poly or [(x0, y1), (x1, y1), (0.5 * (x0 + x1), y1)]


# ----------------------------------------------------------------------------------------
# Construction du livret
# ----------------------------------------------------------------------------------------

def construire_livret(index_sosa_global, sosa_min, depart, n_gen, niveaux, tous):
    """Liste de triangles (sosa de départ, génération de départ, sosa de référence si redondant)
    dans l'ordre du livret. niveaux = 0 : tant qu'il reste des ancêtres connus.
    Un triangle dont le départ est un implexe déjà traité à un Sosa plus petit (dans ce livret)
    n'est pas imprimé : il est remplacé par un renvoi."""
    triangles = []
    gen_depart = int(math.floor(math.log2(depart)))
    file = [(depart, gen_depart, 0)]
    vus = {}
    redondants = {}
    while file:
        sosa, gen, niveau = file.pop(0)
        ind = index_sosa_global.get(sosa)
        if ind is None and not tous and sosa != depart:
            continue
        if ind is not None and not tous and sosa != depart and ind.pere is None and ind.mere is None:
            continue            # un triangle qui ne contiendrait que sa case de départ n'apporte rien
        if ind is not None and ind.id in vus and sosa != depart:
            redondants[sosa] = vus[ind.id]
            continue
        if ind is not None and sosa != depart:
            cellules = [sosa * 2 ** g + i for g in range(1, n_gen) for i in range(2 ** g)]
            connues = [c for c in cellules if c in index_sosa_global]
            if connues and all(sosa_min.get(index_sosa_global[c].id, c) < c for c in connues):
                # tout le triangle est déjà décrit ailleurs : renvoi vers la référence du père (ou de la mère)
                pere, mere = 2 * sosa, 2 * sosa + 1
                ref = sosa_min[index_sosa_global[pere].id] if pere in index_sosa_global else sosa_min[index_sosa_global[mere].id]
                redondants[sosa] = ref
                continue
        if ind is not None:
            vus[ind.id] = sosa
        triangles.append((sosa, gen))
        if niveaux == 0 or niveau + 1 < niveaux:
            base = sosa * 2 ** (n_gen - 1)
            suite = [(base + i, gen + n_gen - 1, niveau + 1) for i in range(2 ** (n_gen - 1))]
            if niveaux == 0 and not tous and not any(s in index_sosa_global for s, _, _ in suite):
                continue
            file.extend(suite)
    triangles.sort(key=lambda t: t[0])
    return triangles, redondants


# ----------------------------------------------------------------------------------------
# Notice illustrée
# ----------------------------------------------------------------------------------------

BLEU_PAPIER = Color(0.85, 0.92, 0.98)
BLEU_PAPIER2 = Color(0.78, 0.87, 0.96)
ROUGE = Color(0.85, 0.15, 0.15)
ENCRE = Color(0.15, 0.15, 0.2)
GRIS_TEXTE = Color(0.35, 0.35, 0.4)


def _fleche(c, x0, y0, x1, y1, taille=3.0):
    c.line(x0, y0, x1, y1)
    ang = math.atan2(y1 - y0, x1 - x0)
    for d in (ang + 2.6, ang - 2.6):
        c.line(x1, y1, x1 + taille * math.cos(d), y1 + taille * math.sin(d))


def _fleche_courbe(c, cx, cy, r, a0, a1, taille=3.0):
    """Arc de cercle de a0 à a1 (degrés) terminé par une pointe."""
    p = c.beginPath()
    p.arc(cx - r, cy - r, cx + r, cy + r, a0, a1 - a0)
    c.drawPath(p, stroke=1, fill=0)
    a = math.radians(a1)
    sens = 1 if a1 > a0 else -1
    tx, ty = -math.sin(a) * sens, math.cos(a) * sens          # tangente dans le sens du parcours
    x1, y1 = cx + r * math.cos(a), cy + r * math.sin(a)
    ang = math.atan2(ty, tx)
    for d in (ang + 2.6, ang - 2.6):
        c.line(x1, y1, x1 + taille * math.cos(d), y1 + taille * math.sin(d))


def _ciseaux(c, x, y, ang_deg, taille=9.0):
    c.saveState()
    c.translate(x, y)
    c.rotate(ang_deg)
    c.setStrokeColor(ENCRE)
    c.setLineWidth(0.9)
    t = taille
    c.line(-0.25 * t, -0.2 * t, 0.9 * t, 0.35 * t)
    c.line(-0.25 * t, 0.2 * t, 0.9 * t, -0.35 * t)
    c.circle(-0.45 * t, -0.35 * t, 0.22 * t, stroke=1, fill=0)
    c.circle(-0.45 * t, 0.35 * t, 0.22 * t, stroke=1, fill=0)
    c.restoreState()


def _poly(c, pts, fill, stroke=ENCRE, lw=0.7):
    p = c.beginPath()
    p.moveTo(*pts[0])
    for q in pts[1:]:
        p.lineTo(*q)
    p.close()
    c.setFillColor(fill)
    if stroke is not None:
        c.setStrokeColor(stroke)
        c.setLineWidth(lw)
    c.drawPath(p, stroke=1 if stroke is not None else 0, fill=1)


def _ombre(c, pts, dx=2.2, dy=-2.2):
    _poly(c, [(x + dx, y + dy) for x, y in pts], Color(0.80, 0.80, 0.84), stroke=None)


BLEU_CLAIR = Color(0.86, 0.93, 0.99)
BLEU_MOYEN = Color(0.72, 0.84, 0.96)
BLEU_SOMBRE = Color(0.58, 0.72, 0.88)
ROSE_CLAIR = Color(0.97, 0.80, 0.84)
ROSE_SOMBRE = Color(0.90, 0.62, 0.70)


def _persp(x, y, z, kx=0.55, ky=0.32):
    """Perspective cavalière : (x, y) dans le plan de la feuille posée, z = hauteur."""
    return (x + kx * y, 0.0 + ky * y + z)


def _vignette_decouper(c, x, y, w):
    """Feuille carrée posée à plat, en perspective, diagonale pointillée, ciseaux en train de couper."""
    s_ = 0.5 * w
    ox, oy = x + 0.10 * w, y + 0.08 * w
    P = lambda u, v, z=0.0: (ox + _persp(u, v, z, 0.38, 0.58)[0], oy + _persp(u, v, z, 0.38, 0.58)[1])
    feuille = [P(0, 0), P(s_, 0), P(s_, s_), P(0, s_)]
    _ombre(c, feuille, 3, -3)
    _poly(c, feuille, BLEU_CLAIR)
    # le triangle supérieur gauche, déjà détaché, se soulève par son coin libre
    _poly(c, [P(0, 0), P(0.06 * s_, 0.94 * s_, 6.0), P(s_, s_)], BLEU_MOYEN, lw=0.6)
    c.saveState(); c.setStrokeColor(ROUGE); c.setDash(3, 2); c.setLineWidth(0.8)
    c.line(*P(0, 0), *P(s_, s_)); c.setDash(); c.restoreState()
    mx, my = P(0.45 * s_, 0.45 * s_, 1.0)
    _ciseaux(c, mx, my, math.degrees(math.atan2(P(s_, s_)[1] - P(0, 0)[1], P(s_, s_)[0] - P(0, 0)[0])))


def _vignette_plier(c, x, y, w):
    """Triangle posé à plat, moitié droite en train de se rabattre."""
    h = 0.42 * w
    ox, oy = x + 0.74 * w, y + 0.10 * w
    P = lambda u, v, z=0.0: (ox + _persp(u, v, z, -0.5, 0.4)[0], oy + _persp(u, v, z, -0.5, 0.4)[1])
    # triangle rectangle isocèle posé : pointe en (0,0), hypoténuse de (-h, h) à (h, h) ; on le
    # dessine avec la pointe vers l'avant (v = 0) et l'hypoténuse au fond (v = h)
    moitie_g = [P(0, 0), P(-h, h), P(0, h)]
    _ombre(c, [P(0, 0), P(-h, h), P(0.3 * h, h), P(0.35 * h, 0.4 * h)], 3, -3)
    _poly(c, moitie_g, BLEU_CLAIR)
    # moitié droite relevée d'environ 60° : son coin (h, h) monte et se rapproche de l'axe
    ang = math.radians(55)
    coin = P(h * math.cos(ang), h, h * math.sin(ang))
    _poly(c, [P(0, 0), P(0, h), coin], BLEU_MOYEN)
    c.saveState(); c.setStrokeColor(ROUGE); c.setDash(3, 2); c.setLineWidth(0.8)
    c.line(*P(0, 0), *P(0, h)); c.setDash(); c.restoreState()
    c.setStrokeColor(ROUGE); c.setLineWidth(0.8)
    cx, cy = P(0.15 * h, 0.75 * h, 0.5 * h)
    _fleche_courbe(c, cx, cy, 0.2 * h, -20, 110)


def _tente(c, px, py, h, demi, numero=None, police=None, teinte=0):
    """Triangle plié debout, vu de trois quarts : deux faces, l'une éclairée, l'autre ombrée."""
    sommet = (px, py + h)
    g = [(px - demi, py), sommet, (px - 0.15 * demi, py + 0.12 * h)]
    d = [(px - 0.15 * demi, py + 0.12 * h), sommet, (px + demi * 0.9, py + 0.05 * h)]
    _ombre(c, [(px - demi, py), (px + 0.9 * demi, py + 0.05 * h), (px + 1.3 * demi, py - 0.1 * h), (px - 0.4 * demi, py - 0.15 * h)], 0, 0)
    _poly(c, g, BLEU_CLAIR if teinte == 0 else BLEU_MOYEN)
    _poly(c, d, BLEU_SOMBRE)
    if numero is not None and police:
        c.setFillColor(ENCRE); c.setFont(police, 7)
        c.drawCentredString(px, py + h + 3, f"n° {numero}")


def _vignette_classer(c, x, y, w, police=None):
    """Trois triangles pliés debout, côte à côte, numérotés."""
    h = 0.42 * w
    demi = 0.12 * w
    for i in range(3):
        _tente(c, x + 0.2 * w + i * 0.3 * w, y + 0.08 * w, h, demi, numero=i + 1, police=police, teinte=i % 2)


def _vignette_coller(c, x, y, w):
    """Deux triangles pliés face à face, ouverts en V : les faces intérieures à encoller sont
    visibles (roses, hachurées), une flèche rapproche les deux."""
    h = 0.5 * w
    yb = y + 0.07 * w
    for k, cx in enumerate((x + 0.30 * w, x + 0.70 * w)):
        sens = 1 if k == 0 else -1          # face à encoller tournée vers le centre
        ext = [(cx, yb), (cx - sens * 0.32 * h, yb + h), (cx - sens * 0.05 * h, yb + 0.97 * h)]
        inte = [(cx, yb), (cx - sens * 0.05 * h, yb + 0.97 * h), (cx + sens * 0.22 * h, yb + 1.02 * h)]
        _ombre(c, ext + inte[2:], 2, -2)
        _poly(c, ext, BLEU_CLAIR if k == 0 else BLEU_MOYEN)
        _poly(c, inte, ROSE_CLAIR)
        c.saveState(); c.setStrokeColor(ROSE_SOMBRE); c.setLineWidth(0.45)
        for t in range(1, 8):
            f = t / 8
            xa, ya = cx + f * (inte[1][0] - cx), yb + f * (inte[1][1] - yb)
            xb, yb2 = cx + f * (inte[2][0] - cx), yb + f * (inte[2][1] - yb)
            c.line(xa, ya, xb, yb2)
        c.restoreState()
    c.setStrokeColor(ROUGE); c.setLineWidth(0.9)
    _fleche(c, x + 0.44 * w, yb + 0.55 * h, x + 0.56 * w, yb + 0.55 * h)


def _vignette_livret(c, x, y, w):
    """Livret triangulaire fermé, vu de trois quarts : pile de triangles pliés avec une page
    entrouverte."""
    h = 0.5 * w
    demi = 0.36 * h
    px, py = x + 0.5 * w, y + 0.08 * w
    ep = 1.6
    n = 6
    _ombre(c, [(px - demi - 2, py - 2), (px + demi + n * ep + 4, py - 2), (px + demi + n * ep + 4, py + 0.1 * h), (px + 0.3 * demi, py + h * 0.9)], 0, 0)
    # tranche : pages empilées, décalées pour montrer l'épaisseur
    for i in range(n):
        dx = i * ep
        pts = [(px + dx, py - 0.6 * dx), (px - demi + dx, py + h - 0.6 * dx), (px + demi + dx, py + h - 0.6 * dx)]
        _poly(c, pts, BLEU_MOYEN if i < n - 1 else BLEU_CLAIR, lw=0.5)
    # page de dessus entrouverte : moitié droite soulevée
    dx = (n - 1) * ep
    sommet = (px + dx, py - 0.6 * dx)
    haut_g = (px - demi + dx, py + h - 0.6 * dx)
    haut_m = (px + dx, py + h - 0.6 * dx)
    _poly(c, [sommet, haut_g, haut_m], BLEU_CLAIR, lw=0.6)
    ouverte = (px + dx + 0.55 * demi, py + h - 0.6 * dx + 0.22 * h)
    _poly(c, [sommet, haut_m, ouverte], Color(0.93, 0.96, 1.0), lw=0.6)
    c.setStrokeColor(ROUGE); c.setLineWidth(0.8)
    _fleche_courbe(c, px + dx + 0.3 * demi, py + h - 0.6 * dx + 0.02 * h, 0.22 * h, 100, 25)


def _triangle_annote(c, police, x, y, h, n_gen):
    """Triangle schématique avec bandes, numéros Sosa, légendes de lecture."""
    tri = Triangle(1, 1, 0, n_gen, h)
    c.saveState()
    c.translate(x, y)
    couleurs = {g: eventail.palette(g, 40) for g in range(n_gen)}
    for g, i, sosa, x0, x1, y0, y1 in tri.cellules():
        poly = RenduTriangle._polygone_case(None, x0, x1, y0, y1)
        p = c.beginPath(); p.moveTo(*poly[0])
        for pt in poly[1:]:
            p.lineTo(*pt)
        p.close()
        implexe_demo = (g == n_gen - 1 and i == 5)
        c.setFillColor(ORANGE_IMPLEXE if implexe_demo else couleurs[g]); c.setStrokeColor(GRIS_TRAIT); c.setLineWidth(0.4)
        c.drawPath(p, stroke=1, fill=1)
        if g <= 2 or (g == n_gen - 1 and i in (0, 5, 2 ** g - 1)):
            fs = 6 if g <= 2 else 4.5
            c.setFont(police, fs); c.setFillColor(ENCRE)
            xa, xb, ya, yb = tri.boites_texte(g, x0, x1, y0, y1)[0]
            c.drawCentredString(0.5 * (xa + xb), 0.5 * (ya + yb) - fs * 0.35, str(sosa))
    c.setStrokeColor(ENCRE); c.setLineWidth(0.8)
    c.line(-h, h, 0, 0); c.line(0, 0, h, h); c.line(-h, h, h, h)
    c.saveState(); c.setStrokeColor(ROUGE); c.setDash(2, 2); c.setLineWidth(0.5); c.line(0, 0, 0, h); c.setDash(); c.restoreState()
    c.restoreState()
    # légendes autour
    c.setFont(police, 8); c.setFillColor(ENCRE); c.setStrokeColor(GRIS_TEXTE); c.setLineWidth(0.5)
    leg = [
        (x + 0.12 * h, y + 0.1 * h, x + h + 10, y + 0.08 * h, "pointe : personne de départ (Sosa 1 ici)"),
        (x - 0.6 * tri.y[2], y + 0.5 * (tri.y[1] + tri.y[2]), x - h - 10, y + 0.5 * (tri.y[1] + tri.y[2]), "père à gauche (Sosa pair)"),
        (x + 0.6 * tri.y[2], y + 0.5 * (tri.y[1] + tri.y[2]), x + h + 10, y + 0.5 * (tri.y[1] + tri.y[2]), "mère à droite (Sosa impair)"),
        (x + 0.02 * h, y + 0.75 * h, x + h + 10, y + 0.62 * h, "pliure : hauteur du triangle"),
        (x, y + h + 2, x, y + h + 10, f"dernière bande : {2 ** (n_gen - 1)} ancêtres, chacun avec son renvoi → n° k"),
    ]
    for (x0, y0, x1, y1, texte) in leg:
        c.line(x0, y0, x1, y1)
        if x1 > x:
            c.drawString(x1 + 2, y1 - 3, texte)
        elif x1 < x:
            c.drawRightString(x1 - 2, y1 - 3, texte)
        else:
            c.drawCentredString(x1, y1 + 2, texte)
    # implexe : case orangée de la dernière bande
    yi = tri.y[n_gen - 1] + 0.5 * (tri.y[n_gen] - tri.y[n_gen - 1])
    xi = -tri.y[n_gen] + 5.5 * (2 * 0.5 * (tri.y[n_gen - 1] + tri.y[n_gen]) / 2 ** (n_gen - 1))
    c.line(x + xi, y + yi, x - h - 10, y + 0.85 * h)
    c.drawRightString(x - h - 12, y + 0.85 * h - 3, "case orangée : implexe, « ×2 (Sosa 42) »")


def page_notice(c, police, titre, triangles, n_gen, args, nb_pages, redondants, index_sosa):
    pw, ph = c._pagesize
    marge = 14 * MM
    y = ph - marge
    c.setFillColor(ENCRE)
    c.setFont(police, 18)
    c.drawString(marge, y - 18, titre)
    y -= 30
    c.setFont(police, 9.5); c.setFillColor(GRIS_TEXTE)
    g0 = int(math.floor(math.log2(args.depart))) + 1
    intro = (f"Livret en triangles pliables : {len(triangles)} triangles de {n_gen} générations sur {nb_pages} page(s) {args.format}, "
             f"générations {g0} à {g0 + (len(set(t.gen0 for t in triangles)) ) * (n_gen - 1)} à partir du Sosa {args.depart}. "
             "Une fois assemblé, c'est un livret triangulaire qui tient dans une poche et se feuillette page après page.")
    for l in simpleSplit(intro, police, 9.5, pw - 2 * marge):
        c.drawString(marge, y - 10, l); y -= 12
    y -= 10
    # ---- bandeau des 5 étapes
    c.setFont(police, 12); c.setFillColor(ENCRE)
    c.drawString(marge, y - 12, "Construire le livret en cinq étapes")
    y -= 20
    n_et = 5
    wv = (pw - 2 * marge - (n_et - 1) * 6) / n_et
    hv = wv * 0.9
    etapes = [
        ("Découper", "Couper chaque carré sur son bord, puis sur la diagonale pointillée : deux triangles par page.", _vignette_decouper),
        ("Plier", "Plier chaque triangle sur la ligne pointillée qui va de la pointe au milieu du grand côté, texte vers l'extérieur.", _vignette_plier),
        ("Classer", "Ranger les triangles pliés par numéro d'ordre croissant (n° 1, 2, 3...), pointe en bas.", _vignette_classer),
        ("Coller", "Encoller la moitié droite du n° 1 et la moitié gauche du n° 2, dos à dos ; recommencer avec le n° 2 et le n° 3, et ainsi de suite.", _vignette_coller),
        ("Feuilleter", "Le livret est prêt : fermé, il garde la forme d'un triangle ; chaque page tournée montre un triangle entier.", _vignette_livret),
    ]
    for i, (nom, texte, dessin) in enumerate(etapes):
        xv = marge + i * (wv + 6)
        yv = y - hv
        c.setStrokeColor(Color(0.8, 0.8, 0.85)); c.setLineWidth(0.5); c.setFillColor(Color(0.985, 0.985, 0.99))
        c.roundRect(xv, yv - 58, wv, hv + 58, 4, stroke=1, fill=1)
        # pastille numérotée
        c.setFillColor(ROUGE); c.circle(xv + 9, yv + hv - 9, 6.5, stroke=0, fill=1)
        c.setFillColor(Color(1, 1, 1)); c.setFont(police, 8); c.drawCentredString(xv + 9, yv + hv - 11.8, str(i + 1))
        c.setFillColor(ENCRE); c.setFont(police, 10); c.drawString(xv + 19, yv + hv - 12.5, nom)
        c.saveState()
        pc = c.beginPath(); pc.rect(xv + 1, yv - 2, wv - 2, hv - 14); c.clipPath(pc, stroke=0, fill=0)
        if dessin is _vignette_classer:
            dessin(c, xv + 4, yv + 2, wv - 8, police)
        else:
            dessin(c, xv + 4, yv + 2, wv - 8)
        c.restoreState()
        c.setFont(police, 7.3); c.setFillColor(GRIS_TEXTE)
        yy = yv - 10
        for l in simpleSplit(texte, police, 7.3, wv - 8):
            c.drawString(xv + 4, yy, l); yy -= 8.8
    y = y - hv - 58 - 16
    # ---- lire un triangle
    c.setFont(police, 12); c.setFillColor(ENCRE)
    c.drawString(marge, y - 12, "Lire un triangle")
    y -= 18
    h_s = 46 * MM
    _triangle_annote(c, police, pw / 2, y - h_s - 14, h_s, min(n_gen, 5))
    y = y - h_s - 14 - 14
    c.setFont(police, 8.6); c.setFillColor(GRIS_TEXTE)
    lecture = [
        "Chaque bande, de la pointe vers le grand côté, est une génération : parents, grands-parents, et ainsi de suite. "
        "Les numéros sont ceux de Sosa-Stradonitz : 1 le de cujus, 2 son père, 3 sa mère ; le père de n porte 2n, sa mère 2n+1.",
        "Chaque case donne le nom, la naissance (°) et le décès (†) ; la date de mariage (x) est inscrite dans la case de l'homme. "
        "Une case orangée est un implexe, c'est-à-dire un ancêtre présent à plusieurs endroits de l'arbre : ×n indique combien de fois, "
        "et le Sosa entre parenthèses la position de référence, celle dont le triangle porte son ascendance complète ; « → n° k p. m » dit où la trouver. "
        "Les cases grises hachurées sont les parents d'un tel implexe : leur ascendance est déjà imprimée à la position de référence, inutile de la répéter.",
        "Dans la dernière bande, « → n° k » renvoie au triangle k, qui repart de cet ancêtre : on passe ainsi d'un triangle au suivant "
        "comme on tournerait les pages. Les cases vides sont des ancêtres encore inconnus, à compléter au crayon."
        + (f" {len(redondants)} triangle(s) dont tout le contenu figurait déjà ailleurs ne sont pas imprimés : leur renvoi indique où le trouver." if redondants else ""),
    ]
    for para in lecture:
        for l in simpleSplit(para, police, 8.6, pw - 2 * marge):
            c.drawString(marge, y - 9, l); y -= 10.6
        y -= 4
    # ---- conseils d'impression
    y -= 4
    c.setFont(police, 12); c.setFillColor(ENCRE)
    c.drawString(marge, y - 12, "Conseils d'impression")
    y -= 18
    c.setFont(police, 8.6); c.setFillColor(GRIS_TEXTE)
    conseils = ("Imprimer à 100 % (sans ajustement à la page), en recto seul, sur un papier de 120 à 160 g/m² qui se plie proprement et résiste "
                "au collage ; une colle en bâton suffit. Marquer les plis avec le dos d'une lame ou un plioir avant de plier. "
                f"Ce livret compte {nb_pages} page(s) de triangles ; les pages de notice et d'index ne se découpent pas.")
    for l in simpleSplit(conseils, police, 8.6, pw - 2 * marge):
        c.drawString(marge, y - 9, l); y -= 10.6
    c.setFont(police, 7); c.setFillColor(GRIS_TEXTE)
    c.drawString(marge, marge * 0.6, f"Généré le {datetime.date.today():%d/%m/%Y} par arbre_triangle.py {VERSION} (licence MIT, https://github.com/droppy94/eventail).")
    c.showPage()


def _mise_en_page_index(n_triangles, pw, ph, marge):
    y0 = ph - marge - 46
    ncol = 1 if n_triangles <= 50 else (2 if n_triangles <= 130 else 3)
    lignes_par_col = max(1, int((y0 - marge - 12) / 10.5) + 1)
    return y0, ncol, lignes_par_col


def _nb_pages_index(n_triangles, pw, ph, marge):
    _, ncol, lpc = _mise_en_page_index(n_triangles, pw, ph, marge)
    return max(1, math.ceil(n_triangles / (ncol * lpc)))


def page_index(c, police, titre, triangles, index_sosa, args, pw, ph, marge):
    c.setFont(police, 14); c.setFillColor(ENCRE)
    c.drawString(marge, ph - marge - 14, "Index des triangles")
    c.setFont(police, 8.5); c.setFillColor(GRIS_TEXTE)
    c.drawString(marge, ph - marge - 28, "Numéro d'ordre du triangle, Sosa et personne de départ, page du PDF où le trouver (deux triangles par page).")
    c.setFillColor(ENCRE)
    y0, ncol, _ = _mise_en_page_index(len(triangles), pw, ph, marge)
    pages_avant = 1 + _nb_pages_index(len(triangles), pw, ph, marge)
    y = y0
    col = 0
    lcol = (pw - 2 * marge) / ncol
    for tri in triangles:
        ind = index_sosa.get(tri.sosa)
        nom = f"{ind.prenoms} {ind.nom.upper()}" if ind else ("(à compléter)" if not args.vierge else "")
        if ind is not None and ind.naissance and ind.naissance[1]:
            nom += f" ({ind.naissance[1]})"
        page = pages_avant + (tri.numero + 1) // 2
        prefixe = f"n° {tri.numero:>3}   Sosa {tri.sosa:<7} p. {page:<4} "
        while pdfmetrics.stringWidth(prefixe + nom, police, 8.5) > lcol - 8 and len(nom) > 6:
            nom = nom[:-2].rstrip() + "…"
        texte = prefixe + nom
        if y < marge + 12:
            col += 1
            y = y0
            if col >= ncol:
                c.showPage()
                c.setFont(police, 8.5); c.setFillColor(ENCRE)
                col = 0
        xcol = marge + col * lcol
        c.drawString(xcol, y, texte)
        y -= 10.5
    c.showPage()


def main(argv=None, individus=None):
    ap = argparse.ArgumentParser(description="Livret d'ascendance en triangles pliables (PDF) depuis un GEDCOM.")
    ap.add_argument("gedcom", nargs="?", help="fichier .ged (facultatif avec --vierge)")
    ap.add_argument("--sosa1", help="identifiant (@I123@) ou nom « Prénom NOM » du de cujus")
    ap.add_argument("-o", "--sortie", help="fichier PDF de sortie")
    ap.add_argument("--par-triangle", type=int, default=5, choices=[3, 4, 5, 6], help="générations par triangle (défaut 5)")
    ap.add_argument("--depart", type=int, default=1, help="numéro Sosa de départ du livret (défaut 1)")
    ap.add_argument("--niveaux", type=int, default=2, help="niveaux de triangles : 1 = un seul triangle, 2 = triangle de départ + ses suites (défaut), 3 = encore une couche, 0 = tant qu'il reste des ancêtres connus")
    ap.add_argument("--lieux", action="store_true", help="ajouter la commune de naissance et de décès dans les cases (4 générations par triangle conseillées)")
    ap.add_argument("--tous", action="store_true", help="inclure aussi les triangles dont l'ancêtre de départ est inconnu (à compléter à la main)")
    ap.add_argument("--vierge", action="store_true", help="cases vides (numéros Sosa seulement), pour remplir à la main")
    ap.add_argument("--sans-sosa", action="store_true", help="ne pas imprimer les numéros Sosa")
    ap.add_argument("--sans-couleur", action="store_true", help="fonds blancs (impression noir et blanc)")
    ap.add_argument("--mariages", action="store_true", default=True, help="date de mariage dans la case de l'homme (défaut)")
    ap.add_argument("--sans-mariages", action="store_true", help="ne pas inscrire les dates de mariage")
    ap.add_argument("--implexes", action="store_true", default=True, help="repérer les implexes (défaut)")
    ap.add_argument("--sans-implexes", action="store_true")
    ap.add_argument("--format", default="A4", choices=["A4", "A3"], help="format de page (défaut A4)")
    ap.add_argument("--marge", type=float, default=6.0, help="marge d'impression en mm (défaut 6)")
    ap.add_argument("--police-max", type=float, default=10.0, help="taille maximale du texte en points")
    ap.add_argument("--police", help="fichier .ttf")
    ap.add_argument("--titre", help="titre du livret")
    args = ap.parse_args(argv)
    args.couleur = not args.sans_couleur
    args.mariages = not args.sans_mariages
    args.implexes = not args.sans_implexes
    if sys.stdout is not None and hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(errors="replace")
        except Exception:
            pass

    n_gen = args.par_triangle
    racine_ind = None
    index_sosa = {}
    occurrences = defaultdict(int)
    sosa_min = {}
    if not args.vierge:
        if not args.gedcom or not args.sosa1:
            sys.exit("Indiquez le fichier GEDCOM et le de cujus (--sosa1), ou utilisez --vierge.")
        if individus is None:
            individus = eventail.charger_base(args.gedcom)
            print(f"{len(individus)} individus lus dans {args.gedcom}")
        racine_ind = eventail.choisir_racine(individus, args.sosa1)
        print(f"De cujus : {racine_ind.id} {racine_ind.prenoms} {racine_ind.nom.upper()}")
        # ascendance complète jusqu'à la profondeur utile
        prof = int(math.floor(math.log2(args.depart))) + (args.niveaux if args.niveaux else 12) * (n_gen - 1) + 1
        _, cases = eventail.construire_arbre(racine_ind, min(prof, 60))
        for k in cases:
            index_sosa[k.sosa] = k.ind
            occurrences[k.ind.id] += 1
            sosa_min[k.ind.id] = min(k.sosa, sosa_min.get(k.ind.id, k.sosa))
    elif args.gedcom and args.sosa1:
        pass

    triangles_def, redondants = construire_livret(index_sosa, sosa_min, args.depart, n_gen, args.niveaux,
                                                  args.tous or args.vierge)
    if not triangles_def:
        sys.exit("Aucun triangle à produire (ancêtre de départ inconnu ?).")

    # page et carré
    page = A4 if args.format == "A4" else A3
    pw, ph = page
    marge = args.marge * MM
    cote = min(pw, ph) - 2 * marge                 # côté du carré
    h = cote / math.sqrt(2)                        # hauteur de chaque triangle (= demi-diagonale)
    y_carre = ph - marge - cote                    # bas du carré (carré en haut de page)
    x_carre = marge

    sortie = args.sortie or ("livret_triangles.pdf" if args.vierge else
                             f"{racine_ind.nom.upper()}_{racine_ind.prenoms.split()[0]}_livret_triangles.pdf".replace(" ", "_"))
    police = eventail.trouver_police(args.police)
    c = rl_canvas.Canvas(sortie, pagesize=page, pageCompression=1)
    titre = args.titre or (f"Ascendance de {racine_ind.prenoms} {racine_ind.nom.upper()}" if racine_ind else "Livret d'ascendance")
    if args.depart != 1:
        titre += f" à partir du Sosa {args.depart}"
    c.setTitle(titre)
    rendu = RenduTriangle(c, police, args)
    couleurs = {g: eventail.palette(g, 40) for g in range(0, 80)}

    # numérotation et renvois
    triangles = []
    numero = {}
    for i, (sosa, gen) in enumerate(triangles_def, 1):
        triangles.append(Triangle(i, sosa, gen, n_gen, h))
        numero[sosa] = i
    gen_dep = int(math.floor(math.log2(args.depart)))
    roots = {t.sosa for t in triangles}

    def triangle_de(sosa):
        """Numéro du triangle imprimé qui contient la position Sosa donnée (en dehors de sa pointe)."""
        g = int(math.floor(math.log2(sosa)))
        k = (g - gen_dep) % (n_gen - 1)
        if k == 0:
            k = n_gen - 1          # dernière bande du triangle précédent
        r = sosa >> k
        return numero.get(r)

    def contenu_triangle(tri):
        """sosa -> (Individu|None, mariage, implexe, ref, mariage_lieu, redondant).
        redondant : un descendant de la case, dans ce triangle, est un implexe hors de sa position
        de référence ; l'ascendance de cette case est donc déjà imprimée ailleurs."""
        d = {}
        for g, i, sosa, *_ in tri.cellules():
            ind = index_sosa.get(sosa)
            mariage = None
            mariage_lieu = None
            if ind is not None and sosa % 2 == 0 and sosa > 1:
                enfant = index_sosa.get(sosa // 2)
                if enfant is not None and enfant.mariage_parents:
                    mariage = enfant.mariage_parents[0] or None
                if enfant is not None and args.lieux and enfant.lieu_mariage_parents:
                    mariage_lieu = enfant.lieu_mariage_parents
            implexe = occurrences[ind.id] if ind is not None else 0
            ref = sosa_min.get(ind.id) if ind is not None else None
            ref = ref if (ref is not None and ref != sosa) else None
            redondant = False
            if args.implexes:
                p = sosa // 2
                while p >= tri.sosa and p > 0:
                    pi = index_sosa.get(p)
                    if pi is not None and sosa_min.get(pi.id, p) < p and p != tri.sosa:
                        redondant = True
                        break
                    p //= 2
            d[sosa] = (ind, mariage, implexe, ref, mariage_lieu, redondant)
        return d

    # pages : notice (1) + index (calculé comme dans page_index) puis les planches
    pages_index = _nb_pages_index(len(triangles), pw, ph, marge)
    pages_avant = 1 + pages_index

    def page_pdf(num_triangle):
        return pages_avant + (num_triangle + 1) // 2

    renvois = {s_: f"→ n° {n} p. {page_pdf(n)}" for s_, n in numero.items()}
    for sosa, ref in redondants.items():
        n = numero.get(ref) or triangle_de(ref)
        if n:
            renvois[sosa] = f"→ n° {n} p. {page_pdf(n)} (Sosa {ref})"
    # toute position d'implexe hors référence renvoie vers le triangle qui porte sa référence
    for sosa, ind in index_sosa.items():
        ref = sosa_min.get(ind.id)
        if ref is not None and ref < sosa and sosa not in renvois:
            n = numero.get(ref) or triangle_de(ref)
            if n:
                renvois[sosa] = f"→ n° {n} p. {page_pdf(n)} (Sosa {ref})"

    # ---- pages de notice (guide illustré) puis index
    nb_pages = (len(triangles) + 1) // 2
    page_notice(c, police, titre, triangles, n_gen, args, nb_pages, redondants, index_sosa)
    page_index(c, police, titre, triangles, index_sosa, args, pw, ph, marge)

    # ---- pages de triangles : deux par carré
    for p in range(nb_pages):
        tA = triangles[2 * p]
        tB = triangles[2 * p + 1] if 2 * p + 1 < len(triangles) else None
        # triangle A : angle droit en bas à droite, repère local tourné de +45° (haut local vers le haut-gauche)
        c.saveState()
        c.translate(x_carre + cote, y_carre)
        c.rotate(45)
        c.saveState()
        p_clip = c.beginPath()
        p_clip.moveTo(0, 0); p_clip.lineTo(-h, h); p_clip.lineTo(h, h); p_clip.close()
        c.clipPath(p_clip, stroke=0, fill=0)
        rendu.dessiner(tA, contenu_triangle(tA), renvois, couleurs, titre)
        c.restoreState()
        c.restoreState()
        if tB is not None:
            # triangle B : angle droit en haut à gauche, repère tourné de 225°
            c.saveState()
            c.translate(x_carre, y_carre + cote)
            c.rotate(225)
            c.saveState()
            p_clip = c.beginPath()
            p_clip.moveTo(0, 0); p_clip.lineTo(-h, h); p_clip.lineTo(h, h); p_clip.close()
            c.clipPath(p_clip, stroke=0, fill=0)
            rendu.dessiner(tB, contenu_triangle(tB), renvois, couleurs, titre)
            c.restoreState()
            c.restoreState()
        # repères de découpe, tracés par-dessus les triangles : filet blanc puis tireté épais
        c.saveState()
        c.setStrokeColor(Color(1, 1, 1)); c.setLineWidth(2.6)
        c.rect(x_carre, y_carre, cote, cote, stroke=1, fill=0)
        c.line(x_carre, y_carre, x_carre + cote, y_carre + cote)
        c.setStrokeColor(Color(0.1, 0.1, 0.1)); c.setLineWidth(1.6); c.setDash(7, 4)
        c.rect(x_carre, y_carre, cote, cote, stroke=1, fill=0)
        c.line(x_carre, y_carre, x_carre + cote, y_carre + cote)
        c.setDash()
        c.restoreState()
        _ciseaux(c, x_carre + 10, y_carre + 10 + 4, 45, taille=8)
        c.setFont(police, 6); c.setFillColor(Color(0.3, 0.3, 0.3))
        c.drawString(x_carre + 2, y_carre - 8, "découper sur les traits gras pointillés (bord du carré et diagonale)")
        # pied de page
        c.setFont(police, 7)
        c.setFillColor(Color(0.4, 0.4, 0.4))
        libelle = f"{titre}   planche {p + 1}/{nb_pages} (page {pages_avant + p + 1} du PDF)   triangles n° {tA.numero}" + (f" et {tB.numero}" if tB else "")
        c.drawRightString(x_carre + cote, y_carre - 8, libelle)
        c.showPage()
    c.save()
    nb_cases = sum(1 for t in triangles for s in (cell[2] for cell in t.cellules()) if s in index_sosa)
    print(f"{len(triangles)} triangles sur {nb_pages} pages, {nb_cases} cases renseignées.")
    print(f"PDF écrit : {sortie} ({os.path.getsize(sortie) / 1e6:.1f} Mo)")


if __name__ == "__main__":
    main()
