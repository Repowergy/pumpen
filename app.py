import io
import re
from pathlib import Path

import pandas as pd
import streamlit as st

st.set_page_config(page_title="Preisvergleich je Artikelnummer", layout="wide")

DEFAULT_DATA_FILE = Path("data/produkte_merged.csv")

COLUMN_ALIASES = {
    "titel": ["titel", "title", "produktname", "product_name", "name", "bezeichnung"],
    "hersteller": ["hersteller", "manufacturer", "brand", "marke"],
    "artikelnummer": ["artikelnummer", "artikel_nr", "artikel-nr", "sku", "article_number", "artnr", "item_number"],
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


@st.cache_data(show_spinner=False)
def read_repo_csv(file_path: str) -> tuple[pd.DataFrame, dict]:
    path = Path(file_path)
    raw = path.read_bytes()
    df, meta = read_uploaded_csv(path.name, raw)
    meta["repo_file"] = str(path)
    return df, meta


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



def format_pct(value):
    if pd.isna(value):
        return ""
    return f"{value:.2f} %".replace(".", ",")



def prepare_dataframe(source_name: str, raw_df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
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
        "fehlender_link": int(df["produktlink"].isna().sum()),
        "fehlende_ean": int(df["ean"].isna().sum()),
        "fehlende_quelle": int(df["quelle"].isna().sum()),
        "gemappte_spalten": rename_map,
    }
    return df, quality



def add_net_prices(df: pd.DataFrame, price_mode: str, vat_rate: float) -> pd.DataFrame:
    out = df.copy()
    if price_mode == "Preis ist brutto":
        out["netto_preis_num"] = out["preis_num"] / (1 + vat_rate / 100)
    else:
        out["netto_preis_num"] = out["preis_num"]
    out["preis_anzeige"] = out["preis_num"].map(format_eur)
    out["netto_preis"] = out["netto_preis_num"].map(format_eur)
    return out



def build_dataset(files, price_mode: str, vat_rate: float) -> tuple[pd.DataFrame, list, list, list]:
    frames = []
    quality_rows = []
    read_meta = []
    read_errors = []

    if files:
        for file in files:
            source_name = Path(file.name).stem
            try:
                raw_df, meta = read_uploaded_csv(file.name, file.getvalue())
                prepared_df, quality = prepare_dataframe(source_name, raw_df)
                frames.append(prepared_df)
                quality_rows.append(quality)
                read_meta.append({"datei": file.name, **meta, "zeilen": len(prepared_df)})
            except Exception as exc:
                read_errors.append({"datei": file.name, "fehler": str(exc)})
    elif DEFAULT_DATA_FILE.exists():
        try:
            raw_df, meta = read_repo_csv(str(DEFAULT_DATA_FILE))
            prepared_df, quality = prepare_dataframe(DEFAULT_DATA_FILE.stem, raw_df)
            frames.append(prepared_df)
            quality_rows.append(quality)
            read_meta.append({"datei": DEFAULT_DATA_FILE.name, **meta, "zeilen": len(prepared_df)})
        except Exception as exc:
            read_errors.append({"datei": str(DEFAULT_DATA_FILE), "fehler": str(exc)})

    if not frames:
        return pd.DataFrame(), quality_rows, read_meta, read_errors

    combined = pd.concat(frames, ignore_index=True)
    combined = add_net_prices(combined, price_mode, vat_rate)
    return combined, quality_rows, read_meta, read_errors



def filter_dataframe(df: pd.DataFrame, selected_sources, selected_categories, selected_manufacturers, only_with_price, only_with_article):
    out = df.copy()
    if selected_sources:
        out = out[out["quelle"].isin(selected_sources)]
    if selected_categories:
        out = out[out["kategorie"].isin(selected_categories)]
    if selected_manufacturers:
        out = out[out["hersteller"].isin(selected_manufacturers)]
    if only_with_price:
        out = out[out["preis_num"].notna()]
    if only_with_article:
        out = out[out["artikelnummer"].notna()]
    return out



def search_articles(df: pd.DataFrame, mode: str, value: str, exact_match: bool) -> pd.DataFrame:
    out = df.copy()
    if not value:
        return out
    needle = value.strip().lower()
    if mode == "Artikelnummer":
        series = out["artikelnummer"].fillna("").str.lower()
        return out[series == needle] if exact_match else out[series.str.contains(re.escape(needle), regex=True, na=False)]
    if mode == "EAN":
        series = out["ean"].fillna("").str.lower()
        return out[series.str.contains(re.escape(needle), regex=True, na=False)]
    series = out["titel"].fillna("").str.lower()
    return out[series.str.contains(re.escape(needle), regex=True, na=False)]



def build_article_options(df: pd.DataFrame) -> list[str]:
    if df.empty:
        return []
    options = []
    dedup = df.drop_duplicates(subset=["artikelnummer"]).copy()
    dedup = dedup.sort_values(by=["artikelnummer", "titel"], na_position="last")
    for _, row in dedup.iterrows():
        artnr = row.get("artikelnummer") or "ohne Artikelnummer"
        title = row.get("titel") or "ohne Titel"
        options.append(f"{artnr} — {title[:120]}")
    return options



def extract_article_number(option_text: str) -> str:
    return option_text.split(" — ", 1)[0].strip()



def build_price_comparison(article_df: pd.DataFrame, reference_shop: str) -> tuple[pd.DataFrame, dict]:
    compare = article_df.copy()
    compare = compare.sort_values(by=["netto_preis_num", "preis_num", "quelle"], ascending=[True, True, True], na_position="last")
    compare = compare.reset_index(drop=True)
    compare["rang"] = compare.index + 1

    cheapest_net = compare["netto_preis_num"].min() if compare["netto_preis_num"].notna().any() else pd.NA
    cheapest_row = compare.loc[compare["netto_preis_num"].idxmin()] if compare["netto_preis_num"].notna().any() else None

    ref_rows = compare[compare["quelle"] == reference_shop] if reference_shop else pd.DataFrame()
    ref_row = None
    if not ref_rows.empty:
        ref_row = ref_rows.sort_values(by=["netto_preis_num", "preis_num"], na_position="last").iloc[0]

    compare["diff_zum_guenstigsten_num"] = compare["netto_preis_num"] - cheapest_net if pd.notna(cheapest_net) else pd.NA
    if pd.notna(cheapest_net) and cheapest_net not in (0, 0.0):
        compare["diff_zum_guenstigsten_pct_num"] = (compare["netto_preis_num"] / cheapest_net - 1) * 100
    else:
        compare["diff_zum_guenstigsten_pct_num"] = pd.NA

    if ref_row is not None and pd.notna(ref_row["netto_preis_num"]):
        compare["diff_zur_referenz_num"] = compare["netto_preis_num"] - ref_row["netto_preis_num"]
        if ref_row["netto_preis_num"] != 0:
            compare["diff_zur_referenz_pct_num"] = (compare["netto_preis_num"] / ref_row["netto_preis_num"] - 1) * 100
        else:
            compare["diff_zur_referenz_pct_num"] = pd.NA
    else:
        compare["diff_zur_referenz_num"] = pd.NA
        compare["diff_zur_referenz_pct_num"] = pd.NA

    compare["status"] = ""
    if cheapest_row is not None:
        compare.loc[compare["quelle"] == cheapest_row["quelle"], "status"] = "🏆 Günstigster"
    if ref_row is not None:
        compare.loc[compare["quelle"] == ref_row["quelle"], "status"] = compare.loc[compare["quelle"] == ref_row["quelle"], "status"].replace("", "⭐ Referenz")
        compare.loc[(compare["quelle"] == ref_row["quelle"]) & (compare["status"] != "⭐ Referenz"), "status"] = "🏆 Günstigster · ⭐ Referenz"

    compare["Preis"] = compare["preis_num"].map(format_eur)
    compare["Netto-Preis"] = compare["netto_preis_num"].map(format_eur)
    compare["Diff. günstigster €"] = compare["diff_zum_guenstigsten_num"].map(format_eur)
    compare["Diff. günstigster %"] = compare["diff_zum_guenstigsten_pct_num"].map(format_pct)
    compare["Diff. Referenz €"] = compare["diff_zur_referenz_num"].map(format_eur)
    compare["Diff. Referenz %"] = compare["diff_zur_referenz_pct_num"].map(format_pct)

    summary = {
        "shops": int(compare["quelle"].nunique()),
        "guenstigster_shop": cheapest_row["quelle"] if cheapest_row is not None else "",
        "guenstigster_netto": cheapest_row["netto_preis_num"] if cheapest_row is not None else pd.NA,
        "referenz_shop": ref_row["quelle"] if ref_row is not None else "",
        "referenz_netto": ref_row["netto_preis_num"] if ref_row is not None else pd.NA,
        "referenz_diff_eur": (ref_row["netto_preis_num"] - cheapest_net) if (ref_row is not None and pd.notna(cheapest_net)) else pd.NA,
        "referenz_diff_pct": ((ref_row["netto_preis_num"] / cheapest_net - 1) * 100) if (ref_row is not None and pd.notna(cheapest_net) and cheapest_net not in (0, 0.0)) else pd.NA,
    }

    view = compare[[
        "rang",
        "status",
        "quelle",
        "titel",
        "hersteller",
        "artikelnummer",
        "ean",
        "Preis",
        "Netto-Preis",
        "Diff. günstigster €",
        "Diff. günstigster %",
        "Diff. Referenz €",
        "Diff. Referenz %",
        "produktlink",
    ]].rename(columns={
        "rang": "Rang",
        "status": "Status",
        "quelle": "Shop",
        "titel": "Titel",
        "hersteller": "Hersteller",
        "artikelnummer": "Artikelnummer",
        "ean": "EAN",
        "produktlink": "Produktlink",
    })
    return view, summary



def build_market_overview(df: pd.DataFrame, reference_shop: str) -> pd.DataFrame:
    if not reference_shop or df.empty:
        return pd.DataFrame()

    valid = df[df["artikelnummer"].notna()].copy()
    if valid.empty:
        return pd.DataFrame()

    cheapest = valid.sort_values(by=["artikelnummer", "netto_preis_num", "preis_num", "quelle"], na_position="last") \
        .drop_duplicates(subset=["artikelnummer"], keep="first")[["artikelnummer", "quelle", "netto_preis_num", "produktlink"]] \
        .rename(columns={"quelle": "guenstigster_shop", "netto_preis_num": "guenstigster_netto_num", "produktlink": "guenstigster_link"})

    reference = valid[valid["quelle"] == reference_shop].copy()
    if reference.empty:
        return pd.DataFrame()
    reference = reference.sort_values(by=["artikelnummer", "netto_preis_num", "preis_num"], na_position="last") \
        .drop_duplicates(subset=["artikelnummer"], keep="first")[["artikelnummer", "titel", "netto_preis_num", "preis_num", "produktlink"]] \
        .rename(columns={"titel": "referenz_titel", "netto_preis_num": "referenz_netto_num", "preis_num": "referenz_preis_num", "produktlink": "referenz_link"})

    overview = reference.merge(cheapest, how="left", on="artikelnummer")
    overview["diff_eur_num"] = overview["referenz_netto_num"] - overview["guenstigster_netto_num"]
    overview["diff_pct_num"] = overview.apply(
        lambda r: ((r["referenz_netto_num"] / r["guenstigster_netto_num"] - 1) * 100)
        if pd.notna(r["referenz_netto_num"]) and pd.notna(r["guenstigster_netto_num"]) and r["guenstigster_netto_num"] not in (0, 0.0)
        else pd.NA,
        axis=1,
    )
    overview["Status"] = overview["diff_eur_num"].apply(
        lambda x: "🏆 Marktführer" if pd.notna(x) and abs(x) < 0.005 else ("🔴 Über Markt" if pd.notna(x) and x > 0 else "🟢 Unter Markt")
    )
    overview["Referenz Netto"] = overview["referenz_netto_num"].map(format_eur)
    overview["Günstigster Netto"] = overview["guenstigster_netto_num"].map(format_eur)
    overview["Differenz €"] = overview["diff_eur_num"].map(format_eur)
    overview["Differenz %"] = overview["diff_pct_num"].map(format_pct)

    return overview[[
        "Status",
        "artikelnummer",
        "referenz_titel",
        "Referenz Netto",
        "guenstigster_shop",
        "Günstigster Netto",
        "Differenz €",
        "Differenz %",
        "referenz_link",
        "guenstigster_link",
    ]].rename(columns={
        "artikelnummer": "Artikelnummer",
        "referenz_titel": "Titel",
        "guenstigster_shop": "Günstigster Shop",
        "referenz_link": "Referenz-Link",
        "guenstigster_link": "Günstigster Link",
    })


st.title("Preisvergleich je Artikelnummer")
st.caption("Vergleiche alle Shops zu einer Artikelnummer, wähle einen Referenz-Shop und sehe sofort günstigsten Anbieter sowie Preisunterschiede in € und %.")

with st.sidebar:
    st.header("Daten & Einstellungen")
    uploaded_files = st.file_uploader(
        "CSV-Dateien hochladen",
        type=["csv", "txt"],
        accept_multiple_files=True,
        help="Eine Gesamtdatei mit Shop-Spalte oder mehrere einzelne Shop-Dateien hochladen.",
    )
    price_mode = st.radio("Preislogik", ["Preis ist brutto", "Preis ist bereits netto"], index=0)
    vat_rate = st.number_input("MwSt. in %", min_value=0.0, max_value=100.0, value=19.0, step=0.1)
    exact_match = st.checkbox("Exakte Suche bei Artikelnummer", value=True)
    only_with_price = st.checkbox("Nur Datensätze mit Preis", value=True)
    only_with_article = st.checkbox("Nur Datensätze mit Artikelnummer", value=True)

combined, quality_rows, read_meta, read_errors = build_dataset(uploaded_files, price_mode, vat_rate)

if combined.empty:
    if DEFAULT_DATA_FILE.exists():
        st.error("Die fest hinterlegte Datei konnte nicht geladen werden.")
    else:
        st.info("Bitte lade mindestens eine CSV hoch oder hinterlege eine Datei unter data/produkte_merged.csv im Repository.")
    if read_errors:
        st.dataframe(pd.DataFrame(read_errors), use_container_width=True, hide_index=True)
    st.stop()

source_options = sorted([x for x in combined["quelle"].dropna().unique().tolist() if x])
category_options = sorted([x for x in combined["kategorie"].dropna().unique().tolist() if x])
manufacturer_options = sorted([x for x in combined["hersteller"].dropna().unique().tolist() if x])

with st.sidebar:
    st.header("Vergleich")
    reference_shop = st.selectbox("Referenz-Shop", options=[""] + source_options, index=0, help="Dein Shop oder der Shop, gegen den alle Preise verglichen werden sollen.")

    st.header("Filter")
    selected_sources = st.multiselect("Shops", source_options, default=source_options)
    selected_categories = st.multiselect("Kategorien", category_options)
    selected_manufacturers = st.multiselect("Hersteller", manufacturer_options)

filtered = filter_dataframe(
    combined,
    selected_sources,
    selected_categories,
    selected_manufacturers,
    only_with_price,
    only_with_article,
)

k1, k2, k3, k4 = st.columns(4)
k1.metric("Shops", filtered["quelle"].nunique())
k2.metric("Datensätze", f"{len(filtered):,}".replace(",", "."))
k3.metric("Artikelnummern", f"{filtered['artikelnummer'].nunique():,}".replace(",", "."))
k4.metric("Referenz-Shop", reference_shop if reference_shop else "nicht gewählt")

if filtered["quelle"].nunique() <= 1:
    st.warning("Aktuell ist nur ein Shop in den Daten erkennbar. Für echten Preisvergleich braucht deine Datei mehrere Shop-/Quellenwerte, z. B. 'quelle', 'shop' oder 'anbieter'.")

search_col, picker_col = st.columns([1, 1])
with search_col:
    search_mode = st.radio("Suchfeld", ["Artikelnummer", "EAN", "Titel"], horizontal=True)
    search_value = st.text_input("Suchbegriff", placeholder="z. B. 2431500, EAN oder Produktname")
with picker_col:
    result_candidates = search_articles(filtered, search_mode, search_value, exact_match)
    article_options = build_article_options(result_candidates if not result_candidates.empty else filtered.head(0))
    selected_option = st.selectbox("Gefundene Artikel", options=article_options, index=0 if article_options else None, placeholder="Artikel auswählen")

if not article_options:
    st.info("Kein passender Artikel gefunden. Prüfe Suche, Filter oder Datenqualität.")
else:
    selected_article_number = extract_article_number(selected_option)
    article_df = filtered[filtered["artikelnummer"].fillna("") == selected_article_number].copy()
    comparison_view, summary = build_price_comparison(article_df, reference_shop)

    first_row = article_df.iloc[0]
    st.markdown("### Artikelübersicht")
    info1, info2, info3, info4 = st.columns(4)
    info1.metric("Artikelnummer", first_row.get("artikelnummer") or "")
    info2.metric("EAN", first_row.get("ean") or "")
    info3.metric("Shops gefunden", summary["shops"])
    info4.metric("Günstigster Shop", summary["guenstigster_shop"] or "")

    info5, info6, info7 = st.columns(3)
    info5.metric("Günstigster Netto-Preis", format_eur(summary["guenstigster_netto"]))
    info6.metric("Referenz-Shop", summary["referenz_shop"] or "nicht gewählt")
    info7.metric(
        "Referenz zu günstigstem",
        format_eur(summary["referenz_diff_eur"]),
        format_pct(summary["referenz_diff_pct"]) if pd.notna(summary["referenz_diff_pct"]) else None,
    )

    st.markdown(f"**Titel:** {first_row.get('titel') or ''}")
    if pd.notna(first_row.get("hersteller")):
        st.markdown(f"**Hersteller:** {first_row.get('hersteller')}")

    st.markdown("### Preisvergleich aller Shops")
    st.dataframe(
        comparison_view,
        use_container_width=True,
        hide_index=True,
        column_config={
            "Produktlink": st.column_config.LinkColumn("Produktlink", display_text="Produkt öffnen"),
        },
    )

    csv_bytes = comparison_view.to_csv(index=False).encode("utf-8-sig")
    st.download_button(
        "Preisvergleich als CSV exportieren",
        data=csv_bytes,
        file_name=f"preisvergleich_{selected_article_number}.csv",
        mime="text/csv",
    )

st.markdown("### Marktüberblick für den Referenz-Shop")
market_view = build_market_overview(filtered, reference_shop)
if market_view.empty:
    st.info("Wähle einen Referenz-Shop mit passenden Artikeln, um die Portfolio-Übersicht gegen den günstigsten Marktpreis zu sehen.")
else:
    mv1, mv2, mv3, mv4 = st.columns(4)
    ref_total = len(market_view)
    over_market = int(market_view["Status"].eq("🔴 Über Markt").sum())
    market_leader = int(market_view["Status"].eq("🏆 Marktführer").sum())
    avg_diff = ""
    if "Differenz %" in market_view.columns and ref_total > 0:
        tmp = filtered[filtered["quelle"] == reference_shop].copy()
        avg_overview = build_market_overview(filtered, reference_shop)
        if not avg_overview.empty:
            pct_numeric = []
            for val in avg_overview["Differenz %"].tolist():
                if val:
                    pct_numeric.append(float(val.replace(" %", "").replace(",", ".")))
            if pct_numeric:
                avg_diff = format_pct(sum(pct_numeric) / len(pct_numeric))
    mv1.metric("Artikel im Referenz-Shop", f"{ref_total:,}".replace(",", "."))
    mv2.metric("Über Markt", f"{over_market:,}".replace(",", "."))
    mv3.metric("Marktführer", f"{market_leader:,}".replace(",", "."))
    mv4.metric("Ø Differenz %", avg_diff)

    st.dataframe(
        market_view,
        use_container_width=True,
        hide_index=True,
        column_config={
            "Referenz-Link": st.column_config.LinkColumn("Referenz-Link", display_text="Referenz öffnen"),
            "Günstigster Link": st.column_config.LinkColumn("Günstigster Link", display_text="Günstigsten öffnen"),
        },
    )

    market_csv = market_view.to_csv(index=False).encode("utf-8-sig")
    st.download_button(
        "Marktüberblick als CSV exportieren",
        data=market_csv,
        file_name="marktueberblick_referenzshop.csv",
        mime="text/csv",
    )

st.markdown("### Datenqualität")
if quality_rows:
    quality_view = pd.DataFrame(quality_rows)[[
        "quelle",
        "zeilen",
        "fehlende_artikelnummer",
        "fehlender_preis",
        "fehlender_link",
        "fehlende_ean",
        "fehlende_quelle",
    ]].rename(columns={
        "quelle": "Datei/Quelle",
        "zeilen": "Zeilen",
        "fehlende_artikelnummer": "Fehlende Artikelnummern",
        "fehlender_preis": "Fehlende Preise",
        "fehlender_link": "Fehlende Links",
        "fehlende_ean": "Fehlende EAN",
        "fehlende_quelle": "Fehlende Shop-/Quellenangaben",
    })
    st.dataframe(quality_view, use_container_width=True, hide_index=True)

if read_errors:
    st.markdown("### Dateifehler")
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
