# -*- coding: utf-8 -*-
"""
geoloc.py : géocodage hors ligne des lieux d'un fichier GEDCOM.

Référentiels embarqués (dossier data/) :
  communes_fr.csv.gz      communes françaises actuelles (centroïde), anciens codes INSEE,
                          communes déléguées et associées (ramenées au chef-lieu)
  geonames_villes.csv.gz  villes de plus de 1 000 habitants des pays voisins et d'émigration (GeoNames)

Ordre de résolution d'un lieu écrit « Commune, code, Département, Région, Pays » :
  1. code INSEE confirmé par le nom          (exact)
  2. code postal confirmé par le nom         (exact)
  3. nom + département                       (exact)
  4. nom seul, s'il est unique en France     (exact)
  5. pays étranger : nom dans GeoNames       (exact)
  6. département seul                        (approché : centre du département)
  7. échec                                   (None)
"""

import csv
import gzip
import math
import os
import re
import sys
import unicodedata
from collections import defaultdict


def _dossier_data():
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "data")


def normaliser(s):
    """Clé de comparaison : minuscules, sans accents, abréviations développées, sans séparateurs."""
    s = (s or "").lower()
    for a, b in (("ł", "l"), ("ø", "o"), ("đ", "d"), ("ß", "ss"), ("æ", "ae"), ("œ", "oe"), ("ı", "i")):
        s = s.replace(a, b)
    s = unicodedata.normalize("NFD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"\[[^\]]*\]\s*-?\s*", " ", s)          # [hameau] -
    s = re.sub(r"\(.*?\)", " ", s)
    s = re.sub(r"\bst\b\.?", "saint", s)
    s = re.sub(r"\bste\b\.?", "sainte", s)
    s = re.sub(r"\bsts\b\.?", "saints", s)
    s = re.sub(r"\b(le|la|les|l|d|de|du|des|en|sur|sous|aux|au|et|lez|les)\b", " ", s)
    s = re.sub(r"\d+(er|e|eme|ème)\b", " ", s)         # paris 12e
    s = re.sub(r"[^a-z0-9]", "", s)
    return s


PAYS = {
    "france": "FR", "fr": "FR", "guadeloupe": "FR", "martinique": "FR", "reunion": "FR", "guyane": "FR",
    "belgique": "BE", "belgium": "BE", "belgie": "BE", "suisse": "CH", "switzerland": "CH", "schweiz": "CH",
    "allemagne": "DE", "germany": "DE", "deutschland": "DE", "italie": "IT", "italy": "IT", "italia": "IT",
    "espagne": "ES", "spain": "ES", "espana": "ES", "portugal": "PT", "paysbas": "NL", "netherlands": "NL",
    "hollande": "NL", "luxembourg": "LU", "royaumeuni": "GB", "angleterre": "GB", "england": "GB",
    "unitedkingdom": "GB", "uk": "GB", "ecosse": "GB", "scotland": "GB", "irlande": "IE", "ireland": "IE",
    "autriche": "AT", "austria": "AT", "osterreich": "AT", "pologne": "PL", "poland": "PL", "polska": "PL",
    "tchequie": "CZ", "republiquetcheque": "CZ", "slovaquie": "SK", "hongrie": "HU", "hungary": "HU",
    "danemark": "DK", "suede": "SE", "norvege": "NO", "finlande": "FI", "andorre": "AD", "monaco": "MC",
    "grece": "GR", "croatie": "HR", "slovenie": "SI", "roumanie": "RO", "bulgarie": "BG", "serbie": "RS",
    "ukraine": "UA", "russie": "RU", "russia": "RU", "turquie": "TR", "maroc": "MA", "algerie": "DZ",
    "tunisie": "TN", "canada": "CA", "quebec": "CA", "etatsunis": "US", "usa": "US", "unitedstates": "US",
    "chili": "CL", "argentine": "AR", "bresil": "BR", "mexique": "MX", "senegal": "SN", "madagascar": "MG",
}


class Geocodeur:
    def __init__(self, dossier=None):
        dossier = dossier or _dossier_data()
        self.par_insee = {}
        self.par_cp = defaultdict(list)
        self.par_nom = defaultdict(list)
        self.par_nom_dept = defaultdict(list)
        self.depts_nom = {}          # clé normalisée du nom de département -> code
        self.dept_centre = {}
        self.cache = {}
        self.stats = defaultdict(int)
        acc = defaultdict(lambda: [0.0, 0.0, 0])
        with gzip.open(os.path.join(dossier, "communes_fr.csv.gz"), "rt", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                lat, lon = float(r["lat"]), float(r["lon"])
                ent = (lat, lon, r["nom"], r["dept"], r["dept_nom"], r["region"])
                self.par_insee.setdefault(r["insee"], ent)
                k = normaliser(r["nom"])
                if r["type"] == "A":
                    self.par_nom[k].append(ent)
                    self.par_nom_dept[(k, r["dept"])].append(ent)
                    for cp in r["cps"].split():
                        self.par_cp[cp].append(ent)
                    a = acc[r["dept"]]
                    a[0] += lat; a[1] += lon; a[2] += 1
                else:
                    self.par_nom[k].append(ent)
                    self.par_nom_dept[(k, r["dept"])].append(ent)
                if r["dept_nom"]:
                    self.depts_nom[normaliser(r["dept_nom"])] = r["dept"]
        for d, (sl, so, n) in acc.items():
            self.dept_centre[d] = (sl / n, so / n)
        self.monde = defaultdict(list)      # (clé, pays) -> [(lat, lon, nom, admin1)]
        acc1 = defaultdict(lambda: [0.0, 0.0, 0])
        with gzip.open(os.path.join(dossier, "geonames_villes.csv.gz"), "rt", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                la, lo = float(r["lat"]), float(r["lon"])
                self.monde[(normaliser(r["nom"]), r["pays"])].append((la, lo, r["nom"], r["admin1"]))
                for adm in (r["admin1"], r["admin2"]):
                    adm = re.sub(r"^(provincie|province|provincia|region|regione|canton|comarca|departamento|powiat)\s+(de\s+|du\s+|d')?", "", adm.lower())
                    a = acc1[(normaliser(adm), r["pays"])]
                    a[0] += la; a[1] += lo; a[2] += 1
        self.admin1_centre = {k: (v[0] / v[2], v[1] / v[2]) for k, v in acc1.items() if k[0]}
        # alias de provinces (nom français / local)
        for alias, cible in (("flandreoccidentale", "westvlaanderen"), ("flandreorientale", "oostvlaanderen"),
                             ("brabantwallon", "walloonbrabant"), ("liege", "liege"), ("hainaut", "hainaut")):
            for pays in ("BE",):
                if (cible, pays) in self.admin1_centre:
                    self.admin1_centre.setdefault((alias, pays), self.admin1_centre[(cible, pays)])
        self.cp_etranger = {}
        self._parts_bruts = []

    # ------------------------------------------------------------------
    def analyser(self, texte):
        """Découpe un lieu GEDCOM en (nom, codes, dept, pays)."""
        parts = [p.strip() for p in texte.split(",")]
        parts = [p for p in parts if p]
        self._parts_bruts = parts[1:]
        if not parts:
            return None
        nom = parts[0]
        nom = re.sub(r"^\[[^\]]*\]\s*-?\s*", "", nom).strip()     # [hameau] - commune
        if " - " in nom and len(nom.split(" - ")) == 2:
            nom = nom.split(" - ")[1].strip()
        codes, dept, pays = [], None, None
        m = re.match(r"^(.*?)[\s-]+-?\s*(\d{2}|2[AaBb])$", nom)
        if m and len(m.group(1)) > 2:
            nom, dept = m.group(1).strip(" -"), m.group(2).upper()
        m = re.match(r"^(.*?)\s+(\d{5})\s+(.*)$", nom)       # "L'Abbaye sous Dol 35095 Ille et Vilaine"
        if m:
            nom = m.group(1).strip()
            codes.append(m.group(2))
        for p in parts[1:]:
            pn = normaliser(p)
            if re.fullmatch(r"\d{4,5}|2[ab]\d{3}", p.lower().replace(" ", "")):
                codes.append(p.replace(" ", "").upper())
            elif re.fullmatch(r"\d{2,3}|2[ab]", p.lower()):
                dept = p.upper() if len(p) <= 3 else None
            elif pn in PAYS:
                pays = PAYS[pn]
            elif pn in self.depts_nom:
                dept = self.depts_nom[pn]
        if pays is None:
            pn0 = normaliser(nom)
            if pn0 in PAYS and len(parts) == 1:
                return None                                  # « suisse » seul : rien à placer
            pays = "FR" if (dept or codes or len(parts) >= 4) else None
        return nom, codes, dept, pays

    @staticmethod
    def _meme_nom(a, b):
        ka, kb = normaliser(a), normaliser(b)
        return ka == kb or (len(ka) > 4 and (ka in kb or kb in ka))

    def apprendre(self, textes):
        """Première passe : retient les codes postaux étrangers des lieux qui se résolvent exactement."""
        for t in textes:
            a = self.analyser(t)
            if not a or a[3] in (None, "FR") or not a[1]:
                continue
            r = self.geocoder(t)
            if r and r[2] == "exact":
                for c in a[1]:
                    self.cp_etranger.setdefault((a[3], c), (r[0], r[1], r[3]))
        self.cache = {k: v for k, v in self.cache.items() if v is not None}
        self.stats.clear()

    def geocoder(self, texte):
        """Renvoie (lat, lon, qualite, libelle) ou None. qualite : 'exact' ou 'approx'."""
        if not texte:
            return None
        if texte in self.cache:
            return self.cache[texte]
        res = self._geocoder(texte)
        self.cache[texte] = res
        self.stats["exact" if res and res[2] == "exact" else ("approx" if res else "echec")] += 1
        return res

    def _geocoder(self, texte):
        a = self.analyser(texte)
        if a is None:
            return None
        nom, codes, dept, pays = a
        k = normaliser(nom)
        if pays in (None, "FR"):
            # 1. code INSEE confirmé par le nom
            for c in codes:
                e = self.par_insee.get(c)
                if e and self._meme_nom(nom, e[2]):
                    return (e[0], e[1], "exact", f"{e[2]} ({e[3]})")
            # 2. code postal confirmé par le nom
            for c in codes:
                for e in self.par_cp.get(c, []):
                    if self._meme_nom(nom, e[2]):
                        return (e[0], e[1], "exact", f"{e[2]} ({e[3]})")
            # département déduit du code si absent
            if dept is None and codes:
                c = codes[0]
                dept = c[:3] if c.startswith("97") else ("2A" if c.startswith("2A") else ("2B" if c.startswith("2B") else c[:2]))
            # 3. nom + département
            if dept:
                l = self.par_nom_dept.get((k, dept), [])
                if l:
                    e = l[0]
                    return (e[0], e[1], "exact", f"{e[2]} ({e[3]})")
            # 4. nom seul si unique (ou code INSEE seul si le nom n'a pas confirmé mais que rien d'autre n'existe)
            l = self.par_nom.get(k, [])
            if len(l) == 1 or (l and dept is None and len({e[3] for e in l}) == 1):
                e = l[0]
                return (e[0], e[1], "exact", f"{e[2]} ({e[3]})")
            if l and dept is None:
                e = l[0]
                return (e[0], e[1], "approx", f"{e[2]} ({e[3]}) ? homonymes")
            for c in codes:
                e = self.par_insee.get(c)
                lcp = self.par_cp.get(c, [])
                if e and not lcp:
                    # code INSEE sans ambiguïté avec un code postal : commune fusionnée ou renommée
                    return (e[0], e[1], "exact", f"{e[2]} ({e[3]}) [INSEE {c}]")
                if lcp:
                    la = sum(x[0] for x in lcp) / len(lcp)
                    lo = sum(x[1] for x in lcp) / len(lcp)
                    return (la, lo, "approx", f"code postal {c} ({lcp[0][3]})")
                if e:
                    return (e[0], e[1], "approx", f"{e[2]} ({e[3]}) ? code")
            # outre-mer : GeoNames a ses propres codes pays
            for cc in ("GP", "MQ", "GF", "RE", "YT", "PM", "NC", "PF", "BL", "MF", "WF"):
                l = self.monde.get((k, cc), [])
                if l:
                    e = l[0]
                    return (e[0], e[1], "exact", f"{e[2]} ({cc})")
            # 6. département seul
            if dept and dept in self.dept_centre:
                la, lo = self.dept_centre[dept]
                return (la, lo, "approx", f"département {dept}")
            if pays is None:
                # peut-être une ville étrangère sans pays : tentative dans tous les pays
                for (kk, pp), l in self.monde.items():
                    if kk == k:
                        e = l[0]
                        return (e[0], e[1], "approx", f"{e[2]} ({pp}) ?")
            return None
        # pays étranger
        l = self.monde.get((k, pays), [])
        if l:
            e = l[0]
            return (e[0], e[1], "exact", f"{e[2]} ({pays})")
        # tolérance : nom contenu (au moins 5 caractères de part et d'autre)
        for (kk, pp), l in self.monde.items():
            if pp == pays and len(k) >= 5 and len(kk) >= 5 and (k in kk or kk in k):
                e = l[0]
                return (e[0], e[1], "approx", f"{e[2]} ({pp}) ?")
        # code postal étranger appris sur un autre lieu de la même base
        for c in codes:
            if (pays, c) in self.cp_etranger:
                la, lo, lib = self.cp_etranger[(pays, c)]
                return (la, lo, "approx", f"code postal {c} ({pays}) près de {lib}")
        # province / région étrangère : centre des villes GeoNames de cette admin1
        for p in self._parts_bruts:
            pk = normaliser(p)
            if pk and pk not in PAYS and (pk, pays) in self.admin1_centre:
                la, lo = self.admin1_centre[(pk, pays)]
                return (la, lo, "approx", f"{p} ({pays})")
        return None


def distance_km(a, b):
    """Distance orthodromique entre deux (lat, lon) en degrés."""
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


# ----------------------------------------------------------------------------------------
# Lieux des individus d'un GEDCOM
# ----------------------------------------------------------------------------------------

def lieux_individus(racines):
    """Pour chaque individu : (lieu retenu, type) avec l'ordre naissance > baptême > mariage > décès > inhumation.
    racines : liste de Noeud (eventail.analyser_gedcom)."""
    fam_mar = {}
    for n in racines:
        if n.tag == "FAM" and n.xref:
            for t in ("MARR", "MARC", "MARB"):
                ev = n.premier(t)
                if ev is not None and ev.val("PLAC"):
                    fam_mar[n.xref] = ev.val("PLAC")
                    break
    res = {}
    for n in racines:
        if n.tag != "INDI" or not n.xref:
            continue
        lieu = None
        for t, lib in (("BIRT", "naissance"), ("BAPM", "baptême"), ("CHR", "baptême")):
            ev = n.premier(t)
            if ev is not None and ev.val("PLAC"):
                lieu = (ev.val("PLAC"), lib)
                break
        if lieu is None:
            for fs in n.tous("FAMS"):
                if fs.valeur in fam_mar:
                    lieu = (fam_mar[fs.valeur], "mariage")
                    break
        if lieu is None:
            for t, lib in (("DEAT", "décès"), ("BURI", "inhumation")):
                ev = n.premier(t)
                if ev is not None and ev.val("PLAC"):
                    lieu = (ev.val("PLAC"), lib)
                    break
        if lieu:
            res[n.xref] = lieu
    return res


if __name__ == "__main__":
    import eventail
    g = Geocodeur()
    racines = eventail.analyser_gedcom(eventail.lire_gedcom_texte(sys.argv[1]))
    lieux = lieux_individus(racines)
    print(len(lieux), "individus avec un lieu")
    g.apprendre({l for (l, t) in lieux.values()})
    echecs = defaultdict(int)
    approx = defaultdict(int)
    for ind, (l, t) in lieux.items():
        r = g.geocoder(l)
        if r is None:
            echecs[l] += 1
        elif r[2] == "approx":
            approx[(l, r[3])] += 1
    tot = sum(g.stats.values())
    n_ind = len(lieux)
    n_ok = sum(1 for (l, t) in lieux.values() if g.cache.get(l) and g.cache[l][2] == "exact")
    n_ap = sum(1 for (l, t) in lieux.values() if g.cache.get(l) and g.cache[l][2] == "approx")
    print(f"lieux distincts : {tot} ; exacts {g.stats['exact']}, approchés {g.stats['approx']}, échecs {g.stats['echec']}")
    print(f"individus : exacts {n_ok} ({100*n_ok/n_ind:.1f} %), approchés {n_ap} ({100*n_ap/n_ind:.1f} %), échecs {n_ind-n_ok-n_ap} ({100*(n_ind-n_ok-n_ap)/n_ind:.1f} %)")
    print("\nPrincipaux échecs :")
    for l, c in sorted(echecs.items(), key=lambda x: -x[1])[:25]:
        print(f"  {c:5d}  {l}")
    print("\nPrincipaux approchés :")
    for (l, lib), c in sorted(approx.items(), key=lambda x: -x[1])[:15]:
        print(f"  {c:5d}  {l}  ->  {lib}")
