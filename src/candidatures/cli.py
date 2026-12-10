"""Commande `candidatures` : scan, web, installer, desinstaller."""
import argparse
import functools
import logging
import smtplib
import subprocess
import sys

import httpx

from candidatures.config import ProfilInvalide, Settings, charger_profil, charger_settings
from candidatures.email_resume import envoyer_resume
from candidatures.sources.ats import SourceATS

log = logging.getLogger("candidatures")


def preparer_sources(settings: Settings, profil, geocodeur, http: httpx.Client, conn,
                     client_ia=None, navigateur=None):
    from candidatures.config import EntrepriseSuivie
    from candidatures.pages import Telecharger
    from candidatures.registre import (StatutEntreprise, importer_profil, lister_entreprises,
                                       synchroniser_grands_groupes)
    from candidatures.sources.adzuna import SourceAdzuna
    from candidatures.sources.flux import SourceSuccessFactors, SourceTalentsoft
    from candidatures.sources.france_travail import SourceFranceTravail
    from candidatures.sources.generique import SourceGenerique, extraire
    from urllib.parse import urlparse

    sources, par_source, non_prises = [], {}, []
    if settings.ft_client_id and settings.ft_client_secret:
        sources.append(SourceFranceTravail(settings.ft_client_id, settings.ft_client_secret, geocodeur, http))
    else:
        par_source["france_travail"] = "Non configurée"
    if settings.adzuna_app_id and settings.adzuna_app_key:
        sources.append(SourceAdzuna(settings.adzuna_app_id, settings.adzuna_app_key, http))
    else:
        par_source["adzuna"] = "Non configurée"
    synchroniser_grands_groupes(conn, settings.chemin_grands_groupes)
    importer_profil(conn, profil)
    telecharger = Telecharger(http, navigateur)
    extracteur, absence = None, "Clé Anthropic absente"
    if settings.moteur_ia == "aucun":
        absence = "Non disponible sans Claude"
    elif settings.moteur_ia == "abonnement":
        from candidatures.claude_code import appeler, binaire_claude
        from candidatures.sources.generique import extraire_claude_code
        if binaire_claude(settings.claude_bin):
            extracteur = functools.partial(extraire_claude_code, settings.modele_ia,
                                           appeler=functools.partial(appeler, binaire=settings.claude_bin))
        else:
            absence = "Claude Code introuvable"
    elif client_ia is not None:
        extracteur = functools.partial(extraire, client_ia, settings.modele_ia)
    for e in lister_entreprises(conn, StatutEntreprise.SUIVIE):
        nom, url, outil = e["nom"], e["url_carrieres"], e["outil"] or "generique"
        if not url or outil == "non_pris_en_charge":
            non_prises.append(f"{nom} ({url or 'pas d URL'})")
            continue
        base = f"{urlparse(url).scheme}://{urlparse(url).hostname}"
        if outil == "talentsoft":
            source = SourceTalentsoft(nom, base, http)
        elif outil == "successfactors":
            source = SourceSuccessFactors(nom, base, http)
        elif outil == "generique":
            if extracteur is None:
                par_source[f"ent:{nom}"] = absence
                continue
            source = SourceGenerique(e, conn, telecharger, extracteur, settings.plafond_extractions)
        else:
            try:
                source = SourceATS(EntrepriseSuivie(nom=nom, url=url), http, nom_source=f"ent:{nom}")
            except ValueError:
                non_prises.append(f"{nom} ({url})")
                continue
        source.entreprise_id = e["id"]
        source.filtre_intitule = e["categorie"] == "grand_groupe"
        sources.append(source)
    return sources, par_source, non_prises


def etape_email(conn, settings: Settings) -> bool:
    if not settings.email_actif:
        return False
    try:
        return envoyer_resume(conn, settings)
    except (smtplib.SMTPException, OSError) as e:
        log.error("Email non envoyé : %s", e)
        print(f"Email non envoyé : {e}")
        return False


def _configurer_logs(settings: Settings) -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s : %(message)s",
        handlers=[logging.FileHandler(settings.data_dir / "logs" / "scan.log", encoding="utf-8"),
                  logging.StreamHandler(sys.stderr)], force=True)


def commande_scan(settings: Settings) -> int:
    import anthropic

    from candidatures.db import connecter
    from candidatures.geo import Geocodeur
    from candidatures.notation import construire_systeme, lire_cv, noter_offre
    from candidatures.scan import RapportScan, executer_scan

    try:
        profil = charger_profil(settings.chemin_profil)
        cv = lire_cv(profil.cv)
    except ProfilInvalide as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 1
    _configurer_logs(settings)
    conn = connecter(settings.chemin_db)
    with httpx.Client(headers={"User-Agent": "assistant-candidatures/0.1"}) as http:
        geo = Geocodeur(conn, http)
        try:
            commune = geo.commune(profil.lieu.ville, profil.lieu.code_postal)
        except httpx.HTTPError as e:
            log.warning("Position du profil inconnue : %s", e)
            commune = None
        position = (commune.lat, commune.lon) if commune else None
        abonnement = settings.moteur_ia == "abonnement"
        sans_claude = settings.moteur_ia == "aucun"
        client = (anthropic.Anthropic(api_key=settings.anthropic_api_key)
                  if settings.anthropic_api_key and not abonnement and not sans_claude else None)
        navigateur = _ouvrir_navigateur(conn)
        try:
            sources, par_source, non_prises = preparer_sources(settings, profil, geo, http, conn, client, navigateur)
            rapport = RapportScan(0, par_source=par_source, non_prises_en_charge=non_prises)
            noteur_lot = None
            if abonnement:
                from candidatures.claude_code import appeler
                from candidatures.notation import noter_lot_claude_code
                noteur = None
                noteur_lot = functools.partial(noter_lot_claude_code, settings.modele_ia, construire_systeme(profil, cv),
                                               appeler=functools.partial(appeler, binaire=settings.claude_bin))
                plafond = settings.plafond_notations
            elif client:
                noteur = functools.partial(noter_offre, client, settings.modele_ia, construire_systeme(profil, cv))
                plafond = settings.plafond_notations
            else:
                if not sans_claude:
                    log.warning("ANTHROPIC_API_KEY absente : aucune notation")
                noteur, plafond = None, 0
            rapport = executer_scan(conn, profil, sources, geo, noteur, plafond, position, rapport,
                                    noteur_lot=noteur_lot)
        finally:
            if navigateur is not None:
                navigateur.fermer()
    if noteur is None and noteur_lot is None:
        rapport.plafond_atteint = False
        print("Mode sans Claude : offres filtrées mais non notées." if sans_claude
              else "Clé Anthropic absente : les offres retenues n'ont pas été notées.")
    _afficher(rapport, abonnement)
    if etape_email(conn, settings):
        print("Email récapitulatif envoyé.")
    return 0


def _ouvrir_navigateur(conn):
    """Navigateur invisible, seulement s'il existe une entreprise suivie lue par le lecteur générique."""
    generiques = conn.execute("SELECT COUNT(*) FROM entreprises WHERE statut='suivie' AND "
                              "(outil='generique' OR outil IS NULL)").fetchone()[0]
    if not generiques:
        return None
    try:
        from candidatures.pages import NavigateurPlaywright
        return NavigateurPlaywright()
    except Exception as e:
        log.warning("Navigateur indisponible (%s) : lancez `uv run playwright install chromium`. "
                    "Lecture des pages sans navigateur.", e)
        return None


def commande_decouvrir(settings: Settings) -> int:
    import anthropic

    from candidatures.db import connecter
    from candidatures.decouverte import DecouverteImpossible, decouvrir

    try:
        profil = charger_profil(settings.chemin_profil)
    except ProfilInvalide as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 1
    if settings.moteur_ia == "aucun":
        print("Erreur : La découverte d'entreprises a besoin de Claude (MOTEUR_IA=aucun).", file=sys.stderr)
        return 1
    if settings.moteur_ia == "api" and not settings.anthropic_api_key:
        print("Erreur : ANTHROPIC_API_KEY absente dans .env : la découverte a besoin de Claude.", file=sys.stderr)
        return 1
    _configurer_logs(settings)
    conn = connecter(settings.chemin_db)
    try:
        client = None
        appel = None
        if settings.moteur_ia == "abonnement":
            import functools

            from candidatures.claude_code import appeler
            appel = functools.partial(appeler, binaire=settings.claude_bin)
        else:
            client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
        ids = decouvrir(conn, client, settings, profil, appeler=appel)
    except DecouverteImpossible as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 1
    print(f"{len(ids)} nouvelle(s) entreprise(s) à valider dans l'onglet Entreprises "
          f"(http://localhost:{settings.port}/entreprises).")
    return 0


def _afficher(r, abonnement: bool = False) -> None:
    print("Scan terminé.")
    for nom, v in r.par_source.items():
        print(f"  - {nom} : {v if isinstance(v, str) else f'{v} offre(s)'}")
    for e in r.non_prises_en_charge:
        print(f"  - page carrières non prise en charge : {e}")
    if r.offres_en_erreur:
        print(f"Offres illisibles ignorées : {r.offres_en_erreur}")
    print(f"Nouvelles : {r.nouvelles} · retenues : {r.retenues} · notées : {r.notees}"
          f" · échecs de notation : {r.echecs_notation} · "
          + (f"coût équivalent (abonnement, non facturé) : {r.cout_usd:.4f} $" if abonnement
             else f"coût IA : {r.cout_usd:.4f} $"))
    if getattr(r, "quota_atteint", False):
        print("Quota Claude atteint : reprise au prochain scan.")
    if r.plafond_atteint:
        print("Plafond quotidien de notations atteint : la suite sera notée demain.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="candidatures", description="Assistant Candidatures")
    sous = parser.add_subparsers(dest="commande", required=True)
    sous.add_parser("scan", help="Récupère, filtre et note les nouvelles offres")
    sous.add_parser("web", help="Lance la page web locale")
    sous.add_parser("decouvrir", help="Cherche de nouvelles entreprises à surveiller (Claude + recherche web)")
    sous.add_parser("mettre-a-jour", help="Installe la dernière version (profil, CV et offres conservés)")
    sous.add_parser("configurer", help="Crée ou modifie votre profil (questions guidées)")
    sous.add_parser("installer", help="Installe les scans (8h, 13h, 18h), la découverte du lundi et la page web permanente (Mac et Windows)")
    sous.add_parser("desinstaller", help="Retire les tâches automatiques (scans, découverte, page web)")
    args = parser.parse_args(argv)
    if args.commande == "mettre-a-jour":
        from pathlib import Path

        from candidatures.mise_a_jour import commande_mettre_a_jour
        return commande_mettre_a_jour(Path.cwd().resolve())
    if args.commande == "configurer":
        from pathlib import Path

        from candidatures.assistant import commande_configurer
        return commande_configurer(Path.cwd().resolve())
    settings = charger_settings()
    if args.commande == "scan":
        return commande_scan(settings)
    if args.commande == "decouvrir":
        return commande_decouvrir(settings)
    if args.commande == "web":
        import uvicorn

        from candidatures.web.app import creer_app
        print(f"Page web : http://localhost:{settings.port}")
        uvicorn.run(creer_app(settings), host="127.0.0.1", port=settings.port)
        return 0
    if args.commande == "installer":
        from pathlib import Path

        from candidatures.installer import installer
        try:
            for chemin in installer(Path.cwd().resolve(), settings.data_dir):
                print(f"Installé : {chemin}")
        except (FileNotFoundError, subprocess.CalledProcessError) as e:
            print(f"Erreur : {e}", file=sys.stderr)
            return 1
        print(f"Scans à 8h, 13h et 18h · découverte le lundi à 7h30 · page web : http://localhost:{settings.port}")
        return 0
    if args.commande == "desinstaller":
        from candidatures.installer import desinstaller
        for chemin in desinstaller():
            print(f"Retiré : {chemin}")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
