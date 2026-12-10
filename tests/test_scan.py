from dataclasses import replace
from pathlib import Path

import pytest

from candidatures.config import Lieu, Poste, Profil
from candidatures.db import lister_ecartees, lister_offres, obtenir_offre
from candidatures.modeles import Contrat, Notation, Offre
from candidatures.notation import NotationImpossible
from candidatures.scan import executer_scan

O1 = Offre("ok", "1", "https://o/1", "Développeur Python", "d", entreprise="ACME", lieu="Lyon", contrat=Contrat.CDI)


class SourceOK:
    def __init__(self, offres, nom="ok"):
        self.offres, self.nom = offres, nom

    def recuperer(self, profil):
        return list(self.offres)


class SourceQuiPlante:
    nom = "plante"

    def recuperer(self, profil):
        raise RuntimeError("401 Unauthorized")


class GeoFactice:
    def __init__(self):
        self.demandes = []

    def localiser(self, texte):
        self.demandes.append(texte)
        return {"Lyon": (45.76, 4.84), "Paris": (48.86, 2.35)}.get(texte)


class Noteur:
    def __init__(self, echoue=False):
        self.echoue, self.appels = echoue, 0

    def __call__(self, row):
        self.appels += 1
        if self.echoue:
            raise NotationImpossible("panne")
        return Notation(score=80, resume="r", points_forts=[], manques=[]), 0.001


@pytest.fixture
def profil():
    return Profil(postes=[Poste(intitule="développeur python")], lieu=Lieu(ville="Lyon", code_postal="69001", rayon_km=30),
                  contrats=[Contrat.CDI], cv=Path("cv"))


def scan(conn, profil, sources, noteur, plafond=100, geo=None):
    return executer_scan(conn, profil, sources, geo or GeoFactice(), noteur, plafond, position_profil=(45.76, 4.84))


def test_source_en_echec_n_arrete_pas_les_autres(conn, profil):
    r = scan(conn, profil, [SourceQuiPlante(), SourceOK([O1])], Noteur())
    assert r.par_source["plante"].startswith("Erreur") and "401" in r.par_source["plante"]
    assert r.par_source["ok"] == 1 and r.nouvelles == 1 and r.notees == 1


def test_geolocalise_et_ecarte_trop_loin(conn, profil):
    loin = replace(O1, source_id="2", lieu="Paris")
    r = scan(conn, profil, [SourceOK([O1, loin])], Noteur())
    assert r.retenues == 1
    assert [x["source_id"] for x in lister_ecartees(conn)] == ["2"]
    assert obtenir_offre(conn, 1)["lieu_verifie"] == 1


def test_lieu_non_verifie(conn, profil):
    flou = replace(O1, lieu="France")
    scan(conn, profil, [SourceOK([flou])], Noteur())
    assert obtenir_offre(conn, 1)["lieu_verifie"] == 0 and len(lister_offres(conn)) == 1


def test_coordonnees_source_conservees(conn, profil):
    geo = GeoFactice()
    scan(conn, profil, [SourceOK([replace(O1, lat=45.7, lon=4.8)])], Noteur(), geo=geo)
    assert geo.demandes == [] and obtenir_offre(conn, 1)["lieu_verifie"] == 1


def test_echec_notation_retente_au_scan_suivant(conn, profil):
    r1 = scan(conn, profil, [SourceOK([O1])], Noteur(echoue=True))
    assert r1.echecs_notation == 1 and r1.notees == 0
    r2 = scan(conn, profil, [SourceOK([O1])], Noteur())
    assert r2.notees == 1


def test_plafond_respecte(conn, profil):
    offres = [replace(O1, source_id=str(i), entreprise=f"E{i}") for i in range(5)]
    n = Noteur()
    r = scan(conn, profil, [SourceOK(offres)], n, plafond=2)
    assert r.notees == 2 and r.plafond_atteint and n.appels == 2
    r2 = scan(conn, profil, [SourceOK(offres)], Noteur(), plafond=2)
    assert r2.notees == 0 and r2.plafond_atteint


def test_echecs_ne_consomment_pas_le_plafond(conn, profil):
    offres = [replace(O1, source_id=str(i), entreprise=f"E{i}") for i in range(3)]
    scan(conn, profil, [SourceOK(offres)], Noteur(echoue=True), plafond=2)
    assert scan(conn, profil, [SourceOK(offres)], Noteur(), plafond=2).notees == 2


def test_relance_meme_jour_ne_renote_pas(conn, profil):
    scan(conn, profil, [SourceOK([O1])], Noteur())
    n = Noteur()
    r2 = scan(conn, profil, [SourceOK([O1])], n)
    assert r2.nouvelles == 0 and r2.notees == 0 and n.appels == 0


def test_offre_ecartee_non_notee(conn, profil):
    n = Noteur()
    r = scan(conn, profil, [SourceOK([replace(O1, intitule="Comptable")])], n)
    assert r.retenues == 0 and n.appels == 0


def test_cout_cumule(conn, profil):
    r = scan(conn, profil, [SourceOK([O1, replace(O1, source_id="2", entreprise="B")])], Noteur())
    assert r.cout_usd == pytest.approx(0.002)


def test_erreur_inattendue_du_noteur_ne_plante_pas(conn, profil):
    def noteur(row):
        raise RuntimeError("imprévu")
    r = scan(conn, profil, [SourceOK([O1])], noteur)
    assert r.echecs_notation == 1


def test_offre_malformee_n_arrete_pas_le_scan(conn, profil):
    mauvaise = replace(O1, source_id="bad", description=None)
    bonne = replace(O1, source_id="good", entreprise="B")
    r = scan(conn, profil, [SourceOK([mauvaise, bonne])], Noteur())
    assert r.offres_en_erreur == 1 and r.nouvelles == 1 and r.notees == 1


class SourcePlafond:
    nom = "ent:PME"

    def recuperer(self, profil):
        from candidatures.sources.generique import PlafondAtteint
        raise PlafondAtteint("plafond")


def test_plafond_extraction_n_arrete_pas_le_scan(conn, profil):
    r = scan(conn, profil, [SourcePlafond(), SourceOK([O1])], Noteur())
    assert r.par_source["ent:PME"] == "Reportée (plafond d'extraction atteint)" and r.nouvelles == 1


def test_filtre_intitule_desactive_pour_pme(conn, profil):
    pme = SourceOK([replace(O1, intitule="Chargé d'affaires")], nom="pme")
    pme.filtre_intitule = False
    gg = SourceOK([replace(O1, source_id="2", intitule="Chargé d'affaires", entreprise="GG")], nom="gg")
    r = scan(conn, profil, [pme, gg], Noteur())
    assert r.retenues == 1 and [x["entreprise"] for x in lister_offres(conn)] == ["ACME"]


def test_cout_et_resultat_registre(conn, profil):
    from candidatures.registre import Categorie, StatutEntreprise, ajouter_entreprise, obtenir_entreprise
    i = ajouter_entreprise(conn, "GG", "https://gg.fr", Categorie.GRAND_GROUPE, StatutEntreprise.SUIVIE, "liste")
    s = SourceOK([O1], nom="ent:GG")
    s.entreprise_id, s.cout_usd = i, 0.5
    plante = SourceQuiPlante()
    plante.entreprise_id = ajouter_entreprise(conn, "P", "https://p.fr", Categorie.PME, StatutEntreprise.SUIVIE, "manuelle")
    r = scan(conn, profil, [s, plante], Noteur())
    assert r.cout_usd == pytest.approx(0.5 + 0.001)
    assert obtenir_entreprise(conn, i)["dernier_resultat"] == "1 offre(s)"
    assert obtenir_entreprise(conn, plante.entreprise_id)["dernier_resultat"].startswith("Erreur")


def offres_n(n):
    return [replace(O1, source_id=str(i), url=f"https://o/{i}", lieu="Lyon", entreprise=f"E{i}") for i in range(n)]


class NoteurLot:
    def __init__(self, oublier=(), exception=None):
        self.lots, self.oublier, self.exception = [], set(oublier), exception

    def __call__(self, rows):
        self.lots.append(len(rows))
        if self.exception:
            raise self.exception
        return {r["id"]: (Notation(score=80, resume="r", points_forts=[], manques=[]), 0.001)
                for r in rows if r["id"] not in self.oublier}


def scan_lot(conn, profil, sources, noteur_lot, plafond=150):
    return executer_scan(conn, profil, sources, GeoFactice(), None, plafond, position_profil=(45.76, 4.84),
                         noteur_lot=noteur_lot, taille_lot=15)


def test_notation_par_lots(conn, profil):
    n = NoteurLot(oublier={3})
    r = scan_lot(conn, profil, [SourceOK(offres_n(20))], n)
    assert n.lots == [15, 5] and r.notees == 19 and r.echecs_notation == 0
    assert obtenir_offre(conn, 3)["score"] is None


def test_lot_en_erreur(conn, profil):
    from candidatures.claude_code import ClaudeCodeIndisponible
    r = scan_lot(conn, profil, [SourceOK(offres_n(20))], NoteurLot(exception=ClaudeCodeIndisponible("x")))
    assert r.echecs_notation == 20 and r.notees == 0 and not r.quota_atteint



def generique(nom, exception=None, entreprise_id=None):
    from candidatures.sources.generique import SourceGenerique

    class G(SourceGenerique):
        def __init__(self):
            self.nom, self.appels, self.cout_usd, self.entreprise_id = nom, 0, 0.0, entreprise_id

        def recuperer(self, profil):
            self.appels += 1
            if exception:
                raise exception
            return []
    return G()


def test_quota_pendant_extraction(conn, profil):
    from candidatures.claude_code import QuotaAtteint
    from candidatures.registre import Categorie, StatutEntreprise, ajouter_entreprise, obtenir_entreprise
    i1 = ajouter_entreprise(conn, "A", "https://a.fr", Categorie.PME, StatutEntreprise.SUIVIE, "manuelle")
    i2 = ajouter_entreprise(conn, "B", "https://b.fr", Categorie.PME, StatutEntreprise.SUIVIE, "manuelle")
    g1, g2 = generique("ent:A", QuotaAtteint("quota"), i1), generique("ent:B", entreprise_id=i2)
    n = NoteurLot()
    r = scan_lot(conn, profil, [g1, g2, SourceOK([O1])], n)
    assert g2.appels == 0 and r.nouvelles == 1 and r.quota_atteint and n.lots == []
    for nom, i in (("ent:A", i1), ("ent:B", i2)):
        assert r.par_source[nom] == "Reportée (quota Claude atteint)"
        assert obtenir_entreprise(conn, i)["dernier_resultat"] == "Reportée (quota Claude atteint)"


def test_quota_pendant_notation(conn, profil):
    from candidatures.claude_code import QuotaAtteint
    n = NoteurLot(exception=QuotaAtteint("quota"))
    r = scan_lot(conn, profil, [SourceOK(offres_n(20))], n)
    assert n.lots == [15] and r.quota_atteint and r.notees == 0


def test_scan_enrichit_avant_les_filtres(conn, profil):
    stage = Offre("ok", "9", "https://o/9", "Stage développeur python", "Ville : Lyon", entreprise="ACME")
    cdi = Offre("ok", "10", "https://o/10", "Développeur Python", "Type de contrat : CDI\nVille : Lyon\nentre 40K€ et 45K€",
                entreprise="Beta")
    scan(conn, profil, [SourceOK([stage, cdi])], Noteur())
    ecartee = lister_ecartees(conn)[0]
    assert ecartee["contrat"] == "STAGE" and "Contrat STAGE non recherché" in ecartee["raisons_rejet"]
    retenue = lister_offres(conn)[0]
    assert (retenue["contrat"], retenue["lieu"], retenue["salaire_min"], retenue["salaire_max"]) == ("CDI", "Lyon", 40000, 45000)


def test_scan_rattrape_les_offres_deja_en_base(conn, profil):
    from candidatures.db import enregistrer_offre, marquer_filtre
    for sid, desc in [("a", "Type de contrat : Alternance"), ("b", "Type de contrat : CDI\n Ville : Lyon\n 50 k€")]:
        id_, _ = enregistrer_offre(conn, Offre("ok", sid, f"https://o/{sid}", "Développeur Python", desc,
                                               entreprise=f"E{sid}"), None, 1)
        marquer_filtre(conn, id_, [])
    scan(conn, profil, [], Noteur())
    a = conn.execute("SELECT * FROM offres WHERE source_id='a'").fetchone()
    b = conn.execute("SELECT * FROM offres WHERE source_id='b'").fetchone()
    assert a["contrat"] == "ALTERNANCE" and a["etat_filtre"] == "ecartee"
    assert "Contrat ALTERNANCE non recherché" in a["raisons_rejet"]
    assert (b["contrat"], b["lieu"], b["salaire_min"], b["etat_filtre"]) == ("CDI", "Lyon", 50000, "retenue")
