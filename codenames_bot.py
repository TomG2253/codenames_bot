import os
import re
import sys
import json
import time
import difflib
import functools
import unicodedata
from dotenv import load_dotenv
from playwright.sync_api import sync_playwright
from groq import Groq

# Affichage immediat dans PowerShell sans mise en memoire tampon
print = functools.partial(print, flush=True)

# Charge exclusivement le fichier .env (override=True ecrase toute variable terminal existante)
load_dotenv(override=True)
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()

if not GROQ_API_KEY or GROQ_API_KEY == "gsk_votre_cle_api_ici":
    raise RuntimeError(
        "Cle API Groq manquante. Creez un fichier '.env' a la racine du projet avec : GROQ_API_KEY=gsk_..."
    )

client = Groq(api_key=GROQ_API_KEY)
MODEL = "openai/gpt-oss-120b"
AUTO_SUBMIT_SPYMASTER = True
AUTO_CLICK_OPERATIVE = True

ROLE_CONFIG = {
    "OR": {"team": "red", "role": "operative", "label": "Operative Red (Agent Rouge)"},
    "OB": {"team": "blue", "role": "operative", "label": "Operative Blue (Agent Bleu)"},
    "SR": {"team": "red", "role": "spymaster", "label": "Spymaster Red (Espion Rouge)"},
    "SB": {"team": "blue", "role": "spymaster", "label": "Spymaster Blue (Espion Bleu)"},
}

SLOT_MAP = {
    "OB": "blueOp",
    "SB": "blueSpy",
    "OR": "redOp",
    "SR": "redSpy",
}

HOMOGLYPHS_MAP = str.maketrans({
    "А": "A", "В": "B", "С": "C", "Е": "E", "Н": "H", "І": "I", "Ј": "J",
    "К": "K", "М": "M", "О": "O", "Р": "P", "Ѕ": "S", "Т": "T", "Х": "X",
    "Ү": "Y", "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z", "Η": "H", "Ι": "I",
    "Κ": "K", "Μ": "M", "Ν": "N", "Ο": "O", "Ρ": "P", "Τ": "T", "Υ": "Y",
    "Χ": "X", "Œ": "OE", "Æ": "AE"
})


def normalize_word(word):
    """Supprime les accents/caracteres invisibles et convertit les homoglyphes/ligatures en ASCII A-Z."""
    no_invisible = "".join(c for c in word if unicodedata.category(c) not in ("Cf", "Cc", "Cs"))
    ascii_mapped = no_invisible.upper().translate(HOMOGLYPHS_MAP)
    nfkd = unicodedata.normalize("NFKD", ascii_mapped)
    without_accents = "".join(c for c in nfkd if not unicodedata.combining(c)).strip()
    return "".join(c for c in without_accents if c.isascii() and c.isalpha())


def validate_clue_anti_cheat(clue, board_words):
    """Verifie mecaniquement qu'un indice respecte les regles officielles de Codenames."""
    clean_clue = normalize_word(clue)

    if not clean_clue or not (clean_clue.isascii() and clean_clue.isalpha()):
        return False, f"Mot invalide detecte ({ascii(clue)} -> {ascii(clean_clue)})."

    for bw in board_words:
        clean_bw = normalize_word(bw)
        if not clean_bw:
            continue
        if clean_clue == clean_bw or clean_clue in clean_bw or clean_bw in clean_clue:
            return False, f"L'indice '{clean_clue}' partage une sous-chaine directe avec '{bw}'."
        if len(clean_clue) >= 5 and len(clean_bw) >= 5 and clean_clue[:4] == clean_bw[:4]:
            return False, f"L'indice '{clean_clue}' appartient a la meme famille morphologique que '{bw}'."

    return True, ""


def extract_json_from_response(raw_text):
    """Extrait et parse le premier objet JSON valide dans la reponse du modele."""
    clean = re.sub(r"```(?:json)?", "", raw_text).strip()
    match = re.search(r"\{.*\}", clean, re.DOTALL)
    if not match:
        raise ValueError(f"Aucun objet JSON trouve dans la reponse : {raw_text[:200]}")
    return json.loads(match.group(0))


def detect_board_language(words):
    """Detecte si le plateau est en francais ou en anglais."""
    joined = " ".join(words).upper()
    if any(ch in joined for ch in "ÉÈÊËÀÂÄÎÏÔÖÙÛÜÇŒÆ"):
        return "FRANÇAIS"
    fr_markers = {
        "LE", "LA", "LES", "DU", "DES", "CHOU", "CHIEN", "CHAT", "MER", "TERRE",
        "FEU", "EAU", "MAIN", "PIED", "TETE", "COEUR", "ROI", "REINE", "TOUR",
        "LIT", "BOIS", "FER", "OR", "ARGENT", "TEMPS", "JOUR", "NUIT", "NOIR",
        "BLANC", "ROUGE", "BLEU", "VERT", "SANG", "CAMP", "FLAMME", "POMPE", "FOU"
    }
    if any(w in fr_markers for w in words):
        return "FRANÇAIS"
    return "ANGLAIS"


def dismiss_quick_guide(page):
    """Desactive le toggle Auto-show (#quick-guide-auto-show) et ferme la pop-up tutoriel."""
    try:
        toggle = page.locator("#quick-guide-auto-show")
        if toggle.count() > 0 and toggle.is_visible():
            if toggle.get_attribute("aria-checked") == "true":
                toggle.click()
                time.sleep(0.25)
                print("[TUTORIEL] Option 'Auto-show' desactivee.")

        got_it_btn = page.locator("button").filter(has_text=re.compile(r"^got\s*it$", re.IGNORECASE)).first
        if got_it_btn.count() > 0 and got_it_btn.is_visible():
            got_it_btn.click()
            time.sleep(0.35)
            print("[TUTORIEL] Pop-up 'Quick Guide' fermee.")
    except Exception:
        pass


def join_room(page, room_code, pseudo):
    """Rejoint la room via son code, valide le pseudo et desactive le Quick Guide."""
    clean_code = room_code.strip().split("/")[-1]
    room_url = "https:" + "//codenames.game/r/" + clean_code
    print(f"[NAVIGATEUR] Connexion a {room_url} ...")
    page.goto(room_url)

    try:
        name_input = page.locator('input[type="text"]').first
        name_input.wait_for(state="visible", timeout=8000)
        name_input.fill(pseudo)
        name_input.press("Enter")
        print(f"[LOBBY] Pseudo '{pseudo}' valide. Le bot est dans la room.")
        time.sleep(1.2)
    except Exception:
        print("[LOBBY] Champ pseudo non detecte (verifiez la fenetre Chromium).")

    dismiss_quick_guide(page)


def select_role_in_lobby(page, role_code):
    """Ferme le Quick Guide avant et apres le clic sur le bouton .joinTeam du slot exact."""
    dismiss_quick_guide(page)
    target = ROLE_CONFIG[role_code]
    slot_name = SLOT_MAP.get(role_code)

    try:
        join_btn = page.locator(f'div[data-match-slot="{slot_name}"] button.joinTeam')
        join_btn.wait_for(state="visible", timeout=3000)
        join_btn.click()
        print(f"[LOBBY] Role rejoint automatiquement : {target['label']} ({slot_name}).")
        time.sleep(0.4)
        dismiss_quick_guide(page)
    except Exception as e:
        print(f"[LOBBY] Impossible de rejoindre {target['label']} automatiquement ({e}). Cliquez manuellement sur JOIN TEAM.")


def submit_spymaster_clue(page, clue, count):
    """Saisit l'indice, choisit le nombre dans la popup Radix sans timeout 30s et valide."""
    dismiss_quick_guide(page)
    if not AUTO_SUBMIT_SPYMASTER:
        print(f"--> ACTION MANUELLE : Saisissez '{clue}' et le chiffre '{count}' dans le navigateur.")
        return False

    try:
        clue_slot = page.locator('section[data-match-slot="clue"]')
        clue_slot.wait_for(state="visible", timeout=4000)

        input_box = clue_slot.locator('input[type="text"]')
        input_box.fill("")
        time.sleep(0.1)
        input_box.fill(clue)
        time.sleep(0.25)

        count_trigger = clue_slot.locator('button[aria-haspopup="dialog"]').first
        target_num = str(count)
        dialog_btns = page.locator('[role="dialog"] button, [data-radix-popper-content-wrapper] button').filter(
            has_text=re.compile(rf"^{re.escape(target_num)}$")
        )

        # Ouvre la popup Radix avec verification effective de son apparition
        for _ in range(2):
            if dialog_btns.count() > 0:
                break
            try:
                count_trigger.click(timeout=1500, force=True)
            except Exception:
                count_trigger.evaluate("el => el.click()", timeout=1500)
            time.sleep(0.35)

        number_btn = dialog_btns.first if dialog_btns.count() > 0 else page.locator("button").filter(
            has_text=re.compile(rf"^{re.escape(target_num)}$")
        ).last

        try:
            number_btn.click(timeout=1500, force=True)
        except Exception:
            number_btn.evaluate("el => el.click()", timeout=1500)

        time.sleep(0.35)

        submit_btn = clue_slot.locator('button[data-slot="tooltip-trigger"]').last
        try:
            submit_btn.click(timeout=1500, force=True)
        except Exception:
            submit_btn.evaluate("el => el.click()", timeout=1500)

        # Verification que le formulaire s'est bien ferme apres l'envoi
        for _ in range(6):
            time.sleep(0.25)
            if clue_slot.locator('input[type="text"]').count() == 0:
                print(f"[AUTO] Indice '{clue}' ({count}) saisi et valide dans le navigateur.")
                return True

        # Deuxieme tentative directe via JS si le bouton est reste actif
        if submit_btn.count() > 0:
            submit_btn.evaluate("el => el.click()", timeout=1500)
            time.sleep(0.5)
            if clue_slot.locator('input[type="text"]').count() == 0:
                print(f"[AUTO] Indice '{clue}' ({count}) valide apres relance JS.")
                return True

        print(f"[FALLBACK] L'indice '{clue}' ({count}) est rempli mais attend la validation.")
        return False

    except Exception as e:
        print(f"[FALLBACK] Echec de la saisie automatique ({e}).")
        print(f"--> ACTION MANUELLE : Entrez '{clue}' ({count}) dans la barre puis validez.")
        return False


def click_end_guessing_button(page):
    """Clique sur le bouton coche verte (End Guessing) dans section[data-match-slot='clue']."""
    try:
        clue_slot = page.locator('section[data-match-slot="clue"]')
        if clue_slot.count() > 0 and clue_slot.locator('input[type="text"]').count() == 0:
            end_btn = clue_slot.locator('button[data-slot="tooltip-trigger"]').first
            if end_btn.count() > 0 and end_btn.is_visible() and end_btn.is_enabled():
                time.sleep(0.4)
                try:
                    end_btn.click(timeout=1500, force=True)
                except Exception:
                    end_btn.evaluate("el => el.click()", timeout=1500)
                print("[OPERATIVE] Bouton 'End Guessing' (coche verte) clique pour terminer le tour.")
                return True
    except Exception:
        pass
    return False


def get_instruction_banner(page):
    """Lit le bandeau d'instruction en haut de l'ecran."""
    try:
        banner = page.locator('section[data-match-slot="instruction"] article[data-quick-guide-anchor="instruction"]').first
        if banner.count() > 0 and banner.is_visible():
            return re.sub(r"\s+", " ", banner.inner_text() or "").strip().lower()
    except Exception:
        pass
    return ""


def check_game_over(state, banner_text=""):
    """Detecte la fin de partie via les 2 textes de victoire ou l'etat du plateau."""
    if "your team wins" in banner_text:
        return True, "FIN DE PARTIE : Your team wins!"
    if "opposing team wins" in banner_text:
        return True, "FIN DE PARTIE : Opposing team wins!"

    cards = state.get("cards", [])
    history = state.get("history", [])
    if len(cards) != 25:
        return False, ""

    for c in cards:
        if c["role"] == "assassin" and c["revealed"]:
            return True, f"FIN DE PARTIE : L'Assassin ({c['word'] or 'carte noire'}) a ete revele !"

    red_cards = [c for c in cards if c["role"] == "red"]
    blue_cards = [c for c in cards if c["role"] == "blue"]
    red_rev = sum(1 for c in red_cards if c["revealed"])
    blue_rev = sum(1 for c in blue_cards if c["revealed"])

    if len(red_cards) + len(blue_cards) >= 17:
        if red_cards and red_rev == len(red_cards):
            return True, f"FIN DE PARTIE : Victoire de l'equipe ROUGE ({red_rev}/{len(red_cards)}) !"
        if blue_cards and blue_rev == len(blue_cards):
            return True, f"FIN DE PARTIE : Victoire de l'equipe BLEUE ({blue_rev}/{len(blue_cards)}) !"
        return False, ""

    first_team = next((h["team"].lower() for h in history if h.get("type") == "clue"), None)
    red_target = 9 if first_team == "red" else (8 if first_team == "blue" else 9)
    blue_target = 9 if first_team == "blue" else (8 if first_team == "red" else 9)

    if red_rev >= red_target:
        return True, f"FIN DE PARTIE : Victoire de l'equipe ROUGE ({red_rev}/{red_target}) !"
    if blue_rev >= blue_target:
        return True, f"FIN DE PARTIE : Victoire de l'equipe BLEUE ({blue_rev}/{blue_target}) !"

    return False, ""


def resolve_board_word(raw_word, unrevealed_cards):
    """Fait correspondre un mot propose par le LLM aux cartes non revelees (ligatures + tolerance orthographique)."""
    target_norm = normalize_word(raw_word)
    if not target_norm:
        return None, ""

    norm_to_word = {}
    for c in unrevealed_cards:
        w = c.get("word", "")
        n = normalize_word(w)
        if n:
            norm_to_word[n] = w

    if target_norm in norm_to_word:
        return norm_to_word[target_norm], target_norm

    close = difflib.get_close_matches(target_norm, list(norm_to_word.keys()), n=1, cutoff=0.8)
    if close:
        matched_norm = close[0]
        return norm_to_word[matched_norm], matched_norm

    return None, target_norm


def execute_operative_guesses(page, guesses, my_team):
    """Clique sur chaque carte une par une, valide via le doigt vert et verifie le Game Log."""
    dismiss_quick_guide(page)
    if not AUTO_CLICK_OPERATIVE:
        print(f"--> ACTION MANUELLE : Cliquez sur {' -> '.join(guesses)} dans le navigateur.")
        return False

    if not guesses:
        print("[OPERATIVE] Aucun mot a cliquer.")
        return False

    expected_team = my_team.upper()
    at_least_one_good = False

    for step_idx, raw_word in enumerate(guesses, start=1):
        current_state = extract_game_state(page)
        unrevealed_cards = [c for c in current_state["cards"] if not c["revealed"] and c["word"]]
        matched_board_word, target_norm = resolve_board_word(raw_word, unrevealed_cards)

        if matched_board_word and normalize_word(raw_word) != target_norm:
            print(f"[OPERATIVE] Correction orthographique : '{raw_word}' -> '{matched_board_word}'")

        display_word = matched_board_word or raw_word
        print(f"\n[OPERATIVE] Tentative {step_idx}/{len(guesses)} sur '{display_word}'...")

        if not matched_board_word:
            print(f"[OPERATIVE] Carte '{raw_word}' introuvable parmi les cartes non revelees. Arret.")
            break

        # 1. Localise la carte sur le plateau (zone superieure vide a 35% de hauteur, avec support ligatures OE/AE)
        card_info = page.evaluate("""(targetNorm) => {
            function norm(s) {
                return s.replace(/Œ/g, "OE").replace(/Æ/g, "AE")
                    .normalize("NFKD").replace(/[\\u0300-\\u036f]/g, "")
                    .toUpperCase().replace(/[^A-Z]/g, "");
            }

            const articles = Array.from(document.querySelectorAll("article"))
                .filter(el => (el.getAttribute("style") || "").includes("--CardColor"));

            for (const art of articles) {
                const span = Array.from(art.querySelectorAll("span.block.whitespace-nowrap"))
                    .find(sp => !sp.closest('[aria-hidden="true"]'));
                if (!span) continue;

                if (norm(span.innerText || "") !== targetNorm) continue;

                const rect = art.getBoundingClientRect();
                return {
                    found: true,
                    clickX: rect.left + rect.width * 0.50,
                    clickY: rect.top + rect.height * 0.35
                };
            }
            return { found: false };
        }""", target_norm)

        if not card_info.get("found"):
            print(f"[OPERATIVE] Carte '{display_word}' introuvable ou deja revelee. Arret.")
            break

        # 2. Tente jusqu'a 2 fois de faire apparaitre et cliquer sur le doigt vert de la carte
        finger_clicked = False
        for click_try in range(2):
            already_visible = page.evaluate("""(targetNorm) => {
                function norm(s) {
                    return s.replace(/Œ/g, "OE").replace(/Æ/g, "AE")
                        .normalize("NFKD").replace(/[\\u0300-\\u036f]/g, "")
                        .toUpperCase().replace(/[^A-Z]/g, "");
                }
                const articles = Array.from(document.querySelectorAll("article"))
                    .filter(el => (el.getAttribute("style") || "").includes("--CardColor"));

                for (const art of articles) {
                    const span = Array.from(art.querySelectorAll("span.block.whitespace-nowrap"))
                        .find(sp => !sp.closest('[aria-hidden="true"]'));
                    if (!span || norm(span.innerText || "") !== targetNorm) continue;

                    const rect = art.getBoundingClientRect();
                    const candidates = Array.from(document.querySelectorAll('button.green-gradient-light, img[src*="icon-touch-card"]'));
                    for (const el of candidates) {
                        const btn = el.tagName === "BUTTON" ? el : el.closest("button");
                        if (!btn) continue;
                        const bRect = btn.getBoundingClientRect();
                        if (bRect.width === 0) continue;
                        const cx = bRect.left + bRect.width / 2;
                        const cy = bRect.top + bRect.height / 2;
                        if (cx >= rect.left - 15 && cx <= rect.right + 15 && cy >= rect.top - 15 && cy <= rect.bottom + 15) {
                            return true;
                        }
                    }
                }
                return false;
            }""", target_norm)

            if not already_visible:
                page.mouse.move(card_info["clickX"], card_info["clickY"])
                page.mouse.click(card_info["clickX"], card_info["clickY"])

            for _ in range(4):
                time.sleep(0.35)
                finger_clicked = page.evaluate("""(targetNorm) => {
                    function norm(s) {
                        return s.replace(/Œ/g, "OE").replace(/Æ/g, "AE")
                            .normalize("NFKD").replace(/[\\u0300-\\u036f]/g, "")
                            .toUpperCase().replace(/[^A-Z]/g, "");
                    }
                    const articles = Array.from(document.querySelectorAll("article"))
                        .filter(el => (el.getAttribute("style") || "").includes("--CardColor"));

                    for (const art of articles) {
                        const span = Array.from(art.querySelectorAll("span.block.whitespace-nowrap"))
                            .find(sp => !sp.closest('[aria-hidden="true"]'));
                        if (!span || norm(span.innerText || "") !== targetNorm) continue;

                        const rect = art.getBoundingClientRect();
                        const candidates = Array.from(document.querySelectorAll('button.green-gradient-light, img[src*="icon-touch-card"]'));
                        for (const el of candidates) {
                            const btn = el.tagName === "BUTTON" ? el : el.closest("button");
                            if (!btn) continue;
                            const bRect = btn.getBoundingClientRect();
                            if (bRect.width === 0) continue;
                            const cx = bRect.left + bRect.width / 2;
                            const cy = bRect.top + bRect.height / 2;
                            if (cx >= rect.left - 15 && cx <= rect.right + 15 && cy >= rect.top - 15 && cy <= rect.bottom + 15) {
                                btn.click();
                                return true;
                            }
                        }
                    }
                    return false;
                }""", target_norm)

                if finger_clicked:
                    break

            if finger_clicked:
                break

        if not finger_clicked:
            print(f"[FALLBACK] Bouton doigt vert introuvable pour '{display_word}'. Validez manuellement.")
            break

        # 3. Attente active (jusqu'a 4s) de l'apparition du clic dans le Game Log
        matched_entry = None
        updated_state = None
        for _ in range(10):
            time.sleep(0.4)
            updated_state = extract_game_state(page)
            guess_entries = [h for h in updated_state["history"] if h["type"] == "guess"]
            for entry in reversed(guess_entries):
                if normalize_word(entry["word"]) == target_norm:
                    matched_entry = entry
                    break
            if matched_entry:
                break

        if not matched_entry:
            print(f"[OPERATIVE] Confirmation de '{display_word}' non detectee dans les logs apres 4s. Arret par securite.")
            break

        result_color = matched_entry["result"]
        print(f"[LOG VERIFIE] {matched_entry['formatted']}")

        if updated_state:
            banner = get_instruction_banner(page)
            ended, end_msg = check_game_over(updated_state, banner)
            if ended:
                print(f"\n>>> {end_msg} <<<")
                return True

        if result_color == expected_team:
            at_least_one_good = True
            print(f"[OPERATIVE] Bonne carte ({result_color}) ! Enchainement sur le mot suivant...")
            time.sleep(0.5)
        else:
            print(f"[OPERATIVE] Carte '{display_word}' est {result_color} (attendu : {expected_team}). Fin immediate du tour.")
            return False

    # 4. Fin de tour volontaire si tous les mots prevus ont ete trouves
    if at_least_one_good:
        click_end_guessing_button(page)

    return False


def extract_game_state(page):
    """Extrait les 25 cartes (--CardColor), parse le Game Log et synchronise les cartes revelees."""
    return page.evaluate("""() => {
        const cardArticles = Array.from(document.querySelectorAll("article"))
            .filter(el => (el.getAttribute("style") || "").includes("--CardColor"));

        cardArticles.sort((a, b) => {
            const ra = a.getBoundingClientRect();
            const rb = b.getBoundingClientRect();
            if (Math.abs(ra.top - rb.top) > 25) return ra.top - rb.top;
            return ra.left - rb.left;
        });

        const cards = cardArticles.slice(0, 25).map((article, index) => {
            const styleAttr = (article.getAttribute("style") || "").toLowerCase();

            let role = "unknown";
            if (styleAttr.includes("--red-")) role = "red";
            else if (styleAttr.includes("--blue-")) role = "blue";
            else if (styleAttr.includes("--black-")) role = "assassin";
            else if (styleAttr.includes("--neutral-")) role = "neutral";

            const visibleSpan = Array.from(article.querySelectorAll("span.block.whitespace-nowrap"))
                .find(sp => !sp.closest('[aria-hidden="true"]'));
            const word = visibleSpan ? visibleSpan.innerText.trim().toUpperCase() : "";

            const frontSection = article.querySelector("section.backface-hidden");
            const frontStyle = frontSection ? (frontSection.getAttribute("style") || "") : "";
            const hasAgentImg = article.querySelector("img") !== null;
            const isRevealed = hasAgentImg || frontStyle.includes("180deg") || (visibleSpan && visibleSpan.offsetParent === null);

            return { index, word, role, revealed: isRevealed };
        });

        const history = [];
        const logHeader = Array.from(document.querySelectorAll("header"))
            .find(h => (h.innerText || "").trim().toUpperCase().includes("GAME LOG"));

        if (logHeader && logHeader.parentElement) {
            const logPanel = logHeader.parentElement;
            const entries = Array.from(logPanel.querySelectorAll("article.contents > article"));

            for (const entry of entries) {
                const nameEl = entry.querySelector("div.overflow-hidden.whitespace-nowrap");
                const player = nameEl ? nameEl.innerText.trim() : "Joueur";

                const clueSection = entry.querySelector("section");
                if (clueSection) {
                    const secStyle = (clueSection.getAttribute("style") || "").toLowerCase();
                    const team = secStyle.includes("red") ? "RED" : (secStyle.includes("blue") ? "BLUE" : "TEAM");
                    const clueWord = (clueSection.querySelector("p")?.innerText || "").trim().toUpperCase();
                    const clueCount = (clueSection.querySelector("b")?.innerText || "").trim();

                    if (clueWord) {
                        history.push({
                            type: "clue",
                            team,
                            player,
                            word: clueWord,
                            count: clueCount,
                            formatted: `[INDICE ${team}] ${player} : ${clueWord} (${clueCount})`
                        });
                    }
                    continue;
                }

                const guessStrong = entry.querySelector("strong");
                if (guessStrong) {
                    const st = (guessStrong.getAttribute("style") || "").toLowerCase();
                    let cardColor = "UNKNOWN";
                    if (st.includes("red")) cardColor = "RED";
                    else if (st.includes("blue")) cardColor = "BLUE";
                    else if (st.includes("neutral")) cardColor = "NEUTRAL";
                    else if (st.includes("black") || st.includes("assassin")) cardColor = "ASSASSIN";

                    const guessedWord = (guessStrong.innerText || "").trim().toUpperCase();
                    if (guessedWord) {
                        history.push({
                            type: "guess",
                            player,
                            word: guessedWord,
                            result: cardColor,
                            formatted: `[CLIC -> ${cardColor}] ${player} : ${guessedWord}`
                        });
                    }
                }
            }
        }

        const guessedMap = new Map();
        for (const h of history) {
            if (h.type === "guess") {
                guessedMap.set(h.word, h.result.toLowerCase());
            }
        }
        for (const card of cards) {
            if (guessedMap.has(card.word)) {
                card.revealed = true;
                if (card.role === "unknown" && guessedMap.get(card.word) !== "unknown") {
                    card.role = guessedMap.get(card.word);
                }
            }
        }

        return { cards, history };
    }""")


def display_game_state(state, title="ANALYSE DU PLATEAU ET DES LOGS"):
    """Affiche la grille 5x5 et l'historique complet du Game Log dans le terminal."""
    cards = state["cards"]
    history = state["history"]

    print(f"\n==================== {title} ====================")
    if len(cards) != 25:
        print(f"[ERREUR] {len(cards)} cartes detectees au lieu de 25. Verifiez que la grille est affichee.")
        return False

    for row in range(5):
        cells = []
        for col in range(5):
            c = cards[row * 5 + col]
            code = {"red": "R", "blue": "B", "neutral": "N", "assassin": "A"}.get(c["role"], "?")
            label = f"{code}-REV" if c["revealed"] else code
            word_display = c["word"] if c["word"] else "(REVELEE)"
            cells.append(f"{word_display:<13} [{label:<5}]")
        print(" | ".join(cells))

    print("-" * 98)
    print(f"Historique Game Log ({len(history)} entree(s)) :")
    if not history:
        print("  (Aucun indice ou clic enregistre pour le moment)")
    else:
        for item in history:
            print(f"  {item['formatted']}")
    print("=" * 98)
    return True


def analyze_team_clues(history, target_team):
    """Calcule deterministiquement l'etat de chaque indice d'une equipe (trouves, clics rates, manquants)."""
    team_tag = target_team.upper()
    clues = []
    current_clue = None

    for entry in history:
        if entry["type"] == "clue":
            if entry["team"] == team_tag:
                try:
                    cnt = int(entry["count"])
                except ValueError:
                    cnt = 1
                current_clue = {
                    "order": len(clues) + 1,
                    "clue": entry["word"],
                    "count": cnt,
                    "found": [],
                    "other_clicks": []
                }
                clues.append(current_clue)
            else:
                current_clue = None
        elif entry["type"] == "guess" and current_clue is not None:
            if entry["result"] == team_tag:
                current_clue["found"].append(entry["word"])
            else:
                current_clue["other_clicks"].append(f"{entry['word']} ({entry['result']})")

    surplus = sum(max(0, len(c["found"]) - c["count"]) for c in clues)
    incomplete = []
    solved = []

    for c in clues:
        deficit = max(0, c["count"] - len(c["found"]))
        if deficit > 0 and surplus > 0:
            absorbed = min(deficit, surplus)
            deficit -= absorbed
            surplus -= absorbed
        if deficit > 0:
            incomplete.append({
                "order": c["order"],
                "clue": c["clue"],
                "count": c["count"],
                "found": c["found"],
                "other_clicks": c["other_clicks"],
                "missing_count": deficit
            })
        else:
            solved.append(c)

    total_missing = sum(item["missing_count"] for item in incomplete)
    return {
        "all_clues": clues,
        "solved": solved,
        "incomplete": incomplete,
        "total_missing": total_missing
    }


def generate_spymaster_clue(board_state, my_team):
    """Genere un indice realiste et adapte au score dans la langue exacte du plateau."""
    all_words = [c["word"] for c in board_state["cards"] if c["word"]]
    unrevealed = [c for c in board_state["cards"] if not c["revealed"] and c["word"]]

    my_words = [c["word"] for c in unrevealed if c["role"] == my_team]
    enemy_team = "blue" if my_team == "red" else "red"
    enemy_words = [c["word"] for c in unrevealed if c["role"] == enemy_team]
    neutral_words = [c["word"] for c in unrevealed if c["role"] == "neutral"]
    assassin_words = [c["word"] for c in unrevealed if c["role"] == "assassin"]
    formatted_logs = [h["formatted"] for h in board_state["history"]]
    board_lang = detect_board_language(all_words)

    if not my_words:
        print("[ESPION] Aucune carte restante de votre equipe detectee.")
        return None

    clue_stats = analyze_team_clues(board_state["history"], my_team)
    enemy_clue_stats = analyze_team_clues(board_state["history"], enemy_team)
    my_count = len(my_words)
    enemy_count = len(enemy_words)
    score_diff = my_count - enemy_count  # > 0 = en retard, < 0 = en avance

    if enemy_count == 1 and my_count >= 2:
        needed_with_bonus = max(1, my_count - 1)
        print(f"[STRATEGIE] SITUATION DESESPEREE : L'adversaire n'a plus qu'1 carte ({enemy_words[0]}). Objectif : finir nos {my_count} cartes ce tour-ci !")
        tactical_instruction = (
            f"ALERTE BALLE DE MATCH ADVERSE (SITUATION DESESPEREE) :\n"
            f"- L'equipe adverse n'a plus qu'1 SEULE CARTE ({enemy_words}) : si tu lui rends la main, elle gagne au tour suivant !\n"
            f"- Il te reste {my_count} carte(s) ({my_words}). Meme si ton Agent trouve {my_count - 1} carte(s) et s'arrete, VOUS PERDEZ.\n"
            f"- REGLE IMPERATIVE DU TOUT POUR LE TOUT : Donne un indice ambitieux avec `count` = {my_count} (ou au minimum `count` = {needed_with_bonus} afin que ton Agent puisse piffer la {my_count}e carte grace a son essai bonus N+1). Accepte un lien large/creatif sur les derniers mots tant que tu evites l'Assassin ({assassin_words}) et la derniere carte adverse ({enemy_words})."
        )
        neutral_rule = "En situation desesperee, un mot NEUTRE en 3e position mentale est acceptable si cela permet de finir maintenant."
    elif score_diff >= 2:
        print(f"[STRATEGIE] EN RETARD ({my_count} vs {enemy_count}) -> Prise de risque offensive (indices a 3 mots) !")
        tactical_instruction = (
            f"MODE RATTRAPAGE OFFENSIF (NOUS SOMMES EN RETARD : {my_count} cartes contre {enemy_count} adverses) :\n"
            f"- Vise en priorite un indice a 3 mots avec une passerelle culturelle, une expression composee exacte ou un lien concret assume.\n"
            f"- Garde un veto absolu sur l'Assassin ({assassin_words}) et les mots adverses ({enemy_words})."
        )
        neutral_rule = "Si un mot NEUTRE apparait dans le Top 2 mental, rejette l'indice."
    elif score_diff <= -2:
        target_hint = 1 if my_count == 1 else 2
        print(f"[STRATEGIE] EN AVANCE ({my_count} vs {enemy_count}) -> Rythme maitrise ({target_hint}-3 mots propres).")
        tactical_instruction = (
            f"MODE AVANCE MAITRISEE (NOUS MENONS : {my_count} cartes contre {enemy_count} adverses) :\n"
            f"- Privilegie la precision (2 mots tres solides, ou {target_hint} mot pour conclure). Ne force pas un 3e mot douteux."
        )
        neutral_rule = "Si un mot NEUTRE apparait dans le Top 2 mental, rejette l'indice ou reduis `count`."
    else:
        print(f"[STRATEGIE] SCORE SERRE ({my_count} vs {enemy_count}) -> Audace calculee (2 ou 3 mots).")
        tactical_instruction = (
            f"MODE NORMAL (SCORE SERRE : {my_count} cartes contre {enemy_count} adverses) :\n"
            f"- Privilegie la precision (2 ou 3 mots solides, concrets ou relies par une expression idiomatique exacte)."
        )
        neutral_rule = "Si un mot NEUTRE apparait dans le Top 2 mental, rejette l'indice ou reduis `count`."

    if clue_stats["incomplete"]:
        incomplete_desc = "\n".join(
            f"  - Tour #{ic['order']} '{ic['clue']} ({ic['count']})' : trouve {ic['found']}, reste {ic['missing_count']} mot(s) cache(s)."
            for ic in clue_stats["incomplete"]
        )
        catchup_instruction = (
            f"INDICES PRECEDENTS INCOMPLETS DETECTES ({clue_stats['total_missing']} mot(s) en attente) :\n"
            f"{incomplete_desc}\n"
            "CONSIGNE : Si un de ces anciens mots s'integre naturellement dans une combinaison avec tes autres mots du tour, inclus-le dans ton nouvel indice et ton `count`. Sinon, laisse-le en `leftover_targets` pour l'essai bonus."
        )
    else:
        catchup_instruction = "AUCUN INDICE INCOMPLET : Tous tes indices precedents ont ete trouves. Laisse `leftover_targets` vide `[]`."

    if enemy_clue_stats["incomplete"]:
        enemy_context = (
            f"INDICES ADVERSES EN COURS ({enemy_team.upper()}) : "
            + ", ".join(f"'{ic['clue']} ({ic['count']})'" for ic in enemy_clue_stats["incomplete"])
            + ". Evite tout indice qui evoquerait leurs cibles."
        )
    else:
        enemy_context = "INDICES ADVERSES : Aucun indice adverse en suspens."

    if board_lang == "FRANÇAIS":
        language_strict_rule = (
            "LANGUE ET ORTHOGRAPHE FRANCAISE STRICTES : Le plateau est en FRANÇAIS. "
            "Utilise UNIQUEMENT un mot francais avec son orthographe francaise officielle (ex: MEDECINE, jamais l'orthographe anglaise MEDICINE). "
            "Interdiction totale des anglicismes ou mots etrangers."
        )
    else:
        language_strict_rule = (
            "LANGUE ET ORTHOGRAPHE ANGLAISE STRICTES : Le plateau est en ANGLAIS. "
            "Utilise UNIQUEMENT un mot anglais avec son orthographe anglaise officielle."
        )

    rejected_feedback = ""

    for attempt in range(4):
        prompt = f"""
Tu es un Maitre-Espion d'elite au jeu Codenames (equipe {my_team.upper()}).
LANGUE OBLIGATOIRE DU PLATEAU : {board_lang}. Tu dois penser et donner ton indice EXCLUSIVEMENT en {board_lang}.

ETAT DU PLATEAU (mots encore caches) :
- TES MOTS A FAIRE DEVINER ({my_count}) : {my_words}
- MOTS ADVERSES ({enemy_count} restant(s) - INTERDICTION ABSOLUE) : {enemy_words}
- MOTS NEUTRES / BLANCS : {neutral_words}
- ASSASSIN (VETO ABSOLU) : {assassin_words}
- TOUS LES MOTS VISIBLES DU PLATEAU : {all_words}
- HISTORIQUE DU GAME LOG : {formatted_logs}

CONTEXTE TACTIQUE :
{tactical_instruction}

SUIVI DES TOURS PRECEDENTS :
{catchup_instruction}

{enemy_context}

SIMULATION ANTI-PIEGES OBLIGATOIRE AVANT DE REPONDRE :
1. Choisis un indice candidat en {board_lang} reliant tes mots cibles par un lien concret, une expression composee exacte (ex: 'rose des sables' pour CHOCOLAT + SABLE) ou une reference culturelle directe.
   - INTERDICTION DES LIENS EN DEUX SAUTS : Chaque mot de `target_words` doit avoir un lien DIRECT avec ton indice (pas de chaine du type "CHAUSSON -> sandale -> plage -> SABLE"). Si un 3e mot necessite une gymnastique mentale, reduis `count` a 2 mots solides.
2. TEST DE POLYSEMIE DE L'ASSASSIN ({assassin_words}) : Examine TOUS les sens possibles du mot Assassin (sens propre, sens figure, expression courante, domaine technique ou botanique).
   - Exemple fatal a eviter : si l'Assassin est BOUTON et que tu donnes PLANTE, un joueur pensera immediatement au 'bouton floral' et cliquera sur l'Assassin !
   - Si l'un des doubles sens de l'Assassin ({assassin_words}) se rattache a ton indice, REJETTE IMMEDIATEMENT cet indice.
3. TEST DU TOP 3 : Regarde TOUS les mots caches du plateau ({my_words + enemy_words + neutral_words + assassin_words}) et classe les 3 mots auxquels un joueur humain penserait EN PREMIER en voyant ton indice.
   - Si l'ASSASSIN ({assassin_words}) ou un MOT ADVERSE ({enemy_words}) apparait dans ce Top 3, REJETTE IMMEDIATEMENT cet indice et cherche un autre angle.
   - {neutral_rule}

REGLES ANTI-TRICHE STRICTES :
- {language_strict_rule}
- UN SEUL MOT : Mot unique, sans espace, tiret, apostrophe ni sigle.
- AUCUNE PARENTE MORPHOLOGIQUE NI INCLUSION : Interdit d'utiliser un mot de la meme famille, meme racine, traduction ou sous-chaine d'un mot du plateau.

{rejected_feedback}

Reponds UNIQUEMENT avec un objet JSON valide, sans texte ni balise markdown autour :
{{
    "clue": "MOT",
    "count": 2,
    "target_words": ["MOT1", "MOT2"],
    "leftover_targets": [],
    "clue_style": "direct, expression-idiomatique, large/thematique ou tout-pour-le-tout",
    "reasoning": "Explication en {board_lang} du test de polysemie de l'Assassin, du Top 3 mental et de la strategie choisie"
}}
"""
        try:
            response = client.chat.completions.create(
                model=MODEL,
                messages=[{"role": "user", "content": prompt}],
                reasoning_effort="low",
                temperature=0.35
            )
            raw_content = response.choices[0].message.content or ""
            decision = extract_json_from_response(raw_content)
        except Exception as e:
            print(f"[GROQ] Reponse invalide ou vide ({e}) -> Nouvel essai ({attempt + 1}/4)...")
            continue

        clue = normalize_word(decision.get("clue", ""))
        is_valid, reason = validate_clue_anti_cheat(clue, all_words)
        if is_valid:
            decision["clue"] = clue
            return decision

        print(f"[ANTI-TRICHE] Indice rejete ({clue}) : {reason} -> Nouvel essai ({attempt + 1}/4)...")
        rejected_feedback = f"ATTENTION : Ton precedent essai '{clue}' a ete rejete : {reason}. Choisis un autre mot completement different en {board_lang}."

    return None


def generate_operative_guesses(board_state, my_team):
    """Securise d'abord les cibles directes du nouvel indice, place le rattrapage en fin et evite l'auto-censure."""
    cards = board_state["cards"]
    history = board_state["history"]
    all_words = [c["word"] for c in cards if c["word"]]
    unrevealed_words = [c["word"] for c in cards if not c["revealed"] and c["word"]]
    formatted_logs = [h["formatted"] for h in history]
    board_lang = detect_board_language(all_words)
    clue_stats = analyze_team_clues(history, my_team)

    latest_clue = clue_stats["all_clues"][-1] if clue_stats["all_clues"] else None
    current_n = latest_clue["count"] if latest_clue else 1
    current_word = latest_clue["clue"] if latest_clue else "INCONNU"

    # 1. Filtrage prudent des indices adverses : jamais d'exclusion sans indice adverse ni sur nos propres cibles
    enemy_team = "blue" if my_team == "red" else "red"
    enemy_clue_stats = analyze_team_clues(history, enemy_team)
    if not enemy_clue_stats["all_clues"]:
        enemy_avoid_rule = (
            f"AUCUN INDICE ADVERSE ENREGISTRE POUR LE MOMENT :\n"
            f"- L'equipe adverse ({enemy_team.upper()}) n'a encore donne aucun indice.\n"
            f"- REGLE ABSOLUE : Laisse `avoided_enemy_words` STRICTEMENT VIDE `[]`."
        )
    elif enemy_clue_stats["incomplete"]:
        enemy_clues_desc = "\n".join(
            f"  - Indice adverse '{ic['clue']} ({ic['count']})' : deja trouve {ic['found']}, reste {ic['missing_count']} mot(s) adverse(s) cache(s)."
            for ic in enemy_clue_stats["incomplete"]
        )
        enemy_avoid_rule = (
            f"FILTRE PRUDENT DES CARTES ADVERSES ({enemy_team.upper()}) :\n"
            f"{enemy_clues_desc}\n"
            f"- Identifie UNIQUEMENT le(s) mot(s) restant(s) dont le lien avec l'indice adverse est 100 % EVIDENT et INDISCUTABLE.\n"
            f"- PRIORITE A TES PROPRES INDICES : Ne mets JAMAIS un mot dans `avoided_enemy_words` s'il correspond aussi a ton propre indice '{current_word}' ou a l'un de tes anciens indices incomplets.\n"
            f"- Si le lien avec l'indice adverse est faible ou discutable, NE L'ECARTE PAS."
        )
    else:
        enemy_avoid_rule = (
            f"TOUS LES INDICES ADVERSES PASSES SONT DEJA RESOLUS : laisse `avoided_enemy_words` vide `[]`."
        )

    # Calcul exact des cartes restantes pour chaque equipe
    first_team = next((h["team"].lower() for h in history if h.get("type") == "clue"), None)
    my_total = 9 if first_team == my_team else (8 if first_team == enemy_team else 9)
    enemy_total = 9 if first_team == enemy_team else (8 if first_team == my_team else 9)

    my_revealed = sum(1 for c in cards if c["revealed"] and c["role"] == my_team)
    enemy_revealed = sum(1 for c in cards if c["revealed"] and c["role"] == enemy_team)
    my_remaining = max(1, my_total - my_revealed)
    enemy_remaining = max(1, enemy_total - enemy_revealed)
    score_diff = my_remaining - enemy_remaining  # > 0 = en retard, < 0 = en avance

    max_allowed_by_rules = current_n + 1
    is_desperate = (enemy_remaining == 1) and (my_remaining <= max_allowed_by_rules) and (my_remaining > current_n)

    past_incomplete = [
        ic for ic in clue_stats["incomplete"]
        if not (latest_clue and ic["clue"] == latest_clue["clue"] and ic["count"] == latest_clue["count"] and len(ic["found"]) == 0)
    ]

    # 2. Regle d'or : securiser d'abord les N mots du nouvel indice, puis placer le rattrapage en N ou N+1
    if is_desperate:
        print(f"[STRATEGIE] SITUATION DESESPEREE : Adversaire a 1 carte restante, nous a {my_remaining} cartes. Activation du pif en N+1 ({my_remaining} essais) !")
        catchup_rule = (
            f"ALERTE BALLE DE MATCH ADVERSE (SITUATION DESESPEREE - TOUT POUR LE TOUT) :\n"
            f"- L'equipe adverse n'a plus qu'1 SEULE CARTE restante : si tu cliques sur End Guessing apres {current_n} mot(s), VOUS PERDEZ AU TOUR SUIVANT.\n"
            f"- Il te reste {my_remaining} carte(s) pour gagner IMMEDIATEMENT ce tour-ci, et les regles t'autorisent jusqu'a {max_allowed_by_rules} essais ({current_n} + 1 bonus).\n"
            f"- CONSIGNE IMPERATIVE : Ta liste `guesses` DOIT contenir EXACTEMENT {my_remaining} mots !\n"
            f"  1. Mets d'abord les {current_n} mots les plus lies a '{current_word} ({current_n})'.\n"
            f"  2. Pour le {my_remaining}e mot (essai bonus N+1), choisis le candidat le plus plausible parmi les mots restants (hors `avoided_enemy_words`)."
        )
    elif past_incomplete:
        past_lines = []
        for ic in past_incomplete:
            failed_str = f" (clics rates : {ic['other_clicks']})" if ic["other_clicks"] else ""
            past_lines.append(
                f"  - '{ic['clue']} ({ic['count']})' : trouve {ic['found']}{failed_str} -> manque {ic['missing_count']} mot(s)."
            )
        past_list = "\n".join(past_lines)
        max_guesses = current_n + 1
        catchup_rule = (
            f"RATTRAPAGE DISPONIBLE (JUSQU'A {max_guesses} CHOIX = {current_n} NOUVEAUX + 1 BONUS N+1) :\n"
            f"Anciens indices incomplets :\n{past_list}\n"
            f"REGLE D'OR DE PRIORITE (ANTI-GASPILLAGE DE TOUR) :\n"
            f"1. PRIORITE AU NOUVEL INDICE : Place EN PREMIER dans `guesses` les {current_n} mots indiscutables du nouvel indice '{current_word} ({current_n})'.\n"
            f"2. POSITION DU RATTRAPAGE : Le mot de rattrapage d'un ancien indice incomplet ne doit JAMAIS passer en position #1 devant une cible sure du nouvel indice (sauf s'il correspond aussi directement au nouvel indice '{current_word}'). Place-le APRES les cibles sures de '{current_word}', en position {current_n} ou {max_guesses}.\n"
            f"3. {'Nous sommes en retard (' + str(my_remaining) + ' vs ' + str(enemy_remaining) + ') : ajoute ce ' + str(max_guesses) + 'e mot de rattrapage des qu une piste credible existe.' if score_diff >= 0 else 'Nous sommes en avance (' + str(my_remaining) + ' vs ' + str(enemy_remaining) + ') : n ajoute ce ' + str(max_guesses) + 'e mot de rattrapage que si le lien est direct et serieux.'}"
        )
    else:
        catchup_rule = (
            f"AUCUN RATTRAPAGE : Tous tes anciens indices ont deja ete resolus a 100 %.\n"
            f"Ne tente AUCUN mot bonus en N+1. Ta liste `guesses` doit contenir STRICTEMENT {current_n} mot(s) maximum pour '{current_word} ({current_n})', tries du plus evident au moins evident."
        )

    prompt = f"""
Tu es Agent dans l'equipe {my_team.upper()} au jeu Codenames.
LANGUE OBLIGATOIRE DU PLATEAU : {board_lang}. Tu dois penser et rediger toute ta reponse EXCLUSIVEMENT en {board_lang}.

SITUATION DU SCORE :
- Cartes restantes pour ton equipe ({my_team.upper()}) : {my_remaining}
- Cartes restantes pour l'adversaire ({enemy_team.upper()}) : {enemy_remaining}

NOUVEL INDICE A RESOUDRE : "{current_word}" pour {current_n} mot(s).
MOTS ENCORE CACHES SUR LE PLATEAU ({len(unrevealed_words)}) : {unrevealed_words}
HISTORIQUE DU GAME LOG : {formatted_logs}

{enemy_avoid_rule}

CONSIGNES IMPERATIVES :
{catchup_rule}

REGLES DE QUALITE :
- Recopie EXACTEMENT l'orthographe des mots telle qu'elle apparait dans `unrevealed_words` (ex: ŒUVRE, TAMBOUR, LUMIÈRE).
- EXPRESSIONS EXACTES ET SENS PREMIERS : Nomme l'expression idiomatique exacte ou le concept reel qui relie l'indice au mot (ex: 'rose des sables' pour SABLE -> CHOCOLAT, ou plage/ponte pour SABLE -> TORTUE). N'invente jamais de formule artificielle ni d'association en deux sauts (ex: "nuit -> cinema -> pop-corn").

Reponds UNIQUEMENT avec un objet JSON valide, sans texte ni balise markdown autour :
{{
    "detected_clue": "{current_word} ({current_n})",
    "catchup_candidates": ["MOT_RATTRAPAGE_EVENTUEL"],
    "avoided_enemy_words": [],
    "catchup_used": true,
    "guesses": ["MOT_NOUVEL_INDICE_1", "MOT_NOUVEL_INDICE_2", "MOT_RATTRAPAGE_EN_FIN"],
    "reasoning": "Justification en {board_lang} de l'ordre choisi (cibles sures du nouvel indice en premier, puis rattrapage eventuel)"
}}
"""
    for attempt in range(3):
        try:
            response = client.chat.completions.create(
                model=MODEL,
                messages=[{"role": "user", "content": prompt}],
                reasoning_effort="low",
                temperature=0.25
            )
            raw_content = response.choices[0].message.content or ""
            return extract_json_from_response(raw_content)
        except Exception as e:
            print(f"[GROQ] Reponse Agent invalide ({e}) -> Nouvel essai ({attempt + 1}/3)...")

    return {"detected_clue": f"{current_word} ({current_n})", "guesses": [], "reasoning": "Impossible d'obtenir une reponse JSON valide."}


def wait_for_game_start(page):
    """Attend automatiquement que la grille de 25 mots soit affichee."""
    print("[AUTO] En attente du lancement de la partie par l'hote...")
    while True:
        dismiss_quick_guide(page)
        state = extract_game_state(page)
        cards = state.get("cards", [])
        if len(cards) == 25 and all(c["word"] for c in cards):
            return state
        time.sleep(0.8)


def wait_for_my_turn(page, cfg, last_acted_clue_idx):
    """Attend uniquement les 4 textes utiles du bandeau superieur."""
    print(f"[AUTO] En attente du tour de {cfg['label']}...")

    while True:
        dismiss_quick_guide(page)
        banner = get_instruction_banner(page)
        state = extract_game_state(page)

        ended, end_msg = check_game_over(state, banner)
        if ended:
            print(f"\n>>> {end_msg} <<<")
            return "GAME_OVER", state, last_acted_clue_idx

        clue_slot = page.locator('section[data-match-slot="clue"]')
        if clue_slot.count() > 0 and clue_slot.is_visible():
            # 1. Spymaster : "Give your operatives a clue"
            if cfg["role"] == "spymaster" and "give your operatives a clue" in banner:
                if clue_slot.locator('input[type="text"]').count() > 0:
                    time.sleep(0.3)
                    return "TURN", extract_game_state(page), last_acted_clue_idx

            # 2. Operative : "Tap on cards you think match the clue"
            if cfg["role"] == "operative" and "tap on cards you think match the clue" in banner:
                end_btn = clue_slot.locator('button[data-slot="tooltip-trigger"]').first
                if end_btn.count() > 0 and end_btn.is_visible() and end_btn.is_enabled():
                    clue_indices = [
                        i for i, h in enumerate(state["history"])
                        if h["type"] == "clue" and h["team"] == cfg["team"].upper()
                    ]
                    if clue_indices and clue_indices[-1] > last_acted_clue_idx:
                        time.sleep(0.3)
                        return "TURN", extract_game_state(page), clue_indices[-1]

        time.sleep(0.6)


def run_bot():
    print("=== DEMARRAGE DU BOT CODENAMES ===")

    # 3 modes de lancement :
    # 1. python codenames_bot.py                     -> demande room puis pseudo
    # 2. python codenames_bot.py zopol-tufik         -> demande pseudo
    # 3. python codenames_bot.py zopol-tufik MyBot   -> connexion directe au lobby
    room_code = sys.argv[1].strip() if len(sys.argv) >= 2 else ""
    pseudo = sys.argv[2].strip() if len(sys.argv) >= 3 else ""

    if not room_code:
        room_code = input("1. Code de la room (ex: dibaf-tohul) : ").strip()
    else:
        print(f"[CLI] Room : {room_code}")

    if not pseudo:
        pseudo = input("2. Pseudo du bot (ex: Bot) : ").strip() or "Bot"
    else:
        print(f"[CLI] Pseudo : {pseudo}")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(viewport={"width": 1366, "height": 820})
        page = context.new_page()

        join_room(page, room_code, pseudo)

        game_number = 1
        while True:
            print(f"\n================ NOUVELLE PARTIE #{game_number} (ROOM: {room_code}) ================")
            role_code = ""
            while role_code not in list(ROLE_CONFIG.keys()) + ["QUIT"]:
                role_code = input(
                    "Choisissez le role du bot pour cette partie (OR, OB, SR, SB) ou 'QUIT' pour quitter : "
                ).strip().upper()

            if role_code == "QUIT":
                print("[ARRET] Fermeture du bot.")
                break

            cfg = ROLE_CONFIG[role_code]
            select_role_in_lobby(page, role_code)

            initial_state = wait_for_game_start(page)
            display_game_state(initial_state, title=f"PARTIE #{game_number} - ANALYSE INITIALE")

            banner = get_instruction_banner(page)
            ended, end_msg = check_game_over(initial_state, banner)
            if ended:
                print(f"\n>>> {end_msg} <<<")
                game_number += 1
                continue

            turn_number = 1
            last_acted_clue_idx = -1
            pending_spymaster_decision = None
            pending_history_len = -1

            while True:
                status, state, last_acted_clue_idx = wait_for_my_turn(page, cfg, last_acted_clue_idx)
                if status == "GAME_OVER":
                    print(f"[PARTIE #{game_number}] Retour automatique au choix du role...")
                    break

                ok = display_game_state(state, title=f"PARTIE #{game_number} - TOUR {turn_number}")
                if not ok:
                    time.sleep(0.8)
                    continue

                if cfg["role"] == "spymaster":
                    current_history_len = len(state["history"])
                    if pending_spymaster_decision and pending_history_len == current_history_len:
                        print(f"[RETRY] Nouvelle tentative de validation pour l'indice '{pending_spymaster_decision['clue']}' ({pending_spymaster_decision['count']}) sans rappeler Groq...")
                        decision = pending_spymaster_decision
                    else:
                        print(f"[GROQ] Reflexion en cours avec {MODEL}...")
                        decision = generate_spymaster_clue(state, cfg["team"])

                    if decision:
                        print("\n>>> ACTION SPYMASTER <<<")
                        print(f"    INDICE  : {decision['clue']}")
                        print(f"    NOMBRE  : {decision['count']}")
                        print(f"    CIBLES  : {', '.join(decision['target_words'])}")
                        if decision.get("leftover_targets"):
                            print(f"    RATTRAPAGE (ancien indice) : {', '.join(decision['leftover_targets'])}")
                        print(f"    STYLE   : {decision.get('clue_style', 'standard')}")
                        print(f"    LOGIQUE : {decision['reasoning']}")

                        submitted = submit_spymaster_clue(page, decision["clue"], decision["count"])
                        if submitted:
                            pending_spymaster_decision = None
                            pending_history_len = -1
                        else:
                            pending_spymaster_decision = decision
                            pending_history_len = current_history_len
                        time.sleep(1.0)
                    else:
                        print("[ERREUR] Impossible de generer un indice valide apres 4 tentatives.")
                else:
                    print(f"[GROQ] Reflexion en cours avec {MODEL}...")
                    decision = generate_operative_guesses(state, cfg["team"])
                    print("\n>>> ACTION OPERATIVE <<<")
                    print(f"    INDICE LU : {decision.get('detected_clue', 'Non precise')}")
                    if decision.get("catchup_candidates"):
                        print(f"    RATTRAPAGE VISÉ : {', '.join(decision['catchup_candidates'])}")
                    if decision.get("avoided_enemy_words"):
                        print(f"    EVITES (ADV) : {', '.join(decision['avoided_enemy_words'])}")
                    print(f"    MOTS      : {' -> '.join(decision.get('guesses', []))}")
                    print(f"    LOGIQUE   : {decision.get('reasoning', '')}")

                    game_ended_on_move = execute_operative_guesses(page, decision.get("guesses", []), cfg["team"])
                    if game_ended_on_move:
                        print(f"[PARTIE #{game_number}] Retour automatique au choix du role...")
                        break
                    time.sleep(1.0)

                turn_number += 1

            game_number += 1


if __name__ == "__main__":
    run_bot()