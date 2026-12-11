import argparse
import os


def main() -> None:
    p = argparse.ArgumentParser(prog="amber", description="Black & amber market terminal")
    p.add_argument("--demo", action="store_true",
                   help="use synthetic offline data (no network needed)")
    p.add_argument("command", nargs="*", help="command to run at start, e.g. NVDA GP")
    a = p.parse_args()
    demo = a.demo or os.environ.get("AMBER_DEMO") == "1"
    from .app import AmberApp
    AmberApp(demo=demo, start=" ".join(a.command) or None).run()


if __name__ == "__main__":
    main()
