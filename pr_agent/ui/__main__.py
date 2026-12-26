import sys

try:
    from pr_agent.status_ui import main
except ImportError as exc:
    print(
        "Tkinter is required for the status view and was not available: "
        f"{exc}",
        file=sys.stderr,
    )
    raise SystemExit(1)

raise SystemExit(main())
