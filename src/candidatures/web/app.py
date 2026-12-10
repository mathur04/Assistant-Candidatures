"""Page web locale : liste des offres, fiche, statuts, offres écartées, dernier scan."""
import json
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from urllib.parse import quote
from fastapi.templating import Jinja2Templates

from candidatures.config import DOMAINES, ProfilInvalide, Settings, charger_profil
from candidatures.edition_profil import (EditionImpossible, Formulaire, appliquer_formulaire, enregistrer_profil,
                                         formulaire_depuis_profil, lire_profil_brut, lister_profils, remplacer_cv,
                                         sauvegarder_sous, utiliser_profil)
from candidatures.preparation import (LIBELLES_PREPARATION, TITRES_PREPARATION, PreparationImpossible,
                                      TypePreparation, generateur, obtenir_preparations, preparer)
from candidatures.suivi import (LIBELLES_ETAPE, Etape, ajouter_candidature_manuelle, changer_etape, evenements,
                                lister_candidatures, mettre_a_jour_suivi, nb_rappels, ouvrir_suivi)
from candidatures.db import (changer_statut, connecter, derniere_execution, lister_ecartees, lister_offres,
                             obtenir_offre, urls_offre)
from candidatures.modeles import Statut
from candidatures.normalisation import lien_sur, normaliser
from candidatures.web.presentation import LIBELLES_CONTRAT, il_y_a, infos, paragraphes, regrouper
from candidatures.registre import (Categorie, StatutEntreprise, ajouter_entreprise, changer_statut_entreprise,
                                   definir_url_carrieres, lister_entreprises, obtenir_entreprise)

LIBELLES_STATUT = {"nouvelle": "Nouvelle", "interesse": "Intéressé", "ignoree": "Ignorée", "postule": "Postulé"}


def _json(v):
    return json.loads(v) if v else {}


_DEFAUT = object()


def creer_app(settings: Settings, generer=_DEFAUT) -> FastAPI:
    if generer is _DEFAUT:
        generer = generateur(settings)
    app = FastAPI(title="Assistant Candidatures")
    templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
    templates.env.filters["json"] = _json
    templates.env.filters["lien_sur"] = lien_sur
    templates.env.globals["libelles_statut"] = LIBELLES_STATUT
    templates.env.globals["libelles_contrat"] = LIBELLES_CONTRAT
    templates.env.filters["il_y_a"] = il_y_a
    templates.env.filters["infos"] = infos
    templates.env.filters["paragraphes"] = paragraphes
    templates.env.filters["date_fr"] = lambda iso: datetime.fromisoformat(iso).strftime("%d/%m/%Y") if iso else ""

    def conn():
        return closing(connecter(settings.chemin_db))

    def _nb_rappels() -> int:
        with conn() as c:
            return nb_rappels(c, date.today())

    templates.env.globals["nb_rappels"] = _nb_rappels
    templates.env.globals["libelles_etape"] = {e.value: l for e, l in LIBELLES_ETAPE.items()}
    templates.env.globals["libelles_preparation"] = {t.value: l for t, l in LIBELLES_PREPARATION.items()}
    templates.env.globals["titres_preparation"] = {t.value: l for t, l in TITRES_PREPARATION.items()}

    @app.get("/", response_class=HTMLResponse)
    def liste(request: Request, statut: str | None = None, score_min: str | None = None,
              source: str | None = None, depuis: str | None = None, tri: str = "score",
              contrat: str | None = None, q: str | None = None):
        st = Statut(statut) if statut in LIBELLES_STATUT else None
        smin = int(score_min) if score_min and score_min.isdigit() else None
        try:
            d = date.fromisoformat(depuis) if depuis else None
        except ValueError:
            d = None
        with conn() as c:
            ct = contrat if contrat in LIBELLES_CONTRAT else None
            offres = lister_offres(c, statut=st, score_min=smin, source=source or None, depuis=d,
                                   tri="date" if tri == "date" else "score", contrat=ct)
            sources = [r[0] for r in c.execute("SELECT DISTINCT source FROM offres ORDER BY source")]
        mots = normaliser(q).split()
        if mots:
            offres = [o for o in offres
                      if all(m in normaliser(f"{o['intitule']} {o['entreprise']} {o['lieu']}") for m in mots)]
        seuil = (datetime.now() - timedelta(hours=24)).isoformat(timespec="seconds")
        return templates.TemplateResponse(request, "liste.html", {
            "cartes": regrouper(offres), "nb_offres": len(offres),
            "nb_nouvelles": sum(o["date_detection"] >= seuil for o in offres), "sources": sources,
            "seuil_nouveau": seuil,
            "filtres": {"statut": statut or "", "score_min": score_min or "", "source": source or "",
                        "depuis": depuis or "", "tri": tri, "contrat": ct or "", "q": q or ""}})

    @app.get("/offre/{id}", response_class=HTMLResponse)
    def fiche(request: Request, id: int, erreur: str | None = None):
        with conn() as c:
            o = obtenir_offre(c, id)
            if o is None:
                raise HTTPException(404, "Offre introuvable")
            urls = urls_offre(c, id)
            journal = evenements(c, id)
            preparations = obtenir_preparations(c, id)
        return templates.TemplateResponse(request, "offre.html", {"o": o, "n": _json(o["notation_json"]), "urls": urls,
                                                               "i": infos(o), "journal": journal,
                                                               "preparations": preparations,
                                                               "claude_dispo": generer is not None,
                                                               "erreur": erreur})

    @app.post("/offre/{id}/statut")
    def statut(request: Request, id: int, statut: str = Form(...)):
        if statut not in LIBELLES_STATUT:
            raise HTTPException(400, "Statut invalide")
        with conn() as c:
            if obtenir_offre(c, id) is None:
                raise HTTPException(404, "Offre introuvable")
            if statut == "postule":
                ouvrir_suivi(c, id, date.today())
            else:
                changer_statut(c, id, Statut(statut))
        retour = request.headers.get("referer") or "/"
        return RedirectResponse(retour, status_code=303)

    def _verifier_offre(c, id: int):
        if obtenir_offre(c, id) is None:
            raise HTTPException(404, "Offre introuvable")

    @app.post("/offre/{id}/etape")
    def etape(request: Request, id: int, etape: str = Form(...)):
        if etape not in {e.value for e in Etape}:
            raise HTTPException(400, "Étape invalide")
        with conn() as c:
            _verifier_offre(c, id)
            changer_etape(c, id, Etape(etape), date.today())
        return RedirectResponse(request.headers.get("referer") or f"/offre/{id}", status_code=303)

    @app.post("/offre/{id}/suivi")
    def suivi(id: int, rappel_le: str = Form(""), contact: str = Form(""), notes: str = Form("")):
        try:
            rappel = date.fromisoformat(rappel_le) if rappel_le.strip() else None
        except ValueError:
            raise HTTPException(400, "Date de rappel invalide (format AAAA-MM-JJ)")
        with conn() as c:
            _verifier_offre(c, id)
            mettre_a_jour_suivi(c, id, rappel, contact, notes)
        return RedirectResponse(f"/offre/{id}#suivi", status_code=303)

    @app.post("/offre/{id}/preparer")
    def preparer_offre(id: int, type: str = Form(...)):
        if type not in {t.value for t in TypePreparation}:
            raise HTTPException(400, "Préparation inconnue")
        with conn() as c:
            _verifier_offre(c, id)
            try:
                if generer is None:
                    raise PreparationImpossible("La préparation a besoin de Claude : choisissez l'abonnement ou une "
                                                "clé API avec « uv run candidatures configurer ».")
                from candidatures.notation import lire_cv
                try:
                    profil = charger_profil(settings.chemin_profil)
                    cv = lire_cv(profil.cv)
                except ProfilInvalide as e:
                    raise PreparationImpossible(str(e)) from e
                preparer(c, id, TypePreparation(type), profil, cv, generer)
            except PreparationImpossible as e:
                return RedirectResponse(f"/offre/{id}?erreur={quote(str(e))}#preparation", status_code=303)
        return RedirectResponse(f"/offre/{id}#prep-{type}", status_code=303)

    @app.get("/candidatures", response_class=HTMLResponse)
    def candidatures(request: Request):
        with conn() as c:
            groupes = lister_candidatures(c, date.today())
        return templates.TemplateResponse(request, "candidatures.html", {
            "groupes": groupes, "aujourd_hui": date.today().isoformat()})

    @app.post("/candidatures")
    def ajouter_candidature(entreprise: str = Form(...), intitule: str = Form(...), url: str = Form(""),
                            lieu: str = Form(""), contrat: str = Form("INCONNU")):
        if url.strip() and not _url_valide(url.strip()):
            raise HTTPException(400, "Le lien doit commencer par http:// ou https://")
        if not intitule.strip():
            raise HTTPException(400, "Indiquez l'intitulé du poste")
        contrat = contrat if contrat in LIBELLES_CONTRAT else "INCONNU"
        with conn() as c:
            id_ = ajouter_candidature_manuelle(c, entreprise, intitule, url, lieu, contrat, date.today())
        return RedirectResponse(f"/offre/{id_}", status_code=303)

    # --- Profil ---------------------------------------------------------------------------------------
    MESSAGES_OK = {"profil": "Profil enregistré. Il s'applique dès le prochain scan.",
                   "cv": "CV remplacé. Claude l'utilisera pour les prochaines notes et préparations.",
                   "sauvegarde": "Profil enregistré dans vos profils.",
                   "change": "Profil changé. Il s'applique dès le prochain scan."}

    def _exemple() -> dict:
        chemin = settings.chemin_profil.parent / "profil.exemple.yaml"
        return lire_profil_brut(chemin) or {"postes": []}

    def _page_profil(request: Request, f: Formulaire | None = None, erreur: str | None = None,
                     ok: str | None = None, statut: int = 200):
        brut = lire_profil_brut(settings.chemin_profil)
        if f is None:
            f = formulaire_depuis_profil(brut or _exemple())
        cv = (brut or {}).get("cv")
        return templates.TemplateResponse(request, "profil.html", {
            "f": f, "erreur": erreur, "ok": MESSAGES_OK.get(ok or ""), "domaines": DOMAINES,
            "cv": Path(cv).name if cv else None, "cv_present": bool(cv and Path(cv).is_file()),
            "profils": lister_profils(settings.chemin_profil), "existe": brut is not None}, status_code=statut)

    @app.get("/profil", response_class=HTMLResponse)
    def profil(request: Request, ok: str | None = None):
        return _page_profil(request, ok=ok)

    def _entier(v: str) -> int | None:
        v = (v or "").strip().replace(" ", "")
        if not v:
            return None
        if not v.lstrip("-").isdigit():
            raise EditionImpossible(f"« {v} » n'est pas un nombre.")
        return int(v)

    @app.post("/profil", response_class=HTMLResponse)
    def modifier_profil(request: Request, prenom: str = Form(""), ville: str = Form(""), code_postal: str = Form(""),
                        rayon_km: str = Form(""), teletravail: str = Form("partiel"),
                        contrats: list[str] = Form([]), stage_debut: str = Form(""), stage_duree: str = Form("6"),
                        domaines: list[str] = Form([]), mots_exclus: str = Form(""), mots_cles: str = Form(""),
                        salaire_min: str = Form(""), recherche: str = Form(""),
                        reecrire_recherche: str = Form("")):
        f = Formulaire(prenom=prenom, ville=ville, code_postal=code_postal, teletravail=teletravail, contrats=contrats,
                       stage_debut=stage_debut, domaines=domaines, mots_exclus=mots_exclus, mots_cles=mots_cles,
                       recherche=recherche, reecrire_recherche=bool(reecrire_recherche))
        try:
            f.rayon_km, f.salaire_min = _entier(rayon_km), _entier(salaire_min)
            f.stage_duree = _entier(stage_duree) or 6
            nouveau = appliquer_formulaire(lire_profil_brut(settings.chemin_profil) or _exemple(), f, _exemple())
        except EditionImpossible as e:
            return _page_profil(request, f, erreur=str(e), statut=400)
        enregistrer_profil(settings.chemin_profil, nouveau)
        return RedirectResponse("/profil?ok=profil", status_code=303)

    @app.post("/profil/cv", response_class=HTMLResponse)
    async def changer_cv(request: Request, fichier: UploadFile = File(...)):
        contenu = await fichier.read(10 * 1024 * 1024 + 1)
        try:
            brut = lire_profil_brut(settings.chemin_profil)
            if brut is None:
                raise EditionImpossible("Enregistrez d'abord votre profil.")
            cible = remplacer_cv(settings.chemin_profil, fichier.filename or "", contenu)
        except EditionImpossible as e:
            return _page_profil(request, erreur=str(e), statut=400)
        brut["cv"] = str(cible)
        enregistrer_profil(settings.chemin_profil, brut)
        return RedirectResponse("/profil?ok=cv", status_code=303)

    @app.post("/profil/sauvegarder", response_class=HTMLResponse)
    def sauvegarder_profil(request: Request, nom: str = Form("")):
        try:
            sauvegarder_sous(settings.chemin_profil, nom)
        except EditionImpossible as e:
            return _page_profil(request, erreur=str(e), statut=400)
        return RedirectResponse("/profil?ok=sauvegarde", status_code=303)

    @app.post("/profil/utiliser", response_class=HTMLResponse)
    def changer_profil(request: Request, ident: str = Form("")):
        try:
            utiliser_profil(settings.chemin_profil, ident)
        except EditionImpossible as e:
            return _page_profil(request, erreur=str(e), statut=400)
        return RedirectResponse("/profil?ok=change", status_code=303)

    @app.get("/ecartees", response_class=HTMLResponse)
    def ecartees(request: Request):
        with conn() as c:
            offres = lister_ecartees(c)
        return templates.TemplateResponse(request, "ecartees.html", {"offres": offres})

    @app.get("/scan", response_class=HTMLResponse)
    def scan(request: Request):
        with conn() as c:
            ex = derniere_execution(c)
        return templates.TemplateResponse(request, "scan.html", {
            "ex": ex, "r": _json(ex["rapport_json"]) if ex else None})

    @app.get("/entreprises", response_class=HTMLResponse)
    def entreprises(request: Request):
        with conn() as c:
            sections = {s: lister_entreprises(c, s) for s in StatutEntreprise}
        return templates.TemplateResponse(request, "entreprises.html", {"sections": sections})

    def _url_valide(url: str) -> bool:
        return url.lower().startswith(("http://", "https://"))

    @app.post("/entreprises/{id}/statut")
    def statut_entreprise(id: int, statut: str = Form(...), url_carrieres: str = Form("")):
        if statut not in {s.value for s in StatutEntreprise}:
            raise HTTPException(400, "Statut invalide")
        url_carrieres = url_carrieres.strip()
        if url_carrieres and not _url_valide(url_carrieres):
            raise HTTPException(400, "L'adresse doit commencer par http:// ou https://")
        with conn() as c:
            e = obtenir_entreprise(c, id)
            if e is None:
                raise HTTPException(404, "Entreprise introuvable")
            if url_carrieres:
                definir_url_carrieres(c, id, url_carrieres)
            elif statut == "suivie" and not e["url_carrieres"]:
                raise HTTPException(400, "Indiquez l'adresse de la page carrières pour suivre cette entreprise")
            changer_statut_entreprise(c, id, StatutEntreprise(statut))
        return RedirectResponse("/entreprises", status_code=303)

    @app.post("/entreprises")
    def ajouter(nom: str = Form(...), url_carrieres: str = Form(...), categorie: str = Form("pme")):
        if not _url_valide(url_carrieres.strip()):
            raise HTTPException(400, "L'adresse doit commencer par http:// ou https://")
        cat = Categorie.GRAND_GROUPE if categorie == "grand_groupe" else Categorie.PME
        with conn() as c:
            if ajouter_entreprise(c, nom.strip(), url_carrieres.strip(), cat, StatutEntreprise.SUIVIE, "manuelle") is None:
                raise HTTPException(400, "Cette entreprise (ou ce site) est déjà dans la liste")
        return RedirectResponse("/entreprises", status_code=303)

    return app
