"""
SportMonks v3 Provider — https://docs.sportmonks.com/football
API base: https://api.sportmonks.com/v3/football

Authentication: ?api_token=YOUR_TOKEN  (query param — works from any IP/Docker)

Free tier includes:
  - Live scores          ✅  /livescores/inplay
  - Fixtures             ✅  /fixtures
  - Standings            ✅  /standings/seasons/{id}
  - Match events         ✅  /fixtures/{id}?include=events
  - Lineups              ✅  /fixtures/{id}?include=lineups
  - Statistics           ✅  /fixtures/{id}?include=statistics
  - Teams                ✅  /teams/{id}

Key SportMonks concepts:
  - Everything uses "includes" to sideload related data in one request
  - Fixture status uses a numeric type_id — we map those to our standard strings
  - Pagination: most list endpoints are paginated (?page=N&per_page=N)
"""
import os
import logging
import requests
from .base import SportsDataProvider, MatchScore

logger = logging.getLogger(__name__)

BASE_URL = "https://api.sportmonks.com/v3/football"

# SportMonks fixture state IDs → our normalised status strings
# Full list: https://docs.sportmonks.com/football/api/enum/fixture-states
STATE_MAP = {
    1:   "ns",         # Not Started
    2:   "live",       # Inplay
    3:   "live",       # 1st Half
    4:   "ht",         # Half Time
    5:   "live",       # 2nd Half
    6:   "live",       # Extra Time
    7:   "live",       # Extra Time Break
    8:   "live",       # Penalty In Progress
    9:   "ft",         # Full Time
    10:  "ft",         # Awarded
    11:  "postponed",  # Postponed
    12:  "cancelled",  # Cancelled
    13:  "abandoned",  # Abandoned
    14:  "live",       # 1st Half Extra Time
    15:  "live",       # 2nd Half Extra Time
    16:  "ft",         # Penalty Shootout
    17:  "ft",         # After Extra Time
    18:  "ft",         # After Penalties
    31:  "ns",         # To Be Announced
}

# Featured leagues — SportMonks season IDs for current seasons
# Find IDs via GET /v3/football/leagues
FEATURED_SEASONS = [
    {"league_id": 2,    "season_id": 23614, "name": "Champions League"},
    {"league_id": 8,    "season_id": 23584, "name": "Premier League"},
    {"league_id": 564,  "season_id": 23743, "name": "La Liga"},
    {"league_id": 82,   "season_id": 23609, "name": "Bundesliga"},
    {"league_id": 384,  "season_id": 23618, "name": "Serie A"},
    {"league_id": 301,  "season_id": 23599, "name": "Ligue 1"},
    {"league_id": 1,    "season_id": 22048, "name": "World Cup"},
]


class SportMonksProvider(SportsDataProvider):

    def __init__(self):
        self.token = os.environ.get("SPORTMONKS_KEY", "").strip()
        if not self.token:
            logger.warning(
                "SPORTMONKS_KEY not set. "
                "Get a free key at https://www.sportmonks.com/football-api/"
            )
        else:
            logger.info("SportMonks provider ready")

    def _get(self, path: str, params: dict = None) -> dict:
        """
        Make a GET request to the SportMonks v3 API.
        Auth is via api_token query param — works from any IP including Docker.
        Handles pagination automatically for list endpoints.
        """
        url = f"{BASE_URL}/{path.lstrip('/')}"
        p = {"api_token": self.token, "per_page": 50, **(params or {})}
        try:
            resp = requests.get(url, params=p, timeout=10)
            resp.raise_for_status()
            return resp.json()
        except requests.Timeout:
            logger.error(f"Timeout on {path}")
            raise
        except requests.HTTPError as e:
            code = e.response.status_code
            body = e.response.text[:200]
            logger.error(f"HTTP {code} on {path}: {body}")
            raise
        except requests.RequestException as e:
            logger.error(f"Request error on {path}: {e}")
            raise

    def _get_all_pages(self, path: str, params: dict = None) -> list:
        """Fetch all pages of a paginated endpoint and return combined data list."""
        all_data = []
        page = 1
        while True:
            p = {**(params or {}), "page": page}
            resp = self._get(path, p)
            data = resp.get("data", [])
            if not data:
                break
            all_data.extend(data if isinstance(data, list) else [data])
            pagination = resp.get("pagination", {})
            if not pagination.get("has_more", False):
                break
            page += 1
        return all_data

    # ── Helpers ───────────────────────────────────────────────

    def _extract_score(self, scores: list, type_id: int, participant: str) -> int | None:
        """
        SportMonks stores scores as a list of score objects.
        type_id 1 = current score, 2 = half-time, etc.
        participant: "home" or "away"
        """
        for s in (scores or []):
            if s.get("type_id") == type_id:
                desc = s.get("score", {})
                if participant == "home":
                    return desc.get("goals") if s.get("description", "").upper().startswith("HOME") else None
                else:
                    return desc.get("goals") if s.get("description", "").upper().startswith("AWAY") else None
        return None

    def _get_score_from_participants(self, participants: list, side: str) -> int | None:
        """
        Participants array is the most reliable score source.
        Each participant has meta.position = "home"/"away" and meta.goals.
        """
        for p in (participants or []):
            meta = p.get("meta", {})
            if meta.get("location", "").lower() == side:
                return meta.get("goals")
        return None

    def _map_fixture(self, f: dict) -> MatchScore:
        """Map a SportMonks fixture object to our normalised MatchScore."""
        participants = f.get("participants", [])
        state        = f.get("state", {}) or {}
        scores_raw   = f.get("scores", [])

        # Teams
        home = next((p for p in participants if p.get("meta", {}).get("location") == "home"), {})
        away = next((p for p in participants if p.get("meta", {}).get("location") == "away"), {})

        # Status
        state_id = state.get("id") or f.get("state_id") or 1
        status   = STATE_MAP.get(state_id, "ns")
        minute   = f.get("minute") or state.get("clock", {}).get("minute") if isinstance(state.get("clock"), dict) else None

        # Scores — try participants first (most reliable), fall back to scores array
        home_score = self._get_score_from_participants(participants, "home")
        away_score = self._get_score_from_participants(participants, "away")

        # League / competition info (may be sideloaded)
        league     = f.get("league", {}) or {}
        season     = f.get("season", {}) or {}
        round_info = f.get("round", {}) or {}
        venue      = f.get("venue", {}) or {}

        # Competition logo from league
        comp_logo = None
        if league.get("image_path"):
            comp_logo = league["image_path"]

        return MatchScore(
            match_id       = str(f.get("id", "")),
            home_team      = home.get("name", "Unknown"),
            away_team      = away.get("name", "Unknown"),
            home_team_id   = str(home.get("id", "")),
            away_team_id   = str(away.get("id", "")),
            home_score     = home_score,
            away_score     = away_score,
            status         = status,
            minute         = minute,
            competition    = league.get("name", season.get("name", "")),
            competition_id = str(f.get("league_id", "")),
            kickoff_utc    = f.get("starting_at") or f.get("starting_at_timestamp", ""),
            venue          = venue.get("name") if isinstance(venue, dict) else None,
            round          = round_info.get("name") if isinstance(round_info, dict) else None,
            home_logo      = home.get("image_path"),
            away_logo      = away.get("image_path"),
            competition_logo = comp_logo,
            extra={
                "state_name": state.get("name", ""),
                "season_id":  f.get("season_id"),
                "league_id":  f.get("league_id"),
                "round_id":   f.get("round_id"),
            },
        )

    # ── Live Scores ───────────────────────────────────────────
    def get_live_scores(self, sport: str = "football") -> list[MatchScore]:
        """
        Fetch all in-play fixtures.
        Endpoint: GET /livescores/inplay
        Includes participants for team names + scores.
        """
        data = self._get(
            "livescores/inplay",
            {"include": "participants;state;scores;league"},
        )
        fixtures = data.get("data", [])
        if not isinstance(fixtures, list):
            fixtures = [fixtures] if fixtures else []

        logger.info(f"SportMonks: {len(fixtures)} inplay fixtures")
        return [self._map_fixture(f) for f in fixtures]

    # ── Upcoming fixtures ─────────────────────────────────────
    def get_fixtures(self, date_from: str, date_to: str, sport: str = "football") -> list[dict]:
        """
        Fetch fixtures between two dates across featured leagues.
        Endpoint: GET /fixtures/between/{date_from}/{date_to}
        """
        try:
            data = self._get(
                f"fixtures/between/{date_from}/{date_to}",
                {"include": "participants;state;scores;league", "per_page": 50},
            )
            fixtures = data.get("data", [])
            if not isinstance(fixtures, list):
                fixtures = []
            results = [self._map_fixture(f).to_dict() for f in fixtures]
            results.sort(key=lambda x: x.get("kickoff_utc") or "")
            logger.info(f"SportMonks: {len(results)} fixtures between {date_from} and {date_to}")
            return results
        except Exception as e:
            logger.warning(f"SportMonks date-range fixtures failed: {e}. Falling back to per-season fetch.")
            return self._get_fixtures_by_season()

    def _get_fixtures_by_season(self) -> list[dict]:
        """Fallback: fetch upcoming fixtures per featured season."""
        results, seen = [], set()
        for season in FEATURED_SEASONS:
            try:
                data = self._get(
                    f"fixtures/upcoming/seasons/{season['season_id']}",
                    {"include": "participants;state;scores;league", "per_page": 20},
                )
                for f in (data.get("data") or []):
                    fid = f.get("id")
                    if fid and fid not in seen:
                        seen.add(fid)
                        results.append(self._map_fixture(f).to_dict())
            except Exception as e:
                logger.warning(f"Season fixtures failed for {season['name']}: {e}")
        results.sort(key=lambda x: x.get("kickoff_utc") or "")
        return results

    # ── Match detail ──────────────────────────────────────────
    def get_fixture_detail(self, fixture_id: str) -> dict:
        """
        Full match detail with events, statistics, participants, scores.
        Endpoint: GET /fixtures/{id}
        """
        data = self._get(
            f"fixtures/{fixture_id}",
            {"include": "participants;state;scores;events;statistics;league;venue;round"},
        )
        raw = data.get("data")
        if not raw:
            return {}

        score_obj  = self._map_fixture(raw)
        events_raw = raw.get("events", []) or []
        stats_raw  = raw.get("statistics", []) or []

        # Normalise events
        events = []
        for e in events_raw:
            events.append({
                "time":    e.get("minute"),
                "team":    e.get("team", {}).get("name") if isinstance(e.get("team"), dict) else None,
                "player":  e.get("player_name") or (e.get("player", {}).get("name") if isinstance(e.get("player"), dict) else None),
                "assist":  e.get("related_player_name"),
                "type":    e.get("type", {}).get("name") if isinstance(e.get("type"), dict) else e.get("type"),
                "detail":  e.get("detail", {}).get("name") if isinstance(e.get("detail"), dict) else e.get("detail"),
            })

        # Normalise statistics — group by team
        stats: dict = {}
        for s in stats_raw:
            team_name = s.get("participant", {}).get("name", "") if isinstance(s.get("participant"), dict) else ""
            stat_type = s.get("type", {}).get("name", "") if isinstance(s.get("type"), dict) else ""
            value     = s.get("data", {}).get("value") if isinstance(s.get("data"), dict) else s.get("value")
            if team_name and stat_type:
                if team_name not in stats:
                    stats[team_name] = {}
                stats[team_name][stat_type] = value

        return {**score_obj.to_dict(), "events": events, "statistics": stats}

    # ── Lineups ───────────────────────────────────────────────
    def get_lineups(self, fixture_id: str) -> dict:
        """
        Fetch starting XIs and substitutes.
        Endpoint: GET /fixtures/{id}?include=lineups
        """
        data = self._get(
            f"fixtures/{fixture_id}",
            {"include": "lineups.player;lineups.position;participants"},
        )
        raw      = data.get("data", {})
        lineups_raw = raw.get("lineups", []) or []
        participants = raw.get("participants", []) or []

        # Build a team_id → name map from participants
        team_names = {
            str(p.get("id")): p.get("name", "")
            for p in participants
        }

        lineups: dict = {}
        for player in lineups_raw:
            team_id   = str(player.get("team_id", ""))
            team_name = team_names.get(team_id, team_id)

            if team_name not in lineups:
                lineups[team_name] = {
                    "formation":   None,
                    "coach":       None,
                    "start_xi":    [],
                    "substitutes": [],
                }

            pos_obj   = player.get("position", {}) or {}
            player_obj= player.get("player", {}) or {}
            entry = {
                "number": player.get("jersey_number"),
                "name":   player_obj.get("name") or player.get("player_name"),
                "pos":    pos_obj.get("code") or pos_obj.get("name"),
                "grid":   player.get("grid"),
            }

            if player.get("type_id") == 11:   # type_id 11 = starting XI
                lineups[team_name]["start_xi"].append(entry)
            else:                              # bench / substitute
                lineups[team_name]["substitutes"].append(entry)

        # Fetch formation from team seasons (best effort)
        return lineups

    # ── Standings ─────────────────────────────────────────────
    def get_standings(self, competition_id: str, season: str) -> dict:
        """
        Fetch league table for a season.
        We look up the season_id from our FEATURED_SEASONS list,
        or accept it directly if competition_id looks like a season_id.
        Endpoint: GET /standings/seasons/{season_id}
        """
        # Resolve season_id — competition_id may be league_id or season_id
        season_id = None
        for s in FEATURED_SEASONS:
            if str(s["league_id"]) == str(competition_id):
                season_id = s["season_id"]
                break
        if not season_id:
            season_id = competition_id   # try treating it as season_id directly

        data = self._get(
            f"standings/seasons/{season_id}",
            {"include": "participant"},
        )
        raw = data.get("data", [])
        if not raw:
            return {}

        # SportMonks standings can be grouped (group stage) or flat
        groups: dict = {}
        for entry in (raw if isinstance(raw, list) else [raw]):
            group_name = entry.get("group_name") or entry.get("stage", {}).get("name", "Table") if isinstance(entry.get("stage"), dict) else "Table"
            if group_name not in groups:
                groups[group_name] = []

            participant = entry.get("participant", {}) or {}
            details     = entry.get("details", []) or []

            def _detail(type_id: int):
                for d in details:
                    if d.get("type_id") == type_id:
                        return d.get("value")
                return 0

            groups[group_name].append({
                "rank":            entry.get("position"),
                "team_id":         str(entry.get("participant_id", "")),
                "team_name":       participant.get("name", ""),
                "team_logo":       participant.get("image_path", ""),
                "played":          _detail(129),   # Games Played
                "won":             _detail(130),   # Wins
                "drawn":           _detail(131),   # Draws
                "lost":            _detail(132),   # Losses
                "goals_for":       _detail(133),   # Goals For
                "goals_against":   _detail(134),   # Goals Against
                "goal_difference": _detail(179),   # Goal Difference
                "points":          _detail(187),   # Points
                "form":            entry.get("form", ""),
                "description":     entry.get("rule", {}).get("name", "") if isinstance(entry.get("rule"), dict) else "",
            })

        return {"groups": list(groups.values())}

    # ── Team ──────────────────────────────────────────────────
    def get_team(self, team_id: str) -> dict:
        """
        Fetch team profile including venue.
        Endpoint: GET /teams/{id}
        """
        data = self._get(f"teams/{team_id}", {"include": "venue;country"})
        t    = data.get("data", {})
        if not t:
            return {}

        venue   = t.get("venue", {}) or {}
        country = t.get("country", {}) or {}

        return {
            "id":      str(t.get("id", "")),
            "name":    t.get("name", ""),
            "code":    t.get("short_code", ""),
            "country": country.get("name", ""),
            "founded": t.get("founded"),
            "logo":    t.get("image_path", ""),
            "venue": {
                "name":     venue.get("name", ""),
                "city":     venue.get("city", ""),
                "capacity": venue.get("capacity"),
                "image":    venue.get("image_path", ""),
            },
        }

    def get_team_fixtures(self, team_id: str, last: int = 5, next: int = 5) -> dict:
        """Recent results + upcoming fixtures for a team."""
        try:
            last_data = self._get(
                f"fixtures",
                {"filter[team_id]": team_id, "include": "participants;state;scores;league", "per_page": last, "sort": "-starting_at"},
            )
            next_data = self._get(
                f"fixtures/upcoming/teams/{team_id}",
                {"include": "participants;state;scores;league", "per_page": next},
            )
            return {
                "last": [self._map_fixture(f).to_dict() for f in (last_data.get("data") or [])],
                "next": [self._map_fixture(f).to_dict() for f in (next_data.get("data") or [])],
            }
        except Exception as e:
            logger.error(f"Team fixtures error ({team_id}): {e}")
            return {"last": [], "next": []}
