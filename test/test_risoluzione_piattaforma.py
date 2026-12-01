"""Offline tests: an instrument the universal page does not resolve is looked up once in the site search, for its platform.

Since the end of 2026 the universal page no longer resolves an EuroTLX bond from its ISIN alone, nor from ISIN and mic:
it stays on ``/search/scheda.html`` until it is given the platform too (``platform=TLX``). A caller that knows only the
ISIN (typed by hand) or ISIN and mic (a binding saved before) got ``StrumentoNonRisolto``.

The rule: when the universal page does not resolve and the caller gave no platform, one request to the site search for
the ISIN; a result with that ISIN (and that mic, when the caller gave one) whose link names a platform gives mic and
platform for one more try. One request more, only on the failure; never a guess: no platform in the link, no search
result, a search that does not answer → the original ``StrumentoNonRisolto``. A platform the caller gave is the
caller's: no search.

The fixtures are copies of the real pages of 1/12/2026 (Anima Holding 1.5% Apr 2028, XS2331921390, EuroTLX): the
universal page that does not resolve, the scheda and the dati-completi page, the search's JSON for the ISIN and for an
ISIN that does not exist; scripts, styles and images removed.
"""

from __future__ import annotations

import copy
import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from bs4 import BeautifulSoup

from borsa_italiana_scraping import StrumentoNonRisolto, ottieni_scheda
from borsa_italiana_scraping.eccezioni import ErroreConnessione

_FIXTURES = Path(__file__).parent / "fixtures"
_ISIN = "XS2331921390"
_SCHEDA = "https://www.borsaitaliana.it/borsa/obbligazioni/eurotlx/scheda/XS2331921390-ETLX.html"
_UNIVERSALE = "https://www.borsaitaliana.it/borsa/search/scheda.html"
_RICERCA = "https://www.borsaitaliana.it/borsa/searchengine/all/json/search.html"


def _soup(nome: str) -> BeautifulSoup:
    return BeautifulSoup((_FIXTURES / nome).read_text(encoding="utf-8"), "lxml")


def _json(nome: str) -> dict[str, Any]:
    return json.loads((_FIXTURES / nome).read_text(encoding="utf-8"))


class FakeSessione:
    """The site as it answered on 1/12/2026: the universal page resolves the EuroTLX bond only with ``platform=TLX``.

    ``non_risolve_mai`` makes the universal page refuse even then; ``ricerca`` replaces the search's JSON (``None``: the
    saved one for the ISIN, an empty one for any other query); ``ricerca_guasta`` makes the search fail in the network.
    Every request is recorded, in order.
    """

    def __init__(
        self,
        non_risolve_mai: bool = False,
        ricerca: dict[str, Any] | None = None,
        ricerca_guasta: bool = False,
    ) -> None:
        self.non_risolve_mai = non_risolve_mai
        self.ricerca = ricerca
        self.ricerca_guasta = ricerca_guasta
        self.richieste: list[tuple[str, dict]] = []

    def get_html_con_url(self, url: str, params: dict | None = None) -> tuple[BeautifulSoup, str]:
        params = dict(params or {})
        self.richieste.append(("scheda", params))
        lingua = params["lang"]
        if url == _SCHEDA:  # the canonical page, asked directly
            return _soup(f"scheda_{_ISIN}_{lingua}.html"), f"{_SCHEDA}?lang={lingua}"
        assert url == _UNIVERSALE
        if params.get("platform") == "TLX" and params.get("mic") in (None, "ETLX") and not self.non_risolve_mai:
            return _soup(f"scheda_{_ISIN}_{lingua}.html"), f"{_SCHEDA}?lang={lingua}"
        return _soup(f"universale_{_ISIN}_{lingua}.html"), f"{_UNIVERSALE}?code={params['code']}&lang={lingua}"

    def get_json(self, url: str, params: dict | None = None) -> dict:
        params = dict(params or {})
        self.richieste.append(("ricerca", params))
        assert url == _RICERCA
        if self.ricerca_guasta:
            raise ErroreConnessione(f"Timeout per {url}")
        if self.ricerca is not None:
            return copy.deepcopy(self.ricerca)
        if params["q"] == _ISIN:
            return _json(f"ricerca_{_ISIN}_{params['lang']}.json")
        return _json("ricerca_vuota.json")

    def get_html(self, url: str, params: dict | None = None) -> BeautifulSoup:
        params = dict(params or {})
        self.richieste.append(("dati_completi", params))
        return _soup(f"dati_completi_{_ISIN}_{params['lang']}.html")

    def chiudi(self) -> None:
        pass

    def tipi(self) -> list[str]:
        return [tipo for tipo, _ in self.richieste]

    def ricerche(self) -> list[dict]:
        return [params for tipo, params in self.richieste if tipo == "ricerca"]

    def schede(self) -> list[dict]:
        return [params for tipo, params in self.richieste if tipo == "scheda"]


def _senza_piattaforma(dati: dict[str, Any]) -> dict[str, Any]:
    """The saved search JSON with ``platform`` taken out of every link (the site's answer, minus that one parameter)."""
    dati = copy.deepcopy(dati)
    for chiave in ("exactSymbolMatch", "quotes"):
        for quote in dati.get(chiave) or []:
            for campo in ("link", "id"):
                quote[campo] = quote[campo].replace("&platform=TLX", "")
    return dati


# ---------------------------------------------------------------------------
# Guards on the fixtures: the site really behaves as the tests assume
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("lingua", ["en", "it"])
def test_la_ricerca_salvata_trova_l_isin_con_la_piattaforma(lingua: str) -> None:
    dati = _json(f"ricerca_{_ISIN}_{lingua}.json")

    links = [quote["link"] for quote in dati["quotes"] if quote["symbol"] == _ISIN]
    assert links, "barrier: the saved search finds the ISIN"
    assert all("mic=ETLX" in link and "platform=TLX" in link for link in links), links


def test_la_ricerca_vuota_non_ha_risultati() -> None:
    assert _json("ricerca_vuota.json")["quotes"] == []


# ---------------------------------------------------------------------------
# The search gives the platform: one request more, then the scheda
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("lingua", ["en", "it"])
def test_solo_isin_si_risolve_con_una_ricerca(lingua: str) -> None:
    sessione = FakeSessione()
    scheda = ottieni_scheda(_ISIN, lingua=lingua, sessione=sessione)

    assert scheda.nome == "Anima H Tf 1,5% Ap28 Call Eur"
    assert scheda.tipo == "obbligazione"
    assert scheda.prezzo == Decimal("96.82")
    assert scheda.emittente == "Anima Holding S.P.A."
    assert scheda.scadenza == date(2028, 4, 22)
    assert scheda.url_pagina == f"{_SCHEDA}?lang={lingua}"
    assert sessione.tipi() == ["scheda", "ricerca", "scheda", "dati_completi"], "one search, one more try, nothing else"
    assert sessione.ricerche() == [{"lang": lingua, "q": _ISIN}]
    assert sessione.schede() == [
        {"code": _ISIN, "lang": lingua},
        {"code": _ISIN, "lang": lingua, "mic": "ETLX", "platform": "TLX"},
    ]


def test_isin_e_mic_senza_piattaforma_si_risolve_con_una_ricerca() -> None:
    """A binding saved with the mic alone: the search adds the platform."""
    sessione = FakeSessione()
    scheda = ottieni_scheda(_ISIN, mic="ETLX", lingua="en", sessione=sessione)

    assert scheda.url_pagina == f"{_SCHEDA}?lang=en"
    assert len(sessione.ricerche()) == 1
    assert sessione.schede() == [
        {"code": _ISIN, "lang": "en", "mic": "ETLX"},
        {"code": _ISIN, "lang": "en", "mic": "ETLX", "platform": "TLX"},
    ]


def test_il_codice_si_normalizza_prima_della_ricerca() -> None:
    sessione = FakeSessione()
    ottieni_scheda(f"  {_ISIN.lower()} ", lingua="en", sessione=sessione)

    assert sessione.ricerche() == [{"lang": "en", "q": _ISIN}]


# ---------------------------------------------------------------------------
# No search: the caller's platform, a page already resolved, a direct URL
# ---------------------------------------------------------------------------


def test_con_la_piattaforma_del_chiamante_nessuna_ricerca() -> None:
    sessione = FakeSessione()
    ottieni_scheda(_ISIN, mic="ETLX", platform="TLX", lingua="en", sessione=sessione)

    assert sessione.ricerche() == []
    assert len(sessione.schede()) == 1


def test_una_piattaforma_del_chiamante_che_non_risolve_non_cerca() -> None:
    """The platform the caller gave is the caller's: no search to second-guess it."""
    sessione = FakeSessione(non_risolve_mai=True)

    with pytest.raises(StrumentoNonRisolto):
        ottieni_scheda(_ISIN, mic="ETLX", platform="TLX", lingua="en", sessione=sessione)
    assert sessione.ricerche() == []
    assert len(sessione.schede()) == 1


def test_con_l_url_diretto_nessuna_ricerca() -> None:
    sessione = FakeSessione()
    ottieni_scheda(_ISIN, lingua="en", sessione=sessione, url_diretto=_SCHEDA)

    assert sessione.ricerche() == []


# ---------------------------------------------------------------------------
# The search does not help: the original error, never a guess
# ---------------------------------------------------------------------------


def test_un_isin_che_la_ricerca_non_trova_resta_non_risolto() -> None:
    sessione = FakeSessione()

    with pytest.raises(StrumentoNonRisolto):
        ottieni_scheda("XS0000000000", lingua="en", sessione=sessione)
    assert sessione.ricerche() == [{"lang": "en", "q": "XS0000000000"}], "one request, no probe, no variants"
    assert len(sessione.schede()) == 1, "no second try"


def test_un_risultato_senza_piattaforma_non_si_indovina() -> None:
    """A link without ``platform`` says nothing: no try with a platform made up (the ``comparto`` is not one)."""
    sessione = FakeSessione(ricerca=_senza_piattaforma(_json(f"ricerca_{_ISIN}_en.json")))

    with pytest.raises(StrumentoNonRisolto):
        ottieni_scheda(_ISIN, lingua="en", sessione=sessione)
    assert len(sessione.ricerche()) == 1
    assert len(sessione.schede()) == 1


def test_un_risultato_di_un_altro_mic_non_si_usa() -> None:
    """The caller's mic says the market: a result on another one is another listing, not this one."""
    sessione = FakeSessione()

    with pytest.raises(StrumentoNonRisolto):
        ottieni_scheda(_ISIN, mic="MOTX", lingua="en", sessione=sessione)
    assert len(sessione.ricerche()) == 1
    assert len(sessione.schede()) == 1


def test_un_risultato_di_un_altro_isin_non_si_usa() -> None:
    dati = _json(f"ricerca_{_ISIN}_en.json")
    for chiave in ("exactSymbolMatch", "quotes"):
        for quote in dati[chiave]:
            quote["symbol"] = "XS9999999999"
    sessione = FakeSessione(ricerca=dati)

    with pytest.raises(StrumentoNonRisolto):
        ottieni_scheda(_ISIN, lingua="en", sessione=sessione)
    assert len(sessione.schede()) == 1


def test_una_ricerca_che_non_risponde_lascia_l_errore_originale() -> None:
    """The search failing in the network is not the caller's problem: the scheda's own error, not the search's."""
    sessione = FakeSessione(ricerca_guasta=True)

    with pytest.raises(StrumentoNonRisolto):
        ottieni_scheda(_ISIN, lingua="en", sessione=sessione)
    assert len(sessione.ricerche()) == 1
    assert len(sessione.schede()) == 1


def test_il_secondo_tentativo_fallito_dice_cosa_ha_provato() -> None:
    sessione = FakeSessione(non_risolve_mai=True)

    with pytest.raises(StrumentoNonRisolto, match="platform=TLX"):
        ottieni_scheda(_ISIN, lingua="en", sessione=sessione)
    assert len(sessione.ricerche()) == 1
    assert len(sessione.schede()) == 2, "one more try, never a loop"
