# CWF · Chat with Fundamentals

Un assistant local pour préparer une séance de swing trading discrétionnaire. Consultez la participation du marché, ouvrez le graphique d’un candidat et vérifiez si ses comptes confortent votre scénario. Vous choisissez les niveaux, le risque et la décision finale. CWF ne possède aucune connexion à un courtier.

Cette version française contient le moteur Rust, le serveur local et son interface intégrée. Elle utilise EODHD APIs pour les données financières et Ollama pour les questions en langage naturel. Le briefing et les calculs fonctionnent sans modèle.

## Premier essai

Construisez le programme avec une version stable de Rust prenant en charge l’édition 2024 et un compilateur C pour SQLite intégré.

```sh
cargo build --release --locked
./target/release/chat-with-fundamentals
```

Le navigateur s’ouvre sur une adresse privée de `127.0.0.1`. Gardez le terminal ouvert. Utilisez `--no-browser` pour ouvrir le lien vous-même ou `--port 0` pour sélectionner un port libre. Arrêtez le programme avec Ctrl+C.

1. Dans **Données**, choisissez **Exemple public AAPL.US**. Confirmez le chargement des cours et des comptes avec le [jeton de démonstration EODHD](https://eodhd.com/financial-apis/quick-start-with-our-financial-data-apis). Une connexion Internet est nécessaire. Aucune clé personnelle n’est utilisée.
2. Survolez les chandeliers et comparez la dernière clôture, le volume relatif et les moyennes à 20 et 50 séances. Vérifiez la date de la dernière observation.
3. Passez des comptes annuels aux comptes trimestriels. Avec un modèle local installé, demandez « Les flux de trésorerie confirment-ils le résultat net ? ». Ouvrez **Sources chiffrées** pour contrôler les périodes et les données de départ.
4. Cliquez sur **Créer un scénario**. Renseignez un déclencheur, une invalidation, un objectif, une perte théorique acceptable et une exposition maximale. Inscrivez ce qui vous ferait changer d’avis.

Les données de marché et les conversations ne sont pas incluses dans le dépôt. Au démarrage, seule la détection des modèles locaux et la lecture éventuelle des archives configurées sont automatiques.

## Deux briefings, une décision humaine

Les heures indiquées sont celles de **Paris** toute l’année. À chaque créneau, CWF lit les deux marchés. Le tableau correspondant au créneau est prioritaire.

| Créneau | Marché principal | Référence |
| --- | --- | --- |
| 09 h 30 | Euronext Paris | CAC.PA |
| 15 h 30 | États-Unis | SPY.US |

Pendant les semaines de décalage entre les changements d’heure américains et européens, 15 h 30 à Paris correspond à 10 h 30 à New York. CWF conserve l’horaire parisien. Les [jours de fermeture de Paris](https://www.euronext.com/en/trading/trading-hours-holidays) et [du NYSE](https://www.nyse.com/trade/hours-calendars) sont renseignés pour 2026 et 2027. Le calendrier des décisions de la [Fed](https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm) et de la [BCE](https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html) est un instantané à vérifier, limité à septembre 2027.

**L’heure est celle de préparation du rapport.** Les prix du briefing proviennent de la dernière clôture disponible avant la séance. Un rapport horodaté 09 h 30 ne décrit pas les trente premières minutes de Paris. Chaque tableau montre la date des cours, la couverture et les avertissements. Le week-end, l’application permet de revoir les derniers chiffres. Elle ne produit aucun nouveau bulletin pour un marché fermé.

### Comment lire la sélection

- Chaque marché affiche jusqu’à cinq longs et cinq shorts indépendants. Les noms manquants restent manquants. Le filtre retient des séries propres et liquides et écarte les opérations sur titre identifiées dans la fenêtre. La référence est exclue.
- Le classement utilise le rendement sur 21 séances. Les baisses sur cinq séances sont prioritaires pour les shorts. Un rebond bloque le test papier du panier short. Les règles limitent chaque secteur connu à deux titres par sens.
- La clôture doit atteindre 5 unités de cotation. Sur 20 séances, les médianes minimales sont 50 000 titres et 5 millions échangés. La dernière séance doit représenter au moins 1 million. Les seuils restent des hypothèses de recherche.
- Si une sélection SLMar Quant datée de la même clôture est configurée, CWF reprend son ordre et revérifie les candidats avec les cours de la base. Sinon, CWF classe les membres de l’univers mensuel directement. Cette seconde voie ignore les contraintes propres au portefeuille SLMar Quant, notamment les positions existantes et les pondérations cibles. La provenance est affichée.
- Le **sentiment technique** combine quatre votes de même poids. Chaque vote apporte +25, 0 ou −25 selon le signe de la variation de la référence sur une et cinq séances, la majorité des titres en hausse et la majorité au-dessus de leur moyenne à vingt séances. Un score d’au moins +50 est haussier. À −50 ou moins, il est baissier. Entre les deux, la lecture est partagée. Avec moins de 90 % de séries complètes ou sans référence, le score est indisponible. La barre représente la proportion de hausses.
- Vérifiez séparément les résultats à venir, les dépêches, les opérations sur titres, le spread, le coût et la disponibilité de l’emprunt. Aucune validation automatique de ces conditions. Un classement ne donne pas une probabilité de réussite.

### Sources locales pour les briefings

La vue automatique nécessite deux bases de cours SQLite compatibles avec le schéma du lecteur de [marché](src/brief.rs). Le programme les ouvre en lecture seule. La collecte et l’actualisation de ces bases restent indépendantes de CWF. Configurez `~/.local/share/cwf/markets.json` en dehors du dépôt. Les chemins ci-dessous sont fictifs.

```json
{
  "fr": "~/market-data/fr/lake.sqlite",
  "us": "~/market-data/us/lake.sqlite"
}
```

Le champ facultatif `boards` désigne le dossier absolu des sélections préexistantes, avec `evaluation.json` et un sous-dossier daté. Seuls les symboles de la sélection du jour sont repris. Pour un autre emplacement, utilisez `CWF_HOME` pour le dossier de travail ou `CWF_MARKETS` pour le fichier de configuration.

Le programme vérifie les horaires toutes les 15 secondes lorsqu’il tourne. Une tâche Linux facultative [cwf-brief.timer](desktop/cwf-brief.timer) appelle [cwf-brief.service](desktop/cwf-brief.service) même si le navigateur est fermé. Le service attend l’exécutable `~/.local/bin/cwf` et la configuration standard. Il ne dispose que de sockets Unix et ne télécharge rien. La notification de bureau dépend de `notify-send` et de votre session graphique.

```sh
install -d ~/.local/bin ~/.config/systemd/user
install -m 755 target/release/chat-with-fundamentals ~/.local/bin/cwf
install -m 644 desktop/cwf-brief.* ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now cwf-brief.timer
systemctl --user list-timers cwf-brief.timer
```

Pour désactiver la tâche, utilisez `systemctl --user disable --now cwf-brief.timer`. L’ordinateur et le gestionnaire de services utilisateur doivent être actifs. Les séances manquées ne sont pas reconstruites après coup. Le premier bulletin enregistré dans les cinq minutes du créneau est conservé dans `~/.local/share/cwf/briefs`. Les vingt derniers sont disponibles dans le menu du briefing. Ces fichiers privés contiennent des prix et des symboles.

## Créer son propre screener

Le screener personnel fonctionne aussi sans les deux bases locales. Dans **Données**, saisissez vos symboles ou sélectionnez des composantes d’un ETF ou un secteur américain. Utilisez des codes comme `AAPL.US` et `MC.PA`. Ajoutez la référence du marché pour contrôler sa tendance. Le filtre par secteur s’applique quand la classification est disponible. Les séries de cours seules ne fournissent pas toujours cette information.

| Requête EODHD APIs | Coût estimé en unités |
| --- | --- |
| Historique quotidien | 1 par titre |
| Comptes et valorisation | 10 par titre |
| Composition d’un ETF | 10 par recherche |
| Secteur américain | 5 par recherche |

Vérifiez les [limites officielles](https://eodhd.com/financial-apis/api-limits) et les droits de votre abonnement. Commencez par les cours, puis ajoutez les comptes des titres que vous souhaitez examiner. Chaque lot demande confirmation. Une interruption conserve les réponses déjà reçues. La clé doit être saisie à nouveau.

**Publicité · [Comparer les offres EODHD APIs](https://eodhd.com/pricing?via=slmar)**

Lien affilié. Je peux recevoir une commission sur un abonnement éligible. Vous pouvez également utiliser un compte existant.

Le screener personnel classe les titres par valeur médiane échangée sur 63 observations positives avant le mois étudié. Il exige 100 observations dans les 126 séances précédentes. La liste active d’un ETF peut introduire un biais de survivance dans un test passé. Les paramètres du screener ne changent pas le briefing automatique.

## Interroger les comptes avec Ollama

Lancez Ollama localement sur `127.0.0.1:11434` avec un modèle déjà installé. Le test de référence utilise `qwen3:8b`. Dans **Réglages**, vérifiez le modèle détecté. CWF exclut les modèles déclarés distants et vérifie la présence des poids locaux. Pour désactiver également les fonctions cloud dans Ollama, consultez la [configuration officielle du mode local](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features).

Le contexte contient au maximum trois sociétés, trois périodes par société, les ratios actuels, les indicateurs techniques disponibles, la question et les deux derniers échanges. Le modèle sélectionne les champs à citer. Rust vérifie leur présence et restitue les montants, dates et unités à partir de la fiche. Le commentaire du modèle peut rester inexact ou omettre une limite importante. Aucune exécution de code produit par le modèle.

Les comptes proviennent des [états financiers EODHD APIs](https://eodhd.com/financial-apis/stock-etfs-fundamental-data-feeds). Les trois tableaux sont rapprochés par date de clôture. Les taux annuels comparent deux périodes distantes de 350 à 380 jours, avec une base positive. Les dates de publication connues sont distinguées des dates de clôture. Une donnée absente reste indisponible. Le score F est une approximation sur neuf critères, calculée uniquement si les données nécessaires sont présentes. L’absence d’émission est approchée par la variation des actions en circulation. Les ratios actuels ne sont jamais présentés comme une valorisation historique.

## Risque, confidentialité et tests

La taille théorique est la plus petite des deux quantités entières permises par le budget de risque et l’exposition maximale. La distance entre l’entrée et l’invalidation détermine le risque par titre. Le mouvement visé divisé par cette distance donne le multiple R. [Un stop ne garantit pas le prix d’exécution](https://www.investor.gov/introduction-investing/general-resources/news-alerts/alerts-bulletins/investor-bulletins-15).

Les paniers sont des expériences indépendantes. Les tests comparent les clôtures brutes à l’horizon fixé. Ils excluent les coûts, l’emprunt, les dividendes, le glissement, la fiscalité et les effets de change. Les résultats restent hypothétiques. La fenêtre de prix importée est limitée. Une séance manquante ou une révision peut interrompre le calcul.

- **Par défaut**, cours importés, scénarios et notes restent en mémoire. Activez leur conservation dans **Réglages** pour les retrouver dans le même profil et sur le même port. La base du navigateur ne chiffre pas ces données.
- **Ne partagez pas** l’adresse de session, les clés, les traces réseau, les notes ou les bulletins privés. La clé passe par le serveur local puis par HTTPS vers EODHD. Le programme ne l’enregistre pas. Les conversations restent dans l’onglet.
- **Tests hors ligne** avec `cargo test --locked`. Les données de test sont fictives. Les scénarios couvrent le calendrier, les deux horaires, les garde-fous du screener, les unités, les profils d’entreprise, la confidentialité et les simulations.

La [v2 historique](legacy/v2/README.md) reste disponible à titre de référence. Elle ne fait pas partie du programme exécuté. La v3 se concentre sur la préparation de séance et le suivi discrétionnaire. Elle ne reprend pas l’exécution libre de Python, les modèles hébergés, l’entraînement ML ou le stockage intrajournalier de la v2.

[Licence Apache 2.0](LICENSE.md)
