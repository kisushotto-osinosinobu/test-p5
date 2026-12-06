"""Read live single-run costs for all stamina cards without starting combat."""

import threading

from gui.backend import Backend
from gui.settings import load_settings


def main():
    cancel = threading.Event()
    settings = load_settings()
    backend = Backend()
    backend.ensure_connection(
        settings["adb"], settings["address"], cancel, print
    )
    backend.ensure_main_menu(cancel, print)
    result_path = backend.run_stamina_cost_audit(cancel, print)
    backend.verify_main_menu_with_escape(cancel, print)
    print(f"核验记录：{result_path}")


if __name__ == "__main__":
    main()
