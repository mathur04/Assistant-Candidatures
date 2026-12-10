"""Téléchargement de pages carrières (httpx, repli navigateur invisible) et empreinte de contenu."""
import hashlib
import logging
import re
import time
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Callable
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import httpx

from candidatures.normalisation import normaliser

log = logging.getLogger(__name__)

USER_AGENT = "Mozilla/5.0 (Macintosh) assistant-candidatures/0.2 (usage personnel)"
_IGNORES = {"script", "style", "noscript", "svg", "nav", "footer", "template"}
_TITRES = {"h1", "h2", "h3", "h4"}
_VIDES = {"br", "img", "input", "meta", "link", "hr", "source", "wbr", "area", "base", "col", "embed", "param", "track"}


@dataclass
class Page:
    url: str
    texte: str
    liens: list[tuple[str, str]] = field(default_factory=list)
    titres: list[str] = field(default_factory=list)


class _Analyseur(HTMLParser):
    def __init__(self, url: str):
        super().__init__(convert_charrefs=True)
        self.url = url
        self.pile_ignore = 0
        self.morceaux: list[str] = []
        self.liens: list[tuple[str, str]] = []
        self.titres: list[str] = []
        self._lien: tuple[str, list[str]] | None = None
        self._titre: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag in _VIDES:
            return
        if tag in _IGNORES:
            self.pile_ignore += 1
            return
        if self.pile_ignore:
            return
        if tag == "a":
            href = dict(attrs).get("href") or ""
            if href and not href.startswith(("#", "mailto:", "tel:", "javascript:")):
                self._lien = (urljoin(self.url, href), [])
        elif tag in _TITRES:
            self._titre = []
        elif tag in ("p", "div", "li", "tr", "section", "article"):
            self.morceaux.append("\n")

    def handle_endtag(self, tag):
        if tag in _IGNORES:
            self.pile_ignore = max(0, self.pile_ignore - 1)
            return
        if self.pile_ignore:
            return
        if tag == "a" and self._lien:
            texte = " ".join("".join(self._lien[1]).split())
            if texte:
                self.liens.append((texte, self._lien[0]))
            self._lien = None
        elif tag in _TITRES and self._titre is not None:
            t = " ".join("".join(self._titre).split())
            if t:
                self.titres.append(t)
            self._titre = None

    def handle_data(self, data):
        if self.pile_ignore:
            return
        self.morceaux.append(data)
        if self._lien:
            self._lien[1].append(data)
        if self._titre is not None:
            self._titre.append(data)


def analyser_html(html: str, url: str) -> Page:
    a = _Analyseur(url)
    a.feed(html)
    a.close()
    texte = re.sub(r"[ \t]+", " ", "".join(a.morceaux))
    texte = re.sub(r"\s*\n\s*", "\n", texte).strip()
    return Page(url=url, texte=texte, liens=a.liens, titres=a.titres)


def _sans_chiffres(t: str) -> str:
    return " ".join(re.sub(r"\d+", " ", normaliser(t)).split())


CLES_VOLATILES = {"jsessionid", "sid", "sessionid", "token", "_", "t", "ts", "timestamp", "cache", "cb", "v",
                  "gclid", "fbclid"}


def _url_stable(url: str) -> str:
    u = urlparse(url)
    requete = sorted((k, v) for k, v in parse_qsl(u.query, keep_blank_values=True)
                     if k.lower() not in CLES_VOLATILES and not k.lower().startswith("utm_"))
    chemin = re.sub(r";jsessionid=[^/?#]*", "", u.path, flags=re.I)
    return urlunparse(u._replace(path=chemin, params="", query=urlencode(requete), fragment=""))


def empreinte_page(page: Page) -> str:
    elements = [f"l:{_sans_chiffres(texte)} {_url_stable(url)}" for texte, url in page.liens]
    elements += [f"t:{_sans_chiffres(t)}" for t in page.titres]
    return hashlib.sha1("\n".join(sorted(elements)).encode()).hexdigest()


class _HorlogeReelle:
    def maintenant(self) -> float:
        return time.monotonic()

    def dormir(self, d: float) -> None:
        time.sleep(d)


class Telecharger:
    DELAI = 1.0

    def __init__(self, http: httpx.Client, navigateur: Callable[[str], str] | None, horloge=None):
        self.http = http
        self.navigateur = navigateur
        self.horloge = horloge or _HorlogeReelle()
        self._derniers: dict[str, float] = {}

    def _patienter(self, url: str) -> None:
        hote = urlparse(url).hostname or ""
        dernier = self._derniers.get(hote)
        if dernier is not None:
            attente = self.DELAI - (self.horloge.maintenant() - dernier)
            if attente > 0:
                self.horloge.dormir(attente)
        self._derniers[hote] = self.horloge.maintenant()

    def page(self, url: str) -> Page:
        self._patienter(url)
        r = self.http.get(url, headers={"User-Agent": USER_AGENT}, timeout=30, follow_redirects=True)
        r.raise_for_status()
        page = analyser_html(r.text, str(r.url))
        if (len(page.texte) < 500 or len(page.liens) < 5) and self.navigateur is not None:
            log.info("Page peu remplie, lecture avec le navigateur : %s", url)
            page = analyser_html(self.navigateur(url), url)
        return page


def charger_page(page, url: str) -> str:
    """Charge la page, puis attend au plus 10 s que le réseau se calme (certains sites ne se calment jamais)."""
    from playwright.sync_api import TimeoutError as DelaiPlaywright
    page.goto(url, wait_until="load", timeout=30_000)
    try:
        page.wait_for_load_state("networkidle", timeout=10_000)
    except DelaiPlaywright:
        pass
    return page.content()


class NavigateurPlaywright:
    """Navigateur Chromium invisible, réutilisé pendant tout un scan. Appeler fermer() à la fin."""

    def __init__(self):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        self._navigateur = self._pw.chromium.launch(headless=True)
        self._contexte = self._navigateur.new_context(user_agent=USER_AGENT, locale="fr-FR")

    def __call__(self, url: str) -> str:
        page = self._contexte.new_page()
        try:
            return charger_page(page, url)
        finally:
            page.close()

    def fermer(self) -> None:
        self._contexte.close()
        self._navigateur.close()
        self._pw.stop()
