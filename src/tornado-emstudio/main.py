"""Tornado EMStudio: interfaccia grafica per openEMS (tema HP 9845C)."""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Eseguibile installato: openEMS e' nella cartella 'openEMS' accanto all'exe. L'impostazione vale
# anche per il processo figlio che esegue la simulazione.
if getattr(sys, "frozen", False) and not os.environ.get("OPENEMS_PATH"):
    _b = os.path.join(os.path.dirname(sys.executable), "openEMS")
    if os.path.isdir(_b):
        os.environ["OPENEMS_PATH"] = _b


def _run_script(argv: list) -> int:
    """Modo interno dell'exe compilato: esegue lo script simula.py generato (nessun Python esterno)."""
    import runpy
    script = argv[0]
    sys.argv = [script] + argv[1:]
    sys.path.insert(0, os.path.dirname(os.path.abspath(script)))
    runpy.run_path(script, run_name="__main__")
    return 0


from emstudio import __version__  # noqa: E402


def main() -> int:
    if len(sys.argv) > 2 and sys.argv[1] == "--emstudio-run":
        return _run_script(sys.argv[2:])
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("progetto", nargs="?", help="file .emsp.json da aprire")
    ap.add_argument("--no-crt", action="store_true", help="senza effetto CRT")
    ap.add_argument("--no-splash", action="store_true", help="senza schermata di avvio")
    a, rest = ap.parse_known_args()
    from emstudio.branding import app_icon
    from emstudio.gui.mainwindow import MainWindow
    from emstudio.splash import SplashScreen
    from tornado_ui.app import run_app

    def factory():
        t0 = time.monotonic()
        sp = None
        if not a.no_splash:
            sp = SplashScreen(__version__)
            sp.show()
            sp.set_progress(0.05, "Avvio Tornado EMStudio…")
        w = MainWindow()
        w.setWindowIcon(app_icon())
        if a.progetto:
            w.exec_command(f'APRI "{a.progetto}"')
        if sp:
            sp.run(seconds=10.0, t0=t0)
        return w

    return run_app(factory, "Tornado EMStudio", __version__, crt=not a.no_crt, argv=[sys.argv[0]] + rest)


if __name__ == "__main__":
    sys.exit(main())
