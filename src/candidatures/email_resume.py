"""Email récapitulatif des nouvelles offres pertinentes."""
import json
import logging
import smtplib
from email.message import EmailMessage
from html import escape

from candidatures.config import Settings
from candidatures.db import marquer_emailees, offres_pour_email, urls_offre
from candidatures.normalisation import lien_sur

log = logging.getLogger(__name__)


def _notation(row) -> dict:
    return json.loads(row["notation_json"]) if row["notation_json"] else {}


def construire_email(offres: list, urls: dict[int, list[tuple[str, str]]], port: int,
                     expediteur: str, destinataire: str) -> EmailMessage | None:
    if not offres:
        return None
    offres = sorted(offres, key=lambda r: r["score"] or 0, reverse=True)
    msg = EmailMessage()
    msg["Subject"] = (f"Assistant Candidatures : {len(offres)} nouvelle(s) offre(s) — "
                      f"meilleur score {offres[0]['score']}")
    msg["From"] = expediteur
    msg["To"] = destinataire
    texte, blocs = [], []
    for r in offres:
        n = _notation(r)
        lien = lien_sur((urls.get(r["id"]) or [("", r["url"])])[0][1])
        local = f"http://localhost:{port}/offre/{r['id']}"
        entreprise = r["entreprise"] or "Entreprise non communiquée"
        lieu = r["lieu"] or "Lieu non précisé"
        forts, manques = n.get("points_forts", []), n.get("manques", [])
        texte.append(f"[{r['score']}] {r['intitule']} — {entreprise} — {lieu} — {r['contrat']}\n"
                     f"{n.get('resume', '')}\n+ {', '.join(forts) or '—'}\n- {', '.join(manques) or '—'}\n"
                     f"Annonce : {lien}\nDans l'app : {local}\n")
        blocs.append(f"""<div style="margin:0 0 20px;padding:12px;border:1px solid #ddd;border-radius:8px">
<div style="font-size:18px"><b>{r['score']}</b> · <a href="{escape(lien)}">{escape(r['intitule'])}</a></div>
<div style="color:#555">{escape(entreprise)} · {escape(lieu)} · {escape(r['contrat'])}</div>
<p>{escape(n.get('resume', ''))}</p>
<div>✅ {escape(', '.join(forts) or '—')}</div>
<div>⚠️ {escape(', '.join(manques) or '—')}</div>
<div style="margin-top:8px;font-size:13px"><a href="{escape(lien)}">Voir l'annonce</a> · <a href="{local}">Ouvrir dans l'app (sur ce Mac)</a></div>
</div>""")
    msg.set_content("\n".join(texte))
    msg.add_alternative(f"<html><body style=\"font-family:sans-serif\">{''.join(blocs)}</body></html>", subtype="html")
    return msg


def envoyer_resume(conn, settings: Settings) -> bool:
    offres = offres_pour_email(conn, settings.seuil_email)
    if not offres:
        log.info("Aucune nouvelle offre au-dessus du seuil : pas d'email")
        return False
    if not (settings.smtp_user and settings.smtp_app_password and settings.email_dest):
        log.info("Email non configuré (SMTP_USER, SMTP_APP_PASSWORD, EMAIL_DEST) : pas d'envoi")
        return False
    urls = {r["id"]: urls_offre(conn, r["id"]) for r in offres}
    msg = construire_email(offres, urls, settings.port, settings.smtp_user, settings.email_dest)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
        smtp.login(settings.smtp_user, settings.smtp_app_password)
        smtp.send_message(msg)
    marquer_emailees(conn, [r["id"] for r in offres])
    log.info("Email envoyé : %d offre(s)", len(offres))
    return True
