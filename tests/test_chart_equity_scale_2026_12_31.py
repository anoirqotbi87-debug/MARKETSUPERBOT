"""Regression v1.5.5 : la serie « Courbe d'equite » ne doit pas etendre l'echelle de temps du graphique
en mode chandeliers.

Cause du bug constate en v1.5.4 : la serie equity (859 points espaces de 5 min ~ 3,6 jours) etait
alimentee en permanence sur le meme graphique que les bougies. Au changement de position,
fitContent() fittait l'union des deux series -> les 200 bougies M5 du symbole (16,6 h) etaient
compressees dans une mince bande a droite (fond noir + volume seulement).
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHART = ROOT / "frontend" / "src" / "components" / "ChartPanel.tsx"


def _src() -> str:
    return CHART.read_text(encoding="utf-8")


def test_equity_series_only_fed_in_equity_mode():
    src = _src()
    guard = "if (chartType !== 'equity' || equityCurve.length === 0) {"
    assert guard in src
    assert "series.setData([]);" in src
    # le garde qui vide la serie precede toujours l'alimentation par les valeurs d'equite
    assert src.index(guard) < src.index("series.setData(equityCurve.map(")
    # l'effet depend bien de chartType (sinon pas de vidage au retour en mode chandeliers)
    assert "}, [chartType, equityCurve, symbolCandles, selectedTimeframe]);" in src


def test_fit_content_on_chart_type_switch():
    src = _src()
    assert "const equityShownRef = useRef(false);" in src
    assert "if (chartType !== 'equity') chart.timeScale().fitContent();" in src
    assert "if (!equityShownRef.current) {" in src


def test_candles_fit_content_still_present():
    src = _src()
    assert "(symbolChanged || prevCandleLenRef.current === 0)" in src
    assert "chartRef.current.timeScale().fitContent();" in src
