"""
fetch_nba_stats.py
Fetches current 2026-27 NBA player per-game stats via nba_api (no login/API key needed)
and writes nba_stats.csv in the exact format HoopsRank-v5.html expects.
"""
import time
import pandas as pd
from nba_api.stats.endpoints import leaguedashplayerstats

SEASON = "2026-27"
OUTPUT_CSV = "nba_stats.csv"

def main():
    print(f"Fetching Base per-game stats for {SEASON}...")
    base_df = leaguedashplayerstats.LeagueDashPlayerStats(
        season=SEASON,
        season_type_all_star="Regular Season",
        per_mode_detailed="PerGame",
        measure_type_detailed_defense="Base",
    ).get_data_frames()[0]

    # Small pause to stay polite with stats.nba.com rate limits
    time.sleep(2)

    print(f"Fetching Advanced stats (for USG%) for {SEASON}...")
    adv_df = leaguedashplayerstats.LeagueDashPlayerStats(
        season=SEASON,
        season_type_all_star="Regular Season",
        per_mode_detailed="PerGame",
        measure_type_detailed_defense="Advanced",
    ).get_data_frames()[0]

    merged = base_df.merge(
        adv_df[["PLAYER_ID", "USG_PCT"]],
        on="PLAYER_ID",
        how="left",
    )

    out = pd.DataFrame({
        "Name": merged["PLAYER_NAME"],
        "Team": merged["TEAM_ABBREVIATION"],
        "Pos": "",
        "Inj": "",
        "G": merged["GP"],
        "MPG": merged["MIN"].round(2),
        "PTS": merged["PTS"].round(2),
        "3PM": merged["FG3M"].round(2),
        "REB": merged["REB"].round(2),
        "AST": merged["AST"].round(2),
        "STL": merged["STL"].round(2),
        "BLK": merged["BLK"].round(2),
        "FG%": merged["FG_PCT"].round(3),
        "FGA": merged["FGA"].round(2),
        "FT%": merged["FT_PCT"].round(3),
        "FTA": merged["FTA"].round(2),
        "TO": merged["TOV"].round(2),
        "USG%": (merged["USG_PCT"].fillna(0) * 100).round(1),
    })

    out = out.sort_values(by=["PTS"], ascending=False)
    out.to_csv(OUTPUT_CSV, index=False)
    print(f"Saved {len(out)} players to {OUTPUT_CSV}")

if __name__ == "__main__":
    main()
