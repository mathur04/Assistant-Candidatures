"""Orchestration d'un scan : collecte → enregistrement → géolocalisation → filtres → notation."""
import logging
from dataclasses import asdict, dataclass, field, replace
from datetime import date
from typing import Callable

from candidatures.claude_code import QuotaAtteint
from candidatures.config import Profil
from candidatures.db import (
    debut_execution, definir_position, enregistrer_notation, enregistrer_offre, fin_execution,
    marquer_filtre, nb_notations_du_jour, offres_a_noter,
)
import json

from candidatures.enrichissement import enrichir
from candidatures.filtres import evaluer
from candidatures.modeles import Contrat, Notation, Offre
from candidatures.normalisation import empreinte
from candidatures.registre import enregistrer_resultat_scan
from candidatures.sources.generique import PlafondAtteint, SourceGenerique

log = logging.getLogger(__name__)


def _traiter_offre(conn, offre, profil, geocodeur, position_profil, execution_id, rapport,
                   filtre_intitule: bool = True) -> None:
    offre = enrichir(offre)
    id_, nouvelle = enregistrer_offre(conn, offre, empreinte(offre), execution_id)
    if not nouvelle:
        return
    if offre.lat is None or offre.lon is None:
        coords = geocodeur.localiser(offre.lieu)
        if coords:
            offre = replace(offre, lat=coords[0], lon=coords[1])
        definir_position(conn, id_, offre.lat, offre.lon, coords is not None)
    else:
        definir_position(conn, id_, offre.lat, offre.lon, True)
    raisons = evaluer(offre, profil, position_profil, filtre_intitule)
    marquer_filtre(conn, id_, raisons)
    rapport.nouvelles += 1
    if not raisons:
        rapport.retenues += 1


def rattraper_enrichissement(conn, profil: Profil) -> int:
    """Relit contrat, lieu et salaire des offres déjà en base ; écarte celles dont le contrat n'est plus recherché."""
    modifiees = 0
    for r in conn.execute("SELECT * FROM offres WHERE doublon_de IS NULL").fetchall():
        try:
            contrat = Contrat(r["contrat"])
        except ValueError:
            contrat = Contrat.INCONNU
        avant = Offre(r["source"], r["source_id"], r["url"], r["intitule"], r["description"], lieu=r["lieu"],
                      contrat=contrat, salaire_min=r["salaire_min"], salaire_max=r["salaire_max"])
        apres = enrichir(avant)
        if (apres.contrat, apres.lieu, apres.salaire_min, apres.salaire_max) == \
                (avant.contrat, avant.lieu, avant.salaire_min, avant.salaire_max):
            continue
        conn.execute("UPDATE offres SET contrat=?, lieu=?, salaire_min=?, salaire_max=? WHERE id=?",
                     (str(apres.contrat), apres.lieu, apres.salaire_min, apres.salaire_max, r["id"]))
        if (r["etat_filtre"] == "retenue" and apres.contrat != avant.contrat
                and apres.contrat != Contrat.INCONNU and apres.contrat not in profil.contrats):
            raisons = json.loads(r["raisons_rejet"] or "[]") + [f"Contrat {apres.contrat} non recherché"]
            conn.execute("UPDATE offres SET etat_filtre='ecartee', raisons_rejet=? WHERE id=?",
                         (json.dumps(raisons, ensure_ascii=False), r["id"]))
        modifiees += 1
    conn.commit()
    return modifiees


def _noter_par_lots(conn, a_noter, noteur_lot, taille_lot, rapport) -> None:
    for debut in range(0, len(a_noter), taille_lot):
        lot = a_noter[debut:debut + taille_lot]
        try:
            notes = noteur_lot(lot)
        except QuotaAtteint as e:
            log.warning("Notation interrompue : %s", e)
            rapport.quota_atteint = True
            return
        except Exception as e:  # lot en échec : ses offres seront retentées au prochain scan
            log.warning("Lot de %d offre(s) non noté : %s", len(lot), e)
            rapport.echecs_notation += len(lot)
            continue
        for id_, (notation, cout) in notes.items():
            enregistrer_notation(conn, id_, notation, cout)
            rapport.notees += 1
            rapport.cout_usd += cout


@dataclass
class RapportScan:
    execution_id: int
    par_source: dict[str, int | str] = field(default_factory=dict)
    non_prises_en_charge: list[str] = field(default_factory=list)
    nouvelles: int = 0
    retenues: int = 0
    notees: int = 0
    echecs_notation: int = 0
    offres_en_erreur: int = 0
    cout_usd: float = 0.0
    plafond_atteint: bool = False
    quota_atteint: bool = False


def executer_scan(conn, profil: Profil, sources: list, geocodeur,
                  noteur: Callable[..., tuple[Notation, float]], plafond: int,
                  position_profil: tuple[float, float] | None = None,
                  rapport: RapportScan | None = None,
                  noteur_lot: Callable[[list], dict[int, tuple[Notation, float]]] | None = None,
                  taille_lot: int = 15) -> RapportScan:
    execution_id = debut_execution(conn)
    if rapport is None:
        rapport = RapportScan(execution_id)
    rapport.execution_id = execution_id
    try:
        rattraper_enrichissement(conn, profil)
    except Exception as e:  # le rattrapage ne doit jamais bloquer le scan
        conn.rollback()
        log.warning("Rattrapage contrat/lieu/salaire impossible : %s", e)

    QUOTA = "Reportée (quota Claude atteint)"
    for source in sources:
        entreprise_id = getattr(source, "entreprise_id", None)
        if rapport.quota_atteint and isinstance(source, SourceGenerique):
            rapport.par_source[source.nom] = QUOTA
            if entreprise_id:
                enregistrer_resultat_scan(conn, entreprise_id, QUOTA)
            continue
        try:
            offres = source.recuperer(profil)
        except QuotaAtteint:
            rapport.quota_atteint = True
            rapport.par_source[source.nom] = QUOTA
            if entreprise_id:
                enregistrer_resultat_scan(conn, entreprise_id, QUOTA)
            continue
        except PlafondAtteint:
            rapport.par_source[source.nom] = "Reportée (plafond d'extraction atteint)"
            continue
        except Exception as e:  # une source en panne ne bloque jamais les autres
            log.warning("Source %s en échec : %s", source.nom, e)
            rapport.par_source[source.nom] = f"Erreur : {e}"
            if entreprise_id:
                enregistrer_resultat_scan(conn, entreprise_id, f"Erreur : {e}")
            continue
        finally:
            rapport.cout_usd += getattr(source, "cout_usd", 0.0) or 0.0
        rapport.par_source[source.nom] = len(offres)
        if entreprise_id and not isinstance(source, SourceGenerique):
            enregistrer_resultat_scan(conn, entreprise_id, f"{len(offres)} offre(s)")
        for offre in offres:
            try:
                _traiter_offre(conn, offre, profil, geocodeur, position_profil, execution_id, rapport,
                               getattr(source, "filtre_intitule", True))
            except Exception as e:  # une offre malformée ne bloque pas le scan
                conn.rollback()
                log.warning("Offre %s/%s ignorée : %s", source.nom, offre.source_id, e)
                rapport.offres_en_erreur += 1

    restant = plafond - nb_notations_du_jour(conn, date.today())
    a_noter = [] if rapport.quota_atteint else offres_a_noter(conn, restant)
    if noteur_lot is not None:
        _noter_par_lots(conn, a_noter, noteur_lot, taille_lot, rapport)
        a_noter = []
    for row in a_noter:
        try:
            notation, cout = noteur(row)
        except Exception as e:  # NotationImpossible ou erreur imprévue : on réessaiera
            log.warning("Notation impossible pour l'offre %s : %s", row["id"], e)
            rapport.echecs_notation += 1
            continue
        enregistrer_notation(conn, row["id"], notation, cout)
        rapport.notees += 1
        rapport.cout_usd += cout
    rapport.plafond_atteint = nb_notations_du_jour(conn, date.today()) >= plafond and bool(offres_a_noter(conn, 1))

    fin_execution(conn, execution_id, asdict(rapport))
    log.info("Scan terminé : %s", asdict(rapport))
    return rapport
