from dataclasses import replace

from candidatures.config import Settings
from candidatures.db import offres_pour_email, debut_execution, enregistrer_notation, enregistrer_offre, marquer_filtre, obtenir_offre
from candidatures.email_resume import construire_email, envoyer_resume
from candidatures.modeles import Notation


def ajouter(conn, offre, e, score, sid):
    i, _ = enregistrer_offre(conn, replace(offre, source_id=sid, url=f"https://origine/{sid}"), None, e)
    marquer_filtre(conn, i, [])
    enregistrer_notation(conn, i, Notation(score=score, resume=f"Résumé {sid}", points_forts=["Python"], manques=["Anglais"]), 0)
    return i


def test_aucun_email_si_rien():
    assert construire_email([], {}, 8765, "a@x", "b@x") is None


def test_contenu_et_lien_principal(conn, offre):
    e = debut_execution(conn)
    i = ajouter(conn, offre, e, 85, "1")
    row = obtenir_offre(conn, i)
    msg = construire_email([row], {i: [("france_travail", "https://origine/1")]}, 8765, "a@x", "b@x")
    assert msg["Subject"] == "Assistant Candidatures : 1 nouvelle(s) offre(s) — meilleur score 85"
    assert msg["From"] == "a@x" and msg["To"] == "b@x"
    html = msg.get_body(("html",)).get_content()
    assert html.index("https://origine/1") < html.index("http://localhost:8765/offre/")
    for attendu in ["85", "Développeur Python", "ACME", "Résumé 1", "Python", "Anglais", "CDI"]:
        assert attendu in html
    assert "https://origine/1" in msg.get_body(("plain",)).get_content()


def test_entreprise_non_communiquee(conn, offre):
    e = debut_execution(conn)
    i = ajouter(conn, replace(offre, entreprise=None), e, 80, "1")
    msg = construire_email([obtenir_offre(conn, i)], {i: [("x", "https://o")]}, 8765, "a@x", "b@x")
    assert "Entreprise non communiquée" in msg.get_body(("html",)).get_content()


def test_tri_par_score(conn, offre):
    e = debut_execution(conn)
    a = ajouter(conn, offre, e, 72, "a")
    b = ajouter(conn, offre, e, 95, "b")
    msg = construire_email([obtenir_offre(conn, a), obtenir_offre(conn, b)],
                           {a: [("x", "https://origine/a")], b: [("x", "https://origine/b")]}, 8765, "a@x", "b@x")
    html = msg.get_body(("html",)).get_content()
    assert html.index("https://origine/b") < html.index("https://origine/a")
    assert "meilleur score 95" in msg["Subject"]


class SMTPFactice:
    envoyes = []

    def __init__(self, hote, port):
        assert (hote, port) == ("smtp.gmail.com", 465)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def login(self, u, p):
        self.identifiants = (u, p)

    def send_message(self, msg):
        SMTPFactice.envoyes.append(msg)


def test_envoyer_resume_jamais_deux_fois(conn, offre, monkeypatch, tmp_path):
    monkeypatch.setattr("candidatures.email_resume.smtplib.SMTP_SSL", SMTPFactice)
    SMTPFactice.envoyes = []
    s = Settings(data_dir=tmp_path, smtp_user="a@x", smtp_app_password="p", email_dest="b@x")
    e1 = debut_execution(conn)
    ajouter(conn, offre, e1, 90, "1")
    assert envoyer_resume(conn, s) is True
    e2 = debut_execution(conn)
    assert envoyer_resume(conn, s) is False and len(SMTPFactice.envoyes) == 1
    ajouter(conn, offre, e2, 75, "2")
    assert envoyer_resume(conn, s) is True
    html = SMTPFactice.envoyes[1].get_body(("html",)).get_content()
    assert "https://origine/2" in html and "https://origine/1" not in html


def test_offre_notee_apres_sa_detection_est_envoyee(conn, offre):
    from candidatures.db import marquer_filtre as mf
    e1 = debut_execution(conn)
    i, _ = enregistrer_offre(conn, offre, None, e1)
    mf(conn, i, [])
    debut_execution(conn)
    enregistrer_notation(conn, i, Notation(score=90, resume="r", points_forts=[], manques=[]), 0)
    assert [r["id"] for r in offres_pour_email(conn, 70)] == [i]


def test_lien_javascript_neutralise(conn, offre):
    e = debut_execution(conn)
    i = ajouter(conn, offre, e, 85, "1")
    msg = construire_email([obtenir_offre(conn, i)], {i: [("x", "javascript:alert(1)")]}, 8765, "a@x", "b@x")
    assert "javascript:" not in msg.get_body(("html",)).get_content()


def test_envoyer_resume_sans_smtp(conn, offre, tmp_path):
    e = debut_execution(conn)
    ajouter(conn, offre, e, 90, "1")
    assert envoyer_resume(conn, Settings(data_dir=tmp_path)) is False
