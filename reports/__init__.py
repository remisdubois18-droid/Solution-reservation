"""Module « rapports » : statistiques, générateur de rapports et export des données (EF-19, EF-22).

Pour retrouver son chemin :

- urls.py            adresses (/gestion/rapports/…) ;
- views.py           pages de rapports standard et leur export CSV ;
- views_builder.py   générateur de rapports et rapports enregistrés ;
- views_export.py    export complet des données (administrateur) ;
- access.py          contrôle des droits (core.permissions) et limitation de débit ;
- forms.py           formulaires (période, générateur, enregistrement, export) ;
- standard.py        les rapports standard : une fonction par rapport + la liste STANDARD_REPORTS ;
- builder.py         configuration JSON d'un rapport composé : validation stricte puis exécution ;
- dimensions.py      LISTE BLANCHE des regroupements (jamais de nom de champ venu de l'utilisateur) ;
- queries.py         requêtes d'agrégation (tout est calculé par la base de données) ;
- periods.py         périodes prédéfinies (30 jours, mois, année civile, année scolaire) ;
- tables.py          structure d'un tableau, partagée par la page et l'export ;
- csvutil.py         règles communes des fichiers CSV (BOM, point-virgule, protection des formules) ;
- fulldump.py        export complet JSON / CSV (format décrit dans EXPORT.md) ;
- management/commands/export_data.py   la même fonction en ligne de commande.

Règles qui valent pour tout le module : aucun rapport ne contient de coordonnée ni de nom d'élève ;
les chiffres sont toujours limités aux professeurs que l'agent connecté peut voir ; les dates sont
rattachées au jour de Paris ; un « rendez-vous compté » est un rendez-vous non annulé.
"""
