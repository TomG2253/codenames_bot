import sys
import time
import subprocess

DEFAULT_ROOM = "code_room"  # Remplacez par le code de la room par defaut si aucun argument n'est fourni
PSEUDOS = ["Bot1", "Bot2", "Bot3", "Bot4"]  # Le nombre de pseudos dans cette liste definit le nombre de bots lances


def main():
    room_code = sys.argv[1].strip() if len(sys.argv) >= 2 else DEFAULT_ROOM
    print(f"Lancement de {len(PSEUDOS)} bot(s) pour la room '{room_code}'...")

    for pseudo in PSEUDOS:
        cmd = [sys.executable, "codenames_bot.py", room_code, pseudo]
        subprocess.Popen(cmd, creationflags=subprocess.CREATE_NEW_CONSOLE)
        print(f"  -> Terminal ouvert : python codenames_bot.py {room_code} {pseudo}")
        time.sleep(0.5)


if __name__ == "__main__":
    main()