from datetime import datetime

import pytest

from candidatures.db import connecter
from candidatures.modeles import Contrat, Offre


@pytest.fixture
def conn(tmp_path):
    c = connecter(tmp_path / "t.db")
    yield c
    c.close()


@pytest.fixture
def offre():
    return Offre(
        source="france_travail", source_id="1", url="https://ft/1",
        intitule="Développeur Python H/F", description="Super poste",
        entreprise="ACME", lieu="69 - Lyon", contrat=Contrat.CDI,
        date_publication=datetime(2026, 11, 30),
    )
