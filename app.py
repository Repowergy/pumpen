from pathlib import Path
import io
import re

import pandas as pd
import streamlit as st

st.set_page_config(page_title="Preisvergleich Dashboard", layout="wide")

DEFAULT_DATA_FILE = Path("data/produkte_dashboard_ready_normalisiert.csv")
MISSING_VALUES = {"", "not_found", "null", "none", "nan", "n/a", "na", "-"}

COLUMN_ALIASES = {
    "record_id": ["record_id"],
    "source_shop": ["source_shop", "quelle", "shop", "anbieter", "haendler", "vendor", "competitor"],
    "source_file": ["source_file"],
    "source_url": ["source_url"],
    "scraped_at": ["scraped_at"],
    "product_title": ["product_title", "titel", "title", "produktname", "name", "bezeichnung"],
    "brand_norm": ["brand_norm", "brand", "marke"],
    "manufacturer_norm": ["manufacturer_norm", "manufacturer", "hersteller"],
    "article_number_norm": ["article_number_norm", "artikelnummer", "article_number", "artnr"],
    "manufacturer_article_number_norm": ["manufacturer_article_number_norm", "manufacturer_article_number", "mfr_article_number"],
    "sku_norm": ["sku_norm", "sku"],
    "ean_norm": ["ean_norm", "ean"],
    "gtin_norm": ["gtin_norm", "gtin"],
    "price_value": ["price_value", "preis", "price", "gross_price", "brutto_preis", "bruttopreis", "netto_preis", "net_price"],
    "currency_norm": ["currency_norm", "waehrung", "currency"],
    "category_norm": ["category_norm", "kategorie", "category"],
    "subcategory_norm": ["subcategory_norm", "subcategory", "unterkategorie"],
    "availability_norm": ["availability_norm", "availability", "verfuegbarkeit"],
    "status_norm": ["status_norm", "status"],
    "product_url": ["product_url", "produkt_url", "url", "link", "produktlink"],
    "image_url": ["image_url", "bild_url", "image"],
    "search_text": ["search_text"],
}


def normalize_header(value: str) -> str:
    value = "" if value is None else str(value).strip().lower()
    value = value.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    value = re.sub(r"[^a-z0-9]+", "_", value)
    return value.strip("_")


NORMALIZED_ALIASES = {
    key: {normalize_header(key), *[normalize_header(v) for v in values]}
    for key, values in COLUMN_ALIASES.items()
}


EXPECTED_COLUMNS = list(COLUMN_ALIASES.keys())


def is_missing(value) -> bool:
    if pd.isna(value):
        return True
    txt = str(value).strip()
    return normalize_header(txt) in MISSING_VALUES or txt.lower().strip() in MISSING_VALUES


def clean_text(value):
    if is_missing(value):
        return pd.NA
    return str(value).strip()


def clean_identifier(value):
    if is_missing(value):
        return pd.NA
    txt = str(value).strip().upper()
    txt = re.sub(r"\s+", "", txt)
    return txt or pd.NA


def parse_price(value):
    if is_missing(value):
        return pd.NA
    txt = str(value).strip().replace("\xa0", " ")
    txt = re.sub(r"[^0-9,.-]", "", txt)
    if not txt:
        return pd.NA

    if "," in txt and "." in txt:
        if txt.rfind(",") > txt.rfind("."):
            txt = txt.replace(".", "")
            txt = txt.replace(",", ".")
        else:
            txt = txt.replace(",", "")
    elif "," in txt:
        txt = txt.replace(".", "")
        txt = txt.replace(",", ".")

    try:
        return float(txt)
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


def detect_delimiter(file_bytes: bytes) -> str:
    head = file_bytes[:4096].decode("utf-8", errors="ignore")
    sample = "\n".join(head.splitlines()[:5])
    return ";" if sample.count(";") > sample.count(",") else ","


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
def read_repo_csv(path_str: str) -> tuple[pd.DataFrame, dict]:
    path = Path(path_str)
    raw = path.read_bytes()
    df, meta = read_uploaded_csv(path.name, raw)
    meta["repo_file"] = str(path)
    return df, meta


def align_columns(raw_df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    normalized_columns = {col: normalize_header(col) for col in raw_df.columns}
    rename_map = {}
    for canonical, aliases in NORMALIZED_ALIASES.items():
        for original, normalized in normalized_columns.items():
            if normalized in aliases and canonical not in rename_map.values():
                rename_map[original] = canonical
                break

    df = raw_df.rename(columns=rename_map).copy()
    for col in EXPECTED_COLUMNS:
        if col not in df.columns:
            df[col] = pd.NA
    return df[EXPECTED_COLUMNS], rename_map


def build_match_key(row: pd.Series) -> tuple:
    ean = row.get("ean_norm")
    gtin = row.get("gtin_norm")
    man_art = row.get("manufacturer_article_number_norm")
    article = row.get("article_number_norm")
    sku = row.get("sku_norm")

    if pd.notna(ean):
        return f"EAN:{ean}", "EAN", "Hoch"
    if pd.notna(gtin):
        return f"GTIN:{gtin}", "GTIN", "Hoch"
    if pd.notna(man_art):
        return f"MFR:{man_art}", "Hersteller-Art.-Nr.", "Mittel"
    if pd.notna(article):
        return f"ART:{article}", "Artikelnummer", "Mittel"
    if pd.notna(sku):
        return f"SKU:{sku}", "SKU", "Mittel"
    return pd.NA, pd.NA, pd.NA


def build_display_identifier(row: pd.Series) -> str:
    for col in ["article_number_norm", "manufacturer_article_number_norm", "sku_norm", "ean_norm", "gtin_norm"]:
        value = row.get(col)
        if pd.notna(value):
            return str(value)
    return "ohne Kennung"


def normalize_dataset(raw_df: pd.DataFrame, fallback_source: str) -> tuple[pd.DataFrame, dict]:
    df, rename_map = align_columns(raw_df)

    text_columns = [
        "record_id", "source_shop", "source_file", "source_url", "scraped_at", "product_title",
        "brand_norm", "manufacturer_norm", "category_norm", "subcategory_norm", "availability_norm",
        "status_norm", "product_url", "image_url", "search_text"
    ]
    id_columns = ["article_number_norm", "manufacturer_article_number_norm", "sku_norm", "ean_norm", "gtin_norm"]

    for col in text_columns:
        df[col] = df[col].map(clean_text)
    for col in id_columns:
        df[col] = df[col].map(clean_identifier)

    df["price_value"] = df["price_value"].map(parse_price)
    df["source_shop"] = df["source_shop"].fillna(fallback_source)
    df["manufacturer_final"] = df["manufacturer_norm"].fillna(df["brand_norm"])
    df["title_final"] = df["product_title"]
    df["display_identifier"] = df.apply(build_display_identifier, axis=1)

    key_parts = df.apply(build_match_key, axis=1, result_type="expand")
    key_parts.columns = ["match_key", "match_key_type", "match_quality"]
    df = pd.concat([df, key_parts], axis=1)

    quality = {
        "quelle": fallback_source,
        "zeilen": len(df),
        "mit_shop": int(df["source_shop"].notna().sum()),
        "mit_preis": int(df["price_value"].notna().sum()),
        "mit_match_key": int(df["match_key"].notna().sum()),
        "mit_artikelnummer": int(df["article_number_norm"].notna().sum()),
        "mit_hersteller_artikelnummer": int(df["manufacturer_article_number_norm"].notna().sum()),
        "mit_sku": int(df["sku_norm"].notna().sum()),
        "mit_ean": int(df["ean_norm"].notna().sum()),
        "mit_gtin": int(df["gtin_norm"].notna().sum()),
        "mit_bild": int(df["image_url"].notna().sum()),
        "mit_link": int(df["product_url"].notna().sum()),
        "gemappte_spalten": rename_map,
    }
    return df, quality


def add_price_columns(df: pd.DataFrame, price_mode: str, vat_rate: float) -> pd.DataFrame:
    out = df.copy()
    if price_mode == "Preis ist brutto":
        out["netto_preis_num"] = out["price_value"] / (1 + vat_rate / 100)
    else:
        out["netto_preis_num"] = out["price_value"]
    out["preis_anzeige"] = out["price_value"].map(format_eur)
    out["netto_preis_anzeige"] = out["netto_preis_num"].map(format_eur)
    return out


def build_dataset(uploaded_files, price_mode: str, vat_rate: float):
    frames = []
    quality_rows = []
    read_meta = []
    read_errors = []

    if uploaded_files:
        for file in uploaded_files:
            source_name = Path(file.name).stem
            try:
                raw_df, meta = read_uploaded_csv(file.name, file.getvalue())
                norm_df, quality = normalize_dataset(raw_df, source_name)
                frames.append(norm_df)
                quality_rows.append(quality)
                read_meta.append({"datei": file.name, **meta, "zeilen": len(norm_df)})
            except Exception as exc:
                read_errors.append({"datei": file.name, "fehler": str(exc)})
    elif DEFAULT_DATA_FILE.exists():
        try:
            raw_df, meta = read_repo_csv(str(DEFAULT_DATA_FILE))
            norm_df, quality = normalize_dataset(raw_df, DEFAULT_DATA_FILE.stem)
            frames.append(norm_df)
            quality_rows.append(quality)
            read_meta.append({"datei": DEFAULT_DATA_FILE.name, **meta, "zeilen": len(norm_df)})
        except Exception as exc:
            read_errors.append({"datei": str(DEFAULT_DATA_FILE), "fehler": str(exc)})

    if not frames:
        return pd.DataFrame(), quality_rows, read_meta, read_errors

    df = pd.concat(frames, ignore_index=True)
    df = add_price_columns(df, price_mode, vat_rate)
    return df, quality_rows, read_meta, read_errors


def filter_df(df: pd.DataFrame, shops, categories, manufacturers, only_with_price, only_with_key):
    out = df.copy()
    if shops:
        out = out[out["source_shop"].isin(shops)]
    if categories:
        out = out[out["category_norm"].isin(categories)]
    if manufacturers:
        out = out[out["manufacturer_final"].isin(manufacturers)]
    if only_with_price:
        out = out[out["price_value"].notna()]
    if only_with_key:
        out = out[out["match_key"].notna()]
    return out


def auto_search(df: pd.DataFrame, search_value: str, search_mode: str, exact_match: bool) -> pd.DataFrame:
    if not search_value:
        return df.copy()

    needle = search_value.strip().lower()
    out = df.copy()

    if search_mode == "Auto":
        numeric_only = re.fullmatch(r"[0-9\-_/\.A-Za-z]+", search_value.strip()) is not None
        if numeric_only and len(search_value.strip()) >= 6:
            mask = (
                out["article_number_norm"].fillna("").str.lower().str.contains(re.escape(needle), regex=True, na=False)
                | out["manufacturer_article_number_norm"].fillna("").str.lower().str.contains(re.escape(needle), regex=True, na=False)
                | out["sku_norm"].fillna("").str.lower().str.contains(re.escape(needle), regex=True, na=False)
                | out["ean_norm"].fillna("").str.lower().str.contains(re.escape(needle), regex=True, na=False)
                | out["gtin_norm"].fillna("").str.lower().str.contains(re.escape(needle), regex=True, na=False)
            )
            return out[mask]
        mask = out["search_text"].fillna("").str.lower().str.contains(re.escape(needle), regex=True, na=False)
        return out[mask]

    if search_mode == "Titel":
        mask = out["product_title"].fillna("").str.lower().str.contains(re.escape(needle), regex=True, na=False)
        return out[mask]

    col_map = {
        "Artikelnummer": "article_number_norm",
        "Hersteller-Art.-Nr.": "manufacturer_article_number_norm",
        "SKU": "sku_norm",
        "EAN / GTIN": "ean_norm",
        "Match-Key": "match_key",
    }
    col = col_map[search_mode]

    if search_mode == "EAN / GTIN":
        mask = (
            out["ean_norm"].fillna("").str.lower().str.contains(re.escape(needle), regex=True, na=False)
            | out["gtin_norm"].fillna("").str.lower().str.contains(re.escape(needle), regex=True, na=False)
        )
        return out[mask]

    series = out[col].fillna("").str.lower()
    return out[series == needle] if exact_match else out[series.str.contains(re.escape(needle), regex=True, na=False)]


def build_article_selector_df(df: pd.DataFrame) -> pd.DataFrame:
    comparable = df[df["match_key"].notna()].copy()
    if comparable.empty:
        return pd.DataFrame()

    shop_counts = comparable.groupby("match_key")["source_shop"].nunique().rename("shop_anzahl")
    min_net = comparable.groupby("match_key")["netto_preis_num"].min().rename("min_netto")
    first_rows = comparable.sort_values(by=["match_key", "product_title"], na_position="last").drop_duplicates(subset=["match_key"], keep="first")
    selector = first_rows.merge(shop_counts, on="match_key", how="left").merge(min_net, on="match_key", how="left")
    selector["label"] = selector.apply(
        lambda r: f"{r['display_identifier']} | {str(r['product_title'])[:90]} | {int(r['shop_anzahl'])} Shops | ab {format_eur(r['min_netto'])}",
        axis=1,
    )
    return selector.sort_values(by=["shop_anzahl", "min_netto", "product_title"], ascending=[False, True, True], na_position="last")


def best_offer_per_shop(article_df: pd.DataFrame) -> pd.DataFrame:
    compare = article_df.copy()
    compare = compare[compare["price_value"].notna() & compare["source_shop"].notna()]
    if compare.empty:
        return compare
    compare = compare.sort_values(by=["source_shop", "netto_preis_num", "price_value"], ascending=[True, True, True], na_position="last")
    compare = compare.drop_duplicates(subset=["source_shop"], keep="first")
    compare = compare.sort_values(by=["netto_preis_num", "price_value", "source_shop"], ascending=[True, True, True], na_position="last").reset_index(drop=True)
    compare["rang"] = compare.index + 1
    return compare


def build_comparison_view(article_df: pd.DataFrame, reference_shop: str):
    compare = best_offer_per_shop(article_df)
    if compare.empty:
        return pd.DataFrame(), {}

    cheapest_row = compare.iloc[0]
    cheapest_net = cheapest_row["netto_preis_num"]

    ref_row = None
    if reference_shop:
        ref_candidates = compare[compare["source_shop"] == reference_shop]
        if not ref_candidates.empty:
            ref_row = ref_candidates.iloc[0]

    compare["diff_guenstigster_num"] = compare["netto_preis_num"] - cheapest_net
    compare["diff_guenstigster_pct_num"] = compare["diff_guenstigster_num"].apply(
        lambda x: (x / cheapest_net * 100) if pd.notna(x) and pd.notna(cheapest_net) and cheapest_net not in (0, 0.0) else pd.NA
    )

    if ref_row is not None and pd.notna(ref_row["netto_preis_num"]):
        compare["diff_referenz_num"] = compare["netto_preis_num"] - ref_row["netto_preis_num"]
        compare["diff_referenz_pct_num"] = compare["diff_referenz_num"].apply(
            lambda x: (x / ref_row["netto_preis_num"] * 100) if pd.notna(x) and ref_row["netto_preis_num"] not in (0, 0.0) else pd.NA
        )
    else:
        compare["diff_referenz_num"] = pd.NA
        compare["diff_referenz_pct_num"] = pd.NA

    compare["status"] = ""
    compare.loc[compare.index == 0, "status"] = "🏆 günstigster Anbieter"
    if ref_row is not None:
        ref_idx = compare.index[compare["source_shop"] == reference_shop]
        if len(ref_idx) > 0:
            idx = ref_idx[0]
            if compare.loc[idx, "status"]:
                compare.loc[idx, "status"] = compare.loc[idx, "status"] + " · ⭐ Referenz"
            else:
                compare.loc[idx, "status"] = "⭐ Referenz"

    compare["Preis"] = compare["price_value"].map(format_eur)
    compare["Netto"] = compare["netto_preis_num"].map(format_eur)
    compare["Diff. günstigster €"] = compare["diff_guenstigster_num"].map(format_eur)
    compare["Diff. günstigster %"] = compare["diff_guenstigster_pct_num"].map(format_pct)
    compare["Diff. Referenz €"] = compare["diff_referenz_num"].map(format_eur)
    compare["Diff. Referenz %"] = compare["diff_referenz_pct_num"].map(format_pct)

    view = compare[[
        "rang", "status", "source_shop", "match_key_type", "match_quality", "display_identifier",
        "manufacturer_article_number_norm", "sku_norm", "ean_norm", "gtin_norm", "Preis", "Netto",
        "Diff. günstigster €", "Diff. günstigster %", "Diff. Referenz €", "Diff. Referenz %",
        "availability_norm", "scraped_at", "product_url"
    ]].rename(columns={
        "rang": "Rang",
        "status": "Status",
        "source_shop": "Shop",
        "match_key_type": "Match-Typ",
        "match_quality": "Trefferqualität",
        "display_identifier": "Anzeige-Kennung",
        "manufacturer_article_number_norm": "Hersteller-Art.-Nr.",
        "sku_norm": "SKU",
        "ean_norm": "EAN",
        "gtin_norm": "GTIN",
        "availability_norm": "Verfügbarkeit",
        "scraped_at": "Letzter Crawl",
        "product_url": "Produktlink",
    })

    summary = {
        "shops": int(compare["source_shop"].nunique()),
        "guenstigster_shop": cheapest_row["source_shop"],
        "guenstigster_netto": cheapest_net,
        "referenz_shop": ref_row["source_shop"] if ref_row is not None else "",
        "referenz_netto": ref_row["netto_preis_num"] if ref_row is not None else pd.NA,
        "referenz_diff_eur": (ref_row["netto_preis_num"] - cheapest_net) if ref_row is not None else pd.NA,
        "referenz_diff_pct": ((ref_row["netto_preis_num"] - cheapest_net) / cheapest_net * 100) if ref_row is not None and cheapest_net not in (0, 0.0) else pd.NA,
    }
    return view, summary


def build_market_overview(df: pd.DataFrame, reference_shop: str) -> pd.DataFrame:
    if not reference_shop:
        return pd.DataFrame()

    valid = df[df["match_key"].notna() & df["price_value"].notna() & df["source_shop"].notna()].copy()
    if valid.empty:
        return pd.DataFrame()

    valid = valid.sort_values(by=["match_key", "source_shop", "netto_preis_num", "price_value"], na_position="last")
    valid = valid.drop_duplicates(subset=["match_key", "source_shop"], keep="first")

    cheapest = valid.sort_values(by=["match_key", "netto_preis_num", "price_value", "source_shop"], na_position="last")
    cheapest = cheapest.drop_duplicates(subset=["match_key"], keep="first")[[
        "match_key", "source_shop", "netto_preis_num", "product_url"
    ]].rename(columns={
        "source_shop": "guenstigster_shop",
        "netto_preis_num": "guenstigster_netto_num",
        "product_url": "guenstigster_link",
    })

    reference = valid[valid["source_shop"] == reference_shop].copy()
    if reference.empty:
        return pd.DataFrame()

    reference = reference[[
        "match_key", "display_identifier", "product_title", "manufacturer_final", "netto_preis_num", "product_url", "match_key_type"
    ]].rename(columns={
        "display_identifier": "kennung",
        "product_title": "titel",
        "manufacturer_final": "hersteller",
        "netto_preis_num": "referenz_netto_num",
        "product_url": "referenz_link",
        "match_key_type": "match_typ",
    })

    overview = reference.merge(cheapest, on="match_key", how="left")
    overview["differenz_eur_num"] = overview["referenz_netto_num"] - overview["guenstigster_netto_num"]
    overview["differenz_pct_num"] = overview.apply(
        lambda r: ((r["referenz_netto_num"] - r["guenstigster_netto_num"]) / r["guenstigster_netto_num"] * 100)
        if pd.notna(r["referenz_netto_num"]) and pd.notna(r["guenstigster_netto_num"]) and r["guenstigster_netto_num"] not in (0, 0.0)
        else pd.NA,
        axis=1,
    )
    overview["Status"] = overview["differenz_eur_num"].apply(
        lambda x: "🏆 Marktführer" if pd.notna(x) and abs(x) < 0.005 else ("🔴 über Markt" if pd.notna(x) and x > 0 else "🟢 unter Markt")
    )
    overview["Referenz Netto"] = overview["referenz_netto_num"].map(format_eur)
    overview["Günstigster Netto"] = overview["guenstigster_netto_num"].map(format_eur)
    overview["Differenz €"] = overview["differenz_eur_num"].map(format_eur)
    overview["Differenz %"] = overview["differenz_pct_num"].map(format_pct)

    return overview[[
        "Status", "kennung", "match_typ", "titel", "hersteller", "Referenz Netto", "guenstigster_shop",
        "Günstigster Netto", "Differenz €", "Differenz %", "referenz_link", "guenstigster_link"
    ]].rename(columns={
        "kennung": "Kennung",
        "match_typ": "Match-Typ",
        "titel": "Titel",
        "hersteller": "Hersteller",
        "guenstigster_shop": "Günstigster Shop",
        "referenz_link": "Referenz-Link",
        "guenstigster_link": "Günstigster Link",
    })


def build_quality_summary(df: pd.DataFrame) -> dict:
    total = len(df)
    if total == 0:
        return {}
    return {
        "rows": total,
        "shops": int(df["source_shop"].nunique()),
        "with_price": int(df["price_value"].notna().sum()),
        "with_match_key": int(df["match_key"].notna().sum()),
        "with_article": int(df["article_number_norm"].notna().sum()),
        "with_mfr_article": int(df["manufacturer_article_number_norm"].notna().sum()),
        "with_ean": int(df["ean_norm"].notna().sum()),
        "with_gtin": int(df["gtin_norm"].notna().sum()),
        "with_link": int(df["product_url"].notna().sum()),
        "with_image": int(df["image_url"].notna().sum()),
        "with_shop": int(df["source_shop"].notna().sum()),
    }


def pct(part, total):
    return 0 if total == 0 else round(part / total * 100, 1)


st.title("Preisvergleich Dashboard")
st.caption("Optimiert für die normalisierte CSV-Struktur mit kanonischem Match-Key, Referenz-Shop-Vergleich und Datenqualitäts-Panel.")

with st.sidebar:
    st.header("Daten laden")
    uploaded_files = st.file_uploader(
        "CSV-Dateien hochladen",
        type=["csv", "txt"],
        accept_multiple_files=True,
        help="Lade deine normalisierte Gesamtdatei oder mehrere Dateien hoch.",
    )
    price_mode = st.radio("Preislogik", ["Preis ist brutto", "Preis ist bereits netto"], index=0)
    vat_rate = st.number_input("MwSt. in %", min_value=0.0, max_value=100.0, value=19.0, step=0.1)
    exact_match = st.checkbox("Exakte Suche für Kennungen", value=True)
    only_with_price = st.checkbox("Nur Datensätze mit Preis", value=True)
    only_with_key = st.checkbox("Nur Datensätze mit Match-Key", value=True)

combined, quality_rows, read_meta, read_errors = build_dataset(uploaded_files, price_mode, vat_rate)

if combined.empty:
    st.info("Bitte lade eine CSV hoch oder hinterlege eine Datei unter data/produkte_dashboard_ready_normalisiert.csv im Repository.")
    if read_errors:
        st.dataframe(pd.DataFrame(read_errors), use_container_width=True, hide_index=True)
    st.stop()

summary = build_quality_summary(combined)

shops = sorted([x for x in combined["source_shop"].dropna().unique().tolist() if x])
categories = sorted([x for x in combined["category_norm"].dropna().unique().tolist() if x])
manufacturers = sorted([x for x in combined["manufacturer_final"].dropna().unique().tolist() if x])

with st.sidebar:
    st.header("Vergleich")
    reference_shop = st.selectbox("Referenz-Shop", options=[""] + shops, index=0)

    st.header("Filter")
    selected_shops = st.multiselect("Shops", shops, default=shops)
    selected_categories = st.multiselect("Kategorien", categories)
    selected_manufacturers = st.multiselect("Hersteller", manufacturers)

filtered = filter_df(
    combined,
    selected_shops,
    selected_categories,
    selected_manufacturers,
    only_with_price,
    only_with_key,
)

m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("Zeilen", f"{summary['rows']:,}".replace(",", "."))
m2.metric("Shops", summary["shops"])
m3.metric("mit Preis", f"{summary['with_price']:,}".replace(",", "."), f"{pct(summary['with_price'], summary['rows'])} %")
m4.metric("mit Match-Key", f"{summary['with_match_key']:,}".replace(",", "."), f"{pct(summary['with_match_key'], summary['rows'])} %")
m5.metric("mit Shop", f"{summary['with_shop']:,}".replace(",", "."), f"{pct(summary['with_shop'], summary['rows'])} %")

if summary["with_price"] < summary["rows"] * 0.5:
    st.warning("Die Preisabdeckung ist noch niedrig. Für belastbare Marktvergleiche sollten mehr Datensätze einen Preis haben.")
if summary["with_match_key"] < summary["rows"] * 0.5:
    st.warning("Viele Produkte haben noch keinen Match-Key. Dadurch bleiben Vergleichsmöglichkeiten ungenutzt.")
if summary["with_shop"] < summary["rows"]:
    st.warning("Nicht alle Zeilen enthalten einen Shop. Ohne Shop-Zuordnung ist kein sauberer Anbieter-Vergleich möglich.")

tab1, tab2, tab3 = st.tabs(["Artikelsuche & Preisvergleich", "Marktüberblick", "Datenqualität"])

with tab1:
    c1, c2 = st.columns([1, 1])
    with c1:
        search_mode = st.radio(
            "Suche nach",
            ["Auto", "Artikelnummer", "Hersteller-Art.-Nr.", "SKU", "EAN / GTIN", "Match-Key", "Titel"],
            horizontal=True,
        )
        search_value = st.text_input("Suchbegriff", placeholder="z. B. 2533575, I243L090201AK oder Produktname")
    with c2:
        candidate_rows = auto_search(filtered, search_value, search_mode, exact_match)
        selector_df = build_article_selector_df(candidate_rows)
        option_map = dict(zip(selector_df["match_key"], selector_df["label"])) if not selector_df.empty else {}
        selected_match_key = st.selectbox(
            "Gefundene vergleichbare Artikel",
            options=list(option_map.keys()),
            format_func=lambda x: option_map.get(x, x),
            index=0 if option_map else None,
            placeholder="Bitte suchen oder Artikel wählen",
        )

    if not search_value:
        st.info("Gib eine Artikelnummer, Hersteller-Art.-Nr., EAN/GTIN, SKU oder einen Titel ein. Die App gruppiert Treffer über den kanonischen Match-Key.")

    if selector_df.empty:
        st.info("Keine vergleichbaren Treffer mit Match-Key gefunden. Prüfe Suche, Filter oder Datenqualität.")
    else:
        article_df = filtered[filtered["match_key"] == selected_match_key].copy()
        comparison_view, comparison_summary = build_comparison_view(article_df, reference_shop)
        first_row = article_df.iloc[0]

        top1, top2, top3, top4 = st.columns(4)
        top1.metric("Kennung", first_row.get("display_identifier") or "")
        top2.metric("Match-Typ", first_row.get("match_key_type") or "")
        top3.metric("Trefferqualität", first_row.get("match_quality") or "")
        top4.metric("Shops gefunden", comparison_summary.get("shops", 0))

        top5, top6, top7 = st.columns(3)
        top5.metric("Günstigster Shop", comparison_summary.get("guenstigster_shop", ""))
        top6.metric("Günstigster Netto-Preis", format_eur(comparison_summary.get("guenstigster_netto", pd.NA)))
        top7.metric(
            "Referenz zu günstigstem",
            format_eur(comparison_summary.get("referenz_diff_eur", pd.NA)),
            format_pct(comparison_summary.get("referenz_diff_pct", pd.NA)) if pd.notna(comparison_summary.get("referenz_diff_pct", pd.NA)) else None,
        )

        st.markdown(f"**Titel:** {first_row.get('product_title') or ''}")
        if pd.notna(first_row.get("manufacturer_final")):
            st.markdown(f"**Hersteller:** {first_row.get('manufacturer_final')}")
        if pd.notna(first_row.get("image_url")):
            st.image(first_row.get("image_url"), width=180)

        st.dataframe(
            comparison_view,
            use_container_width=True,
            hide_index=True,
            column_config={
                "Produktlink": st.column_config.LinkColumn("Produktlink", display_text="Produkt öffnen"),
            },
        )

        export_csv = comparison_view.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            "Preisvergleich exportieren",
            data=export_csv,
            file_name=f"preisvergleich_{first_row.get('display_identifier', 'artikel')}.csv",
            mime="text/csv",
        )

with tab2:
    market_view = build_market_overview(filtered, reference_shop)
    if market_view.empty:
        st.info("Wähle einen Referenz-Shop mit Preisen und Match-Keys, um den Marktüberblick zu sehen.")
    else:
        over_market = int(market_view["Status"].eq("🔴 über Markt").sum())
        market_leader = int(market_view["Status"].eq("🏆 Marktführer").sum())
        under_market = int(market_view["Status"].eq("🟢 unter Markt").sum())

        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Referenz-Artikel", f"{len(market_view):,}".replace(",", "."))
        k2.metric("Marktführer", f"{market_leader:,}".replace(",", "."))
        k3.metric("Über Markt", f"{over_market:,}".replace(",", "."))
        k4.metric("Unter Markt", f"{under_market:,}".replace(",", "."))

        st.dataframe(
            market_view,
            use_container_width=True,
            hide_index=True,
            column_config={
                "Referenz-Link": st.column_config.LinkColumn("Referenz-Link", display_text="Referenz öffnen"),
                "Günstigster Link": st.column_config.LinkColumn("Günstigster Link", display_text="Günstigsten öffnen"),
            },
        )

        market_export = market_view.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            "Marktüberblick exportieren",
            data=market_export,
            file_name="marktueberblick_referenzshop.csv",
            mime="text/csv",
        )

with tab3:
    q1, q2, q3, q4, q5 = st.columns(5)
    q1.metric("mit Artikelnummer", f"{summary['with_article']:,}".replace(",", "."), f"{pct(summary['with_article'], summary['rows'])} %")
    q2.metric("mit Hersteller-Art.-Nr.", f"{summary['with_mfr_article']:,}".replace(",", "."), f"{pct(summary['with_mfr_article'], summary['rows'])} %")
    q3.metric("mit EAN", f"{summary['with_ean']:,}".replace(",", "."), f"{pct(summary['with_ean'], summary['rows'])} %")
    q4.metric("mit GTIN", f"{summary['with_gtin']:,}".replace(",", "."), f"{pct(summary['with_gtin'], summary['rows'])} %")
    q5.metric("mit Bild", f"{summary['with_image']:,}".replace(",", "."), f"{pct(summary['with_image'], summary['rows'])} %")

    by_shop = filtered.groupby("source_shop", dropna=False).agg(
        zeilen=("record_id", "count"),
        mit_preis=("price_value", lambda s: int(s.notna().sum())),
        mit_match_key=("match_key", lambda s: int(s.notna().sum())),
        mit_ean=("ean_norm", lambda s: int(s.notna().sum())),
        mit_artikelnummer=("article_number_norm", lambda s: int(s.notna().sum())),
        mit_bild=("image_url", lambda s: int(s.notna().sum())),
    ).reset_index().rename(columns={"source_shop": "Shop"})

    if not by_shop.empty:
        by_shop["Preisquote %"] = by_shop.apply(lambda r: round(r["mit_preis"] / r["zeilen"] * 100, 1) if r["zeilen"] else 0, axis=1)
        by_shop["Keyquote %"] = by_shop.apply(lambda r: round(r["mit_match_key"] / r["zeilen"] * 100, 1) if r["zeilen"] else 0, axis=1)
        st.markdown("#### Datenqualität nach Shop")
        st.dataframe(by_shop.sort_values(by=["zeilen"], ascending=False), use_container_width=True, hide_index=True)

    if quality_rows:
        quality_df = pd.DataFrame(quality_rows)
        quality_df = quality_df.rename(columns={
            "quelle": "Datei/Quelle",
            "zeilen": "Zeilen",
            "mit_shop": "mit Shop",
            "mit_preis": "mit Preis",
            "mit_match_key": "mit Match-Key",
            "mit_artikelnummer": "mit Artikelnummer",
            "mit_hersteller_artikelnummer": "mit Hersteller-Art.-Nr.",
            "mit_sku": "mit SKU",
            "mit_ean": "mit EAN",
            "mit_gtin": "mit GTIN",
            "mit_bild": "mit Bild",
            "mit_link": "mit Link",
        })
        st.markdown("#### Import- und Strukturübersicht")
        st.dataframe(quality_df.drop(columns=["gemappte_spalten"]), use_container_width=True, hide_index=True)

    if read_errors:
        st.markdown("#### Dateifehler")
        st.dataframe(pd.DataFrame(read_errors), use_container_width=True, hide_index=True)

    with st.expander("Import-Protokoll & Spaltenmapping"):
        if read_meta:
            st.dataframe(pd.DataFrame(read_meta), use_container_width=True, hide_index=True)
        mapping_rows = []
        for row in quality_rows:
            mapping_rows.append({
                "Quelle": row["quelle"],
                "Gemappte Spalten": ", ".join([f"{k}→{v}" for k, v in row["gemappte_spalten"].items()]) or "Keine Alias-Zuordnung nötig",
            })
        if mapping_rows:
            st.dataframe(pd.DataFrame(mapping_rows), use_container_width=True, hide_index=True)
