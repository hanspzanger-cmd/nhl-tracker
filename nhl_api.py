"""
NHL API Connection Module
Connects to the NHL API to fetch live game data, scores, and events.
"""

import urllib.request
import urllib.error
import json
from datetime import datetime
from typing import Optional


class NHLApi:
    """Client for the NHL API."""

    BASE_URL = "https://api-web.nhle.com/v1"

    def __init__(self):
        self.session_headers = {
            "User-Agent": "NHL-Tracker/1.0",
            "Accept": "application/json"
        }

    def _make_request(self, endpoint: str) -> Optional[dict]:
        """Make a GET request to the NHL API."""
        url = f"{self.BASE_URL}/{endpoint}"
        try:
            request = urllib.request.Request(url, headers=self.session_headers)
            with urllib.request.urlopen(request, timeout=10) as response:
                return json.loads(response.read().decode())
        except urllib.error.HTTPError as e:
            print(f"HTTP Error {e.code}: {e.reason}")
            return None
        except urllib.error.URLError as e:
            print(f"URL Error: {e.reason}")
            return None
        except json.JSONDecodeError as e:
            print(f"JSON Decode Error: {e}")
            return None

    def get_todays_schedule(self) -> Optional[dict]:
        """Get today's game schedule."""
        today = datetime.now().strftime("%Y-%m-%d")
        return self._make_request(f"schedule/{today}")

    def get_schedule_by_date(self, date: str) -> Optional[dict]:
        """Get game schedule for a specific date (YYYY-MM-DD format)."""
        return self._make_request(f"schedule/{date}")

    def get_game_landing(self, game_id: int) -> Optional[dict]:
        """Get detailed game information including live data."""
        return self._make_request(f"gamecenter/{game_id}/landing")

    def get_game_boxscore(self, game_id: int) -> Optional[dict]:
        """Get boxscore for a specific game."""
        return self._make_request(f"gamecenter/{game_id}/boxscore")

    def get_game_play_by_play(self, game_id: int) -> Optional[dict]:
        """Get play-by-play data for a specific game."""
        return self._make_request(f"gamecenter/{game_id}/play-by-play")

    def get_standings(self) -> Optional[dict]:
        """Get current league standings."""
        return self._make_request("standings/now")

    def get_team_schedule(self, team_abbrev: str) -> Optional[dict]:
        """Get schedule for a specific team."""
        return self._make_request(f"club-schedule-season/{team_abbrev}/now")

    def get_team_stats(self, team_abbrev: str) -> Optional[dict]:
        """Get team stats including record."""
        return self._make_request(f"club-stats/{team_abbrev}/now")

    def get_team_roster(self, team_abbrev: str) -> Optional[dict]:
        """Get team roster."""
        return self._make_request(f"roster/{team_abbrev}/current")

    def get_player_landing(self, player_id: int) -> Optional[dict]:
        """Get detailed player info."""
        return self._make_request(f"player/{player_id}/landing")


def get_team_record_from_standings(standings: dict, team_abbrev: str) -> dict:
    """Extract a team's record from standings data."""
    if not standings:
        return {"wins": 0, "losses": 0, "ot_losses": 0, "points": 0}

    for team in standings.get("standings", []):
        if team.get("teamAbbrev", {}).get("default") == team_abbrev:
            return {
                "wins": team.get("wins", 0),
                "losses": team.get("losses", 0),
                "ot_losses": team.get("otLosses", 0),
                "points": team.get("points", 0),
                "streak": f"{team.get('streakCode', '')}{team.get('streakCount', '')}",
                "last_10": f"{team.get('l10Wins', 0)}-{team.get('l10Losses', 0)}-{team.get('l10OtLosses', 0)}",
                "division_rank": team.get("divisionSequence", 0),
                "league_rank": team.get("leagueSequence", 0),
            }

    return {"wins": 0, "losses": 0, "ot_losses": 0, "points": 0}


def parse_scratches_and_injuries(landing_data: dict) -> dict:
    """Parse scratches and injuries from game landing data."""
    result = {
        "away": {"scratches": [], "injuries": []},
        "home": {"scratches": [], "injuries": []},
    }

    if not landing_data:
        return result

    # Game info section has scratches
    game_info = landing_data.get("summary", {}).get("gameInfo", {})

    # Away team
    away_scratches = game_info.get("awayTeam", {}).get("scratches", [])
    for player in away_scratches:
        name = f"{player.get('firstName', {}).get('default', '')} {player.get('lastName', {}).get('default', '')}"
        result["away"]["scratches"].append(name.strip())

    # Home team
    home_scratches = game_info.get("homeTeam", {}).get("scratches", [])
    for player in home_scratches:
        name = f"{player.get('firstName', {}).get('default', '')} {player.get('lastName', {}).get('default', '')}"
        result["home"]["scratches"].append(name.strip())

    # Injuries from headToHead or team reports
    # The NHL API provides injury info in different places depending on game state
    player_by_game_stats = landing_data.get("playerByGameStats", {})

    return result


def calculate_powerplay_status(pbp_data: dict) -> dict:
    """Calculate power play status from play-by-play data.

    Returns dict with away_on_pp and home_on_pp booleans.
    """
    result = {"away_on_pp": False, "home_on_pp": False}

    if not pbp_data:
        return result

    clock = pbp_data.get("clock", {})
    in_intermission = clock.get("inIntermission", False)

    # No power plays during intermission
    if in_intermission:
        return result

    current_period = pbp_data.get("periodDescriptor", {}).get("number", 0)
    time_remaining = clock.get("timeRemaining", "20:00")

    # Get team IDs
    away_team_id = pbp_data.get("awayTeam", {}).get("id")
    home_team_id = pbp_data.get("homeTeam", {}).get("id")

    if not away_team_id or not home_team_id:
        return result

    # Convert time string to seconds
    def time_to_seconds(t):
        try:
            parts = t.split(":")
            return int(parts[0]) * 60 + int(parts[1])
        except:
            return 0

    # Calculate current game time in total seconds from start
    # Each period is 20 minutes (1200 seconds)
    remaining_secs = time_to_seconds(time_remaining)
    elapsed_in_period = 1200 - remaining_secs
    current_game_seconds = (current_period - 1) * 1200 + elapsed_in_period

    # Find all penalties and track active ones
    plays = pbp_data.get("plays", [])

    # Track penalty counts per team (negative = on penalty kill)
    away_penalty_count = 0
    home_penalty_count = 0

    for play in plays:
        type_desc = play.get("typeDescKey", "").lower()
        # Only process actual penalty events, not delayed-penalty signals
        if type_desc != "penalty":
            continue

        details = play.get("details", {})
        penalty_period = play.get("periodDescriptor", {}).get("number", 0)
        time_in_period = play.get("timeInPeriod", "0:00")
        duration = details.get("duration") or 2  # Default 2 min if missing/None
        team_id = details.get("eventOwnerTeamId")

        # Skip coincidental majors (fighting) - they don't create power plays
        if details.get("typeCode") == "MAJ" and details.get("descKey") == "fighting":
            continue

        # Calculate when penalty was taken (in total game seconds)
        penalty_seconds = time_to_seconds(time_in_period)
        penalty_start = (penalty_period - 1) * 1200 + penalty_seconds

        # Penalty expires after duration minutes (but carries across periods)
        penalty_end = penalty_start + (duration * 60)

        # Check if penalty is still active
        if penalty_start <= current_game_seconds < penalty_end:
            if team_id == away_team_id:
                away_penalty_count += 1
            elif team_id == home_team_id:
                home_penalty_count += 1

    # Power play = opponent has more players in penalty box
    # 5v4, 5v3, or 4v3 situations
    if home_penalty_count > away_penalty_count:
        result["away_on_pp"] = True
    elif away_penalty_count > home_penalty_count:
        result["home_on_pp"] = True

    if away_penalty_count > 0 or home_penalty_count > 0:
        print(f"PP status: away_penalties={away_penalty_count}, home_penalties={home_penalty_count}, "
              f"game_time={current_game_seconds}s, period={current_period}, remaining={time_remaining}")
        print(f"PP result: {result}")

    return result


def parse_shootout_from_landing(landing_data: dict) -> dict:
    """Parse shootout data from game landing data.

    Returns dict with away_attempts and home_attempts lists.
    Each attempt is a dict with 'result' ('goal' or 'save/miss').
    """
    result = {
        "in_shootout": False,
        "away_attempts": [],  # List of {'result': 'goal'|'save'}
        "home_attempts": [],
    }

    if not landing_data:
        return result

    # Shootout data can be at root level or in summary.shootout
    shootout = landing_data.get("shootout", {})
    if not shootout:
        shootout = landing_data.get("summary", {}).get("shootout", {})
    if not shootout:
        return result

    events = shootout.get("events", [])
    if not events:
        return result

    result["in_shootout"] = True

    # Get team abbreviations to match attempts
    away_abbrev = landing_data.get("awayTeam", {}).get("abbrev", "")
    home_abbrev = landing_data.get("homeTeam", {}).get("abbrev", "")

    for event in events:
        # Team abbrev can be a string or dict with 'default' key
        team_data = event.get("teamAbbrev", "")
        if isinstance(team_data, dict):
            team = team_data.get("default", "")
        else:
            team = team_data
        shot_result = event.get("result", "")  # "goal" or "save"

        attempt = {"result": shot_result}

        if team == away_abbrev:
            result["away_attempts"].append(attempt)
        elif team == home_abbrev:
            result["home_attempts"].append(attempt)

    return result


def parse_game_info(game: dict) -> dict:
    """Parse raw game data into a simplified format."""
    # Parse situation (power play info)
    situation = game.get("situation", {})
    home_skaters = situation.get("homeTeam", {}).get("situationDescriptions", [])
    away_skaters = situation.get("awayTeam", {}).get("situationDescriptions", [])

    # Determine power play status
    # PP = Power Play, SH = Short Handed
    away_on_pp = "PP" in away_skaters
    home_on_pp = "PP" in home_skaters

    # Get team abbreviations for constructing PNG logo URLs
    away_abbrev = game.get("awayTeam", {}).get("abbrev", "")
    home_abbrev = game.get("homeTeam", {}).get("abbrev", "")

    # Logo identifiers (resolved to local bundled PNGs or remote SVGs by the app)
    away_logo = away_abbrev if away_abbrev else None
    home_logo = home_abbrev if home_abbrev else None

    return {
        "game_id": game.get("id"),
        "game_state": game.get("gameState"),  # FUT, LIVE, OFF, FINAL, etc.
        "game_type": game.get("gameType"),  # 2 = regular season, 3 = playoffs
        "start_time": game.get("startTimeUTC"),
        "away_team": {
            "abbrev": away_abbrev,
            "name": game.get("awayTeam", {}).get("placeName", {}).get("default", ""),
            "score": game.get("awayTeam", {}).get("score", 0),
            "logo": away_logo,
            "on_powerplay": away_on_pp,
        },
        "home_team": {
            "abbrev": home_abbrev,
            "name": game.get("homeTeam", {}).get("placeName", {}).get("default", ""),
            "score": game.get("homeTeam", {}).get("score", 0),
            "logo": home_logo,
            "on_powerplay": home_on_pp,
        },
        "period": game.get("periodDescriptor", {}).get("number"),
        "period_type": game.get("periodDescriptor", {}).get("periodType"),
        # REG, OT or SO once the game is over
        "last_period_type": game.get("gameOutcome", {}).get("lastPeriodType"),
        "clock": game.get("clock", {}).get("timeRemaining"),
        "venue": game.get("venue", {}).get("default", ""),
    }


# Quick test when run directly
if __name__ == "__main__":
    print("Testing NHL API Connection...\n")

    api = NHLApi()

    # Test 1: Get today's schedule
    print("=" * 50)
    print("Fetching today's schedule...")
    schedule = api.get_todays_schedule()

    if schedule:
        games = schedule.get("gameWeek", [{}])[0].get("games", [])
        print(f"Found {len(games)} game(s) today\n")

        for game in games:
            info = parse_game_info(game)
            away = info["away_team"]
            home = info["home_team"]
            state = info["game_state"]

            if state == "LIVE":
                period = info["period"]
                clock = info["clock"]
                print(f"🔴 LIVE: {away['abbrev']} {away['score']} @ {home['abbrev']} {home['score']} - P{period} {clock}")
            elif state == "FINAL" or state == "OFF":
                print(f"✅ FINAL: {away['abbrev']} {away['score']} @ {home['abbrev']} {home['score']}")
            else:
                start = info["start_time"]
                print(f"⏰ SCHEDULED: {away['abbrev']} @ {home['abbrev']} - {start}")

            print(f"   Game ID: {info['game_id']}")
            print()
    else:
        print("Failed to fetch schedule. Check your internet connection.")

    print("=" * 50)
    print("API connection test complete!")
