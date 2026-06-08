import io
import re
from pathlib import Path

import pandas as pd
import streamlit as st

st.set_page_config(page_title="Wettbewerber-Dashboard", layout="wide")

COLUMN_ALIASES = {
    "titel": ["titel", "title", "produktname", "product_name", "name", "bezeichnung"],
    "hersteller": ["hersteller", "manufacturer", "brand", "marke"],
    "artikelnummer": ["artikelnummer", "artikel_nr", "artikel-nr", "sku", "article_number", "artnr", "artikel no", "item_number"],
    "ean": ["ean", "gtin", "barcode"],
    "preis": ["preis", "price", "gross_price", "brutto_preis", "bruttopreis", "verkaufspreis", "net_price", "nettopreis", "netto_preis"],
    "waehrung": ["waehrung", "currency", "curr"],
    "kategorie": ["kategorie", "category", "warengruppe"],
    "produkt_url": ["produkt_url", "product_url", "url", "link", "produktlink", "product_link"],
    "quelle": ["quelle", "shop", "anbieter", "haendler", "haendlername", "vendor", "competitor", "wettbewerber", "store", "seller"],
}

EXPECTED_COLUMNS = list(COLUMN_ALIASES.keys())
MISSING_MARKERS = {"", "not_found", "null", "none", "nan", "n/a", "na", "-"}


def normalize_header(value: str) -> str:
    if value is None:
        return ""
    value = str(value).strip().lower()
    value = value.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    value = re.sub(r"[^a-z0-9]+", "_", value)
    return value.strip("_")


NORMALIZED_ALIAS_MAP = {
    canonical: {normalize_header(canonical), *[normalize_header(a) for a in aliases]}
    for canonical, aliases in COLUMN_ALIASES.items()
}


def detect_delimiter(file_bytes: bytes) -> str:
    head = file_bytes[:4096].decode("utf-8", errors="ignore")
    first_lines = "\n".join(head.splitlines()[:5])
    semicolons = first_lines.count(";")
    commas = first_lines.count(",")
    return ";" if semicolons > commas else ","


@st.cache_data(show_spinner=False)
def read_uploaded_csv(file_name: str, file_bytes: bytes) -> tuple[pd.DataFrame, dict]:
    delimiter = detect_delimiter(file_bytes)
    last_error = None
    for encoding in ["utf-8-sig", "utf-8", "latin-1"]:
        try:
            df = pd.read_csv(io.BytesIO(file_bytes), sep=delimiter, encoding=encoding, dtype=str)
            return df, {"encoding": encoding, "delimiter": delimiter}
        except Exception as exc:
            last_error = exc
    raise ValueError(f"CSV konnte nicht gelesen werden: {last_error}")


def map_columns(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    rename_map = {}
    existing_normalized = {col: normalize_header(col) for col in df.columns}
    for canonical, aliases in NORMALIZED_ALIAS_MAP.items():
        for original, normalized in existing_normalized.items():
            if normalized in aliases and canonical not in rename_map.values():
                rename_map[original] = canonical
                break

    mapped = df.rename(columns=rename_map).copy()
    for col in EXPECTED_COLUMNS:
        if col not in mapped.columns:
            mapped[col] = pd.NA
    return mapped[EXPECTED_COLUMNS], rename_map


def clean_text_value(value):
    if pd.isna(value):
        return pd.NA
    text = str(value).strip()
    if normalize_header(text) in MISSING_MARKERS or text.lower().strip() in MISSING_MARKERS:
        return pd.NA
    return text


def parse_price(value):
    if pd.isna(value):
        return pd.NA
    text = str(value).strip()
    if not text:
        return pd.NA
    low = text.lower().strip()
    if low in MISSING_MARKERS:
        return pd.NA

    text = text.replace("\xa0", " ")
    text = re.sub(r"[^0-9,.-]", "", text)
    if not text:
        return pd.NA

    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "")
            text = text.replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        text = text.replace(".", "")
        text = text.replace(",", ".")

    try:
        return float(text)
    except Exception:
        return pd.NA


def format_eur(value):
    if pd.isna(value):
        return ""
    return f"{value:,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")


def build_download_frame(df: pd.DataFrame) -> pd.DataFrame:
    export_df = df.copy()
    numeric_cols = [
        "preis_num",
        "netto_preis_num",
        "master_preis_num",
        "master_netto_preis_num",
        "wettbewerber_preis_num",
        "wettbewerber_netto_preis_num",
    ]
    for col in numeric_cols:
        if col in export_df.columns:
            export_df[col] = export_df[col].round(2)
    return export_df


def prepare_source_dataframe(source_name: str, raw_df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    df, rename_map = map_columns(raw_df)
    for col in EXPECTED_COLUMNS:
        df[col] = df[col].map(clean_text_value)

    df["preis_num"] = df["preis"].map(parse_price)
    df["quelle"] = df["quelle"].fillna(source_name)
    df["produktlink"] = df["produkt_url"]

    quality = {
        "quelle": source_name,
        "zeilen": len(df),
        "fehlende_artikelnummer": int(df["artikelnummer"].isna().sum()),
        "fehlender_preis": int(df["preis_num"].isna().sum()),
        "fehlender_link": int(df["produkt_url"].isna().sum()),
        "fehlende_ean": int(df["ean"].isna().sum()),
        "fehlende_quelle": int(df["quelle"].isna().sum()),
        "gemappte_spalten": rename_map,
    }
    return df, quality


def add_net_prices(df: pd.DataFrame, price_mode: str, vat_rate: float) -> pd.DataFrame:
    out = df.copy()
    if price_mode == "Preis ist brutto":
        out["netto_preis_num"] = out["preis_num"] / (1 + vat_rate / 100)
        out["preis_typ"] = "brutto"
    else:
        out["netto_preis_num"] = out["preis_num"]
        out["preis_typ"] = "netto"
    out["preis_anzeige"] = out["preis_num"].map(format_eur)
    out["netto_preis"] = out["netto_preis_num"].map(format_eur)
    return out


def build_cheapest_competitor_table(competitor_df: pd.DataFrame) -> pd.DataFrame:
    valid = competitor_df[competitor_df["artikelnummer"].notna()].copy()
    if valid.empty:
        return pd.DataFrame(columns=[
            "artikelnummer",
            "wettbewerber",
            "wettbewerber_titel",
            "wettbewerber_preis",
            "wettbewerber_preis_num",
            "wettbewerber_netto_preis",
            "wettbewerber_netto_preis_num",
            "wettbewerber_link",
            "wettbewerber_ean",
            "wettbewerber_kategorie",
        ])

    valid["sort_netto"] = valid["netto_preis_num"].fillna(float("inf"))
    valid["sort_preis"] = valid["preis_num"].fillna(float("inf"))
    valid = valid.sort_values(
        by=["artikelnummer", "sort_netto", "sort_preis", "quelle"],
        ascending=[True, True, True, True],
        na_position="last",
    )
    cheapest = valid.drop_duplicates(subset=["artikelnummer"], keep="first").copy()
    cheapest = cheapest.rename(columns={
        "quelle": "wettbewerber",
        "titel": "wettbewerber_titel",
        "preis_anzeige": "wettbewerber_preis",
        "preis_num": "wettbewerber_preis_num",
        "netto_preis": "wettbewerber_netto_preis",
        "netto_preis_num": "wettbewerber_netto_preis_num",
        "produktlink": "wettbewerber_link",
        "ean": "wettbewerber_ean",
        "kategorie": "wettbewerber_kategorie",
    })
    return cheapest[[
        "artikelnummer",
        "wettbewerber",
        "wettbewerber_titel",
        "wettbewerber_preis",
        "wettbewerber_preis_num",
        "wettbewerber_netto_preis",
        "wettbewerber_netto_preis_num",
        "wettbewerber_link",
        "wettbewerber_ean",
        "wettbewerber_kategorie",
    ]]


def build_master_match_table(master_df: pd.DataFrame, cheapest_df: pd.DataFrame) -> pd.DataFrame:
    if master_df.empty:
        return pd.DataFrame()
    base = master_df.copy().rename(columns={
        "titel": "master_titel",
        "hersteller": "master_hersteller",
        "ean": "master_ean",
        "preis_anzeige": "master_preis",
        "preis_num": "master_preis_num",
        "netto_preis": "master_netto_preis",
        "netto_preis_num": "master_netto_preis_num",
        "waehrung": "master_waehrung",
        "kategorie": "master_kategorie",
        "produktlink": "master_link",
    })
    merged = base.merge(cheapest_df, how="left", on="artikelnummer")
    merged["hat_wettbewerbertreffer"] = merged["wettbewerber"].notna().map(lambda x: "Ja" if x else "Nein")
    merged["preisabstand_netto_num"] = merged["master_netto_preis_num"] - merged["wettbewerber_netto_preis_num"]
    merged["preisabstand_netto"] = merged["preisabstand_netto_num"].map(format_eur)
    return merged


st.title("Wettbewerber-Dashboard für Produktdaten")
st.caption("CSV-Dateien hochladen, nach Artikelnummer suchen und Wettbewerberpreise inkl. Netto-Wert vergleichen.")

with st.sidebar:
    st.header("Daten & Einstellungen")
    master_file = st.file_uploader(
        "Master-CSV hochladen",
        type=["csv", "txt"],
        accept_multiple_files=False,
        help="Eigene Produkt-Masterdatei oder kombinierte Gesamtdaten-Datei.",
    )
    uploaded_files = st.file_uploader(
        "Wettbewerber-CSV-Dateien hochladen",
        type=["csv", "txt"],
        accept_multiple_files=True,
        help="Optional: mehrere einzelne Wettbewerber-Dateien hochladen.",
    )

    price_mode = st.radio(
        "Preislogik",
        options=["Preis ist brutto", "Preis ist bereits netto"],
        index=0,
    )
    vat_rate = st.number_input("MwSt. in %", min_value=0.0, max_value=100.0, value=19.0, step=0.1)
    exact_match = st.checkbox("Exakte Suche bei Artikelnummer", value=False)
    only_with_price = st.checkbox("Nur Datensätze mit Preis", value=False)
    only_with_article = st.checkbox("Nur Datensätze mit Artikelnummer", value=False)
    only_master_hits = st.checkbox("Im Master-Abgleich nur Treffer mit Wettbewerber anzeigen", value=False)

if not uploaded_files and master_file is None:
    st.info("Bitte lade mindestens eine Datei hoch. Du kannst entweder nur eine kombinierte Master/Gesamtdatei nutzen oder zusätzlich einzelne Wettbewerber-CSV-Dateien hochladen.")
    st.stop()

all_frames = []
quality_rows = []
read_meta = []
read_errors = []

for file in uploaded_files or []:
    source_name = Path(file.name).stem
    file_bytes = file.getvalue()
    try:
        raw_df, meta = read_uploaded_csv(file.name, file_bytes)
        prepared_df, quality = prepare_source_dataframe(source_name, raw_df)
        all_frames.append(prepared_df)
        quality_rows.append(quality)
        read_meta.append({"datei": file.name, **meta, "zeilen": len(prepared_df), "typ": "Wettbewerber"})
    except Exception as exc:
        read_errors.append({"datei": file.name, "fehler": str(exc), "typ": "Wettbewerber"})

combined = pd.concat(all_frames, ignore_index=True) if all_frames else pd.DataFrame(columns=EXPECTED_COLUMNS + ["preis_num", "produktlink"])
if not combined.empty:
    combined = add_net_prices(combined, price_mode, vat_rate)

master_df = pd.DataFrame()
master_quality = None
if master_file is not None:
    try:
        raw_master_df, master_meta = read_uploaded_csv(master_file.name, master_file.getvalue())
        master_df, master_quality = prepare_source_dataframe(Path(master_file.name).stem, raw_master_df)
        master_df = add_net_prices(master_df, price_mode, vat_rate)
        quality_rows.append(master_quality)
        read_meta.append({"datei": master_file.name, **master_meta, "zeilen": len(master_df), "typ": "Master/Gesamtdatei"})
    except Exception as exc:
        read_errors.append({"datei": master_file.name, "fehler": str(exc), "typ": "Master/Gesamtdatei"})
        st.error(f"Datei konnte nicht verarbeitet werden: {exc}")

if combined.empty and master_df.empty:
    st.error("Keine Datei konnte erfolgreich verarbeitet werden.")
    if read_errors:
        st.dataframe(pd.DataFrame(read_errors), use_container_width=True)
    st.stop()

search_base = combined.copy() if not combined.empty else master_df.copy()
search_base_label = "Wettbewerberdaten" if not combined.empty else "Gesamtdatei"

with st.sidebar:
    st.header("Filter")
    source_options = sorted([x for x in search_base["quelle"].dropna().unique().tolist() if x])
    selected_sources = st.multiselect("Quelle / Shop", source_options, default=source_options)

    category_options = sorted([x for x in search_base["kategorie"].dropna().unique().tolist() if x])
    selected_categories = st.multiselect("Kategorie", category_options)

    manufacturer_options = sorted([x for x in search_base["hersteller"].dropna().unique().tolist() if x])
    selected_manufacturers = st.multiselect("Hersteller", manufacturer_options)

filtered = search_base.copy()
if selected_sources:
    filtered = filtered[filtered["quelle"].isin(selected_sources)]
if selected_categories:
    filtered = filtered[filtered["kategorie"].isin(selected_categories)]
if selected_manufacturers:
    filtered = filtered[filtered["hersteller"].isin(selected_manufacturers)]
if only_with_price:
    filtered = filtered[filtered["preis_num"].notna()]
if only_with_article:
    filtered = filtered[filtered["artikelnummer"].notna()]

col1, col2, col3, col4 = st.columns(4)
col1.metric("Wettbewerber-Dateien", len(all_frames))
col2.metric(f"Datensätze in {search_base_label}", f"{len(search_base):,}".replace(",", "."))
col3.metric("Nach Filtern", f"{len(filtered):,}".replace(",", "."))
col4.metric("Master geladen", "Ja" if not master_df.empty else "Nein")

if combined.empty and not master_df.empty:
    st.info("Aktuell wird nur deine hochgeladene Gesamt-/Masterdatei für die Suche verwendet. Wenn darin eine Spalte wie 'quelle', 'shop' oder 'anbieter' existiert, kannst du links nach Shops filtern.")

st.subheader(f"Suche in {search_base_label}")
search_mode = st.radio("Suchfeld", ["Artikelnummer", "EAN", "Titel"], horizontal=True)
search_value = st.text_input("Suchbegriff", placeholder="z. B. 123456 oder EAN oder Produktbezeichnung")

search_df = filtered.copy()
if search_value:
    needle = search_value.strip().lower()
    if search_mode == "Artikelnummer":
        series = search_df["artikelnummer"].fillna("").str.lower()
        if exact_match:
            search_df = search_df[series == needle]
        else:
            search_df = search_df[series.str.contains(re.escape(needle), regex=True, na=False)]
    elif search_mode == "EAN":
        series = search_df["ean"].fillna("").str.lower()
        search_df = search_df[series.str.contains(re.escape(needle), regex=True, na=False)]
    else:
        series = search_df["titel"].fillna("").str.lower()
        search_df = search_df[series.str.contains(re.escape(needle), regex=True, na=False)]

sort_option = st.selectbox(
    "Sortierung",
    ["Niedrigster Netto-Preis", "Niedrigster Preis", "Quelle A-Z"],
    index=0,
)

if sort_option == "Niedrigster Netto-Preis":
    search_df = search_df.sort_values(by=["netto_preis_num", "preis_num"], ascending=[True, True], na_position="last")
elif sort_option == "Niedrigster Preis":
    search_df = search_df.sort_values(by=["preis_num", "netto_preis_num"], ascending=[True, True], na_position="last")
else:
    search_df = search_df.sort_values(by=["quelle", "titel"], ascending=[True, True], na_position="last")

if not search_df.empty and search_df["netto_preis_num"].notna().any():
    min_net = search_df["netto_preis_num"].min()
    search_df["guenstigster_anbieter"] = search_df["netto_preis_num"].apply(
        lambda x: "✅ günstigster Anbieter" if pd.notna(x) and x == min_net else ""
    )
else:
    search_df["guenstigster_anbieter"] = ""

st.metric("Treffer", f"{len(search_df):,}".replace(",", "."))

show_df = search_df[
    [
        "quelle",
        "titel",
        "hersteller",
        "artikelnummer",
        "ean",
        "preis_anzeige",
        "netto_preis",
        "waehrung",
        "kategorie",
        "produktlink",
        "guenstigster_anbieter",
    ]
].rename(
    columns={
        "quelle": "Quelle",
        "titel": "Titel",
        "hersteller": "Hersteller",
        "artikelnummer": "Artikelnummer",
        "ean": "EAN",
        "preis_anzeige": "Preis",
        "netto_preis": "Netto-Preis",
        "waehrung": "Währung",
        "kategorie": "Kategorie",
        "produktlink": "Produktlink",
        "guenstigster_anbieter": "Hinweis",
    }
)

st.subheader("Suchergebnisse")
st.dataframe(
    show_df,
    use_container_width=True,
    column_config={
        "Produktlink": st.column_config.LinkColumn("Produktlink", display_text="Produkt öffnen"),
    },
    hide_index=True,
)

if not show_df.empty:
    export_base = build_download_frame(search_df)
    csv_bytes = export_base.to_csv(index=False).encode("utf-8-sig")
    st.download_button(
        "Suchergebnisse als CSV exportieren",
        data=csv_bytes,
        file_name="suchergebnisse.csv",
        mime="text/csv",
    )

    excel_buffer = io.BytesIO()
    with pd.ExcelWriter(excel_buffer, engine="openpyxl") as writer:
        build_download_frame(search_df).to_excel(writer, index=False, sheet_name="Ergebnisse")
    st.download_button(
        "Suchergebnisse als Excel exportieren",
        data=excel_buffer.getvalue(),
        file_name="suchergebnisse.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

if not combined.empty and not master_df.empty:
    st.subheader("Direkter Artikelnummer-Abgleich mit Master-CSV")
    cheapest_competitor = build_cheapest_competitor_table(filtered)
    master_match = build_master_match_table(master_df, cheapest_competitor)

    master_search = st.text_input(
        "Master-Suche",
        placeholder="Artikelnummer, EAN oder Titel aus der Master-CSV suchen",
        key="master_search",
    )
    master_mode = st.radio(
        "Suche im Master",
        ["Artikelnummer", "EAN", "Titel"],
        horizontal=True,
        key="master_mode",
    )

    if master_search:
        needle = master_search.strip().lower()
        if master_mode == "Artikelnummer":
            series = master_match["artikelnummer"].fillna("").str.lower()
            if exact_match:
                master_match = master_match[series == needle]
            else:
                master_match = master_match[series.str.contains(re.escape(needle), regex=True, na=False)]
        elif master_mode == "EAN":
            series = master_match["master_ean"].fillna("").str.lower()
            master_match = master_match[series.str.contains(re.escape(needle), regex=True, na=False)]
        else:
            series = master_match["master_titel"].fillna("").str.lower()
            master_match = master_match[series.str.contains(re.escape(needle), regex=True, na=False)]

    if only_with_article:
        master_match = master_match[master_match["artikelnummer"].notna()]
    if only_master_hits:
        master_match = master_match[master_match["wettbewerber"].notna()]

    match_count = int(master_match["wettbewerber"].notna().sum())
    m1, m2, m3 = st.columns(3)
    m1.metric("Master-Datensätze", f"{len(master_df):,}".replace(",", "."))
    m2.metric("Treffer mit Wettbewerber", f"{match_count:,}".replace(",", "."))
    m3.metric("Ohne Treffer", f"{(len(master_match) - match_count):,}".replace(",", "."))

    master_view = master_match[[
        "artikelnummer",
        "master_titel",
        "master_hersteller",
        "master_ean",
        "master_preis",
        "master_netto_preis",
        "master_link",
        "wettbewerber",
        "wettbewerber_titel",
        "wettbewerber_preis",
        "wettbewerber_netto_preis",
        "preisabstand_netto",
        "wettbewerber_link",
        "hat_wettbewerbertreffer",
    ]].rename(columns={
        "artikelnummer": "Artikelnummer",
        "master_titel": "Master-Titel",
        "master_hersteller": "Master-Hersteller",
        "master_ean": "Master-EAN",
        "master_preis": "Eigener Preis",
        "master_netto_preis": "Eigener Netto-Preis",
        "master_link": "Eigener Link",
        "wettbewerber": "Günstigster Wettbewerber",
        "wettbewerber_titel": "Wettbewerber-Titel",
        "wettbewerber_preis": "Wettbewerber-Preis",
        "wettbewerber_netto_preis": "Wettbewerber-Netto-Preis",
        "preisabstand_netto": "Preisabstand Netto",
        "wettbewerber_link": "Wettbewerber-Link",
        "hat_wettbewerbertreffer": "Treffer",
    })

    st.dataframe(
        master_view,
        use_container_width=True,
        column_config={
            "Eigener Link": st.column_config.LinkColumn("Eigener Link", display_text="Master öffnen"),
            "Wettbewerber-Link": st.column_config.LinkColumn("Wettbewerber-Link", display_text="Produkt öffnen"),
        },
        hide_index=True,
    )

    if not master_view.empty:
        export_master = build_download_frame(master_match)
        csv_master = export_master.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            "Master-Abgleich als CSV exportieren",
            data=csv_master,
            file_name="master_wettbewerber_abgleich.csv",
            mime="text/csv",
        )

        excel_master = io.BytesIO()
        with pd.ExcelWriter(excel_master, engine="openpyxl") as writer:
            export_master.to_excel(writer, index=False, sheet_name="Master-Abgleich")
        st.download_button(
            "Master-Abgleich als Excel exportieren",
            data=excel_master.getvalue(),
            file_name="master_wettbewerber_abgleich.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
elif not master_df.empty and combined.empty:
    st.info("Kein separater Wettbewerber-Upload vorhanden. Deine Master-/Gesamtdatei wird bereits oben durchsucht. Für einen direkten Master-vs.-Wettbewerber-Abgleich brauchst du zusätzlich separate Wettbewerber-Dateien oder eine Shop-/Quellen-Spalte in der Gesamtdatei zur Auswertung.")

st.subheader("Datenqualität")
quality_df = pd.DataFrame(quality_rows)
if not quality_df.empty:
    quality_view = quality_df[["quelle", "zeilen", "fehlende_artikelnummer", "fehlender_preis", "fehlender_link", "fehlende_ean", "fehlende_quelle"]].rename(
        columns={
            "quelle": "Datei/Quelle",
            "zeilen": "Zeilen",
            "fehlende_artikelnummer": "Fehlende Artikelnummern",
            "fehlender_preis": "Fehlende Preise",
            "fehlender_link": "Fehlende Links",
            "fehlende_ean": "Fehlende EAN",
            "fehlende_quelle": "Fehlende Shop-/Quellenangaben",
        }
    )
    st.dataframe(quality_view, use_container_width=True, hide_index=True)

for row in quality_rows:
    if row["fehlende_artikelnummer"] == row["zeilen"]:
        st.warning(f"In Datei '{row['quelle']}' fehlen alle Artikelnummern.")
    if row["fehlender_preis"] == row["zeilen"]:
        st.warning(f"In Datei '{row['quelle']}' fehlen alle Preise. Netto-Berechnung ist dort nicht möglich.")

if read_errors:
    st.subheader("Dateifehler")
    st.dataframe(pd.DataFrame(read_errors), use_container_width=True, hide_index=True)

with st.expander("Import-Protokoll"):
    if read_meta:
        st.dataframe(pd.DataFrame(read_meta), use_container_width=True, hide_index=True)
    mapped_rows = []
    for row in quality_rows:
        mapped_rows.append({
            "Quelle": row["quelle"],
            "Gemappte Spalten": ", ".join([f"{k}→{v}" for k, v in row["gemappte_spalten"].items()]) or "Keine Alias-Zuordnung nötig",
        })
    if mapped_rows:
        st.dataframe(pd.DataFrame(mapped_rows), use_container_width=True, hide_index=True)
