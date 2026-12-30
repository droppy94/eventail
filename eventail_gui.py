#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
eventail_gui.py : interface graphique (Tkinter) pour eventail.py.

Choix du fichier GEDCOM, recherche de la personne de référence (Sosa 1), type d'arbre
(demi-éventail ou cercle complet), nombre de générations, puis génération du PDF vectoriel.
"""

import contextlib
import io
import os
import queue
import subprocess
import sys
import threading
import unicodedata

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import eventail


def _norm(s):
    s = unicodedata.normalize("NFD", s or "").lower()
    return "".join(ch for ch in s if not unicodedata.combining(ch))


class Application(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"Éventail généalogique  (eventail.py {eventail.VERSION})")
        self.minsize(780, 640)
        self.individus = None
        self.candidats = []
        self.file_messages = queue.Queue()
        self.fil_travail = None
        # Hors du dossier temporaire de PyInstaller : la boîte de dialogue Windows change le
        # répertoire courant du processus, et un répertoire courant dans _MEIxxxx empêcherait
        # sa suppression à la fermeture.
        self.dossier_initial = os.path.join(os.path.expanduser("~"), "Documents")
        if not os.path.isdir(self.dossier_initial):
            self.dossier_initial = os.path.expanduser("~")
        try:
            os.chdir(self.dossier_initial)
        except OSError:
            pass
        self.protocol("WM_DELETE_WINDOW", self._fermer)
        self._construire()
        self.after(150, self._vider_messages)

    def _fermer(self):
        """Fermeture ordonnée : on attend la fin d'une génération en cours, puis on quitte."""
        fil = self.fil_travail
        if fil is not None and fil.is_alive():
            fil.join(timeout=30)
        try:
            os.chdir(self.dossier_initial)
        except OSError:
            pass
        self.destroy()

    @staticmethod
    def ouvrir_pdf(chemin):
        """Ouvre le PDF dans le lecteur par défaut, par un processus détaché qui n'hérite de rien."""
        try:
            if sys.platform.startswith("win"):
                flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                subprocess.Popen(["cmd", "/c", "start", "", chemin], close_fds=True, creationflags=flags,
                                 cwd=os.path.dirname(chemin) or None,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", chemin], close_fds=True)
            else:
                subprocess.Popen(["xdg-open", chemin], close_fds=True)
        except Exception:
            pass

    # ------------------------------------------------------------------ interface
    def _construire(self):
        pad = {"padx": 8, "pady": 4}
        cadre = ttk.Frame(self)
        cadre.pack(fill="both", expand=True)

        # 1. fichier GEDCOM
        bloc1 = ttk.LabelFrame(cadre, text="1. Fichier GEDCOM")
        bloc1.pack(fill="x", **pad)
        self.var_ged = tk.StringVar()
        ttk.Entry(bloc1, textvariable=self.var_ged).pack(side="left", fill="x", expand=True, padx=6, pady=6)
        ttk.Button(bloc1, text="Parcourir...", command=self._choisir_ged).pack(side="left", padx=6)
        self.bouton_charger = ttk.Button(bloc1, text="Charger", command=self._charger)
        self.bouton_charger.pack(side="left", padx=6)
        self.lbl_base = ttk.Label(bloc1, text="aucune base chargée")
        self.lbl_base.pack(side="left", padx=6)

        # 2. personne de référence
        bloc2 = ttk.LabelFrame(cadre, text="2. Personne de référence (Sosa 1)")
        bloc2.pack(fill="both", expand=True, **pad)
        ligne = ttk.Frame(bloc2)
        ligne.pack(fill="x", padx=6, pady=4)
        ttk.Label(ligne, text="Rechercher (nom, prénom, identifiant) :").pack(side="left")
        self.var_recherche = tk.StringVar()
        ent = ttk.Entry(ligne, textvariable=self.var_recherche)
        ent.pack(side="left", fill="x", expand=True, padx=6)
        ent.bind("<KeyRelease>", lambda e: self._rechercher())
        colonnes = ("id", "nom", "naissance", "deces")
        self.table = ttk.Treeview(bloc2, columns=colonnes, show="headings", height=8)
        for c, t, w in (("id", "Identifiant", 90), ("nom", "Nom", 320), ("naissance", "Naissance", 120), ("deces", "Décès", 120)):
            self.table.heading(c, text=t)
            self.table.column(c, width=w, anchor="w")
        self.table.pack(fill="both", expand=True, padx=6, pady=4)
        self.table.bind("<<TreeviewSelect>>", self._selectionner)
        self.lbl_choix = ttk.Label(bloc2, text="Personne choisie : (aucune)", font=("TkDefaultFont", 10, "bold"))
        self.lbl_choix.pack(anchor="w", padx=6, pady=4)
        self.sosa1 = None

        # 3. options
        self.bloc3 = bloc3 = ttk.LabelFrame(cadre, text="3. Arbre")
        bloc3.pack(fill="x", **pad)
        l1 = ttk.Frame(bloc3)
        l1.pack(fill="x", padx=6, pady=4)
        ttk.Label(l1, text="Type :").pack(side="left")
        self.var_type = tk.StringVar(value="180")
        ttk.Radiobutton(l1, text="Demi-éventail (180°)", variable=self.var_type, value="180").pack(side="left", padx=6)
        ttk.Radiobutton(l1, text="Cercle complet (360°)", variable=self.var_type, value="360").pack(side="left", padx=6)
        ttk.Radiobutton(l1, text="Autre ouverture :", variable=self.var_type, value="autre").pack(side="left", padx=6)
        self.var_ouverture = tk.StringVar(value="240")
        ttk.Entry(l1, textvariable=self.var_ouverture, width=5).pack(side="left")
        ttk.Label(l1, text="°").pack(side="left")
        l2 = ttk.Frame(bloc3)
        l2.pack(fill="x", padx=6, pady=4)
        ttk.Label(l2, text="Générations :").pack(side="left")
        self.var_gen = tk.IntVar(value=20)
        ttk.Spinbox(l2, from_=1, to=60, textvariable=self.var_gen, width=5).pack(side="left", padx=6)
        ttk.Label(l2, text="   Texte minimal (pt) :").pack(side="left")
        self.var_pmin = tk.StringVar(value="1.0")
        ttk.Entry(l2, textvariable=self.var_pmin, width=6).pack(side="left", padx=6)
        ttk.Label(l2, text="   Page maximale (mm) :").pack(side="left")
        self.var_pmax = tk.StringVar(value="5000")
        ttk.Entry(l2, textvariable=self.var_pmax, width=7).pack(side="left", padx=6)
        l2b = ttk.Frame(bloc3)
        l2b.pack(fill="x", padx=6, pady=4)
        self.var_mariages = tk.BooleanVar(value=True)
        ttk.Checkbutton(l2b, text="Dates de mariage (x) dans la case du père", variable=self.var_mariages).pack(side="left")
        self.var_implexes = tk.BooleanVar(value=True)
        ttk.Checkbutton(l2b, text="Repérer les implexes (cases orangées, ×n, Sosa de référence)", variable=self.var_implexes).pack(side="left", padx=16)
        self.var_lieux = tk.BooleanVar(value=False)
        ttk.Checkbutton(l2b, text="Communes de naissance et de décès", variable=self.var_lieux).pack(side="left")
        l3 = ttk.Frame(bloc3)
        l3.pack(fill="x", padx=6, pady=4)
        ttk.Label(l3, text="Fichier PDF :").pack(side="left")
        self.var_sortie = tk.StringVar()
        ttk.Entry(l3, textvariable=self.var_sortie).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(l3, text="...", width=3, command=self._choisir_sortie).pack(side="left")
        self.var_ouvrir = tk.BooleanVar(value=True)
        ttk.Checkbutton(l3, text="Ouvrir le PDF à la fin", variable=self.var_ouvrir).pack(side="left", padx=8)

        # 4. génération
        self.bloc4 = bloc4 = ttk.Frame(cadre)
        bloc4.pack(fill="both", expand=True, **pad)
        self.bouton_go = ttk.Button(bloc4, text="Générer l'arbre", command=self._generer, state="disabled")
        self.bouton_go.pack(anchor="w", pady=4)
        self.journal = tk.Text(bloc4, height=10, wrap="word", state="disabled", font=("Consolas", 9))
        self.journal.pack(fill="both", expand=True)

    # ------------------------------------------------------------------ actions
    def _choisir_ged(self):
        ch = filedialog.askopenfilename(title="Choisir un fichier GEDCOM", initialdir=self.dossier_initial,
                                        filetypes=[("Fichiers GEDCOM", "*.ged"), ("Tous les fichiers", "*.*")])
        if ch:
            self.var_ged.set(ch)
            self._charger()

    def _charger(self):
        ch = self.var_ged.get().strip()
        if not os.path.isfile(ch):
            messagebox.showerror("Fichier introuvable", f"Le fichier\n{ch}\nn'existe pas.")
            return
        self.bouton_charger.config(state="disabled")
        self.lbl_base.config(text="lecture en cours...")
        self.individus = None
        self.sosa1 = None
        self.lbl_choix.config(text="Personne choisie : (aucune)")
        self.bouton_go.config(state="disabled")

        def travail():
            try:
                inds = eventail.charger_base(ch)
                self.file_messages.put(("base", inds))
            except Exception as exc:  # noqa
                self.file_messages.put(("erreur", f"Lecture impossible : {exc}"))

        self.fil_travail = threading.Thread(target=travail, daemon=True)
        self.fil_travail.start()

    def _rechercher(self):
        if not self.individus:
            return
        q = _norm(self.var_recherche.get())
        self.table.delete(*self.table.get_children())
        if len(q) < 2:
            return
        mots = q.split()
        trouves = []
        for ind in self.individus.values():
            chaine = _norm(ind.prenoms + " " + ind.nom + " " + ind.id)
            if all(m in chaine for m in mots):
                trouves.append(ind)
                if len(trouves) >= 300:
                    break
        trouves.sort(key=lambda i: (_norm(i.nom), _norm(i.prenoms)))
        self.candidats = trouves
        for ind in trouves:
            n = ind.naissance[0] if ind.naissance else ""
            d = ind.deces[0] if ind.deces else ""
            self.table.insert("", "end", iid=ind.id, values=(ind.id, f"{ind.prenoms} {ind.nom.upper()}", n, d))

    def _selectionner(self, _evt=None):
        sel = self.table.selection()
        if not sel:
            return
        ind = self.individus[sel[0]]
        self.sosa1 = ind
        self.lbl_choix.config(text=f"Personne choisie : {ind.prenoms} {ind.nom.upper()}  ({ind.id})")
        self.bouton_go.config(state="normal")
        if not self.var_sortie.get().strip():
            self._sortie_par_defaut()

    def _sortie_par_defaut(self):
        if not self.sosa1:
            return
        base = os.path.dirname(self.var_ged.get()) or os.getcwd()
        nom = f"{self.sosa1.nom.upper()}_{self.sosa1.prenoms}".replace(" ", "_")
        nom = "".join(ch for ch in nom if ch.isalnum() or ch in "_-")
        typ = "cercle" if self.var_type.get() == "360" else "eventail"
        self.var_sortie.set(os.path.join(base, f"{nom}_{typ}_{self.var_gen.get()}_generations.pdf"))

    def _choisir_sortie(self):
        ch = filedialog.asksaveasfilename(title="Enregistrer le PDF", defaultextension=".pdf",
                                          initialfile=os.path.basename(self.var_sortie.get()),
                                          filetypes=[("PDF", "*.pdf")])
        if ch:
            self.var_sortie.set(ch)

    def _generer(self):
        if not (self.individus and self.sosa1):
            return
        if self.var_type.get() == "autre":
            try:
                ouverture = float(self.var_ouverture.get().replace(",", "."))
            except ValueError:
                messagebox.showerror("Ouverture", "L'ouverture doit être un nombre de degrés.")
                return
        else:
            ouverture = float(self.var_type.get())
        if not self.var_sortie.get().strip():
            self._sortie_par_defaut()
        sortie = self.var_sortie.get().strip()
        argv = [self.var_ged.get(), "--sosa1", self.sosa1.id, "-g", str(self.var_gen.get()),
                "--ouverture", str(ouverture), "--police-min", self.var_pmin.get().replace(",", "."),
                "--page-max", self.var_pmax.get().replace(",", "."), "-o", sortie]
        if self.var_mariages.get():
            argv.append("--mariages")
        if self.var_implexes.get():
            argv.append("--implexes")
        if self.var_lieux.get():
            argv.append("--lieux")
        self.bouton_go.config(state="disabled")
        self._journal_effacer()
        self._journal(f"Génération : {' '.join(argv)}\n")

        def travail():
            tampon = io.StringIO()
            ok = False
            try:
                with contextlib.redirect_stdout(tampon):
                    eventail.main(argv, individus=self.individus)
                ok = True
            except SystemExit as exc:
                tampon.write(f"\nArrêt : {exc}\n")
            except Exception as exc:  # noqa
                import traceback
                tampon.write("\nErreur : " + "".join(traceback.format_exception(exc)))
            self.file_messages.put(("fin", (ok, tampon.getvalue(), sortie)))

        self.fil_travail = threading.Thread(target=travail, daemon=True)
        self.fil_travail.start()

    # ------------------------------------------------------------------ messages du fil de travail
    def _vider_messages(self):
        try:
            while True:
                genre, contenu = self.file_messages.get_nowait()
                if genre == "base":
                    self.individus = contenu
                    self.lbl_base.config(text=f"{len(contenu)} individus")
                    self.bouton_charger.config(state="normal")
                    self._rechercher()
                elif genre == "erreur":
                    self.bouton_charger.config(state="normal")
                    self.lbl_base.config(text="erreur")
                    messagebox.showerror("Erreur", contenu)
                elif genre == "fin":
                    ok, texte, sortie = contenu
                    self._journal(texte)
                    self.bouton_go.config(state="normal")
                    if ok and self.var_ouvrir.get() and os.path.isfile(sortie):
                        self.ouvrir_pdf(sortie)
        except queue.Empty:
            pass
        self.after(150, self._vider_messages)

    def _journal(self, texte):
        self.journal.config(state="normal")
        self.journal.insert("end", texte)
        self.journal.see("end")
        self.journal.config(state="disabled")

    def _journal_effacer(self):
        self.journal.config(state="normal")
        self.journal.delete("1.0", "end")
        self.journal.config(state="disabled")


def main():
    if len(sys.argv) > 1:
        # mode ligne de commande (ex. Eventail.exe base.ged --sosa1 @I61@ -g 20 -o arbre.pdf) ;
        # l'exécutable est sans console : le compte rendu va dans eventail_journal.txt à côté du PDF
        argv = sys.argv[1:]
        sortie = None
        for i, a in enumerate(argv):
            if a in ("-o", "--sortie") and i + 1 < len(argv):
                sortie = argv[i + 1]
        journal = os.path.join(os.path.dirname(os.path.abspath(sortie)) if sortie else os.getcwd(), "eventail_journal.txt")
        with open(journal, "w", encoding="utf-8") as f, contextlib.redirect_stdout(f), contextlib.redirect_stderr(f):
            try:
                eventail.main(argv)
            except SystemExit as exc:
                print("Arrêt :", exc)
            except Exception:
                import traceback
                traceback.print_exc()
        return
    app = Application()
    app.mainloop()


if __name__ == "__main__":
    main()
