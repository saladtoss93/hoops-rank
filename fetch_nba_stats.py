"""
fetch_nba_stats.py
Fetches current 2026-27 NBA player per-game stats via nba_api (no login/API key needed)
and writes nba_stats.csv in the exact format HoopsRank-v5.html expects.
"""
from __future__ import annotations

import os
import time
from typing import Any

import pandas as pd
import requests
from nba_api.stats.endpoints import leaguedashplayerstats
from nba_api.stats.library import http as stats_http

SEASON = "2026-27"
OUTPUT_CSV = "nba_stats.csv"

NBA_HEADERS: dict[str, str] = {
    "Host": "stats.nba.com",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nba.com/",
    "Origin": "https://www.nba.com",
    "Connection": "keep-alive",
    "x-nba-stats-origin": "stats",
    "x-nba-stats-token": "true",
}


def patch_nba_api_session() -> None:
    """Apply browser-like headers and clear stale pooled sessions between retries."""
    stats_http.STATS_HEADERS = dict(NBA_HEADERS)
    stats_http.NBAStatsHTTP.headers = dict(NBA_HEADERS)
    if hasattr(stats_http.NBAStatsHTTP, "_session"):
        stats_http.NBAStatsHTTP._session = None


def fetch_endpoint_with_retry(
    measure_type: str,
    retries: int = 4,
    base_timeout: int = 90,
    backoff_seconds: int = 10,
) -> pd.DataFrame:
    last_err: Exception | None = None

    for attempt in range(1, retries + 1):
        timeout = base_timeout + (attempt - 1) * 30
        patch_nba_api_session()
        try:
            print(
                f"Fetching {measure_type} per-game stats for {SEASON} "
                f"(attempt {attempt}/{retries}, timeout={timeout}s)..."
            )
            endpoint = leaguedashplayerstats.LeagueDashPlayerStats(
                season=SEASON,
                season_type_all_star="Regular Season",
                per_mode_detailed="PerGame",
                measure_type_detailed_defense=measure_type,
                headers=NBA_HEADERS,
                timeout=timeout,
            )
            frames = endpoint.get_data_frames()
            if not frames or frames[0].empty:
                raise RuntimeError(f"Empty dataframe returned for {measure_type}")
            return frames[0]
        except Exception as exc:
            last_err = exc
            print(f"Attempt {attempt} failed for {measure_type}: {exc}")
            if attempt < retries:
                sleep_for = backoff_seconds * attempt + (attempt * 3)
                print(f"Waiting {sleep_for}s before retry...")
                time.sleep(sleep_for)

    raise RuntimeError(f"Failed to fetch {measure_type} after {retries} attempts") from last_err


def try_fallback_csv(output_path: str) -> bool:
    """Optional fallback if stats.nba.com blocks datacenter IPs (e.g., GitHub Actions)."""
    fallback_url = os.environ.get("STATS_FALLBACK_URL", "").strip()
    if not fallback_url:
        return False

    try:
        print(f"Attempting fallback CSV download from {fallback_url}...")
        resp = requests.get(fallback_url, timeout=30)
        resp.raise_for_status()
        df = pd.read_csv(pd.io.common.StringIO(resp.text))
        if "Name" not in df.columns or df.empty:
            raise ValueError("Fallback CSV missing required columns or rows.")
        df.to_csv(output_path, index=False)
        print(f"Saved {len(df)} players from fallback CSV to {output_path}")
        return True
    except Exception as exc:
        print(f"Fallback CSV failed: {exc}")
        return False


def build_output_dataframe(base_df: pd.DataFrame, adv_df: pd.DataFrame) -> pd.DataFrame:
    adv_cols = [c for c in ["PLAYER_ID", "USG_PCT"] if c in adv_df.columns]
    merged: Any = base_df.merge(
        adv_df[adv_cols].drop_duplicates(subset=["PLAYER_ID"]),
        on="PLAYER_ID",
        how="left",
    )

    usg_series = (
        merged["USG_PCT"].fillna(0) * 100
        if "USG_PCT" in merged.columns
        else pd.Series(0.0, index=merged.index)
    )

    out = pd.DataFrame({
        "Name": merged["PLAYER_NAME"],
        "Team": merged["TEAM_ABBREVIATION"],
        "Pos": "",
        "Inj": "",
        "G": merged["GP"],
        "MPG": pd.to_numeric(merged["MIN"], errors="coerce").fillna(0).round(2),
        "PTS": pd.to_numeric(merged["PTS"], errors="coerce").fillna(0).round(2),
        "3PM": pd.to_numeric(merged["FG3M"], errors="coerce").fillna(0).round(2),
        "REB": pd.to_numeric(merged["REB"], errors="coerce").fillna(0).round(2),
        "AST": pd.to_numeric(merged["AST"], errors="coerce").fillna(0).round(2),
        "STL": pd.to_numeric(merged["STL"], errors="coerce").fillna(0).round(2),
        "BLK": pd.to_numeric(merged["BLK"], errors="coerce").fillna(0).round(2),
        "FG%": pd.to_numeric(merged["FG_PCT"], errors="coerce").fillna(0).round(3),
        "FGA": pd.to_numeric(merged["FGA"], errors="coerce").fillna(0).round(2),
        "FT%": pd.to_numeric(merged["FT_PCT"], errors="coerce").fillna(0).round(3),
        "FTA": pd.to_numeric(merged["FTA"], errors="coerce").fillna(0).round(2),
        "TO": pd.to_numeric(merged["TOV"], errors="coerce").fillna(0).round(2),
        "USG%": pd.to_numeric(usg_series, errors="coerce").fillna(0).round(1),
    })

    out = out.dropna(subset=["Name"]).sort_values(by=["PTS", "Name"], ascending=[False, True])
    return out


def main() -> None:
    try:
        base_df = fetch_endpoint_with_retry("Base")
        time.sleep(5)
        adv_df = fetch_endpoint_with_retry("Advanced")
    except Exception as exc:
        if try_fallback_csv(OUTPUT_CSV):
            return
        if os.path.exists(OUTPUT_CSV) and os.path.getsize(OUTPUT_CSV) > 0:
            print(f"Warning: {exc}. Preserving existing {OUTPUT_CSV}.")
            return
        raise

    out = build_output_dataframe(base_df, adv_df)
    if out.empty:
        raise RuntimeError("Resulting player table is empty; refusing to overwrite CSV.")

    tmp_path = f"{OUTPUT_CSV}.tmp"
    out.to_csv(tmp_path, index=False)
    os.replace(tmp_path, OUTPUT_CSV)
    print(f"Saved {len(out)} players to {OUTPUT_CSV}")


if __name__ == "__main__":
    main()
