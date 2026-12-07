"""`python -m orionparser.engine` starts the resident Tri-View engine on stdio.

Tri-View settings (.vscode/settings.json):

    "triview.engine.mode": "auto",
    "triview.engine.command": ["-m", "orionparser.engine"],
    "triview.python.path": "python"
"""
from .server import main

if __name__ == "__main__":
    main()
