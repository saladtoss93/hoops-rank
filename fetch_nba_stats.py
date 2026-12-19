"""
fetch_nba_stats.py
Fetches 2026-27 NBA player per-game + advanced stats and writes nba_stats.csv
in the exact format HoopsRank-v5.html expects.
Tries nba_api first (fast fail), then falls back to Basketball-Reference for cloud runners.
"""
from __future__ import annotations

import io
import os
import time
from typing import Any

import pandas as pd
import requests
from nba_api.stats.endpoints import leaguedashplayerstats

SEASON = "2026-27"
BBR_YEAR = "2027"
OUTPUT_CSV = "nba_stats.csv"

BBR_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


def try_nba_api() -> pd.DataFrame | None:
    try:
        print(f"Trying nba_api Base stats for {SEASON} (timeout=15s)...")
        base_df = leaguedashplayerstats.LeagueDashPlayerStats(
            season=SEASON,
            season_type_all_star="Regular Season",
            per_mode_detailed="PerGame",
            measure_type_detailed_defense="Base",
            timeout=15,
        ).get_data_frames()[0]

        time.sleep(2)
        print(f"Trying nba_api Advanced stats for {SEASON} (timeout=15s)...")
        adv_df = leaguedashplayerstats.LeagueDashPlayerStats(
            season=SEASON,
            season_type_all_star="Regular Season",
            per_mode_detailed="PerGame",
            measure_type_detailed_defense="Advanced",
            timeout=15,
        ).get_data_frames()[0]

        merged = base_df.merge(
            adv_df[["PLAYER_ID", "USG_PCT"]].drop_duplicates(subset=["PLAYER_ID"]),
            on="PLAYER_ID",
            how="left",
        )
        return pd.DataFrame({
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
            "USG%": (pd.to_numeric(merged["USG_PCT"], errors="coerce").fillna(0) * 100).round(1),
        })
    except Exception as exc:
        print(f"nba_api unavailable/blocked: {exc}")
        return None


def _fetch_bbr_table(url: str, table_id: str) -> pd.DataFrame:
    resp = requests.get(url, headers=BBR_HEADERS, timeout=25)
    resp.raise_for_status()
    tables = pd.read_html(io.StringIO(resp.text), attrs={"id": table_id})
    if not tables:
        raise RuntimeError(f"Could not find table #{table_id} at {url}")
    df = tables[0]
    df = df[df["Player"].notna() & (df["Player"] != "Player")].copy()
    return df


def _collapse_traded_players(df: pd.DataFrame) -> pd.DataFrame:
    """Prefer multi-team total rows (2TM/3TM/TOT) when a player was traded mid-season."""
    if "Team" not in df.columns:
        return df
    df = df.copy()
    df["_is_tot"] = df["Team"].astype(str).str.endswith("TM") | (df["Team"] == "TOT")
    df = df.sort_values(by=["_is_tot"], ascending=[False])
    df = df.drop_duplicates(subset=["Player"], keep="first")
    return df.drop(columns=["_is_tot"])


def try_basketball_reference() -> pd.DataFrame | None:
    per_game_url = f"https://www.basketball-reference.com/leagues/NBA_{BBR_YEAR}_per_game.html"
    adv_url = f"https://www.basketball-reference.com/leagues/NBA_{BBR_YEAR}_advanced.html"

    try:
        print("Fetching Basketball-Reference per-game stats...")
        pg = _collapse_traded_players(_fetch_bbr_table(per_game_url, "per_game_stats"))
        time.sleep(3)
        print("Fetching Basketball-Reference advanced stats...")
        adv = _collapse_traded_players(_fetch_bbr_table(adv_url, "advanced"))

        merged: Any = pg.merge(
            adv[["Player", "USG%"]].drop_duplicates(subset=["Player"]),
            on="Player",
            how="left",
        )

        def num(col: str, default: float = 0.0) -> pd.Series:
            if col not in merged.columns:
                return pd.Series(default, index=merged.index)
            return pd.to_numeric(merged[col], errors="coerce").fillna(default)

        return pd.DataFrame({
            "Name": merged["Player"],
            "Team": merged.get("Team", ""),
            "Pos": merged.get("Pos", ""),
            "Inj": "",
            "G": num("G").astype(int),
            "MPG": num("MP").round(2),
            "PTS": num("PTS").round(2),
            "3PM": num("3P").round(2),
            "REB": num("TRB").round(2),
            "AST": num("AST").round(2),
            "STL": num("STL").round(2),
            "BLK": num("BLK").round(2),
            "FG%": num("FG%").round(3),
            "FGA": num("FGA").round(2),
            "FT%": num("FT%").round(3),
            "FTA": num("FTA").round(2),
            "TO": num("TOV").round(2),
            "USG%": num("USG%").round(1),
        })
    except Exception as exc:
        print(f"Basketball-Reference fallback failed: {exc}")
        return None


def main() -> None:
    out = try_nba_api()
    if out is None or out.empty:
        out = try_basketball_reference()

    if out is None or out.empty:
        if os.path.exists(OUTPUT_CSV) and os.path.getsize(OUTPUT_CSV) > 0:
            print(f"All sources failed; keeping existing {OUTPUT_CSV}.")
            return
        raise RuntimeError("Failed to fetch NBA stats from both nba_api and Basketball-Reference.")

    out = out.dropna(subset=["Name"]).sort_values(by=["PTS", "Name"], ascending=[False, True])
    tmp_path = f"{OUTPUT_CSV}.tmp"
    out.to_csv(tmp_path, index=False)
    os.replace(tmp_path, OUTPUT_CSV)
    print(f"Saved {len(out)} players to {OUTPUT_CSV}")


if __name__ == "__main__":
    main()
