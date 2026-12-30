#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
eventail_geo_gui.py : fenêtre d'EventailGeo, l'éventail coloré selon les lieux de vie.

Reprend la fenêtre d'eventail_gui.py (choix du GEDCOM, de la personne, du type d'arbre et du
nombre de générations) et y ajoute le mode de coloration géographique et le lieu de référence.
"""

import contextlib
import io
import os
import sys
import threading

import tkinter as tk
from tkinter import ttk

import eventail
import eventail_geo
import eventail_gui


class ApplicationGeo(eventail_gui.Application):
    def __init__(self):
        super().__init__()
        self.title(f"Éventail géographique  (EventailGeo {eventail_geo.VERSION}, moteur eventail.py {eventail.VERSION})")
        self.racines = None

    def _construire(self):
        super()._construire()
        # bloc supplémentaire inséré avant le bouton Générer
        bloc = ttk.LabelFrame(self, text="4. Coloration géographique")
        bloc.pack(fill="x", padx=8, pady=4, before=self.bouton_go.master)
        l1 = ttk.Frame(bloc)
        l1.pack(fill="x", padx=6, pady=4)
        self.var_mode = tk.StringVar(value="deplacement")
        ttk.Radiobutton(l1, text="Déplacement : distance entre le lieu de l'ancêtre et celui de son enfant (met en évidence les migrants)",
                        variable=self.var_mode, value="deplacement").pack(anchor="w")
        ttk.Radiobutton(l1, text="Berceau : distance au lieu de naissance de la personne de référence (ou au lieu indiqué ci-dessous)",
                        variable=self.var_mode, value="berceau").pack(anchor="w")
        ttk.Radiobutton(l1, text="Terroirs : une couleur par département ou pays",
                        variable=self.var_mode, value="terroir").pack(anchor="w")
        l2 = ttk.Frame(bloc)
        l2.pack(fill="x", padx=6, pady=4)
        ttk.Label(l2, text="Lieu de référence (mode berceau, facultatif) :").pack(side="left")
        self.var_reference = tk.StringVar()
        ttk.Entry(l2, textvariable=self.var_reference, width=40).pack(side="left", padx=6)
        ttk.Label(l2, text="ex. Siaugues-Sainte-Marie, 43").pack(side="left")
        ttk.Label(bloc, text="Lieu retenu pour chaque ancêtre : naissance, sinon baptême, mariage, décès, inhumation. "
                             "Lieux non reconnus en gris ; les lieux non reconnus les plus fréquents sont listés dans le journal.",
                  wraplength=720, foreground="#444").pack(anchor="w", padx=6, pady=2)

    def _sortie_par_defaut(self):
        super()._sortie_par_defaut()
        ch = self.var_sortie.get()
        if ch and "_geo_" not in ch:
            base, ext = os.path.splitext(ch)
            self.var_sortie.set(f"{base}_geo_{self.var_mode.get()}{ext}")

    def _generer(self):
        if not (self.individus and self.sosa1):
            return
        if self.var_type.get() == "autre":
            try:
                ouverture = float(self.var_ouverture.get().replace(",", "."))
            except ValueError:
                from tkinter import messagebox
                messagebox.showerror("Ouverture", "L'ouverture doit être un nombre de degrés.")
                return
        else:
            ouverture = float(self.var_type.get())
        if not self.var_sortie.get().strip():
            self._sortie_par_defaut()
        sortie = self.var_sortie.get().strip()
        argv = [self.var_ged.get(), "--sosa1", self.sosa1.id, "-g", str(self.var_gen.get()),
                "--ouverture", str(ouverture), "--police-min", self.var_pmin.get().replace(",", "."),
                "--page-max", self.var_pmax.get().replace(",", "."), "-o", sortie,
                "--mode", self.var_mode.get()]
        if self.var_mariages.get():
            argv.append("--mariages")
        if self.var_implexes.get():
            argv.append("--implexes")
        if self.var_lieux.get():
            argv.append("--lieux")
        ref = self.var_reference.get().strip()
        if ref and self.var_mode.get() == "berceau":
            argv += ["--reference", ref]
        self.bouton_go.config(state="disabled")
        self._journal_effacer()
        self._journal(f"Génération : {' '.join(argv)}\n")
        individus, racines, ged = self.individus, self.racines, self.var_ged.get()

        def travail():
            tampon = io.StringIO()
            ok = False
            try:
                with contextlib.redirect_stdout(tampon):
                    if racines is None:
                        self.racines = eventail.analyser_gedcom(eventail.lire_gedcom_texte(ged))
                    eventail_geo.generer(argv, individus=individus, racines=self.racines)
                ok = True
            except SystemExit as exc:
                tampon.write(f"\nArrêt : {exc}\n")
            except Exception as exc:  # noqa
                import traceback
                tampon.write("\nErreur : " + "".join(traceback.format_exception(exc)))
            self.file_messages.put(("fin", (ok, tampon.getvalue(), sortie)))

        self.fil_travail = threading.Thread(target=travail, daemon=True)
        self.fil_travail.start()

    def _charger(self):
        self.racines = None
        super()._charger()


def main():
    if len(sys.argv) > 1:
        argv = sys.argv[1:]
        sortie = None
        for i, a in enumerate(argv):
            if a in ("-o", "--sortie") and i + 1 < len(argv):
                sortie = argv[i + 1]
        journal = os.path.join(os.path.dirname(os.path.abspath(sortie)) if sortie else os.getcwd(), "eventail_journal.txt")
        with open(journal, "w", encoding="utf-8") as f, contextlib.redirect_stdout(f), contextlib.redirect_stderr(f):
            try:
                eventail_geo.generer(argv)
            except SystemExit as exc:
                print("Arrêt :", exc)
            except Exception:
                import traceback
                traceback.print_exc()
        return
    app = ApplicationGeo()
    app.mainloop()


if __name__ == "__main__":
    main()
