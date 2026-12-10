"""Filtres par règles, gratuits, appliqués avant la notation IA."""
from candidatures.config import Profil
from candidatures.geo import distance_km
from candidatures.modeles import Contrat, Offre, Teletravail
from candidatures.normalisation import normaliser, tokens

PAYS_ETRANGERS = [
    "espagne", "spain", "allemagne", "germany", "royaume uni", "united kingdom", "uk", "england", "etats unis",
    "united states", "usa", "belgique", "belgium", "suisse", "switzerland", "italie", "italy", "portugal",
    "pays bas", "netherlands", "pologne", "poland", "inde", "india", "chine", "china", "singapour", "singapore",
    "bresil", "brazil", "mexique", "mexico", "canada", "australie", "australia", "maroc", "morocco", "emirats",
    "uae", "united arab emirates", "qatar", "japon", "japan", "afrique du sud", "south africa", "chili", "chile",
    "egypte", "egypt", "kazakhstan", "nigeria", "norvege", "norway", "danemark", "denmark", "suede", "sweden",
    "irlande", "ireland", "grece", "greece", "roumanie", "romania", "turquie", "turkey", "arabie saoudite",
    "saudi arabia", "argentine", "argentina", "colombie", "colombia", "kenya", "vietnam", "indonesie",
    "indonesia", "philippines", "coree", "korea", "luxembourg",
]
ETATS_US = set("al ak az ar ca co ct de fl ga hi id il in ia ks ky la me md ma mi mn ms mo mt ne nv nh nj nm ny "
               "nc nd oh ok or pa ri sc sd tn tx ut vt va wa wv wi wy".split())
CODES_PAYS = set("es de gb uk us be ch it pt nl pl in cn sg br mx ca au ma ae qa jp za cl eg kz ng no dk se ie gr "
                 "ro tr sa ar co ke vn id ph kr lu".split())
_DOM_TOM = ("guyane", "reunion", "martinique", "guadeloupe", "mayotte", "nouvelle caledonie", "polynesie", "france")


def hors_de_france(lieu: str | None) -> bool:
    n = normaliser(lieu)
    if not n:
        return False
    if any(f" {d} " in f" {n} " for d in _DOM_TOM):
        return False
    if any(f" {p} " in f" {n} " for p in PAYS_ETRANGERS):
        return True
    if lieu and "," in lieu:
        for segment in lieu.split(",")[1:]:
            mots = normaliser(segment).split()
            if len(mots) == 1 and not mots[0].isdigit() and (mots[0] in ETATS_US or mots[0] in CODES_PAYS):
                return True
    return False


def intitule_correspond(intitule: str, profil: Profil) -> bool:
    mots = tokens(intitule)
    for poste in profil.postes:
        for cible in [poste.intitule, *poste.synonymes]:
            t = tokens(cible)
            if t and t <= mots:
                return True
    return False


def evaluer(offre: Offre, profil: Profil, position_profil: tuple[float, float] | None,
            filtre_intitule: bool = True) -> list[str]:
    raisons: list[str] = []
    if filtre_intitule and not intitule_correspond(offre.intitule, profil):
        raisons.append("Intitulé hors cible")
    if offre.contrat != Contrat.INCONNU and offre.contrat not in profil.contrats:
        raisons.append(f"Contrat {offre.contrat} non recherché")
    if hors_de_france(offre.lieu):
        raisons.append("Hors de France")
    if (profil.lieu.rayon_km is not None and offre.lat is not None and offre.lon is not None
            and position_profil is not None):
        d = distance_km(position_profil, (offre.lat, offre.lon))
        teletravail_ok = offre.teletravail == Teletravail.TOTAL and profil.lieu.teletravail != "non"
        if d > profil.lieu.rayon_km and not teletravail_ok:
            raisons.append(f"À {round(d)} km (max {profil.lieu.rayon_km})")
    mots = tokens(offre.intitule)
    for mot in profil.mots_exclus:
        t = tokens(mot)
        if t and t <= mots:
            raisons.append(f"Mot exclu : {mot}")
    if offre.entreprise and normaliser(offre.entreprise) in {normaliser(e) for e in profil.entreprises_exclues}:
        raisons.append("Entreprise exclue")
    if profil.salaire_min is not None and offre.salaire_max is not None and offre.salaire_max < profil.salaire_min:
        raisons.append(f"Salaire max {offre.salaire_max} € < minimum")
    return raisons
