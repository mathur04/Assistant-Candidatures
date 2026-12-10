import httpx

from candidatures.pages import Telecharger, analyser_html, empreinte_page

RICHE = "<html><body>" + "<p>" + "Texte de présentation de l'entreprise. " * 30 + "</p>" + \
    "".join(f'<a href="/offre/{i}">Offre {i}</a>' for i in range(6)) + "</body></html>"


def test_analyser_html():
    p = analyser_html('<html><head><script>var x=1</script><style>a{}</style></head><body><nav><a href="/menu">Menu</a></nav>'
                      '<h1>Nos offres</h1><h3>Ingénieur PV</h3><a href="/o/1">Ingénieur PV</a> <a href="mailto:a@b">Mail</a>'
                      '<a href="#top">Haut</a><a href="javascript:void(0)">JS</a><a href="https://autre.fr/x">Autre</a>'
                      '<footer><a href="/mentions">Mentions</a></footer></body></html>', "https://x.fr/carrieres/")
    assert p.liens == [("Ingénieur PV", "https://x.fr/o/1"), ("Autre", "https://autre.fr/x")]
    assert p.titres == ["Nos offres", "Ingénieur PV"]
    assert "var x" not in p.texte and "Menu" not in p.texte and "Ingénieur PV" in p.texte


def test_empreinte_stable_malgre_dates_et_compteurs():
    a = analyser_html('<h1>Nos offres (12)</h1><p>Mis à jour le 01/12</p><a href="/o/1?t=123">Ingénieur PV</a>', "https://x.fr")
    b = analyser_html('<h1>Nos offres (13)</h1><p>Mis à jour le 02/12</p><a href="/o/1?t=999">Ingénieur PV</a>', "https://x.fr")
    assert empreinte_page(a) == empreinte_page(b)


def test_empreinte_change_si_nouvelle_offre():
    a = analyser_html('<a href="/o/1">Ingénieur PV</a>', "https://x.fr")
    b = analyser_html('<a href="/o/1">Ingénieur PV</a><a href="/o/2">Chargé d\'études</a>', "https://x.fr")
    assert empreinte_page(a) != empreinte_page(b)


class Horloge:
    def __init__(self):
        self.t, self.attentes = 100.0, []

    def maintenant(self):
        return self.t

    def dormir(self, d):
        self.attentes.append(d)
        self.t += d


def test_repli_navigateur_si_page_vide(respx_mock):
    respx_mock.get("https://x.fr/jobs").respond(text='<div id="app"></div>')
    appels = []

    def nav(url):
        appels.append(url)
        return RICHE
    p = Telecharger(httpx.Client(), nav, horloge=Horloge()).page("https://x.fr/jobs")
    assert appels == ["https://x.fr/jobs"] and len(p.liens) == 6


def test_pas_de_repli_si_page_riche(respx_mock):
    respx_mock.get("https://x.fr/jobs").respond(text=RICHE)
    p = Telecharger(httpx.Client(), lambda u: (_ for _ in ()).throw(AssertionError), horloge=Horloge()).page("https://x.fr/jobs")
    assert len(p.liens) == 6


def test_politesse_par_hote(respx_mock):
    respx_mock.get(url__startswith="https://x.fr/").respond(text=RICHE)
    h = Horloge()
    t = Telecharger(httpx.Client(), None, horloge=h)
    t.page("https://x.fr/a")
    t.page("https://x.fr/b")
    assert h.attentes and h.attentes[0] >= 0.99


def test_empreinte_change_si_meme_intitule_autre_id():
    a = analyser_html('<a href="/job?id=1">Technicien PV H/F</a>', "https://x.fr")
    b = analyser_html('<a href="/job?id=1">Technicien PV H/F</a><a href="/job?id=2">Technicien PV H/F</a>', "https://x.fr")
    assert empreinte_page(a) != empreinte_page(b)


def test_empreinte_ignore_jeton_de_session():
    a = analyser_html('<a href="/o/1;jsessionid=AB12?utm_source=x">Ingénieur PV</a>', "https://x.fr")
    b = analyser_html('<a href="/o/1;jsessionid=ZZ99?utm_source=y">Ingénieur PV</a>', "https://x.fr")
    assert empreinte_page(a) == empreinte_page(b)


def test_chargement_tolere_reseau_jamais_calme():
    from playwright.sync_api import TimeoutError as DelaiPlaywright

    from candidatures.pages import charger_page

    class FaussePage:
        def __init__(self):
            self.appels = []

        def goto(self, url, wait_until, timeout):
            self.appels.append(("goto", wait_until))

        def wait_for_load_state(self, etat, timeout):
            self.appels.append(("attente", etat))
            raise DelaiPlaywright("réseau jamais calme")

        def content(self):
            return "<html>offres</html>"
    p = FaussePage()
    assert charger_page(p, "https://x.fr") == "<html>offres</html>"
    assert p.appels == [("goto", "load"), ("attente", "networkidle")]
