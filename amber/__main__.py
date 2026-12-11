import argparse
import contextlib
import os
import sys


def _load_openbb() -> None:
    """Import OpenBB on the MAIN thread before the UI starts.

    On the first run (or after installing/removing an OpenBB extension) OpenBB
    rebuilds itself, and that build calls signal.signal(), which Python only
    allows on the main thread. The app's data workers run in background threads,
    so the import has to happen here first; later imports just reuse the module.
    """
    import time

    if sys.stderr.isatty():  # never write to stdout: `textual serve` uses it
        print("Loading OpenBB… (first run builds it, can take a minute)", file=sys.stderr, flush=True)
    # `textual serve` starts one app process per browser tab/refresh, so two can try to
    # build at once; OpenBB then refuses the second. Wait for the other build to finish.
    deadline = time.monotonic() + 300
    while True:
        try:
            # OpenBB prints build progress; keep stdout clean for `textual serve`'s protocol
            with contextlib.redirect_stdout(sys.stderr):
                from openbb import obb  # noqa: F401
            return
        except Exception as e:  # noqa: BLE001 - the app shows the error in its status bar
            if "Another build process" in str(e) and time.monotonic() < deadline:
                time.sleep(3)
                continue
            print(f"OpenBB failed to load: {e}", file=sys.stderr, flush=True)
            return


def main() -> None:
    p = argparse.ArgumentParser(prog="amber", description="Black & amber market terminal")
    p.add_argument("--demo", action="store_true",
                   help="use synthetic offline data (no network needed)")
    p.add_argument("command", nargs="*", help="command to run at start, e.g. NVDA GP")
    a = p.parse_args()
    demo = a.demo or os.environ.get("AMBER_DEMO") == "1"
    if not demo:
        _load_openbb()
    from .app import AmberApp
    AmberApp(demo=demo, start=" ".join(a.command) or None).run()


if __name__ == "__main__":
    main()
