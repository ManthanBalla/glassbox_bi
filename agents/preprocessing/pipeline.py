"""
Preprocessing Pipeline for GlassBox-BI Data Preprocessing Agent.
Executes a 10-step, time-series aware, explainable transformation pipeline.
DOES NOT normalize/scale data (leaves scaling to Forecasting Agent).
"""

import os
import re
import csv
import json
import logging
from typing import Dict, Any, List, Optional, Tuple
import pandas as pd
import numpy as np

if __package__:
    from .formulas import compute_data_quality_score, compute_forecast_readiness_score
    from .intelligence import detect_roles, time_health, forecastability
else:
    from formulas import compute_data_quality_score, compute_forecast_readiness_score
    from intelligence import detect_roles, time_health, forecastability

logger = logging.getLogger("preprocessing_pipeline")


def to_snake_case(text: str) -> str:
    """Normalizes string to clean snake_case."""
    s = re.sub(r'[\s\-]+', '_', text.strip())
    s = re.sub(r'[^\w_]', '', s)
    s = re.sub(r'__+', '_', s)
    return s.strip('_').lower()


def recommended_aggregation(column: str) -> Optional[str]:
    tokens = set(re.split(r"[^a-z0-9]+", str(column).lower()))
    if tokens & {"inventory","balance","stock"}:
        return "last"
    if tokens & {"pct","rate", "ratio", "percent", "percentage", "price", "margin", "average", "mean"}:
        return "mean"
    if tokens & {"sales", "revenue", "quantity", "units", "demand", "count", "volume", "amount", "profit", "orders", "total"}:
        return "sum"
    return None


def period_anchor(dates: pd.Series, frequency: str) -> pd.Series:
    """Map observations to a calendar bucket for fixed reporting frequencies."""
    parsed = pd.to_datetime(dates, errors="coerce")
    freq = str(frequency).upper()
    if freq.startswith("W"):
        suffix = freq if "-" in freq else "W-" + pd.to_datetime(dates.dropna().iloc[0]).day_name()[:3].upper()
        return parsed.dt.to_period(suffix).dt.end_time.dt.normalize()
    period = "M" if freq == "MS" else "Q" if freq == "QS" else "Y" if freq == "YS" else None
    return parsed.dt.to_period(period).dt.to_timestamp() if period else parsed


def aggregate_periods(df: pd.DataFrame, date_col: str, target_col: str, method: str, weight=None) -> pd.DataFrame:
    if method=="weighted_mean":
        if weight not in df or weight in (date_col,target_col):
            raise ValueError("Choose a separate numeric weight column")
        w=pd.to_numeric(df[weight],errors="coerce").astype(float)
        v=pd.to_numeric(df[target_col],errors="coerce").astype(float)
        if ((~np.isfinite(w) | (w<0)) & v.notna()).any():
            raise ValueError("Observed targets require finite nonnegative weights")
        w=w.where(v.notna())
        denom=w.groupby(df[date_col]).sum()
        result=(v*w).groupby(df[date_col]).sum(min_count=1)/denom.where(denom>0)
        if result.notna().sum()==0:
            raise ValueError("No positive matched weight")
        return result.rename(target_col).reset_index()
    if method not in ("sum", "mean", "median", "min", "max", "first", "last"):
        raise ValueError(f"Unsupported target aggregation: {method}")
    values = pd.to_numeric(df[target_col], errors="coerce")
    source = pd.DataFrame({date_col: df[date_col], target_col: values})
    if method=="sum":
        return source.groupby(date_col,as_index=False,dropna=False)[target_col].sum(min_count=1)
    rule=method
    return source.groupby(date_col, as_index=False, dropna=False).agg({target_col: rule})


def infer_frequency(dates: pd.Series) -> str:
    """Return a supported calendar frequency only when the evidence is clear."""
    valid = pd.Series(pd.to_datetime(dates, errors="coerce").dropna().unique()).sort_values().reset_index(drop=True)
    if len(valid) < 3:
        return "irregular"
    try:
        with pd.option_context("future.infer_freq_returns_offset", True):
            inferred = pd.infer_freq(valid)
    except pd.errors.OptionError:
        inferred = pd.infer_freq(valid)
    if inferred:
        freq = str(getattr(inferred, "freqstr", inferred)).upper()
        if freq.startswith(("W-", "B", "D", "H", "MS", "QS", "YS")):
            return freq
        if freq.startswith("ME"):
            return "ME"
        if freq.startswith("QE"):
            return "QE"
        if freq.startswith("YE"):
            return "YE"
    delta = valid.diff().dropna().dt.total_seconds() / 86400
    if not len(delta):
        return "irregular"
    weekly = delta.between(6.5, 7.5).mean() >= .9 and valid.dt.dayofweek.nunique() == 1
    if weekly:
        return "W-" + valid.iloc[0].day_name()[:3].upper()
    return "irregular"


class PreprocessingPipeline:
    def __init__(self, file_path: str, user_id: str, job_id: str, config: Optional[Dict[str, Any]] = None):
        self.file_path = file_path
        self.user_id = str(user_id)
        self.job_id = str(job_id)
        self.config = config or {}
        self.audit_log: List[Dict[str, Any]] = []
        self.step_counter = 0

        # State tracking
        self.df_raw: Optional[pd.DataFrame] = None
        self.df_cleaned: Optional[pd.DataFrame] = None
        self.business_quality: Optional[Dict[str, Any]] = None
        self.profile_before: Dict[str, Any] = {}
        self.profile_after: Dict[str, Any] = {}
        self.date_col: Optional[str] = None
        self.target_col: Optional[str] = None
        self.frequency: Optional[str] = None
        self.detected_date_col: Optional[str] = None
        self.suggested_target_col: Optional[str] = None
        self.role_analysis: Dict[str, Any] = {}
        self.evaluation_source: Optional[pd.DataFrame] = None
        self.outlier_events: List[Dict[str, Any]] = []
        self.gap_report: Dict[str, Any] = {}
        self.raw_chart: List[Dict[str, Any]] = []
        self.invalid_dates_before = 0
        self.duplicate_dates_before = 0
        self.outlier_count = 0
        self.agg_method: Optional[str] = None
        self.agg_confirmed = False

    def _log_action(self, step_name: str, column_name: str, action: str, method: str, rows_affected: int, description: str, before=None, after=None, reason=None):
        self.step_counter += 1
        entry = {
            "step_order": self.step_counter,
            "step_name": step_name,
            "column_name": column_name or "ALL",
            "action": action,
            "method": method,
            "rows_affected": int(rows_affected),
            "description": description
        }
        entry.update({"reason": reason or description, "before": before, "after": after})
        self.audit_log.append(entry)
        logger.info(f"[{step_name}] {description}")

    def _write_progress(self, output_dir: str, stage: str):
        if os.path.exists(os.path.join(output_dir,".cancelled")):
            raise RuntimeError("Run cancelled")
        os.makedirs(output_dir, exist_ok=True)
        path = os.path.join(output_dir, "progress.json")
        temporary = path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump({"stage": stage}, handle)
        os.replace(temporary, path)

    # -------------------------------------------------------------
    # STEP 1: LOAD
    # -------------------------------------------------------------
    def step1_load(self, sheet_name: Optional[str] = None, max_rows: Optional[int] = None) -> pd.DataFrame:
        if not os.path.exists(self.file_path):
            raise FileNotFoundError(f"Dataset file not found at: {self.file_path}")

        ext = os.path.splitext(self.file_path)[1].lower()

        if ext in ['.xlsx', '.xls']:
            with pd.ExcelFile(self.file_path, engine='openpyxl' if ext == '.xlsx' else None) as excel_file:
                available_sheets = excel_file.sheet_names
                chosen_sheet = sheet_name if sheet_name and sheet_name in available_sheets else available_sheets[0]
                df = pd.read_excel(excel_file, sheet_name=chosen_sheet, nrows=max_rows)
            self._log_action(
                "LOAD", "ALL", "READ_EXCEL", "OPENPYXL", len(df),
                f"Loaded Excel dataset from sheet '{chosen_sheet}' with {len(df)} rows and {len(df.columns)} columns."
            )
        else:
            # CSV Handling with encoding and delimiter detection
            encoding = 'utf-8'
            delimiter = ','
            try:
                with open(self.file_path, 'rb') as f:
                    raw_bytes = f.read(16384)
                    for enc in ['utf-8', 'utf-8-sig', 'latin-1', 'cp1252']:
                        try:
                            raw_bytes.decode(enc)
                            encoding = enc
                            break
                        except UnicodeDecodeError:
                            continue

                with open(self.file_path, 'r', encoding=encoding, errors='ignore') as f:
                    sample_text = f.read(8192)
                    try:
                        dialect = csv.Sniffer().sniff(sample_text, delimiters=[',', ';', '\t', '|'])
                        delimiter = dialect.delimiter
                    except Exception:
                        delimiter = ','
            except Exception as e:
                logger.warning(f"CSV sniffing note: {e}, falling back to default utf-8 and comma delimiter.")

            df = pd.read_csv(self.file_path, delimiter=delimiter, encoding=encoding, nrows=max_rows, low_memory=False)
            self._log_action(
                "LOAD", "ALL", "READ_CSV", f"ENCODING_{encoding.upper()}_DELIMITER_{repr(delimiter)}", len(df),
                f"Loaded CSV dataset using {encoding} encoding and '{delimiter}' delimiter with {len(df)} rows and {len(df.columns)} columns."
            )

        self.df_raw = df.copy()
        return df

    # -------------------------------------------------------------
    # STEP 2: PROFILE (BEFORE CLEANING)
    # -------------------------------------------------------------
    def step2_profile(self, df: pd.DataFrame) -> Dict[str, Any]:
        total_rows = len(df)
        total_cols = len(df.columns)
        dup_rows = int(df.duplicated().sum())

        column_profiles = []
        constant_columns = []
        profile_roles = {item["column"]: item["role"] for item in detect_roles(df)["columns"]}

        for col in df.columns:
            s = df[col]
            missing_count = int(s.isna().sum())
            missing_pct = round((missing_count / total_rows) * 100, 2) if total_rows > 0 else 0
            unique_count = int(s.nunique(dropna=False))

            col_info = {
                "name": str(col),
                "dtype": str(s.dtype),
                "missing_count": missing_count,
                "missing_pct": missing_pct,
                "unique_count": unique_count,
                "sample_values": [str(v) if pd.notna(v) else None for v in s.dropna().head(3).tolist()]
            }

            if pd.api.types.is_numeric_dtype(s) and profile_roles.get(col) in ("numerical_measure", "continuous_variable", "discrete_numerical"):
                valid_num = s.dropna()
                if len(valid_num) > 0:
                    col_info["min"] = round(float(valid_num.min()), 2)
                    col_info["max"] = round(float(valid_num.max()), 2)
                    col_info["mean"] = round(float(valid_num.mean()), 2)
                    col_info["std"] = round(float(valid_num.std()), 2) if len(valid_num) > 1 else 0.0

            if unique_count <= 1:
                constant_columns.append(str(col))

            column_profiles.append(col_info)

        quality = compute_data_quality_score(df)

        profile = {
            "total_rows": total_rows,
            "total_columns": total_cols,
            "duplicate_rows": dup_rows,
            "constant_columns": constant_columns,
            "quality_score": quality["score"],
            "quality_breakdown": quality["breakdown"],
            "columns": column_profiles,
            "sample_rows": df.head(5).replace({np.nan: None}).to_dict(orient="records")
        }

        self.profile_before = profile
        self._log_action(
            "PROFILE", "ALL", "CALCULATE_METRICS", "PROFILE_BEFORE", total_rows,
            f"Profiled dataset: {total_rows} rows, {total_cols} columns, {dup_rows} duplicates. Initial Data Quality Score: {quality['score']}/100."
        )
        return profile

    # -------------------------------------------------------------
    # STEP 3: STANDARDIZE
    # -------------------------------------------------------------
    def step3_standardize(self, df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()

        # 1. Normalize column names to snake_case
        old_cols = list(df.columns)
        new_cols = [to_snake_case(str(c)) for c in old_cols]
        # Guarantee unique column names if collision
        unique_cols = []
        counts = {}
        for c in new_cols:
            if not c:
                c = "col"
            if c in counts:
                counts[c] += 1
                unique_cols.append(f"{c}_{counts[c]}")
            else:
                counts[c] = 1
                unique_cols.append(c)

        renamed_count = sum(1 for o, n in zip(old_cols, unique_cols) if str(o) != n)
        df.columns = unique_cols

        if renamed_count > 0:
            self._log_action(
                "STANDARDIZE", "ALL", "NORMALIZE_HEADERS", "SNAKE_CASE", renamed_count,
                f"Normalized {renamed_count} column header(s) to standardized snake_case format."
            )

        # 2. Trim whitespace on string cells & standardize placeholders to NaN
        placeholder_values = {'n/a', 'na', 'null', 'none', '-', '?', '', 'nan', '<na>'}

        for col in df.columns:
            if df[col].dtype == object or pd.api.types.is_string_dtype(df[col]):
                # Strip leading/trailing whitespaces
                s_str = df[col].astype(str).str.strip()
                # Check for placeholders
                mask_placeholder = s_str.str.lower().isin(placeholder_values)
                if mask_placeholder.any():
                    count_replaced = int(mask_placeholder.sum())
                    df.loc[mask_placeholder, col] = np.nan
                    self._log_action(
                        "STANDARDIZE", col, "REPLACE_PLACEHOLDERS", "TO_NAN", count_replaced,
                        f"Converted {count_replaced} text placeholder(s) in '{col}' to standard null/NaN."
                    )
                else:
                    df[col] = s_str

                # Try numeric conversion for dirty currencies/percentages
                sample_valid = df[col].dropna().astype(str)
                if len(sample_valid) > 0:
                    clean_pattern = sample_valid.str.replace(r'[$€£¥,%\s]', '', regex=True)
                    # Check if at least 70% convert to float
                    converted = pd.to_numeric(clean_pattern, errors='coerce')
                    if converted.notna().mean() >= 0.70 and converted.notna().sum() >= 2:
                        # Full column cleaning
                        cleaned_full = df[col].dropna().astype(str).str.replace(r'[$€£¥,%\s]', '', regex=True)
                        df[col] = pd.to_numeric(cleaned_full, errors='coerce')
                        self._log_action(
                            "STANDARDIZE", col, "CAST_NUMERIC", "REGEX_STRIP_SYMBOLS", int(df[col].notna().sum()),
                            f"Standardized dirty strings (currency/percentages/commas) in column '{col}' into clean numeric floats."
                        )

        # 3. Convert boolean-like text
        bool_map = {'true': True, 'yes': True, '1': True, 'y': True, 'false': False, 'no': False, '0': False, 'n': False}
        for col in df.columns:
            if df[col].dtype == object:
                sample_s = df[col].dropna().astype(str).str.strip().str.lower()
                if len(sample_s) > 0 and sample_s.isin(bool_map.keys()).mean() >= 0.90:
                    df[col] = sample_s.map(bool_map)
                    self._log_action(
                        "STANDARDIZE", col, "CAST_BOOLEAN", "BOOL_MAPPING", len(sample_s),
                        f"Converted boolean-like text in column '{col}' into standard boolean values."
                    )

        return df

    # -------------------------------------------------------------
    # STEP 4: DETECT COLUMNS
    # -------------------------------------------------------------
    def step4_detect_columns(self, df: pd.DataFrame) -> Tuple[Optional[str], Optional[str]]:
        self.role_analysis = detect_roles(df)
        allowed_roles = {"datetime", "numerical_measure", "continuous_variable", "discrete_numerical", "categorical_dimension", "ordinal_category", "boolean", "binary_flag", "primary_identifier", "foreign_identifier", "text", "target", "external_feature", "derived", "unknown"}
        for item in self.role_analysis["columns"]:
            override = (self.config.get("semantic_roles") or {}).get(item["column"])
            if override is not None:
                if override not in allowed_roles:
                    raise ValueError(f"Unsupported semantic role for {item['column']}: {override}")
                item.update(role=override, confidence=None, confidence_kind="user_selected", reason="User-selected role", manual_confirmation_required=False)
        date_candidates: List[Tuple[str, float]] = []
        target_candidates: List[Tuple[str, float]] = []

        date_keywords = ['date', 'time', 'timestamp', 'dt', 'day', 'month', 'year', 'period']
        target_keywords = ['sales', 'revenue', 'demand', 'quantity', 'amount', 'orders', 'units', 'count', 'total', 'volume', 'price', 'metric']

        primary_target_keywords = {'sales', 'revenue', 'demand', 'target', 'volume', 'profit', 'gmv', 'turnover'}
        secondary_target_keywords = {'quantity', 'units', 'orders', 'amount', 'total', 'count', 'price', 'metric'}
        discount_penalty_keywords = {'discount', 'pct', 'percent', 'percentage', 'rate', 'ratio', 'flag', 'status'}

        for col in df.columns:
            col_lower = col.lower()
            tokens = set(re.split(r'[\W_]+', col_lower))
            s = df[col]

            # 1. Date Detection
            score_date = 0.0
            for kw in date_keywords:
                if kw in tokens or kw in col_lower:
                    score_date += 3.0

            if pd.api.types.is_datetime64_any_dtype(s):
                score_date += 10.0
            elif s.dtype == object or pd.api.types.is_string_dtype(s):
                # Sample 30 items and test date parsing
                sample = s.dropna().head(30)
                if len(sample) > 5:
                    parsed = pd.to_datetime(sample, errors='coerce', format='mixed')
                    parse_rate = parsed.notna().mean()
                    score_date += parse_rate * 5.0

            if score_date > 2.0:
                date_candidates.append((col, score_date))

            # 2. Target Detection (Must be numeric)
            score_target = 0.0
            if pd.api.types.is_numeric_dtype(s):
                valid = s.dropna()
                if len(valid) > 5:
                    std_val = float(valid.std()) if len(valid) > 1 else 0.0
                    if std_val > 1e-6:
                        score_target += 2.0
                        # Check tokens
                        if any(kw in tokens for kw in primary_target_keywords):
                            score_target += 8.0
                        elif any(kw in tokens for kw in secondary_target_keywords):
                            score_target += 4.0

                        if any(kw in tokens for kw in discount_penalty_keywords):
                            score_target -= 2.0

                        # Prefer columns with low missing rate
                        missing_rate = s.isna().mean()
                        score_target += (1.0 - missing_rate) * 2.0
                        target_candidates.append((col, score_target))

        # Select top candidates
        date_candidates.sort(key=lambda x: x[1], reverse=True)
        target_candidates.sort(key=lambda x: x[1], reverse=True)

        date_ranked = self.role_analysis["date_candidates"]
        target_ranked = self.role_analysis["target_candidates"]
        self.detected_date_col = date_ranked[0]["column"] if date_ranked and date_ranked[0]["confidence"] >= 50 else None
        self.suggested_target_col = target_ranked[0]["column"] if target_ranked and target_ranked[0]["confidence"] >= 35 else None

        self._log_action(
            "DETECT_COLUMNS", "ALL", "AUTO_DETECT", "HEURISTIC_KEYWORD_DTYPE", 1,
            f"Detected candidate date column: '{self.detected_date_col}' and suggested target column: '{self.suggested_target_col}'."
        )
        return self.detected_date_col, self.suggested_target_col

    # -------------------------------------------------------------
    # STEP 5: DUPLICATES
    # -------------------------------------------------------------
    def step5_duplicates(self, df: pd.DataFrame, date_col: str, target_col: str, agg_method: str = "sum") -> pd.DataFrame:
        df = df.copy()

        # 1. Exact duplicate rows
        exact_dups = int(df.duplicated().sum())
        if exact_dups > 0:
            df = df.drop_duplicates().reset_index(drop=True)
            self._log_action(
                "DUPLICATES", "ALL", "REMOVE_EXACT_DUPLICATES", "DROP_DUPLICATES", exact_dups,
                f"Removed {exact_dups} exact duplicate row(s).", before=len(df) + exact_dups, after=len(df), reason="Identical rows would double-count the same observation."
            )
        else:
            self._log_action(
                "DUPLICATES", "ALL", "CHECK_EXACT_DUPLICATES", "NONE_FOUND", 0,
                "No exact duplicate rows found in dataset."
            )

        # Repeated timestamps are legitimate business observations. Aggregation
        # happens only when constructing a separate forecast artifact.
        if date_col in df.columns:
            df[date_col] = pd.to_datetime(df[date_col], errors='coerce')
            dup_dates = int(df[date_col].duplicated().sum())
            if dup_dates > 0:
                self._log_action(
                    "DUPLICATES", date_col, "PRESERVE_REPEATED_TIMESTAMPS", "BUSINESS_ROWS", dup_dates,
                    f"Preserved {dup_dates} additional business observations sharing a timestamp."
                )

        return df

    # -------------------------------------------------------------
    # STEP 6: MISSING VALUES
    # -------------------------------------------------------------
    def step6_missing_values(self, df: pd.DataFrame, date_col: str, target_col: str, drop_threshold_pct: float = 60.0) -> pd.DataFrame:
        df = df.copy()
        total_rows = len(df)

        # Missingness alone does not justify deleting business dimensions.
        cols_to_drop = []
        for col in df.columns:
            if col in [date_col, target_col]:
                continue
            missing_ratio = (df[col].isna().sum() / total_rows) * 100 if total_rows > 0 else 0
            if self.config.get("drop_sparse_columns", False) and missing_ratio >= drop_threshold_pct:
                cols_to_drop.append((col, missing_ratio))

        if cols_to_drop:
            for col, pct in cols_to_drop:
                df = df.drop(columns=[col])
                self._log_action(
                    "MISSING_VALUES", col, "DROP_COLUMN", f"THRESHOLD_{drop_threshold_pct}%", int((pct / 100) * total_rows),
                    f"Dropped column '{col}' due to excessive missingness ({round(pct, 1)}% >= threshold {drop_threshold_pct}%).", before=f"{round(pct, 1)}% missing", after="Column removed", reason="Supporting column met the configured missingness threshold."
                )

        # Targets stay observed. The forecasting agent fits its training-only
        # transformation after the chronological split.
        if target_col in df.columns:
            target_nulls = int(df[target_col].isna().sum())
            if target_nulls > 0:
                self._log_action(
                    "MISSING_VALUES", target_col, "PRESERVE_MISSING_TARGET", "TRAIN_ONLY_LATER", target_nulls,
                    f"Preserved {target_nulls} missing target observations for leakage-safe downstream processing."
                )

        # 3. Other numeric columns -> Median
        for col in df.columns:
            if col == target_col or col == date_col or col == self.config.get("weight_column"):
                continue
            role = next((item["role"] for item in self.role_analysis.get("columns", []) if item["column"] == col), "unknown")
            if pd.api.types.is_numeric_dtype(df[col]) and role in ("numerical_measure", "continuous_variable", "discrete_numerical"):
                num_nulls = int(df[col].isna().sum())
                if num_nulls > 0:
                    med_val = df[col].median()
                    if pd.isna(med_val):
                        continue
                    df[col] = df[col].fillna(med_val)
                    self._log_action(
                        "MISSING_VALUES", col, "IMPUTE", "MEDIAN", num_nulls,
                        f"Imputed {num_nulls} missing values in numeric column '{col}' with median ({round(float(med_val), 2)})."
                    )

        # 4. Categorical columns -> Mode or 'Unknown'
        for col in df.columns:
            if col == target_col or col == date_col or col == self.config.get("weight_column"):
                continue
            if not pd.api.types.is_numeric_dtype(df[col]) and self.config.get("impute_categorical", False):
                cat_nulls = int(df[col].isna().sum())
                if cat_nulls > 0:
                    modes = df[col].mode(dropna=True)
                    replacement = str(modes.iloc[0]) if len(modes) > 0 else "Unknown"
                    df[col] = df[col].fillna(replacement)
                    self._log_action(
                        "MISSING_VALUES", col, "IMPUTE", "MODE_OR_UNKNOWN", cat_nulls,
                        f"Imputed {cat_nulls} missing values in categorical column '{col}' with '{replacement}'."
                    )

        return df

    # -------------------------------------------------------------
    # STEP 7: OUTLIERS
    # -------------------------------------------------------------
    def step7_outliers(self, df: pd.DataFrame, target_col: str, method: str = "iqr", action: str = "flag") -> pd.DataFrame:
        df = df.copy()

        if target_col not in df.columns or action == "none":
            self._log_action(
                "OUTLIERS", target_col or "ALL", "SKIP", "USER_NONE", 0,
                f"Outlier processing skipped on target column '{target_col}' per configuration."
            )
            return df

        s = pd.to_numeric(df[target_col], errors='coerce')
        target_role = next((item["role"] for item in self.role_analysis.get("columns", []) if item["column"] == target_col), None)
        if target_role in ("primary_identifier", "foreign_identifier", "categorical_dimension", "boolean", "binary_flag"):
            raise ValueError(f"Outlier detection is inappropriate for {target_role} column '{target_col}'. Choose a quantitative target.")
        if len(s.dropna()) < 10:
            self._log_action("OUTLIERS", target_col, "INSUFFICIENT_EVIDENCE", method.upper(), 0,
                             "Fewer than 10 observed values; statistical outliers were not assessed.")
            return df

        # Detect bounds
        if method == "zscore":
            mean_val = s.mean()
            std_val = s.std()
            if std_val > 1e-9:
                lower_bound = mean_val - 3.0 * std_val
                upper_bound = mean_val + 3.0 * std_val
            else:
                return df
        elif method in ("modified_zscore", "mad"):
            center = s.median()
            mad = (s - center).abs().median()
            if not pd.notna(mad) or mad <= 0:
                return df
            multiplier = 3.5 / 0.6745
            lower_bound, upper_bound = center - multiplier * mad, center + multiplier * mad
        elif method == "iqr":
            q1 = s.quantile(0.25)
            q3 = s.quantile(0.75)
            iqr = q3 - q1
            if iqr <= 0:
                return df
            lower_bound = q1 - 1.5 * iqr
            upper_bound = q3 + 1.5 * iqr
        else:
            raise ValueError(f"Unsupported outlier method: {method}")

        outliers_mask = (s < lower_bound) | (s > upper_bound)
        outlier_count = int(outliers_mask.sum())
        self.outlier_count = outlier_count
        self.outlier_events = []
        if outlier_count:
            date_name = self.date_col if self.date_col in df.columns else None
            for idx in np.flatnonzero(outliers_mask.to_numpy())[:500]:
                value = float(s.iloc[idx])
                distance = (lower_bound - value) if value < lower_bound else (value - upper_bound)
                width = max(float(upper_bound - lower_bound), 1e-9)
                self.outlier_events.append({"date": str(df.iloc[idx][date_name]) if date_name else None, "value": value, "expected_range": [round(float(lower_bound), 3), round(float(upper_bound), 3)], "severity": "Severe" if distance > width else "Unusual", "action": "Capped" if action == "cap" else "Flagged" if action == "flag" else "Unchanged"})

        if outlier_count > 0:
            if action == "cap":
                df[target_col] = s.clip(lower=lower_bound, upper=upper_bound)
                self._log_action(
                    "OUTLIERS", target_col, "CAP_WINSORIZE", f"{method.upper()}_BOUNDS", outlier_count,
                    f"Capped (winsorized) {outlier_count} extreme outlier(s) in '{target_col}' within range [{round(lower_bound, 2)}, {round(upper_bound, 2)}].", before=f"{outlier_count} outside bounds", after="Values clipped to bounds", reason="User explicitly selected capping."
                )
            elif action == "flag":
                flag_col = f"{target_col}_outlier"
                df[flag_col] = outliers_mask
                self._log_action(
                    "OUTLIERS", target_col, "FLAG_ONLY", f"{method.upper()}_INDICATOR", outlier_count,
                    f"Flagged {outlier_count} outlier(s) in new indicator column '{flag_col}' without modifying values.", before=f"{outlier_count} unusual values", after=f"{outlier_count} flags; original values retained", reason="Business spikes may represent genuine events."
                )
        else:
            self._log_action(
                "OUTLIERS", target_col, "CHECK_OUTLIERS", f"{method.upper()}_SAFE", 0,
                f"No outliers detected in target column '{target_col}' using {method.upper()} bounds."
            )

        return df

    # -------------------------------------------------------------
    # STEP 8: TIME-SERIES ALIGNMENT
    # -------------------------------------------------------------
    def step8_time_series_alignment(self, df: pd.DataFrame, date_col: str, target_col: str, frequency: Optional[str] = None) -> Tuple[pd.DataFrame, str]:
        df = df.copy()
        if date_col not in df.columns:
            return df, "irregular"
        df[date_col] = pd.to_datetime(df[date_col], errors='coerce')
        df = df.dropna(subset=[date_col]).sort_values(by=date_col,kind="stable").reset_index(drop=True)
        if df.empty:
            return df, "irregular"
        freq_map = {
            'hourly': 'h', 'daily': 'D', 'business_day': 'B',
            'weekly': 'W', 'monthly': 'MS', 'quarterly': 'QS', 'yearly': 'YS',
            'h': 'h', 'd': 'D', 'b': 'B', 'w': 'W', 'm': 'MS', 'q': 'QS', 'y': 'YS'
        }
        requested = str(frequency or "auto")
        clean_freq = infer_frequency(df[date_col]) if requested.lower() in ('auto', 'infer', 'detect') else freq_map.get(requested.lower(), requested)
        if clean_freq.upper() == "W":
            clean_freq = "W-" + df[date_col].iloc[0].day_name()[:3].upper()
        if clean_freq == "irregular":
            if df[date_col].duplicated().any() and not self.agg_confirmed:
                raise ValueError(f"Choose an aggregation for '{target_col}' before combining repeated timestamps.")
            self._log_action("TIME_SERIES_ALIGNMENT", date_col, "PRESERVE_IRREGULAR", "NO_INFERRED_CALENDAR", 0,
                             "Frequency evidence is insufficient or irregular; no dates were invented.")
            self.frequency = clean_freq
            return df, clean_freq
        if df[date_col].duplicated().any() and period_anchor(df[date_col],clean_freq).equals(df[date_col]):
            if not self.agg_confirmed:
                raise ValueError(f"Choose an aggregation for '{target_col}' before combining repeated timestamps.")
            before = len(df)
            df = aggregate_periods(df, date_col, target_col, self.agg_method, self.config.get("weight_column"))
            self._log_action("FORECAST_AGGREGATION", target_col, "AGGREGATE_REPEATED_TIMESTAMPS",
                             self.agg_method.upper(), before - len(df),
                             f"Aggregated only {target_col} across repeated timestamps; business dimensions remain in cleaned business data.")
        anchored = period_anchor(df[date_col], clean_freq)
        if not anchored.equals(df[date_col]):
            if anchored.duplicated().any() and not self.agg_confirmed:
                raise ValueError(f"Choose an aggregation for '{target_col}' before calendar resampling.")
            before = len(df)
            df[date_col] = anchored
            df = aggregate_periods(df, date_col, target_col, self.agg_method, self.config.get("weight_column"))
            self._log_action("TIME_SERIES_ALIGNMENT", date_col, "AGGREGATE_PERIODS", f"FREQUENCY_{clean_freq}", before - len(df), f"Aligned {before} observations to {clean_freq} using {self.agg_method} for {target_col}.", before=before, after=len(df))

        start_date = df[date_col].min()
        end_date = df[date_col].max()
        try:
            full_date_range = pd.date_range(start=start_date, end=end_date, freq=clean_freq, name=date_col)
            original_len = len(df)
            df_reindexed = pd.DataFrame({date_col: full_date_range})
            df = pd.merge(df_reindexed, df, on=date_col, how='left')
            new_periods = len(df) - original_len
            if new_periods > 0:
                self._log_action(
                    "TIME_SERIES_ALIGNMENT", date_col, "INSERT_MISSING_PERIODS", f"FREQUENCY_{clean_freq}", new_periods,
                    f"Inserted {new_periods} calendar period(s) with missing, unobserved targets; no target values were fabricated."
                )
            else:
                self._log_action(
                    "TIME_SERIES_ALIGNMENT", date_col, "VERIFY_CONTINUITY", f"FREQUENCY_{clean_freq}", 0,
                    f"Timeline is already continuous at frequency '{clean_freq}'. No missing periods detected."
                )
        except (TypeError, ValueError) as e:
            logger.warning(f"Calendar alignment unavailable: {e}.")
            clean_freq = 'irregular'

        self.frequency = clean_freq
        return df, clean_freq

    # -------------------------------------------------------------
    # STEP 9: VALIDATE READINESS
    # -------------------------------------------------------------
    def step9_validate_readiness(self, df: pd.DataFrame, date_col: str, target_col: str, frequency: str) -> Dict[str, Any]:
        readiness = compute_forecast_readiness_score(df, date_col, target_col, frequency)
        quality_after = compute_data_quality_score(df, self.role_analysis.get("columns", []))

        self.profile_after = {
            "total_rows": len(df),
            "total_columns": len(df.columns),
            "duplicate_rows": int(df.duplicated().sum()),
            "missing_cells": int(df.isna().sum().sum()),
            "quality_score": quality_after["score"],
            "quality_breakdown": quality_after["breakdown"],
            "readiness_score": readiness["readiness_score"],
            "overall_status": readiness["overall_status"],
            "checklist": readiness["checklist"]
        }

        self._log_action(
            "VALIDATE_READINESS", "ALL", "EVALUATE_FORECAST_READINESS", "SCORE_ASSESSMENT", len(df),
            f"Evaluated readiness: Forecast Readiness Score {readiness['readiness_score']}/100 ({readiness['overall_status']}). Final Data Quality: {quality_after['score']}/100."
        )

        return {
            "readiness": readiness,
            "quality_after": quality_after
        }

    # -------------------------------------------------------------
    # STEP 10: EXPORT
    # -------------------------------------------------------------
    def step10_export(self, df: pd.DataFrame, output_dir: str, date_col: str, target_col: str, readiness_info: Dict[str, Any]) -> Tuple[str, str]:
        os.makedirs(output_dir, exist_ok=True)

        cleaned_csv_path = os.path.join(output_dir, "cleaned_data.csv")
        report_json_path = os.path.join(output_dir, "report.json")

        # Format date column nicely before exporting
        export_df = df.copy()
        if date_col in export_df.columns:
            export_df[date_col] = pd.to_datetime(export_df[date_col], errors='coerce').dt.strftime('%Y-%m-%d %H:%M:%S').str.replace(' 00:00:00', '')

        export_df.to_csv(cleaned_csv_path, index=False)

        # Evaluation source preserves target gaps and original extreme values.
        # The forecasting agent splits this file before learning any imputation/outlier bounds.
        evaluation_path = os.path.join(output_dir, "evaluation_source.csv")
        eval_source = self.evaluation_source.copy()
        eval_source[date_col] = pd.to_datetime(eval_source[date_col], errors="coerce")
        eval_source = eval_source.dropna(subset=[date_col])
        anchored = period_anchor(eval_source[date_col], self.frequency)
        eval_source[date_col] = anchored
        eval_source = aggregate_periods(eval_source, date_col, target_col, self.agg_method, self.config.get("weight_column"))
        eval_frame = pd.DataFrame({date_col: pd.to_datetime(df[date_col])}).merge(eval_source, on=date_col, how="left")
        eval_frame.to_csv(evaluation_path, index=False)

        roles = self.role_analysis or detect_roles(df)
        dimensions = [item["column"] for item in roles["columns"] if item["role"] in ("categorical_dimension", "ordinal_category", "foreign_identifier", "primary_identifier", "binary_flag", "boolean")]
        quality = readiness_info["quality_after"]
        qb = quality["breakdown"]
        quality_dimensions = {
            "completeness": round(100 * (1 - self.profile_after.get("missing_cells", 0) / max(1, df.size)), 1),
            "consistency": round(100 * (1 - len(qb.get("ambiguous_columns", [])) / max(1, len(roles["columns"]))), 1),
            "validity": round(100 * (1 - pd.to_datetime(df[date_col], errors="coerce").isna().sum() / max(1, len(df))), 1),
            "uniqueness": round(100 * (1 - df.duplicated().sum() / max(1, len(df))), 1)}
        readiness = readiness_info["readiness"]
        forecast_analysis = forecastability(df, date_col, target_col, self.frequency)
        before_missing = self.profile_before.get("quality_breakdown", {}).get("missing_cells", 0)
        before_duplicates = self.profile_before.get("duplicate_rows", 0)
        dropped = [a["column_name"] for a in self.audit_log if a["action"] == "DROP_COLUMN"]
        filled = sum(a["rows_affected"] for a in self.audit_log if a["action"] in ("IMPUTE", "INTERPOLATE", "FILL_PERIOD_GAPS"))
        confidence_reasons = ["Valid target" if pd.to_numeric(df[target_col], errors="coerce").notna().all() else "Target needs review", "Regular time series" if self.gap_report.get("missing_periods", 0) == 0 else "Period gaps were filled", "Low missingness" if self.profile_after.get("missing_cells", 0) == 0 else "Missing values remain", "Sufficient history" if len(df) >= 50 else "Limited history"]
        confidence_score = (readiness["readiness_score"] + quality["score"] + forecast_analysis["score"]) / 3
        confidence = {"level": "LOW" if readiness["overall_status"] == "FAIL" else "HIGH" if confidence_score >= 80 and readiness["overall_status"] == "READY" else "MEDIUM" if confidence_score >= 55 else "LOW", "score": round(confidence_score, 1), "score_kind": "heuristic assessment", "formula": "(forecast_readiness + forecast_data_quality + forecastability) / 3", "components": {"forecast_readiness": readiness["readiness_score"], "forecast_data_quality": quality["score"], "forecastability": forecast_analysis["score"]}, "reasons": confidence_reasons, "limitations": ["Not a calibrated probability or expected model accuracy."]}
        contract = {"date_column": date_col, "target_column": target_col, "frequency": self.frequency, "target_type": "numeric", "date_start": str(pd.to_datetime(df[date_col]).min().date()), "date_end": str(pd.to_datetime(df[date_col]).max().date()), "observations": len(df), "business_dimensions": dimensions, "forecast_readiness": readiness["readiness_score"], "version": 2, "dataset_id": self.config.get("dataset_id"), "processing_run_id": self.job_id, "original_data": self.file_path, "cleaned_business_data": "business_data.csv", "forecast_ready_data": "cleaned_data.csv", "evaluation_source": "evaluation_source.csv", "semantic_roles": roles["columns"], "aggregation_rules": {target_col: self.agg_method}, "grouping_dimensions": self.config.get("grouping_dimensions", []), "external_feature_availability": self.config.get("external_feature_availability", {}), "time_anchor": self.frequency.split("-", 1)[1] if "-" in self.frequency else None, "business_quality": self.business_quality, "forecast_quality": quality}
        import hashlib
        from pathlib import Path
        contract.update(weight_column=self.config.get("weight_column"),user_id=self.config.get("user_id"),
          dataset_sha256=hashlib.sha256(Path(self.file_path).read_bytes()).hexdigest(),
          artifact_hashes={name:hashlib.sha256((Path(output_dir)/name).read_bytes()).hexdigest()
            for name in ("observations.csv","business_data.csv","cleaned_data.csv","evaluation_source.csv") if (Path(output_dir)/name).is_file()})
        comparison = {"rows": {"before": self.profile_before.get("total_rows"), "after": len(df)}, "missing_values": {"before": before_missing, "after": self.profile_after.get("missing_cells")}, "duplicates": {"before": before_duplicates, "after": self.profile_after.get("duplicate_rows")}, "invalid_dates": {"before": self.invalid_dates_before, "after": 0}, "outliers": {"detected": self.outlier_count, "flagged": self.outlier_count if self.config.get("outlier_action", "flag") == "flag" else 0}}
        recipe = {"duplicates_removed": before_duplicates, "duplicate_timestamps_aggregated": self.duplicate_dates_before, "missing_values_filled": filled, "columns_dropped": dropped, "imputation_strategy": self.config.get("imputation_strategy", "linear"), "outlier_method": self.config.get("outlier_method", "iqr"), "outlier_action": self.config.get("outlier_action", "flag"), "aggregation": self.agg_method, "missing_threshold": self.config.get("missing_threshold", 60)}
        metadata = {"version": 2, "evaluation_source": "evaluation_source.csv", "evaluation_policy": "Forecasting holdout uses the unfilled, uncapped target; training imputation and bounds are calculated after chronological split.", "limitations": ["Duplicate timestamp aggregation and calendar alignment are structural operations performed before the forecasting split.", "Forecasting metrics exclude holdout periods with no observed target.", "Grouped forecast series and external future features are not included in the single-series forecast CSV.", "Model-internal validation folds must fit any future learned feature transformations independently."]}
        package = {"schema.json": {"version": 2, "columns": roles["columns"]}, "data_quality.json": quality, "forecast_readiness.json": readiness, "forecastability.json": forecast_analysis, "transformation_log.json": self.audit_log, "data_contract.json": contract, "preprocessing_metadata.json": metadata}
        for name, payload in package.items():
            with open(os.path.join(output_dir, name), "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2, default=str)

        # Full structured report
        report_data = {
            "job_id": self.job_id,
            "user_id": self.user_id,
            "source_file": os.path.basename(self.file_path),
            "date_column": date_col,
            "target_column": target_col,
            "frequency": self.frequency,
            "rows_before": self.profile_before.get("total_rows", 0),
            "rows_after": len(export_df),
            "columns_before": self.profile_before.get("total_columns", 0),
            "columns_after": len(export_df.columns),
            "quality_score_before": self.profile_before.get("quality_score", 0.0),
            "original_quality": {"score": self.profile_before.get("quality_score", 0.0), "breakdown": self.profile_before.get("quality_breakdown", {})},
            "quality_score_after": self.profile_after.get("quality_score", 0.0),
            "readiness_score": self.profile_after.get("readiness_score", 0.0),
            "overall_status": self.profile_after.get("overall_status", "UNKNOWN"),
            "checklist": self.profile_after.get("checklist", []),
            "audit_log": self.audit_log,
            "cleaned_csv_path": cleaned_csv_path,
            "sample_cleaned_data": export_df.head(50).replace({np.nan: None}).to_dict(orient="records")
        }
        chart_rows = df.iloc[np.linspace(0, len(df) - 1, min(500, len(df)), dtype=int)] if len(df) else df
        chart_cleaned = [{"date": str(pd.to_datetime(row[date_col]).date()), "value": float(row[target_col]) if pd.notna(row[target_col]) else None} for _, row in chart_rows.iterrows()]
        report_data.update({"role_analysis": roles, "time_health": self.gap_report, "forecastability": forecast_analysis, "processing_confidence": confidence, "comparison": comparison, "outlier_events": self.outlier_events, "transformation_recipe": recipe, "data_contract": contract, "quality_breakdown": quality["breakdown"], "business_quality": self.business_quality, "quality_dimensions": quality_dimensions, "raw_chart": self.raw_chart, "chart_cleaned": chart_cleaned, "handoff_files": list(package) + ["cleaned_data.csv", "business_data.csv", "evaluation_source.csv"], "preprocessing_metadata": metadata})

        self._log_action(
            "EXPORT", "ALL", "WRITE_ARTIFACTS", "CSV_AND_JSON", len(export_df),
            f"Saved cleaned time-series dataset ({len(export_df)} rows) and explainability audit dossier."
        )
        report_data["audit_log"] = self.audit_log
        with open(os.path.join(output_dir, "transformation_log.json"), "w", encoding="utf-8") as handle:
            json.dump(self.audit_log, handle, indent=2, default=str)
        with open(report_json_path, 'w', encoding='utf-8') as f:
            json.dump(report_data, f, indent=2, default=str)

        return cleaned_csv_path, report_json_path

    # -------------------------------------------------------------
    # FULL EXECUTION RUNNER
    # -------------------------------------------------------------
    def _run_business_only(self, df: pd.DataFrame, output_dir: str) -> Dict[str, Any]:
        """Process tabular data without inventing a date or forecast target."""
        df = self.step5_duplicates(df, "", "")
        df = self.step6_missing_values(df, "", "")
        os.makedirs(output_dir, exist_ok=True)
        csv_path = os.path.join(output_dir, "business_data.csv")
        df.to_csv(csv_path, index=False)
        quality = compute_data_quality_score(df, self.role_analysis.get("columns", []))
        contract = {"version": 2, "dataset_id": self.config.get("dataset_id"),
                    "processing_run_id": self.job_id, "original_data": self.file_path,
                    "cleaned_business_data": "business_data.csv", "forecast_ready_data": None,
                    "evaluation_source": None, "date_column": None, "target_column": None,
                    "frequency": None, "semantic_roles": self.role_analysis["columns"],
                    "forecast_readiness": "NOT_SUITABLE"}
        report = {"job_id": self.job_id, "user_id": self.user_id,
                  "rows_before": self.profile_before["total_rows"], "rows_after": len(df),
                  "columns_before": self.profile_before["total_columns"], "columns_after": len(df.columns),
                  "quality_score_before": self.profile_before["quality_score"],
                  "original_quality": {"score": self.profile_before["quality_score"], "breakdown": self.profile_before["quality_breakdown"]},
                  "quality_score_after": quality["score"], "quality_breakdown": quality["breakdown"],
                  "readiness_score": 0, "overall_status": "NOT_SUITABLE",
                  "checklist": [{"check": "Forecast input", "status": "fail", "reason": "No reliable date and numeric target were selected."}],
                  "role_analysis": self.role_analysis, "audit_log": self.audit_log,
                  "data_contract": contract, "cleaned_csv_path": csv_path,
                  "sample_cleaned_data": df.head(50).replace({np.nan: None}).to_dict(orient="records")}
        for filename, payload in (("data_contract.json", contract), ("schema.json", {"version": 2, "columns": self.role_analysis["columns"]}), ("report.json", report)):
            with open(os.path.join(output_dir, filename), "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2, default=str)
        self._write_progress(output_dir, "complete")
        return {"success": True, "job_id": self.job_id, "user_id": self.user_id,
                "date_column": None, "target_column": None, "frequency": None,
                "rows_before": report["rows_before"], "rows_after": report["rows_after"],
                "columns_before": report["columns_before"], "columns_after": report["columns_after"],
                "quality_score_before": report["quality_score_before"],
                "quality_score_after": report["quality_score_after"], "readiness_score": 0,
                "overall_status": "NOT_SUITABLE", "checklist": report["checklist"],
                "audit_log": self.audit_log, "cleaned_csv_path": csv_path,
                "report_json_path": os.path.join(output_dir, "report.json")}

    def run_pipeline(self, output_dir: str) -> Dict[str, Any]:
        # Step 1: LOAD
        self._write_progress(output_dir, "loading")
        sheet = self.config.get("sheet_name")
        df = self.step1_load(sheet_name=sheet)

        # Step 2: PROFILE
        self._write_progress(output_dir, "profiling")
        self.step2_profile(df)

        # Step 3: STANDARDIZE
        self._write_progress(output_dir, "cleaning")
        df = self.step3_standardize(df)

        # Step 4: DETECT COLUMNS
        detected_date, suggested_target = self.step4_detect_columns(df)
        date_col = self.config.get("date_column") or detected_date
        target_col = self.config.get("target_column") or suggested_target

        if self.config.get("date_column") and date_col not in df.columns:
            raise ValueError(f"Selected date column '{date_col}' does not exist.")
        if self.config.get("target_column") and target_col not in df.columns:
            raise ValueError(f"Selected target column '{target_col}' does not exist.")
        if not date_col or not target_col:
            return self._run_business_only(df, output_dir)
        if self.config.get("grouping_dimensions"):
            raise ValueError("Grouped forecast series are not supported by the current downstream single-series forecasting workflow. Run a total series or analyze groups in business data.")

        if pd.to_numeric(df[target_col], errors="coerce").notna().sum() == 0:
            raise ValueError(f"The selected target column '{target_col}' contains no usable numeric values. Choose another target or correct the dataset.")
        target_role = next((item["role"] for item in self.role_analysis["columns"] if item["column"] == target_col), "unknown")
        if target_role in ("primary_identifier", "foreign_identifier", "categorical_dimension", "boolean", "binary_flag", "text"):
            raise ValueError(f"Column '{target_col}' has semantic role '{target_role}' and cannot be used as a quantitative forecast target. Review its role or choose a measure.")

        parsed_dates = pd.to_datetime(df[date_col], errors="coerce")
        if parsed_dates.notna().sum() == 0:
            raise ValueError(f"Selected date column '{date_col}' has no parseable timestamps. Choose another date column or use business-only processing.")
        self.invalid_dates_before = int(parsed_dates.isna().sum())
        self.duplicate_dates_before = int(parsed_dates.dropna().duplicated().sum())

        self.date_col = date_col
        self.target_col = target_col

        # Step 5: DUPLICATES
        selected_aggregation = self.config.get("duplicate_aggregation")
        suggested_aggregation = recommended_aggregation(target_col)
        if selected_aggregation=="weighted_mean":
            weight=self.config.get("weight_column")
            if weight in (target_col,date_col) or not any(r["column"]==weight and r["role"] in ("numerical_measure","discrete_numerical","continuous_variable","external_feature") for r in self.role_analysis["columns"]):
                raise ValueError("Choose a separate measure as weight and confirm its semantic role")
        self.agg_confirmed = bool(selected_aggregation or suggested_aggregation)
        self.agg_method = selected_aggregation or suggested_aggregation or "first"
        agg_method = self.agg_method
        df = self.step5_duplicates(df, date_col=date_col, target_col=target_col, agg_method=agg_method)
        self.evaluation_source = df.copy()
        os.makedirs(output_dir,exist_ok=True)
        self.evaluation_source.to_csv(os.path.join(output_dir,"observations.csv"),index=False)

        # Step 6: MISSING VALUES
        drop_threshold = float(self.config.get("missing_threshold", 60.0))
        df = self.step6_missing_values(df, date_col=date_col, target_col=target_col, drop_threshold_pct=drop_threshold)
        business_df = df.copy()
        self.business_quality = compute_data_quality_score(business_df, self.role_analysis.get("columns", []))
        os.makedirs(output_dir, exist_ok=True)
        business_path = os.path.join(output_dir, "business_data.csv")
        business_df.to_csv(business_path, index=False)
        self._log_action("EXPORT_BUSINESS", "ALL", "PRESERVE_BUSINESS_GRAIN", "CSV", len(business_df),
                         f"Saved {len(business_df)} cleaned business observations before forecast aggregation.")

        # Step 7: OUTLIERS
        outlier_method = self.config.get("outlier_method", "iqr")
        outlier_action = self.config.get("outlier_action", "flag")
        # Step 8: TIME-SERIES ALIGNMENT
        requested_freq = self.config.get("frequency")
        df, active_freq = self.step8_time_series_alignment(df, date_col=date_col, target_col=target_col, frequency=requested_freq)
        comparable = self.evaluation_source.copy()
        comparable[date_col] = pd.to_datetime(comparable[date_col], errors="coerce")
        comparable = comparable.dropna(subset=[date_col])
        comparable[date_col] = period_anchor(comparable[date_col], active_freq)
        comparable = aggregate_periods(comparable, date_col, target_col, agg_method,self.config.get("weight_column")).sort_values(date_col)
        comparable = comparable.iloc[np.linspace(0, len(comparable) - 1, min(500, len(comparable)), dtype=int)] if len(comparable) else comparable
        self.raw_chart = [{"date": str(row[date_col].date()), "value": float(row[target_col]) if pd.notna(row[target_col]) else None} for _, row in comparable.iterrows()]
        if active_freq != "irregular":
            df = self.step7_outliers(df, target_col=target_col, method=outlier_method, action=outlier_action)
        self.gap_report = time_health(self.evaluation_source, date_col, target_col, active_freq)
        self.gap_report["invalid_dates"] = self.invalid_dates_before
        self.gap_report["duplicate_dates"] = self.duplicate_dates_before

        # Step 9: VALIDATE READINESS
        self._write_progress(output_dir, "validating")
        readiness_info = self.step9_validate_readiness(df, date_col=date_col, target_col=target_col, frequency=active_freq)

        # Step 10: EXPORT
        self._write_progress(output_dir, "reporting")
        cleaned_path, report_path = self.step10_export(df, output_dir, date_col=date_col, target_col=target_col, readiness_info=readiness_info)
        self._write_progress(output_dir, "complete")

        self.df_cleaned = df

        return {
            "success": True,
            "job_id": self.job_id,
            "user_id": self.user_id,
            "date_column": date_col,
            "target_column": target_col,
            "frequency": active_freq,
            "rows_before": self.profile_before.get("total_rows", 0),
            "rows_after": len(df),
            "columns_before": self.profile_before.get("total_columns", 0),
            "columns_after": len(df.columns),
            "quality_score_before": self.profile_before.get("quality_score", 0.0),
            "quality_score_after": self.profile_after.get("quality_score", 0.0),
            "readiness_score": self.profile_after.get("readiness_score", 0.0),
            "overall_status": self.profile_after.get("overall_status", "UNKNOWN"),
            "checklist": self.profile_after.get("checklist", []),
            "audit_log": self.audit_log,
            "cleaned_csv_path": cleaned_path,
            "report_json_path": report_path,
            "sample_cleaned_data": df.head(50).replace({np.nan: None}).to_dict(orient="records")
        }
