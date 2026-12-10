import sqlite3
from pathlib import Path
from types import SimpleNamespace

import anthropic
import httpx
import pytest

from candidatures.config import Lieu, Poste, Profil, ProfilInvalide
from candidatures.modeles import Contrat, Notation
from candidatures.notation import NotationImpossible, construire_systeme, cout_usd, lire_cv, noter_offre

def pdf_minimal(texte: str) -> bytes:
    flux = f"BT /F1 12 Tf 10 50 Td ({texte}) Tj ET".encode()
    objets = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
              b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 100]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
              b"<</Length %d>>stream\n" % len(flux) + flux + b"\nendstream",
              b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    sortie, positions = b"%PDF-1.4\n", []
    for i, o in enumerate(objets, 1):
        positions.append(len(sortie))
        sortie += b"%d 0 obj" % i + o + b"endobj\n"
    xref = len(sortie)
    sortie += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objets) + 1)
    sortie += b"".join(b"%010d 00000 n \n" % p for p in positions)
    sortie += b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(objets) + 1, xref)
    return sortie


def usage(i=1000, o=100, cr=0):
    return SimpleNamespace(input_tokens=i, output_tokens=o, cache_read_input_tokens=cr, cache_creation_input_tokens=0)


class ClientFactice:
    def __init__(self, reponse=None, erreur=None):
        self.appels = []
        self.messages = SimpleNamespace(parse=self._parse)
        self.reponse, self.erreur = reponse, erreur

    def _parse(self, **kw):
        self.appels.append(kw)
        if self.erreur:
            raise self.erreur
        return self.reponse


def ligne_offre():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    return c.execute("SELECT 'Dev Python' intitule, 'ACME' entreprise, 'Lyon' lieu, 'CDI' contrat, 40000 salaire_min, "
                     "NULL salaire_max, 'INCONNU' teletravail, 'Une description' description").fetchone()


@pytest.fixture
def profil():
    return Profil(postes=[Poste(intitule="dev python")], mots_cles_obligatoires=["django"],
                  lieu=Lieu(ville="Lyon", code_postal="69001"), contrats=[Contrat.CDI], cv=Path("cv"),
                  recherche="Une petite équipe")


def test_noter_offre_ok():
    n = Notation(score=82, resume="Bon match", points_forts=["Python"], manques=["Anglais"])
    client = ClientFactice(SimpleNamespace(stop_reason="end_turn", parsed_output=n, usage=usage()))
    notation, cout = noter_offre(client, "claude-haiku-5-5", "SYS", ligne_offre())
    assert notation.score == 82 and cout == pytest.approx(1000 * 0.10 / 1e6 + 100 * 0.50 / 1e6)
    appel = client.appels[0]
    assert appel["model"] == "claude-haiku-5-5" and appel["output_format"] is Notation
    assert appel["system"][0]["cache_control"] == {"type": "ephemeral"} and appel["system"][0]["text"] == "SYS"
    assert "Dev Python" in appel["messages"][0]["content"] and "Une description" in appel["messages"][0]["content"]


def test_score_borne():
    n = Notation(score=140, resume="r", points_forts=[], manques=[])
    client = ClientFactice(SimpleNamespace(stop_reason="end_turn", parsed_output=n, usage=usage()))
    assert noter_offre(client, "claude-haiku-5-5", "S", ligne_offre())[0].score == 100


def test_refus_leve_notation_impossible():
    client = ClientFactice(SimpleNamespace(stop_reason="refusal", parsed_output=None, usage=usage()))
    with pytest.raises(NotationImpossible):
        noter_offre(client, "claude-haiku-5-5", "S", ligne_offre())


def test_sortie_invalide_leve_notation_impossible():
    client = ClientFactice(SimpleNamespace(stop_reason="max_tokens", parsed_output=None, usage=usage()))
    with pytest.raises(NotationImpossible):
        noter_offre(client, "claude-haiku-5-5", "S", ligne_offre())


@pytest.mark.parametrize("erreur", [
    anthropic.RateLimitError("trop", response=httpx.Response(429, request=httpx.Request("POST", "https://x")), body=None),
    anthropic.APIConnectionError(request=httpx.Request("POST", "https://x")),
])
def test_erreur_api_leve_notation_impossible(erreur):
    with pytest.raises(NotationImpossible):
        noter_offre(ClientFactice(erreur=erreur), "claude-haiku-5-5", "S", ligne_offre())


def test_cout_modele_inconnu():
    assert cout_usd(usage(), "modele-inconnu") == 0.0


def test_construire_systeme(profil):
    s = construire_systeme(profil, "CV DE JEAN")
    assert "CV DE JEAN" in s and "dev python" in s and "django" in s and "Une petite équipe" in s


def test_lire_cv_pdf(tmp_path):
    f = tmp_path / "cv.pdf"
    f.write_bytes(pdf_minimal("Jean Python Dev"))
    assert "Jean Python Dev" in lire_cv(f)


def test_lire_cv_texte(tmp_path):
    f = tmp_path / "cv.md"
    f.write_text("# Jean\nPython")
    assert "Python" in lire_cv(f)


def test_lire_cv_absent(tmp_path):
    with pytest.raises(ProfilInvalide):
        lire_cv(tmp_path / "rien.pdf")


def test_sortie_json_invalide_validation_error():
    import pydantic

    def leve():
        try:
            Notation.model_validate_json('{"score": 5')
        except pydantic.ValidationError as e:
            return e
    with pytest.raises(NotationImpossible):
        noter_offre(ClientFactice(erreur=leve()), "claude-haiku-5-5", "S", ligne_offre())


def lignes(n=3):
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    return [c.execute("SELECT ? id, ? intitule, 'ACME' entreprise, 'Lyon' lieu, 'CDI' contrat, NULL salaire_min, "
                      "NULL salaire_max, 'INCONNU' teletravail, 'desc' description", (i, f"Poste {i}")).fetchone()
            for i in range(1, n + 1)]


def faux_appeler(notes, cout=0.003, appels=None):
    from candidatures.notation import NotesLot

    def f(invite, systeme, schema, modele, **kw):
        if appels is not None:
            appels.append((invite, systeme, schema, modele))
        return NotesLot(notes=notes), cout
    return f


def note(i, score=70):
    from candidatures.notation import NoteOffre
    return NoteOffre(id=i, score=score, resume="r", points_forts=[], manques=[])


def test_lot_ids_inconnus_ignores_et_oublis():
    from candidatures.notation import noter_lot_claude_code
    r = noter_lot_claude_code("claude-haiku-5-5", "sys", lignes(), appeler=faux_appeler([note(1), note(3), note(99)]))
    assert set(r) == {1, 3}
    assert r[1][1] == pytest.approx(0.0015) and isinstance(r[1][0], Notation) and r[1][0].score == 70


def test_lot_invite_contient_chaque_offre():
    from candidatures.notation import NotesLot, noter_lot_claude_code
    appels = []
    noter_lot_claude_code("claude-haiku-5-5", "sys", lignes(), appeler=faux_appeler([], appels=appels))
    invite, systeme, schema, modele = appels[0]
    assert "id : 2" in invite and "Poste 1" in invite and "Poste 3" in invite
    assert systeme == "sys" and schema is NotesLot and modele == "claude-haiku-5-5"


def test_lot_score_borne():
    from candidatures.notation import noter_lot_claude_code
    r = noter_lot_claude_code("m", "s", lignes(1), appeler=faux_appeler([note(1, 140)]))
    assert r[1][0].score == 100


def test_systeme_mentionne_stage(profil):
    from candidatures.config import Stage
    p = profil.model_copy(update={"stage": Stage(debut="2027-04", duree_mois=6)})
    s = construire_systeme(p, "cv")
    assert "## Stage recherché" in s and "2027-04" in s and "6 mois" in s


def test_systeme_sans_stage_inchange(profil):
    assert "Stage recherché" not in construire_systeme(profil, "cv")


def test_lot_recopie_contrat_lieu_salaire():
    from candidatures.notation import NoteOffre, noter_lot_claude_code
    n = NoteOffre(id=1, score=60, resume="r", points_forts=[], manques=[], contrat="STAGE", lieu="Lyon",
                  salaire="1 300 €/mois")
    r = noter_lot_claude_code("m", "s", lignes(1), appeler=faux_appeler([n]))
    notation = r[1][0]
    assert (notation.contrat, notation.lieu, notation.salaire) == ("STAGE", "Lyon", "1 300 €/mois")


def test_champs_infos_facultatifs():
    from candidatures.modeles import Notation
    n = Notation.model_validate_json('{"score": 5, "resume": "r", "points_forts": [], "manques": []}')
    assert n.contrat is None and n.lieu is None and n.salaire is None


def test_systeme_demande_contrat_lieu_salaire(profil):
    s = construire_systeme(profil, "cv")
    assert "`contrat`" in s and "`lieu`" in s and "`salaire`" in s
