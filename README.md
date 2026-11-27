# Codenames AI Bot

Bot autonome pour jouer à **Codenames** en ligne sur [codenames.game](https://codenames.game/) en tant qu'**Espion** (*Spymaster*) ou **Agent** (*Operative*). Il combine l'automatisation navigateur via **Playwright** et la réflexion stratégique d'un LLM via l'API **Groq** (`openai/gpt-oss-120b`).

---

## Fonctionnalités

* **Support des 4 rôles :** Spymaster Blue (`SB`), Operative Blue (`OB`), Spymaster Red (`SR`) et Operative Red (`OR`).
* **Détection automatique de la langue :** Adapte la réflexion et les indices au plateau (**Français** ou **Anglais**).
* **Stratégie dynamique :**
  * *Spymaster :* Ajuste l'agressivité (indices à 2 mots sûrs vs 3+ mots offensifs) selon l'écart de score, vérifie la polysémie de l'Assassin et filtre les pièges mentaux.
  * *Operative :* Classe les mots par certitude, gère le rattrapage (`N + 1`) sur les anciens indices incomplets et écarte les cibles adverses évidentes.
* **Filtre anti-triche mécanique :** Vérifie l'absence de mots composés, d'accents/homoglyphes interdits et de parenté morphologique avec les mots du plateau.
* **Boucle multi-parties :** Rejoint automatiquement le rôle choisi, ferme le tutoriel et revient au menu de sélection à la fin de chaque manche.

---

## Prérequis et installation

* **Python 3.8+**
* **Dépendances Python et navigateur Chromium :**

```bash
pip install groq playwright python-dotenv
playwright install chromium
```

---

## Configuration de la clé API Groq (`.env`)

Le bot lit uniquement un fichier `.env` placé à la racine du projet.

### 1. Générer une clé API Groq

1. Rendez-vous sur la console développeur Groq : [console.groq.com](https://console.groq.com/).
2. Créez un compte gratuit ou connectez-vous.
3. Dans le menu de gauche, ouvrez **API Keys**.
4. Cliquez sur **Create API Key**, donnez un nom à la clé (ex. `codenames-bot`) et validez.
5. Copiez immédiatement la clé générée (elle commence par `gsk_...` et ne sera plus affichée ensuite).

### 2. Créer le fichier `.env`

1. À la racine du dossier contenant `codenames_bot.py`, créez un fichier nommé exactement **`.env`** (sans extension `.txt`).
2. Ajoutez-y la ligne suivante en collant votre clé :

```env
GROQ_API_KEY=gsk_votre_vraie_cle_api_ici
```

3. Enregistrez le fichier. Si le fichier `.env` est absent ou vide, le script affichera un message d'erreur explicite au démarrage.

### 3. Options d'automatisation

En haut de `codenames_bot.py`, deux booléens permettent de basculer entre le jeu automatique et le mode conseil dans le terminal :

```python
AUTO_SUBMIT_SPYMASTER = True  # Saisit et valide automatiquement l'indice
AUTO_CLICK_OPERATIVE = True   # Clique et valide automatiquement les cartes
```

---

## Utilisation

### 1. Créer une room

1. Ouvrez [codenames.game](https://codenames.game/) et cliquez sur **Create Room**.
2. Choisissez la langue et le pack de mots souhaités.
3. Copiez le **code de la room** situé à la fin de l'URL (ex. `code_room` pour `https://codenames.game/r/code_room`).

### 2. Lancer le bot

Exécutez `codenames_bot.py` selon l'un des trois modes suivants :

| Mode | Commande | Comportement |
| :--- | :--- | :--- |
| **Interactif** | `python codenames_bot.py` | Demande le code de la room puis le pseudo dans le terminal. |
| **Room pré-remplie** | `python codenames_bot.py code_room` | Rejoint la room et demande uniquement le pseudo. |
| **Lancement direct** | `python codenames_bot.py code_room MonBot` | Ouvre Chromium et entre directement dans le lobby avec le pseudo `MonBot`. |

### 3. Choisir un rôle et jouer

Une fois dans le lobby, indiquez le rôle souhaité dans le terminal :

* `SB` — **Spymaster Blue** (Espion Bleu)
* `OB` — **Operative Blue** (Agent Bleu)
* `SR` — **Spymaster Red** (Espion Rouge)
* `OR` — **Operative Red** (Agent Rouge)

Le bot prend sa place dans le lobby et attend que l'hôte lance la partie. À la fin de la manche, le terminal revient automatiquement à la sélection du rôle pour enchaîner sur une nouvelle partie (tapez `QUIT` pour fermer le bot).

### Lancer plusieurs bots simultanément (`launch_bots.py`)

Pour démarrer plusieurs bots sans ouvrir manuellement plusieurs terminaux, utilisez le script lanceur (remplacez `code_room` par le code de votre partie) :

```bash
python launch_bots.py code_room
```

Vous pouvez modifier dans `launch_bots.py` :

```python
DEFAULT_ROOM = "code_room"  # Remplacez par le code de la room par defaut si aucun argument n'est fourni
PSEUDOS = ["Bot1", "Bot2", "Bot3","Bot4"]  # Le nombre de pseudos dans cette liste definit le nombre de bots lances
```

