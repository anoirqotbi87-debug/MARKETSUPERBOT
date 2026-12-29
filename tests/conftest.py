"""Isolation de la suite de tests vis-a-vis des artefacts de production.

Les tests d'API instancient l'application FastAPI : son lifespan ajoute un
``FileHandler`` sur ``settings.log_file`` (par defaut ``logs/bot.log``). Sans
isolation, chaque execution de pytest ecrit donc des evenements simules
(kill-switch, resets d'ancres, erreurs injectees) dans le meme fichier que le
bot live ; or le dashboard suit ce fichier en continu (``_tail_log_file``) et
les affiche comme des evenements reels dans la page Logs & Terminal.

On redirige ici le log applicatif des tests vers un dossier temporaire. Les
tests qui veulent verifier le parsing de log creent deja leur propre fichier
temporaire, ils ne sont pas affectes.
"""

import os

import pytest


@pytest.fixture(scope="session", autouse=True)
def isolate_application_log(tmp_path_factory):
    """Redirige ``LOG_FILE`` vers un fichier temporaire pour toute la session."""
    log_dir = tmp_path_factory.mktemp("msb-test-logs")
    log_path = log_dir / "pytest-bot.log"
    os.environ["LOG_FILE"] = str(log_path)
    return str(log_path)
