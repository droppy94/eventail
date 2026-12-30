# Eventail

Eventail dessine un arbre d'ascendance en éventail à partir d'un fichier GEDCOM et l'enregistre en PDF vectoriel. On choisit la personne de départ, la forme (demi-cercle ou cercle complet) et le nombre de générations, et on obtient une seule page que l'on peut agrandir à volonté dans n'importe quel lecteur PDF : les cases de la vingtième génération se lisent aussi nettement que celles de la première, il suffit de zoomer.

J'ai écrit ce programme pour remplacer la fonction éventail de GenoPresse 2, qui n'est plus vendu ni maintenu. Il ne reprend rien de ce logiciel, ni code ni fichiers, seulement l'idée.

Téléchargement de la dernière version pour Windows : https://github.com/droppy94/eventail/releases/latest

## Ce qui le distingue

Un éventail classique donne à chaque ancêtre un secteur d'angle fixe. À la vingtième génération cela fait 524 288 cases sur la couronne extérieure, ce qui est impossible à imprimer et illisible à l'écran. Eventail ne réserve de place qu'aux ancêtres réellement présents dans le fichier, et donne à chaque branche un angle proportionnel à ce qu'elle contient. Une lignée bien documentée s'élargit, une lignée qui s'arrête tôt reste étroite, et aucune case ne descend sous une taille de texte minimale (1 point par défaut). Le père est à gauche, la mère à droite.

Le texte s'adapte à la case : nom et dates complètes quand il y a de la place, puis nom et années, puis prénom usuel et années, puis nom seul dans les cases les plus étroites.

Deux options, actives par défaut dans la fenêtre : la date de mariage du couple est inscrite dans la case du père (x 27/01/1944), et les implexes, ces ancêtres qui apparaissent plusieurs fois dans l'arbre parce que deux lignées se rejoignent, sont colorés en orangé avec le nombre de positions qu'ils occupent et, hors de leur position de référence, le plus petit de leurs numéros Sosa (×3, Sosa 1234). Une troisième option ajoute les communes de naissance, de mariage et de décès, en demi-corps sous chaque date. En ligne de commande : --mariages, --implexes, --lieux.

## EventailGeo : la même roue, colorée par les lieux

EventailGeo.exe est un second programme, construit sur le même moteur, qui colore les cases d'après les lieux de vie des ancêtres au lieu de la génération. Le lieu retenu est la naissance, sinon le baptême, le mariage, le décès ou l'inhumation. Trois lectures :

- Déplacement : chaque case prend la couleur de la distance entre le lieu de l'ancêtre et celui de son enfant. Les lignées sédentaires restent jaune pâle, les migrants ressortent en vert puis en violet. C'est le mode par défaut.
- Berceau : distance au lieu de naissance de la personne de départ, ou à un lieu que l'on indique. On voit d'où viennent les branches.
- Terroirs : une couleur par département ou par pays, avec la légende des plus fréquents.

L'échelle des distances est logarithmique et se cale d'elle-même sur l'arbre (son maximum est arrondi au dessus du 98e centile des distances, pour qu'un croisé ou un émigré ne l'écrase pas). Les lieux non reconnus sont en gris et les plus fréquents sont listés dans le journal, ce qui est aussi un bon moyen de repérer les lieux mal saisis dans sa base.

Le géocodage se fait hors ligne, avec deux référentiels embarqués : les communes françaises (Etalab, avec les anciens codes INSEE et les communes déléguées, centroïdes calculés sur les contours) et les villes de plus de 1 000 habitants des pays voisins et d'émigration (GeoNames). Sur une base de 52 000 individus aux lieux saisis au format Geneanet (Commune, code INSEE ou postal, département, région, pays), 95,8 % des lieux sont placés exactement, 3,6 % de façon approchée (commune voisine, centre du code postal ou du département, province étrangère) et 0,6 % restent inconnus.

En ligne de commande, mêmes arguments qu'eventail.py plus --mode berceau|deplacement|terroir, --reference "Commune, département" et --dmax (borne de l'échelle en km) :

    python eventail_geo.py base.ged --sosa1 @I8770@ -g 20 --mode deplacement --mariages --implexes -o arbre_geo.pdf

## ArbreTriangle : le livret pliable à imprimer

ArbreTriangle.exe est un troisième programme, pour ceux qui veulent emporter leur ascendance en déplacement. Il produit un PDF prêt à imprimer : chaque page A4 (ou A3) porte un carré à découper le long de la diagonale, soit deux triangles rectangles. Dans un triangle, la personne de départ est à la pointe et ses ancêtres montent par bandes vers l'hypoténuse, 5 générations par triangle (réglable de 3 à 6), père à gauche, mère à droite. Chaque triangle se plie sur sa hauteur ; les triangles pliés, classés par numéro, se collent dos à dos et forment un livret en accordéon. Les ancêtres de la dernière bande renvoient chacun au triangle qui les prolonge (« → n° 7 »), et la première page du PDF donne la notice d'assemblage avec l'index des triangles.

Quelques réglages qui le distinguent d'un simple gabarit : les cases sont remplies depuis le GEDCOM (nom, dates, mariage dans la case de l'homme, implexes en orangé) ; le livret peut commencer à n'importe quel numéro Sosa, ce qui permet d'en faire un par branche ; les triangles dont l'ancêtre de départ est inconnu sont omis par défaut, ou imprimés vides pour être complétés à la main (option) ; on peut aussi imprimer un livret entièrement vierge, avec ou sans numéros Sosa, et en noir et blanc. Les marges sont réduites à 6 mm. Le nombre de pages n'est pas fixé : avec un niveau de triangles on a un seul triangle, avec deux (réglage par défaut) le triangle de départ et ses 16 suites, soit 9 pages au plus, et avec le niveau 0 le livret couvre tout ce que le GEDCOM contient, en omettant les triangles qui ne contiendraient que leur case de départ ; on peut aussi faire un livret par branche en partant d'un Sosa donné. Les implexes portent leur Sosa de référence (le plus petit), dont le triangle contient l'ascendance complète, et un triangle dont le départ est un implexe déjà traité, ou dont toutes les cases connues sont des implexes déjà décrits ailleurs, n'est pas réimprimé : le renvoi de sa case de départ indique le triangle et le Sosa où le trouver (« → n° 26 (Sosa 282) »). Sur une base réelle, cela divise par deux le nombre de pages d'un livret complet. Une option ajoute les communes de naissance, de mariage et de décès, en demi-corps sous chaque date ; elle convient surtout aux livrets à 4 générations par triangle. Les parents d'un implexe hors de sa position de référence sont imprimés en gris hachuré, sans texte, puisque leur ascendance figure déjà à la position de référence, vers laquelle la case de l'implexe renvoie avec le numéro de triangle et la page du PDF. Les traits de découpe sont gras et pointillés, et l'index donne les pages du PDF.

    python arbre_triangle.py base.ged --sosa1 @I61@ -o livret.pdf
    python arbre_triangle.py base.ged --sosa1 @I61@ --depart 20 --par-triangle 4 --tous -o livret_sosa20.pdf
    python arbre_triangle.py --vierge --sans-sosa --sans-couleur -o livret_vierge.pdf

## Tailles d'arbre conseillées

Le programme accepte n'importe quel nombre de générations, mais la page grandit avec le nombre d'ancêtres connus. Quelques repères mesurés sur une base de 52 000 individus :

| Usage | Générations | Page obtenue | Remarque |
|---|---|---|---|
| Impression A3 ou A2 | 6 à 8 | 20 à 60 cm | tout se lit à l'oeil nu |
| Impression A1 ou A0 (traceur) | 9 à 12 | 60 cm à 1,2 m | couronnes extérieures à lire de près |
| Consultation à l'écran | 13 à 20 et plus | 1 à 3 m (page virtuelle) | lecture au zoom, 800 % pour les dernières couronnes |

Pour la même base, 20 générations d'une personne née en 1971 (6 587 positions, 5 660 ancêtres distincts) tiennent sur 187 x 97 cm, et 20 générations d'une personne née en 1976 (2 497 positions) sur 96 x 52 cm. Le cercle complet sur 12 générations fait entre 35 et 65 cm de côté. Si l'on veut imprimer des générations profondes, on augmente la taille de texte minimale (option police-min, par exemple 2,5 points) et la page s'agrandit d'autant.

Au delà de 25 générations on entre dans les lignages médiévaux où les implexes sont nombreux : le programme les dessine tous, chaque position Sosa étant une case, ce qui gonfle la page sans ajouter d'ancêtres distincts.

## Plateformes

Eventail.exe fonctionne sous Windows 10 et 11, 64 bits, sans installation et sans Python. Windows signale au premier lancement que l'éditeur est inconnu, l'exécutable n'étant pas signé : Informations complémentaires, puis Exécuter quand même. L'empreinte SHA-256 est fournie avec chaque version.

Le programme lui-même est un script Python (eventail.py pour le moteur, eventail_gui.py pour la fenêtre ; eventail_geo.py, geoloc.py et eventail_geo_gui.py pour la version géographique, avec le dossier data ; arbre_triangle.py et arbre_triangle_gui.py pour le livret). Il tourne aussi sous Linux et macOS avec Python 3.9 ou plus récent et la bibliothèque reportlab ; la fenêtre demande en plus Tkinter, fourni avec Python sur la plupart des systèmes. En ligne de commande :

    python eventail.py base.ged --liste "dupont"
    python eventail.py base.ged --sosa1 @I8770@ -g 20 --mariages --implexes -o arbre.pdf
    python eventail.py base.ged --sosa1 @I8770@ -g 12 --ouverture 360 -o cercle.pdf

L'exécutable Windows accepte les mêmes arguments.

Fichiers GEDCOM acceptés : UTF-8, ANSI et ANSEL, tels que les produisent GeneWeb et Geneanet, Heredis, Généatique, Gramps et la plupart des logiciels de généalogie. Les dates partielles, approximatives et républicaines sont prises en charge.

## Licence

Licence MIT. Le programme est libre : chacun peut l'utiliser, le copier, le modifier et le redistribuer, y compris dans un cadre commercial, à la seule condition de conserver la mention de l'auteur. Il est fourni sans garantie.

T.OLIVIER droppy94, 2026
