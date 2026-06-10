"""
API-Football provider — https://www.api-football.com

HOW AUTHENTICATION WORKS:
  The API has two entry points with different auth methods:

  1. Direct host (v3.football.api-sports.io)
     - Authenticates by WHITELISTED IP ADDRESS
     - Your home IP is whitelisted when you sign up
     - Docker containers use a different IP → 403 Forbidden
     - Good for: production servers with a fixed IP

  2. RapidAPI gateway (v3.football.api-sports.io via api-football-v1.p.rapidapi.com)
     - Authenticates by API KEY in header — works from any IP
     - Works from Docker, CI, any machine
     - Same data, same endpoints, same free tier limits
     - Get your key at: https://rapidapi.com/api-sports/api/api-football

  We use RapidAPI by default so Docker always works.
  Set APIFOOTBALL_USE_RAPIDAPI=false in .env to use direct host (production fixed-IP).

FREE TIER LIMITS (both gateways):
  - 10 requests/minute
  - 100 requests/day
  - fixtures?live=all          ✅
  - fixtures?league=&season=   ✅
  - fixtures?id=               ✅
  - fixtures?team=&last/next=  ✅
  - fixtures?from=&to=         ❌ PAID ONLY
  - standings, events, stats   ✅
"""
import os
import logging
import requests
from .base import SportsDataProvider, MatchScore

logger = logging.getLogger(__name__)

STATUS_MAP = {
    "TBD": "ns",  "NS": "ns",   "1H": "live", "HT": "ht",
    "2H": "live", "ET": "live", "P":  "live", "FT": "ft",
    "AET": "ft",  "PEN": "ft",  "BT": "live", "SUSP": "postponed",
    "INT": "postponed", "PST": "postponed",    "CANC": "cancelled",
    "ABD": "cancelled", "AWD": "ft",           "WO": "ft", "LIVE": "live",
}

# Leagues polled for upcoming fixtures (free tier: fetch by league, not date range)
FEATURED_LEAGUES = [
    {"id": "1",   "season": "2026"},  # World Cup
    {"id": "2",   "season": "2025"},  # UEFA Champions League
    {"id": "39",  "season": "2025"},  # Premier League
    {"id": "140", "season": "2025"},  # La Liga
    {"id": "78",  "season": "2025"},  # Bundesliga
    {"id": "135", "season": "2025"},  # Serie A
    {"id": "61",  "season": "2025"},  # Ligue 1
    {"id": "197", "season": "2025"},  # AFCON
]


class ApiFootballProvider(SportsDataProvider):
    # RapidAPI gateway — works from any IP (Docker, servers, localhost)
    RAPIDAPI_URL  = "https://api-football-v1.p.rapidapi.com/v3"
    RAPIDAPI_HOST = "api-football-v1.p.rapidapi.com"

    # Direct host — works only when your machine IP is whitelisted
    DIRECT_URL    = "https://v3.football.api-sports.io"
    DIRECT_HOST   = "v3.football.api-sports.io"

    def __init__(self):
        self.key = os.environ.get("APIFOOTBALL_KEY", "").strip()
        # Default: use RapidAPI (works from Docker / any IP)
        use_rapidapi = os.environ.get("APIFOOTBALL_USE_RAPIDAPI", "true").lower() != "false"

        if use_rapidapi:
            self.base_url = self.RAPIDAPI_URL
            self.host     = self.RAPIDAPI_HOST
        else:
            self.base_url = self.DIRECT_URL
            self.host     = os.environ.get("APIFOOTBALL_HOST", self.DIRECT_HOST)

        if not self.key:
            logger.warning(
                "APIFOOTBALL_KEY not set. "
                "Get a free key at https://rapidapi.com/api-sports/api/api-football"
            )
        else:
            logger.info(f"API-Football provider ready (gateway: {self.host})")

    def _get(self, endpoint: str, params: dict = None) -> dict:
        url = f"{self.base_url}/{endpoint}"
        headers = {
            "x-rapidapi-host": self.host,
            "x-rapidapi-key":  self.key,
        }
        try:
            resp = requests.get(url, headers=headers, params=params or {}, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            errors = data.get("errors", {})
            if errors and errors not in ({}, []):
                logger.warning(f"API-Football body error [{endpoint}]: {errors}")
            return data
        except requests.Timeout:
            logger.error(f"Timeout on {endpoint}")
            raise
        except requests.HTTPError as e:
            logger.error(f"HTTP {e.response.status_code} on {endpoint} — "
                         f"{'Check your API key and gateway (RapidAPI vs direct)' if e.response.status_code == 403 else e}")
            raise
        except requests.RequestException as e:
            logger.error(f"Request error on {endpoint}: {e}")
            raise

    def _map(self, f: dict) -> MatchScore:
        fixture = f.get("fixture", {})
        teams   = f.get("teams", {})
        goals   = f.get("goals", {})
        league  = f.get("league", {})
        score   = f.get("score", {})

        raw_status = fixture.get("status", {}).get("short", "NS")
        return MatchScore(
            match_id      = str(fixture.get("id", "")),
            home_team     = teams.get("home", {}).get("name", "Unknown"),
            away_team     = teams.get("away", {}).get("name", "Unknown"),
            home_team_id  = str(teams.get("home", {}).get("id", "")),
            away_team_id  = str(teams.get("away", {}).get("id", "")),
            home_score    = goals.get("home"),
            away_score    = goals.get("away"),
            status        = STATUS_MAP.get(raw_status, "ns"),
            minute        = fixture.get("status", {}).get("elapsed"),
            competition   = league.get("name", ""),
            competition_id= str(league.get("id", "")),
            kickoff_utc   = fixture.get("date", ""),
            venue         = fixture.get("venue", {}).get("name"),
            round         = league.get("round"),
            home_logo     = teams.get("home", {}).get("logo"),
            away_logo     = teams.get("away", {}).get("logo"),
            competition_logo = league.get("logo"),
            extra={
                "ht_home": score.get("halftime", {}).get("home"),
                "ht_away": score.get("halftime", {}).get("away"),
                "country": league.get("country", ""),
                "flag":    league.get("flag", ""),
                "season":  league.get("season"),
            },
        )

    # ── Live scores ───────────────────────────────────────────
    def get_live_scores(self, sport: str = "football") -> list[MatchScore]:
        data = self._get("fixtures", {"live": "all"})
        fixtures = data.get("response", [])
        logger.info(f"API-Football: {len(fixtures)} live fixtures")
        return [self._map(f) for f in fixtures]

    # ── Upcoming fixtures (free-tier safe) ────────────────────
    def get_fixtures(self, date_from: str, date_to: str, sport: str = "football") -> list[dict]:
        """
        Fetches next 10 fixtures per featured league.
        The ?from=&to= filter is paid-only — we use ?league=&next= instead.
        """
        results, seen = [], set()
        for league in FEATURED_LEAGUES:
            try:
                data = self._get("fixtures", {
                    "league":   league["id"],
                    "season":   league["season"],
                    "next":     10,
                    "timezone": "UTC",
                })
                for f in data.get("response", []):
                    fid = f.get("fixture", {}).get("id")
                    if fid and fid not in seen:
                        seen.add(fid)
                        results.append(self._map(f).to_dict())
            except Exception as e:
                logger.warning(f"Fixtures failed for league {league['id']}: {e}")

        results.sort(key=lambda x: x.get("kickoff_utc") or "")
        logger.info(f"API-Football: {len(results)} upcoming fixtures")
        return results

    # ── Match detail ──────────────────────────────────────────
    def get_fixture_detail(self, fixture_id: str) -> dict:
        raw = self._get("fixtures", {"id": fixture_id}).get("response", [])
        if not raw:
            return {}
        score_obj = self._map(raw[0])

        events_raw = self._get("fixtures/events", {"fixture": fixture_id}).get("response", [])
        events = [
            {
                "time":   e.get("time", {}).get("elapsed"),
                "team":   e.get("team", {}).get("name"),
                "player": e.get("player", {}).get("name"),
                "assist": e.get("assist", {}).get("name"),
                "type":   e.get("type"),
                "detail": e.get("detail"),
            }
            for e in events_raw
        ]

        stats_raw = self._get("fixtures/statistics", {"fixture": fixture_id}).get("response", [])
        stats = {
            ts.get("team", {}).get("name", ""): {
                s["type"]: s["value"] for s in ts.get("statistics", [])
            }
            for ts in stats_raw
        }

        return {**score_obj.to_dict(), "events": events, "statistics": stats}

    # ── Lineups ───────────────────────────────────────────────
    def get_lineups(self, fixture_id: str) -> dict:
        data = self._get("fixtures/lineups", {"fixture": fixture_id})
        lineups = {}
        for td in data.get("response", []):
            name = td.get("team", {}).get("name", "")
            lineups[name] = {
                "formation": td.get("formation"),
                "coach":     td.get("coach", {}).get("name"),
                "start_xi": [
                    {
                        "number": p.get("player", {}).get("number"),
                        "name":   p.get("player", {}).get("name"),
                        "pos":    p.get("player", {}).get("pos"),
                        "grid":   p.get("player", {}).get("grid"),
                    }
                    for p in td.get("startXI", [])
                ],
                "substitutes": [
                    {
                        "number": p.get("player", {}).get("number"),
                        "name":   p.get("player", {}).get("name"),
                        "pos":    p.get("player", {}).get("pos"),
                    }
                    for p in td.get("substitutes", [])
                ],
            }
        return lineups

    # ── Standings ─────────────────────────────────────────────
    def get_standings(self, competition_id: str, season: str) -> dict:
        data = self._get("standings", {"league": competition_id, "season": season})
        response = data.get("response", [])
        if not response:
            return {}
        standings_raw = response[0].get("league", {}).get("standings", [[]])
        result = {"groups": []}
        for group in standings_raw:
            result["groups"].append([
                {
                    "rank":            e.get("rank"),
                    "team_id":         str(e.get("team", {}).get("id", "")),
                    "team_name":       e.get("team", {}).get("name", ""),
                    "team_logo":       e.get("team", {}).get("logo", ""),
                    "played":          e.get("all", {}).get("played", 0),
                    "won":             e.get("all", {}).get("win", 0),
                    "drawn":           e.get("all", {}).get("draw", 0),
                    "lost":            e.get("all", {}).get("lose", 0),
                    "goals_for":       e.get("all", {}).get("goals", {}).get("for", 0),
                    "goals_against":   e.get("all", {}).get("goals", {}).get("against", 0),
                    "goal_difference": e.get("goalsDiff", 0),
                    "points":          e.get("points", 0),
                    "form":            e.get("form", ""),
                    "description":     e.get("description", ""),
                }
                for e in group
            ])
        return result

    # ── Team ──────────────────────────────────────────────────
    def get_team(self, team_id: str) -> dict:
        data = self._get("teams", {"id": team_id}).get("response", [])
        if not data:
            return {}
        t = data[0]
        return {
            "id":      str(t.get("team", {}).get("id", "")),
            "name":    t.get("team", {}).get("name", ""),
            "code":    t.get("team", {}).get("code", ""),
            "country": t.get("team", {}).get("country", ""),
            "founded": t.get("team", {}).get("founded"),
            "logo":    t.get("team", {}).get("logo", ""),
            "venue": {
                "name":     t.get("venue", {}).get("name", ""),
                "city":     t.get("venue", {}).get("city", ""),
                "capacity": t.get("venue", {}).get("capacity"),
                "image":    t.get("venue", {}).get("image", ""),
            },
        }

    def get_team_fixtures(self, team_id: str, last: int = 5, next: int = 5) -> dict:
        last_data = self._get("fixtures", {"team": team_id, "last": last})
        next_data = self._get("fixtures", {"team": team_id, "next": next})
        return {
            "last": [self._map(f).to_dict() for f in last_data.get("response", [])],
            "next": [self._map(f).to_dict() for f in next_data.get("response", [])],
        }
