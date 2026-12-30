#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
arbre_triangle_gui.py : fenêtre d'ArbreTriangle, le livret d'ascendance en triangles pliables.

Reprend les deux premiers blocs de la fenêtre d'Eventail (fichier GEDCOM, personne de référence)
et les remplace ensuite par les réglages du livret.
"""

import contextlib
import io
import os
import sys
import threading

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import arbre_triangle
import eventail
import eventail_gui


class ApplicationTriangle(eventail_gui.Application):
    def __init__(self):
        super().__init__()
        self.title(f"Livret d'ascendance en triangles  (ArbreTriangle {arbre_triangle.VERSION})")

    def _construire(self):
        super()._construire()
        self.bloc3.pack_forget()
        bloc = ttk.LabelFrame(self, text="3. Livret")
        bloc.pack(fill="x", padx=8, pady=4, before=self.bloc4)
        l1 = ttk.Frame(bloc)
        l1.pack(fill="x", padx=6, pady=4)
        ttk.Label(l1, text="Générations par triangle :").pack(side="left")
        self.var_par = tk.IntVar(value=5)
        ttk.Spinbox(l1, from_=3, to=6, textvariable=self.var_par, width=4).pack(side="left", padx=6)
        ttk.Label(l1, text="   Sosa de départ :").pack(side="left")
        self.var_depart = tk.IntVar(value=1)
        ttk.Entry(l1, textvariable=self.var_depart, width=8).pack(side="left", padx=6)
        ttk.Label(l1, text="   Niveaux de triangles :").pack(side="left")
        self.var_niveaux = tk.IntVar(value=2)
        ttk.Spinbox(l1, from_=0, to=6, textvariable=self.var_niveaux, width=4).pack(side="left", padx=6)
        ttk.Label(l1, text="(0 = tout le GEDCOM)").pack(side="left")
        ttk.Label(l1, text="   Format :").pack(side="left")
        self.var_format = tk.StringVar(value="A4")
        ttk.Combobox(l1, textvariable=self.var_format, values=["A4", "A3"], width=4, state="readonly").pack(side="left", padx=6)
        l2 = ttk.Frame(bloc)
        l2.pack(fill="x", padx=6, pady=4)
        self.var_tous = tk.BooleanVar(value=False)
        ttk.Checkbutton(l2, text="Triangles vides pour les ancêtres inconnus (à compléter à la main)", variable=self.var_tous).pack(side="left")
        self.var_mariages = tk.BooleanVar(value=True)
        ttk.Checkbutton(l2, text="Dates de mariage", variable=self.var_mariages).pack(side="left", padx=14)
        self.var_implexes = tk.BooleanVar(value=True)
        ttk.Checkbutton(l2, text="Implexes", variable=self.var_implexes).pack(side="left")
        self.var_lieux = tk.BooleanVar(value=False)
        ttk.Checkbutton(l2, text="Communes (4 générations par triangle conseillées)", variable=self.var_lieux).pack(side="left", padx=14)
        l3 = ttk.Frame(bloc)
        l3.pack(fill="x", padx=6, pady=4)
        self.var_vierge = tk.BooleanVar(value=False)
        ttk.Checkbutton(l3, text="Livret vierge (cases vides)", variable=self.var_vierge).pack(side="left")
        self.var_sans_sosa = tk.BooleanVar(value=False)
        ttk.Checkbutton(l3, text="Sans numéros Sosa", variable=self.var_sans_sosa).pack(side="left", padx=14)
        self.var_couleur = tk.BooleanVar(value=True)
        ttk.Checkbutton(l3, text="Fonds colorés", variable=self.var_couleur).pack(side="left")
        l4 = ttk.Frame(bloc)
        l4.pack(fill="x", padx=6, pady=4)
        ttk.Label(l4, text="Fichier PDF :").pack(side="left")
        ttk.Entry(l4, textvariable=self.var_sortie).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(l4, text="...", width=3, command=self._choisir_sortie).pack(side="left")
        ttk.Checkbutton(l4, text="Ouvrir le PDF à la fin", variable=self.var_ouvrir).pack(side="left", padx=8)
        ttk.Label(bloc, text="Un livret vierge peut être produit sans fichier GEDCOM : cochez « Livret vierge » puis Générer.",
                  foreground="#444").pack(anchor="w", padx=6, pady=2)
        self.bouton_go.config(state="normal")

    def _sortie_par_defaut(self):
        base = os.path.dirname(self.var_ged.get()) or os.getcwd()
        if self.sosa1 and not self.var_vierge.get():
            nom = f"{self.sosa1.nom.upper()}_{self.sosa1.prenoms}".replace(" ", "_")
            nom = "".join(ch for ch in nom if ch.isalnum() or ch in "_-")
        else:
            nom = "livret"
        dep = f"_sosa{self.var_depart.get()}" if self.var_depart.get() != 1 else ""
        self.var_sortie.set(os.path.join(base, f"{nom}_triangles{dep}.pdf"))

    def _selectionner(self, _evt=None):
        super()._selectionner(_evt)
        self._sortie_par_defaut()

    def _generer(self):
        vierge = self.var_vierge.get()
        if not vierge and not (self.individus and self.sosa1):
            messagebox.showinfo("Personne", "Chargez un fichier GEDCOM et choisissez la personne de départ, ou cochez « Livret vierge ».")
            return
        if not self.var_sortie.get().strip():
            self._sortie_par_defaut()
        sortie = self.var_sortie.get().strip()
        argv = []
        if not vierge:
            argv += [self.var_ged.get(), "--sosa1", self.sosa1.id]
        argv += ["--par-triangle", str(self.var_par.get()), "--depart", str(self.var_depart.get()),
                 "--niveaux", str(self.var_niveaux.get()), "--format", self.var_format.get(), "-o", sortie]
        if self.var_tous.get():
            argv.append("--tous")
        if vierge:
            argv.append("--vierge")
        if self.var_sans_sosa.get():
            argv.append("--sans-sosa")
        if not self.var_couleur.get():
            argv.append("--sans-couleur")
        if not self.var_mariages.get():
            argv.append("--sans-mariages")
        if not self.var_implexes.get():
            argv.append("--sans-implexes")
        if self.var_lieux.get():
            argv.append("--lieux")
        self.bouton_go.config(state="disabled")
        self._journal_effacer()
        self._journal(f"Génération : {' '.join(argv)}\n")
        individus = self.individus

        def travail():
            tampon = io.StringIO()
            ok = False
            try:
                with contextlib.redirect_stdout(tampon):
                    arbre_triangle.main(argv, individus=individus)
                ok = True
            except SystemExit as exc:
                tampon.write(f"\nArrêt : {exc}\n")
            except Exception as exc:  # noqa
                import traceback
                tampon.write("\nErreur : " + "".join(traceback.format_exception(exc)))
            self.file_messages.put(("fin", (ok, tampon.getvalue(), sortie)))

        self.fil_travail = threading.Thread(target=travail, daemon=True)
        self.fil_travail.start()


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
                arbre_triangle.main(argv)
            except SystemExit as exc:
                print("Arrêt :", exc)
            except Exception:
                import traceback
                traceback.print_exc()
        return
    app = ApplicationTriangle()
    app.mainloop()


if __name__ == "__main__":
    main()
