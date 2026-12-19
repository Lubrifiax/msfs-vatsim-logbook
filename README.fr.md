# ✈ Carnet de vol

*[English version](README.md)*

Journal de bord auto-hébergé pour simulation de vol. Il rassemble :

- tes **plans de vol SimBrief / Navigraph** (archivés automatiquement + import de fichiers OFP),
- ton **historique VATSIM** (sessions pilote et plans de vol déposés),
- tes **trajectoires réelles** enregistrées en direct quand tu voles sur VATSIM,

- la **position de ton avion dans Flight Simulator** (MSFS 2020/2024) grâce à un petit pont à lancer sur le PC du simulateur,

et en tire une **carte du monde** de tous tes vols, un **journal** filtrable, des **statistiques**, des **badges** et un **générateur de vols**.

## Installation (n'importe quel serveur avec Docker : Raspberry Pi, NAS, PC…)

```bash
git clone https://github.com/Lubrifiax/msfs-vatsim-logbook.git
cd msfs-vatsim-logbook
docker compose up -d --build
```

Sans git, tu peux aussi télécharger le zip depuis GitHub (bouton vert **Code › Download ZIP**) et le décompresser sur le serveur.

Ouvre ensuite `http://<ip-du-serveur>:8080`. Si le port 8080 est déjà pris, change le port de gauche dans `docker-compose.yml` (par ex. `"8090:8080"`).

Au premier démarrage, l'app télécharge les données OurAirports (aéroports, pistes, balises : ~25 Mo, mises à jour tous les 90 jours).

## Configuration

Dans **Réglages** :

| Champ | Où le trouver |
|---|---|
| Alias Navigraph | Ta page de profil Navigraph (c'est aussi ton nom d'utilisateur SimBrief) |
| Pilot ID SimBrief | SimBrief → Account Settings (facultatif, prioritaire sur l'alias) |
| CID VATSIM | Ton numéro de membre VATSIM |
| Clé d'API VATSIM | Facultative : uniquement si VATSIM refuse l'accès à l'historique |

Enregistre : une première synchronisation se lance tout de suite.

## Comment les données sont récupérées

**SimBrief.** L'API publique de SimBrief ne donne que **le dernier plan de vol** généré. L'app la consulte toutes les 10 minutes et archive chaque nouveau plan : ton historique se construit donc à partir du jour de l'installation. Pour les vols plus anciens, glisse tes fichiers OFP (`.xml`, `.json` ou un `.zip` qui en contient) dans **Réglages → Importer**.

**VATSIM.** L'historique des connexions pilote et les plans de vol déposés sont récupérés toutes les heures depuis l'API membres de VATSIM. Les connexions de contrôleur et celles de moins de 5 minutes (réglable) sont ignorées.

**Suivi en direct.** Toutes les minutes, l'app vérifie si tu es connecté en tant que pilote. Si oui, elle enregistre ta position toutes les 30 secondes (altitude, vitesse, cap) : c'est ce qui donne la trajectoire réelle sur la carte et le profil d'altitude. Le conteneur doit donc tourner pendant que tu voles.

**Rapprochement.** Une session VATSIM est associée automatiquement au plan SimBrief ayant les mêmes départ et arrivée, généré dans les 36 h qui précèdent. Un plan SimBrief jamais volé sur VATSIM apparaît comme « Planifié » (non compté). Dans la fiche du vol, tu peux le passer en « Volé hors ligne » pour qu'il compte dans les stats, le masquer, ou ajouter des notes.

## Planifier un vol propre

**Avions.** Tape le nom ou le code de l'avion pour le trouver parmi les 125 avions de MSFS 2024 et quelques add-ons courants (Fenix, PMDG, iniBuilds, FlyByWire…). Chaque avion a un profil de planification : vitesse et altitude de croisière, plafond, autonomie, longueur de piste, piste en dur ou non, hydravion, hélicoptère, vol local. Ces valeurs sont des moyennes : le manuel de l'avion fait foi.

**Données réelles utilisées.**
- Aéroports, **pistes** (longueur, revêtement) et **balises VOR/NDB** : OurAirports (domaine public), téléchargés sur le serveur.
- **Relief** : modèle Copernicus DEM à 90 m, interrogé via l'API Elevation d'Open-Meteo (gratuite, attribution Copernicus / Open-Meteo) et mis en cache sur le serveur.
- **Airways, SID et STAR** : données AIRAC de Navigraph, via SimBrief (voir plus bas).

**Météo réelle.** MSFS construit sa météo « live » à partir des METAR près des aéroports et d'un modèle de prévision. Le carnet utilise :
- les **METAR et TAF** officiels (aviationweather.gov, NOAA, sans clé) au départ et à l'arrivée ; à l'arrivée, le TAF à l'heure d'arrivée estimée si le vol dure plus de 45 min ;
- le **vent prévu à l'altitude de croisière** (Open-Meteo), pour corriger la durée ;
- **en vol**, la météo réellement appliquée par le simulateur (vent, température, pression, visibilité), envoyée par le pont.

**Piste et approche conseillées.** Selon le vent, le carnet classe les pistes (vent de face, de travers et rafales, limites selon l'avion) et conseille la meilleure au départ et à l'arrivée ; selon le plafond et la visibilité, il conseille l'approche (à vue, aux instruments, ILS obligatoire, sous les minimums) ou le circuit en VFR. Tu peux choisir une autre piste : le lien SimBrief est mis à jour (`origrwy`, `destrwy`) pour que SimBrief choisisse la SID et la STAR correspondantes. La météo se met à jour toutes les 10 minutes (ou avec le bouton « Actualiser ») et le carnet signale tout changement de piste ou de conditions. Pendant un vol MSFS, la carte affiche un encadré « Vol en cours » avec la météo du simulateur et celle de la destination.

**VFR ou IFR.** En VFR, la route conseillée est la directe (avec une alternative par balises radio). En IFR, le carnet propose plusieurs routes : par balises VOR au plus court, une ou deux variantes de part et d'autre, et la directe RNAV. Il conseille la plus adaptée (alertes, distance, relief) et tu choisis celle que tu veux. Pour la route officielle avec airways, SID et STAR, utilise le bouton SimBrief.

**Ce que fait l'analyse d'une route** (« Analyser la route » ou « trajet précis ») :
- échantillonne le relief le long de la route et à ±5 NM de chaque côté ;
- calcule l'**altitude de sécurité** (point le plus haut + 1 000 ft, ou + 2 000 ft en relief montagneux) ;
- propose une **altitude de croisière** compatible avec la distance, le plafond de l'avion et la **règle semi-circulaire** (IFR : niveaux impairs vers l'est, pairs vers l'ouest ; VFR : idem + 500 ft) ;
- trace un **profil vertical** (montée, croisière, descente) et signale les endroits où il passe trop près du relief ;
- vérifie la **longueur des pistes** au départ et à l'arrivée, et l'**autonomie** ;
- exporte la route choisie dans le `.pln` (balises comprises), avec les fréquences dans le tableau.

Le générateur d'idées n'utilise que des aéroports dont les pistes conviennent à l'avion (et des plans d'eau pour les hydravions, des héliports pour les hélicoptères).

**SID, STAR, approches et airways de MSFS 2024.** Le pont les récupère sur ton PC et les envoie au serveur, aéroport par aéroport, quand tu planifies un vol :
- avec **Little Navmap** installé (base MSFS 2024 chargée) : lecture de sa base `little_navmap_msfs24.sqlite`, jeu fermé ou non, plus tout le réseau d'airways (envoyé une fois, puis à chaque rechargement de la base) ;
- sans Little Navmap : interrogation directe de MSFS 2024 par SimConnect quand le jeu est lancé (procédures seulement, pas d'airways ; fonction expérimentale).

**Plans de roulage.** Pour chaque aéroport, un plan réaliste tiré d'OpenStreetMap (pistes, taxiways nommés, aires de stationnement, postes, points d'arrêt), avec ton avion en direct sur le tarmac et le chemin de roulage vers la piste ou ton poste. Boutons « 🛞 Plan de roulage » dans Planifier, la fiche radio et la carte ; dans « En vol », le plan s'affiche tout seul au sol. Avec Little Navmap, le pont envoie le plan exact de la scène MSFS (taxiways, points d'arrêt, postes et portes, y compris pour les scènes ajoutées) : c'est le plan affiché par défaut, OpenStreetMap reste à un clic. Sans Little Navmap, le serveur doit pouvoir joindre l'API Overpass (overpass-api.de) ; chaque plan est gardé 30 jours.

**Espaces aériens (classes A à G).** Avec Little Navmap, le pont envoie aussi les contours des espaces aériens (classes A à G, zones de tour, zones réglementées, interdites et dangereuses), une fois puis à chaque rechargement de la base. Le carnet les dessine sur les cartes (case « Espaces »), liste ceux que la route traverse avec l'altitude prévue et le réglage radio à prévoir, et indique en vol la classe de l'espace où tu te trouves et celle qui arrive droit devant. Sur VATSIM, ces règles s'appliquent quand un contrôleur couvre l'espace ; sinon, on reste sur UNICOM 122.800.

Le serveur garde ces données : une fois reçues, elles restent disponibles même simulateur fermé (rafraîchies tous les 28 jours). En IFR, le carnet choisit la SID qui part de la piste conseillée par la météo vers ta route, la STAR qui arrive sur la piste d'arrivée, l'approche la plus adaptée (ILS d'abord, indispensable par mauvais temps), et calcule une route par les airways entre la sortie de SID et l'entrée de STAR. Tu peux changer SID, STAR, approche ou pistes : la route est recalculée. La route ATC (copiable) part aussi dans le lien SimBrief et dans le `.pln` (avec les airways et les procédures ; vérifie-les dans l'EFB de MSFS au chargement).

Options du pont : `--lnm CHEMIN` pour indiquer une base Little Navmap précise, `--nav-only` pour envoyer seulement les données de navigation, `--no-nav` pour ne pas les envoyer.

**Routes IFR via SimBrief.** Les données AIRAC complètes (Navigraph) ne sont pas redistribuables ; c'est SimBrief qui les utilise. Le bouton SimBrief préremplit départ, arrivée, avion et compagnie. Une fois le plan généré, « Vérifier mon dernier plan SimBrief » affiche la SID, les airways, la STAR, les pistes prévues, contrôle le profil par rapport au relief et donne le **fichier MSFS généré par SimBrief** (lien direct, s'il est activé dans tes options d'export SimBrief). On le retrouve aussi dans la fiche du vol.

## Pistes et tour de piste

Depuis la météo d'un vol préparé, une proposition de destination, l'encadré « Vol en cours » ou un aéroport de la carte, le bouton **Pistes et tour de piste** ouvre la vue de l'aéroport :
- les pistes à l'échelle (positions réelles des seuils OurAirports, largeur, revêtement), avec leurs numéros ;
- le vent du METAR et la piste conseillée (face au vent) ; tu peux en choisir une autre ;
- le **tour de piste** main gauche (standard) ou main droite : montée dans l'axe, vent traversier, vent arrière, étape de base, finale, plus l'intégration à 45° quand on arrive de l'extérieur ;
- chaque étape expliquée simplement, avec cap, vitesse et hauteur adaptés à l'avion choisi (1 000 ft au-dessus du terrain pour un avion léger, 1 500 ft pour les plus rapides) ;
- un avion animé qui fait le tour en affichant sa hauteur.

Le fond satellite est le plus parlant pour cette vue (bouton des calques). Les valeurs sont des repères pour débuter : la carte VAC du terrain et le manuel de l'avion font foi.

## Fiche radio

Dans un vol préparé, le bouton **📻 Fiche radio** donne toutes les communications du vol, étape par étape (IFR : ATIS, clairance, repoussage, roulage, décollage, départ, croisière, descente, approche, atterrissage, roulage ; VFR : roulage, décollage, sortie de zone, arrivée, vent arrière, finale, piste dégagée) :
- ce que tu dis, ce que le contrôleur répond probablement, et ta collation (ce que tu répètes) ;
- remplies avec ton indicatif (ex. AFR7712 → « Air France 7712 », F-HABC → forme courte F-BC), tes pistes, SID, STAR, approche, niveau de croisière, QNH et vent ;
- les **contrôleurs réellement en ligne sur VATSIM** pour le départ et l'arrivée (fréquences, lettre et pistes de l'ATIS), avec la règle de VATSIM : une position supérieure assure les positions fermées du même terrain ;
- si personne n'est en ligne : les annonces d'autoinformation sur UNICOM 122.800 ;
- en anglais ou en français, avec des conseils pour débuter ; les valeurs en violet sont des exemples à remplacer par ce que dit le contrôleur. La fiche s'imprime.

Le carnet ne parle pas à ta place : le code de conduite de VATSIM n'autorise que la parole non modifiée.

## Pistes et procédures sur la carte

Quand un trajet est choisi dans **Planifier**, la carte montre aussi :

- **les pistes** du départ et de l'arrivée, à l'échelle. La piste retenue (vent, ou ton choix) est entourée en orange, avec son sens d'utilisation ;
- **la SID** en vert, depuis le bout de la piste jusqu'au dernier point (transition comprise) ;
- **la STAR** en violet ;
- **l'approche** en rose (depuis la fin de la STAR quand une transition existe) ;
- **la remise des gaz** en rouge pointillé.

Chaque point porte son nom et sa contrainte d'altitude : « 5 000+ » (au moins), « 5 000− » (au plus), ou une plage. Les boutons de la légende zooment sur le départ, le trajet complet ou l'arrivée. Le dernier plan SimBrief bénéficie aussi de ces tracés, avec l'approche conseillée pour sa piste d'arrivée.

Les tracés viennent du pont (Little Navmap ou Flight Simulator). Un aéroport déjà envoyé par un ancien pont est redemandé automatiquement, pour obtenir le tracé de ses approches : relance l'analyse après la synchronisation suivante.

## Montée et descente (T/C, T/D)

Pour chaque route analysée et pour le dernier plan SimBrief, la carte de **Planifier** montre deux repères sur le tracé :

- **T/C** : la fin de la montée ;
- **T/D** : le début de la descente.

Le profil d'altitude les marque aussi par un triangle. Le panneau donne les consignes à tenir pour respecter le plan :

- la **montée** : le taux en ft/min, la pente en ft par NM, la vitesse sol, et le point et le moment où la croisière est atteinte ;
- la **descente** : où la commencer (à combien de NM de l'arrivée), le taux en ft/min, la pente (environ 3°, soit 1 000 ft tous les 3 NM), et le repère « taux ≈ vitesse sol × 5 ».

Les pentes dépendent de la famille d'avion (avion de ligne, turbopropulseur, aviation légère, hélicoptère…). Avec un plan SimBrief, elles sont lues dans le profil du plan. Les calculs sont faits sans vent : avec du vent arrière, commence la descente un peu plus tôt.

## Plan de vol pour VATSIM

Le bouton **📄 Plan de vol VATSIM** apparaît après l'analyse d'un trajet, et sur le dernier plan SimBrief. Il prépare le plan de vol au format OACI (FPL), à déposer sur my.vatsim.net › File Flight Plan :

- le **texte OACI complet** « (FPL-… ) », à copier ou à télécharger en .txt ;
- **chaque champ du formulaire VATSIM**, dans le même ordre que la page, avec un bouton Copier : indicatif, règles, type, turbulence de sillage, équipements, transpondeur, départ, heure UTC, altitude, vitesse, arrivée, dégagement, durée, autonomie, route, puis le champ 18 (PBN/, DOF/, REG/, PER/, RMK/…).

Pour un plan SimBrief, c'est le texte OACI produit par SimBrief qui est repris. Sinon, le carnet le compose :

- les équipements, le transpondeur et le PBN selon la famille d'avion ;
- la turbulence de sillage selon le type ;
- un dégagement proche avec une piste assez longue, de préférence dans le même pays ;
- une autonomie qui couvre le vol, le dégagement et la réserve réglementaire.

Tu peux modifier l'indicatif, l'heure de départ (en UTC), le dégagement, l'immatriculation et les remarques : le texte se met à jour aussitôt.

## En vol : le copilote

L'onglet **En vol** suit le vol en direct grâce au pont. Ouvre-le sur une tablette posée à côté de toi ; le bouton **⛶ Planchette** le passe en plein écran.

- **Phase du vol** détectée automatiquement : parking, mise en route, roulage, décollage, montée, croisière, descente, approche, atterrissage, arrêt.
- **Instruments** : altitude, variomètre, vitesses, cap, distance restante et heure d'arrivée, début de descente (règle des 3 NM par 1 000 ft), carburant et autonomie mesurée, calage altimétrique, transpondeur.
- **Rappels au bon moment** : passer en standard (1013) au-dessus de l'altitude de transition puis régler le QNH de destination en descente, phares sous 10 000 ft, 250 kt sous le FL100, train en approche, carburant juste, frein de parking, et transpondeur différent du code donné par l'ATC (avec l'écoute ATC).
- **Checklist** qui suit la phase. Les lignes « auto » se cochent seules d'après le simulateur ; les autres se cochent d'un clic. Ces listes sont génériques : la checklist officielle de ton avion prime.

L'altitude de transition est estimée selon le pays (5 000 ft en France, 18 000 ft en Amérique du Nord) : vérifie-la sur la carte de l'aéroport.

### Carte de situation, radio et réglages

L'onglet **En vol** rassemble tout au même endroit :

- **La carte de situation**, en relief (OpenTopoMap). Elle montre l'avion, la trajectoire volée, la route prévue et les terrains autour (arrivée, départ, le plus proche, ceux à moins de 25 NM). Chaque piste est colorée selon ton avion :
  - vert : elle convient ;
  - orange : à surveiller (un peu courte, en herbe, étroite, sans balisage de nuit) ;
  - rouge : à éviter (trop courte, non revêtue pour un avion qui exige du dur).

  Les pistes fermées sont barrées. Le zoom suit la phase du vol ; les boutons Suivre, Départ, Arrivée et Tout permettent de naviguer. Sous la carte, la liste des pistes de l'arrivée explique les problèmes, et un rappel prévient si aucune piste ne convient.
- **Radio et réglages, maintenant** :
  - **COM1** : le contrôleur VATSIM qui couvre ta position (d'après la position de ses antennes et sa portée). S'il n'y en a pas, UNICOM 122.800, ou la vraie fréquence CTAF près d'un terrain aux États-Unis, au Canada, au Mexique et aux Caraïbes (moins de 15 NM et sous 5 000 ft, 20 NM et 10 000 ft autour des grands aéroports), comme le prévoit VATSIM. Un rappel s'affiche si ta radio n'est pas sur la bonne fréquence ;
  - **le transpondeur** : le code du contrôleur s'il en a donné un (avec l'écoute ATC), sinon le code du pays (Europe 7000 en VFR et 2000 en IFR ; États-Unis 1200 en VFR ; Canada 1200 en VFR, 1000 en IFR sous 18 000 ft ; Australie 1200 en VFR, 2000 en IFR). Les codes d'urgence sont rappelés ;
  - **l'altimètre** : standard ou QNH selon l'altitude de transition ;
  - **la phrase à dire** maintenant, en anglais avec sa traduction : au contrôleur s'il y en a un, sinon en autoinformation (« Nice traffic, … , Nice »).

## Note d'atterrissage et profil

À chaque atterrissage, le pont mesure le taux de descente au toucher, l'accélération et les rebonds. Le carnet trouve la piste, puis calcule la distance après le seuil et l'écart par rapport à l'axe. La fiche du vol affiche une note sur 100, un schéma de la piste avec ton point de toucher, et des conseils. Le profil d'altitude superpose le profil prévu (SimBrief) et le profil réellement volé.

Avec un ancien pont, la note est « estimée » à partir du dernier taux de descente connu : télécharge à nouveau le pont pour une mesure précise.

## Apprendre

L'onglet **Apprendre** propose :

- un **parcours débutant** de 12 étapes (tour de piste, atterrissage doux, navigation VFR, vol IFR SimBrief, premier vol VATSIM…), qui se valident seules d'après ton carnet ;
- un **entraînement radio** : une voix de synthèse anglaise te donne une consigne et tu tapes ta collation, que l'appli corrige point par point. Trois niveaux : texte et voix, voix seule, voix rapide. La dictée au micro ne fonctionne que si le carnet est servi en https ;
- un petit lexique radio et quelques mots sur les grades pilotes VATSIM.

## Où voler maintenant ?

Dans **Planifier**, la carte « Où voler maintenant ? » liste les terrains où des contrôleurs VATSIM sont en ligne et les liaisons contrôlées aux deux bouts, adaptées à l'avion choisi. Elle affiche aussi les événements VATSIM à venir. Un clic sur une liaison lance l'analyse complète du trajet.

## Vérifier ma configuration, sauvegardes

Dans **Réglages**, **Vérifier ma configuration** teste chaque lien : accès Internet, SimBrief, VATSIM, base des aéroports, SID et STAR, pont, données de vol, écoute ATC, espace disque, sauvegardes. Pour chaque problème, elle indique comment le corriger. Le **journal du pont** reçoit les erreurs du PC de jeu : tu peux le copier d'un clic pour me l'envoyer.

Une **sauvegarde** de la base est faite chaque jour dans `data/sauvegardes/`, et les 14 dernières sont conservées. Pour restaurer : arrête le conteneur, copie le fichier voulu à la place de `data/carnet.db`, puis redémarre.

## Langue (français / anglais)

Les fichiers du PC de jeu suivent la langue de l'interface : en anglais, le zip s'appelle `flight-logbook-bridge.zip` et contient `start_bridge.bat`, `listen_atc.bat`… avec des fenêtres et des explications en anglais. Un lien à côté permet de prendre l'autre langue.

Le drapeau en haut à droite change la langue de toute l'interface (français ou anglais). Le choix est
gardé par le navigateur : chaque appareil (PC, tablette, téléphone) a le sien. En anglais, les dates, les
nombres et les décimales passent aussi au format anglais. La fiche radio garde son propre choix
English / Français pour la phraséologie. Les fenêtres du pont sur le PC restent en français.

## Sur tablette ou téléphone

Le carnet s'installe comme une appli : dans le navigateur, menu › « Ajouter à l'écran d'accueil ». Il s'ouvre alors directement sur **En vol**, en plein écran.

## Écoute ATC (transcription des contrôleurs)

Le bouton **🎧 ATC**, en haut, ouvre un panneau qui affiche ce que disent les contrôleurs, pendant le vol :

- le message transcrit, avec les chiffres regroupés (« QNH 1 0 1 3 » devient « QNH 1013 ») ;
- **POUR TOI** quand ton indicatif est reconnu (« peut-être pour toi » si un chiffre diffère, les autres avions sont masqués par défaut) ;
- chaque consigne expliquée en français (monter, cap, transpondeur, fréquence, autorisation de décollage…) ;
- la **collation** à répéter, avec sa prononciation (« niner », « two seven left ») ;
- un tableau des **consignes en cours** (altitude, cap, vitesse, transpondeur, QNH, prochaine fréquence, piste, approche) ;
- un bip quand un message t'est destiné.

La transcription se fait sur ton PC : dans le dossier du pont, lance **ecouter_atc.bat**. Il écoute **uniquement le son de vPilot** (ou xPilot, swift) grâce à la capture par application de Windows 10 version 2004 et plus récent : les moteurs du simulateur, la musique ou Discord ne faussent pas la transcription. Il utilise Whisper, une reconnaissance vocale qui fonctionne hors ligne. Sur un Windows plus ancien, il écoute tout le son du PC. La première fois, il installe `faster-whisper` et télécharge le modèle (environ 500 Mo pour `small`).

Options utiles (à ajouter après `ecouter_atc.bat`) :

- `--list-devices` : liste les sorties et entrées son ;
- `--appli xPilot.exe` : écoute un autre logiciel que vPilot ;
- `--source sortie` : écoute tout le son du PC (l'ancien fonctionnement) ;
- `--device "nom"` : écoute une sortie ou une entrée son précise (voir `--list-devices`) ;
- `--model base` (plus rapide) ou `--model medium` (plus précis, plus lent) ;
- `--lang en` si tu ne voles qu'avec des contrôleurs anglophones ;
- `--sensitivity 1.8` si des messages faibles sont ratés, `3` si le bruit déclenche trop souvent ;
- `--gpu` pour utiliser une carte NVIDIA (déconseillé pendant que le simulateur tourne).

`ecouter_atc_demo.bat` envoie des messages d'exemple sans son, pour vérifier que le panneau fonctionne.

Quand tu ouvres la **fiche radio**, le carnet transmet à Whisper le vocabulaire du vol : ton indicatif, les villes, les pistes, la SID et la STAR, les points de la route. La reconnaissance de ces mots est meilleure.

Rien n'est jamais émis sur VATSIM : la transcription sert seulement à comprendre, et c'est toi qui réponds au micro (le code de conduite VATSIM n'autorise que la parole non modifiée). Whisper peut se tromper sur un chiffre : en cas de doute, demande « say again ».

## Flight Simulator (MSFS 2020 / 2024)

Le dossier `bridge/` contient `msfs_bridge.py`, un petit programme qui lit la position de l'avion via SimConnect et l'envoie au carnet toutes les 5 secondes. Le plus simple est de télécharger les fichiers depuis **Réglages → Flight Simulator** : le `lancer_pont.bat` proposé est déjà réglé avec la bonne adresse.

Sur le PC du simulateur :
1. Télécharge `pont-carnet-de-vol.zip` depuis Réglages et décompresse-le.
2. Double-clique sur `lancer_pont.bat`. Il déroule 4 étapes, chacune avec sa barre de progression :
   - **Python 3 64 bits** : il le vérifie et, s'il manque, l'installe avec winget ;
   - **bibliothèques** : il les installe depuis pypi.org pour ton compte Windows, **sans droits administrateur** (au premier lancement et après chaque mise à jour du carnet). Le détail est noté dans `journal-installation.txt` ;
   - **connexion au carnet**, avec des conseils s'il ne répond pas ;
   - **lancement** : connexion au carnet, envoi des données de navigation, attente du simulateur, puis une ligne d'état en direct.

Le pont tourne lui aussi **sans** droits administrateur. SimConnect ne relie que deux programmes de même niveau : si Flight Simulator est lancé en administrateur, le pont le détecte et demande l'autorisation pour s'y connecter. Pour forcer ce mode : `lancer_pont.bat --admin`. Si Windows affiche « Windows a protégé votre ordinateur », clique sur « Informations complémentaires » puis « Exécuter quand même ».

Le carnet détecte alors :
- le **décollage** et l'**atterrissage** (avec l'aéroport le plus proche), les touch-and-go étant ignorés ;
- un **repositionnement** dans le simulateur, qui démarre un nouveau vol ;
- les vols faits **en même temps que VATSIM**, qui sont fusionnés avec la session VATSIM (la trace MSFS, plus précise, est utilisée).

Un vol MSFS compte dans les statistiques une fois posé. Un vol interrompu en l'air reste « Incomplet », mais tu peux le compter quand même depuis sa fiche.

Pour tester sans simulateur : `lancer_pont_demo.bat` envoie un vol Paris → Nice accéléré.

## Fonctions

- **Carte** : fond de carte du monde intégré (fonctionne sans Internet, pays visités en couleur), ou au choix fond sombre détaillé, satellite ou OpenStreetMap ; tous tes vols (trajectoire réelle, route SimBrief ou orthodromie), aéroports dimensionnés selon le nombre de passages, avion en direct (VATSIM et MSFS), filtre par année.
- **Planifier** : idées de destinations selon ton avion et la durée voulue (départ = ta dernière arrivée ou ta position MSFS), avec filtres « jamais visité », « nouveau pays », « même pays », continent ; chaque idée s'ouvre dans SimBrief avec départ, arrivée, avion et compagnie préremplis, ou se télécharge en plan `.pln` direct pour MSFS. Tu peux aussi préparer un trajet précis.
- **Journal** : recherche (OACI, ville, avion, compagnie, indicatif…), filtres, export CSV (compatible Excel).
- **Fiche de vol** : carte détaillée (route prévue + trajectoire), profil d'altitude, durée réelle et prévue, carburant, immatriculation, route, notes.
- **Statistiques** : heures, distance, pays et continents, avions, aéroports, compagnies, routes favorites, activité mensuelle, jours et heures de vol, records, écart moyen réel/prévu, 21 badges.

## Données et sauvegarde

Tout est dans `./data` (base SQLite `carnet.db` + `airports.csv`). Sauvegarder ce dossier suffit.

Mise à jour de l'app, dans le dossier du carnet :

```bash
git pull
docker compose up -d --build
```

Tes données (`./data`) ne sont pas touchées. Chaque version est détaillée dans le [CHANGELOG](CHANGELOG.md). La version installée s'affiche dans **Réglages › Vérifier ma configuration**, qui signale aussi quand une nouvelle version est sortie : indique-la si tu [signales un problème](https://github.com/Lubrifiax/msfs-vatsim-logbook/issues). Sans git : télécharge le nouveau zip, remplace les fichiers (sauf `data`) et relance la même commande.

## Ajouter la tuile à Homepage

Dans `services.yaml` :

```yaml
- Loisirs:
    - Carnet de vol:
        icon: mdi-airplane
        href: http://<ip-du-serveur>:8080
        description: Journal de bord SimBrief + VATSIM
```

## Bon à savoir

- L'app n'a **pas d'authentification** : elle est faite pour ton réseau local, ne l'expose pas sur Internet telle quelle.
- Le fond « Monde » est embarqué (Natural Earth). Les fonds sombre, satellite et OpenStreetMap sont chargés depuis Internet par ton navigateur.
- Le plan `.pln` est un plan direct (départ → arrivée) : pour une vraie route avec airways, SID et STAR, passe par SimBrief.
- Les vitesses de croisière du générateur sont des moyennes par type d'avion : les durées proposées sont des estimations.
- Dates affichées à l'heure de ton navigateur ; la répartition par heure de départ est en UTC.
- API utilisées : SimBrief `xml.fetcher.php`, VATSIM `api.vatsim.net` (membres), `slurper.vatsim.net` et `data.vatsim.net/v3` (direct). Si VATSIM modifie ses API, c'est dans `app/vatsim.py` qu'il faudra adapter.

## Licence

Carnet de vol est un logiciel libre, sous licence **GNU GPL v3** (voir [LICENSE](LICENSE)) : tu peux l'utiliser, le modifier et le partager, à condition que les versions modifiées restent libres sous la même licence.

Bibliothèques et données incluses : Leaflet (BSD-2), Chart.js (MIT), topojson-client et world-atlas (ISC), Natural Earth (domaine public). Données récupérées à l'usage : OurAirports (domaine public), aviationweather.gov, Open-Meteo / Copernicus, VATSIM, SimBrief.
