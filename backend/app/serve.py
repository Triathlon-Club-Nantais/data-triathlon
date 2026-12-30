"""Démarrage d'un service : les migrations, puis le serveur, dans un seul processus (#2132).

`python -m app.serve --host 0.0.0.0 --port $PORT`, depuis `backend/`. Les arguments sont
ceux de `uvicorn`. Un échec de migration arrête le processus avant tout serveur.
"""
import sys

from alembic.config import main as alembic_main
from uvicorn.main import main as uvicorn_main


def main() -> None:
    # Les deux points d'entrée des commandes elles-mêmes : journaux, codes de sortie
    # et signaux restent ceux de `alembic upgrade head` puis `uvicorn`.
    alembic_main(argv=["upgrade", "head"])
    uvicorn_main(["app.main:app", *sys.argv[1:]])


if __name__ == "__main__":
    main()
