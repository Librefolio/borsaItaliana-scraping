"""Offline tests: the scheda always reads the dati-completi page too, where it exists (issue #8).

Each page has fields the other lacks. On a share the scheda has the indices and the sector in readable case, while
dati-completi alone has the market capitalisation, the lot size and the market phase (Eni: 75,093,958,213 euro, in
units). On a BTP the scheda alone has the issuer, the yields and the duration, dati-completi alone the coupon type. An
ETF has no dati-completi page (404): the scheda goes on without it.

The rule: the scheda wins, dati-completi fills the empty fields; one request more per instrument, never more. The
fixtures are copies of the real pages of 1/12/2026 (Eni IT0003132476, BTP 3.45% 2048 IT0005273013, iShares Core MSCI
World IE00B4L5Y983), with scripts, styles and images removed.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from borsa_italiana_scraping import ottieni_scheda
from borsa_italiana_scraping.eccezioni import ErroreConnessione
from borsa_italiana_scraping.scheda import _trova_valore

_FIXTURES = Path(__file__).parent / "fixtures"
_ENI = "IT0003132476"
_BTP = "IT0005273013"
_ETF = "IE00B4L5Y983"
_URL = {
    _ENI: "https://www.borsaitaliana.it/borsa/azioni/scheda/IT0003132476-MTAA.html",
    _BTP: "https://www.borsaitaliana.it/borsa/obbligazioni/mot/btp/scheda/IT0005273013-MOTX.html",
    _ETF: "https://www.borsaitaliana.it/borsa/etf/scheda/IE00B4L5Y983-ETFP.html",
}


def _soup(nome: str) -> BeautifulSoup:
    return BeautifulSoup((_FIXTURES / nome).read_text(encoding="utf-8"), "lxml")


class FakeSessione:
    """Serves the saved pages; dati-completi answers 404 where the site does (the ETF), or always with ``senza_dc``."""

    def __init__(self, senza_dc: bool = False) -> None:
        self.senza_dc = senza_dc
        self.richieste_dc: list[str] = []

    def get_html_con_url(self, url: str, params: dict | None = None) -> tuple[BeautifulSoup, str]:
        isin, lingua = params["code"], params["lang"]
        return _soup(f"scheda_{isin}_{lingua}.html"), f"{_URL[isin]}?lang={lingua}"

    def get_html(self, url: str, params: dict | None = None) -> BeautifulSoup:
        self.richieste_dc.append(url)
        nome = f"dati_completi_{params['isin']}_{params['lang']}.html"
        if self.senza_dc or not (_FIXTURES / nome).exists():
            raise ErroreConnessione(f"HTTP 404 per {url}")
        return _soup(nome)

    def chiudi(self) -> None:
        pass


# ---------------------------------------------------------------------------
# A share: what only dati-completi has
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("lingua", ["en", "it"])
def test_azione_prende_capitalizzazione_lotto_e_fase_da_dati_completi(lingua: str) -> None:
    sessione = FakeSessione()
    scheda = ottieni_scheda(_ENI, lingua=lingua, sessione=sessione)

    assert scheda.capitalizzazione == Decimal(75093958213)  # euro, in units
    assert scheda.lotto_minimo == 1
    assert scheda.fase_mercato == "Continuous"
    assert sessione.richieste_dc == ["https://www.borsaitaliana.it/borsa/azioni/dati-completi.html"], "one request more"


@pytest.mark.parametrize(("lingua", "settore"), [("en", "Energy"), ("it", "Energia")])
def test_azione_la_scheda_vince(lingua: str, settore: str) -> None:
    """dati-completi writes the sector in capitals («ENERGY») and has no indices: the scheda's stay."""
    scheda = ottieni_scheda(_ENI, lingua=lingua, sessione=FakeSessione())

    assert scheda.settore == settore
    assert scheda.indici == ["FTSE All-Share Capped", "FTSE Italia All-Share", "FTSE MIB"]
    assert scheda.ticker == "ENI"
    assert scheda.prezzo == Decimal("24.80")
    assert scheda.performance_1y == Decimal("53.73")


@pytest.mark.parametrize("lingua", ["en", "it"])
def test_azione_senza_dati_completi_resta_la_scheda(lingua: str) -> None:
    """A dati-completi page that does not answer leaves the scheda's fields, and only those."""
    scheda = ottieni_scheda(_ENI, lingua=lingua, sessione=FakeSessione(senza_dc=True))

    assert scheda.prezzo == Decimal("24.80")
    assert scheda.ticker == "ENI"
    assert scheda.capitalizzazione is None
    assert scheda.lotto_minimo is None
    assert scheda.fase_mercato is None


# ---------------------------------------------------------------------------
# A BTP: the scheda's issuer and yields, dati-completi's coupon type
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("lingua", "tipo_bond"), [("en", "Fixed Rate"), ("it", "Titolo Con Cedole Tf")])
def test_btp_unisce_le_due_pagine(lingua: str, tipo_bond: str) -> None:
    sessione = FakeSessione()
    scheda = ottieni_scheda(_BTP, lingua=lingua, sessione=sessione)

    # From the scheda alone
    assert scheda.emittente == "REPUBLIC OF ITALY"
    assert scheda.rendimento_lordo == Decimal("4.74")
    assert scheda.rendimento_netto == Decimal("4.24")
    assert scheda.duration_modificata == Decimal("13.78")
    assert scheda.outstanding == Decimal(19882254000)
    # From dati-completi alone
    assert scheda.tipo_bond == tipo_bond
    assert scheda.fase_mercato == "Continuous"
    # On both
    assert scheda.cedola_periodale == Decimal("1.725")
    assert scheda.lotto_minimo == 1000
    assert len(sessione.richieste_dc) == 1


@pytest.mark.parametrize("lingua", ["en", "it"])
def test_btp_scadenza_e_cedola_non_prendono_un_altro_dato(lingua: str) -> None:
    """On the Italian scheda «Scadenza» is also inside «Rendimento effettivo a scadenza lordo» (4,74) and «Cedola»
    inside «Data Stacco prima Cedola» (a date): the expiry is a date, the coupon a rate, never the other row."""
    scheda = ottieni_scheda(_BTP, lingua=lingua, sessione=FakeSessione())

    assert scheda.scadenza == date(2048, 3, 1)
    assert scheda.cedola_periodale == Decimal("1.725")
    assert scheda.cedola_annua is None  # empty on both pages: not invented


def test_btp_le_etichette_ambigue_esistono_davvero() -> None:
    """Guard on the fixture: a loose «Scadenza» or «Cedola» finds the other row, so the exact match is what saves the
    expiry. If this stops holding, the page changed and the test above no longer proves anything."""
    soup = _soup(f"scheda_{_BTP}_it.html")

    assert _trova_valore(soup, ["Scadenza"]) == "4,74"
    assert _trova_valore(soup, ["Cedola"]) == "01/03/17"
    assert _trova_valore(soup, ["Scadenza"], esatta=True) == "01/03/48"


# ---------------------------------------------------------------------------
# An ETF: no dati-completi page
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("lingua", ["en", "it"])
def test_etf_senza_dati_completi_va_avanti(lingua: str) -> None:
    sessione = FakeSessione()
    scheda = ottieni_scheda(_ETF, lingua=lingua, sessione=sessione)

    assert scheda.tipo == "etf"
    assert scheda.prezzo == Decimal("128.94")
    assert scheda.valuta_denominazione == "USD"
    assert scheda.fase_mercato is None
    assert sessione.richieste_dc == ["https://www.borsaitaliana.it/borsa/etf/dati-completi.html"], "asked once, 404"
