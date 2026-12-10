"""Page web locale : liste des offres, fiche, statuts, offres écartées, dernier scan."""
import json
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from candidatures.config import Settings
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


def creer_app(settings: Settings) -> FastAPI:
    app = FastAPI(title="Assistant Candidatures")
    templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
    templates.env.filters["json"] = _json
    templates.env.filters["lien_sur"] = lien_sur
    templates.env.globals["libelles_statut"] = LIBELLES_STATUT
    templates.env.globals["libelles_contrat"] = LIBELLES_CONTRAT
    templates.env.filters["il_y_a"] = il_y_a
    templates.env.filters["infos"] = infos
    templates.env.filters["paragraphes"] = paragraphes

    def conn():
        return closing(connecter(settings.chemin_db))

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
    def fiche(request: Request, id: int):
        with conn() as c:
            o = obtenir_offre(c, id)
            if o is None:
                raise HTTPException(404, "Offre introuvable")
            urls = urls_offre(c, id)
        return templates.TemplateResponse(request, "offre.html", {"o": o, "n": _json(o["notation_json"]), "urls": urls,
                                                               "i": infos(o)})

    @app.post("/offre/{id}/statut")
    def statut(request: Request, id: int, statut: str = Form(...)):
        if statut not in LIBELLES_STATUT:
            raise HTTPException(400, "Statut invalide")
        with conn() as c:
            if obtenir_offre(c, id) is None:
                raise HTTPException(404, "Offre introuvable")
            changer_statut(c, id, Statut(statut))
        retour = request.headers.get("referer") or "/"
        return RedirectResponse(retour, status_code=303)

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
