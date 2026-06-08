# Wettbewerber-Dashboard

Streamlit-App zum Vergleich von Wettbewerber-Produktdaten per CSV.

## Funktionen

- Upload von mehreren **Wettbewerber-CSV-Dateien**
- Upload einer **eigenen Master-CSV**
- Suche nach:
  - Artikelnummer
  - EAN
  - Titel
- direkter **Artikelnummer-Abgleich** zwischen Master und Wettbewerbern
- Anzeige des **günstigsten Wettbewerberpreises** je Artikel
- Anzeige von:
  - Wettbewerber
  - Preis
  - Netto-Preis
  - Produktlink
  - Preisabstand netto
- Filter nach Quelle, Kategorie und Hersteller
- Export der Ergebnisse als **CSV** und **Excel**
- Datenqualitäts-Hinweise bei fehlenden Feldern

## Erwartete CSV-Felder

Die App kann mit leicht abweichenden Spaltennamen umgehen. Optimal sind diese Felder:

- `titel`
- `hersteller`
- `artikelnummer`
- `ean`
- `preis`
- `waehrung`
- `kategorie`
- `produkt_url`

## Lokal starten

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Deployment mit Streamlit Community Cloud

1. Dieses Repository nach GitHub hochladen
2. In Streamlit Community Cloud mit GitHub verbinden
3. Repository auswählen
4. Als Startdatei `app.py` angeben
5. App deployen

## Wichtiger Hinweis

Für den direkten Master-Abgleich müssen in der **Master-CSV** und in den **Wettbewerber-Dateien** idealerweise mindestens diese Felder vorhanden sein:

- `artikelnummer`
- `preis`
- `produkt_url`

Wenn `preis` oder `artikelnummer` fehlen, importiert die App die Datei trotzdem, zeigt aber entsprechende Hinweise zur Datenqualität an.
