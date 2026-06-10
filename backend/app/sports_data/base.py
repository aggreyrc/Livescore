"""
Sports Data Provider — Abstract Base Class.

All provider implementations must inherit from SportsDataProvider.
This allows swapping providers (SportRadar → API-Football → TheSportsDB)
with zero changes to Flask routes or Celery tasks.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class MatchScore:
    """Normalised live match score returned by any provider."""
    match_id: str
    home_team: str
    away_team: str
    home_team_id: str
    away_team_id: str
    home_score: Optional[int]
    away_score: Optional[int]
    status: str          # ns | live | ht | ft | postponed | cancelled
    minute: Optional[int]
    competition: str
    competition_id: str
    kickoff_utc: str
    venue: Optional[str] = None
    round: Optional[str] = None
    home_logo: Optional[str] = None
    away_logo: Optional[str] = None
    competition_logo: Optional[str] = None
    extra: dict = field(default_factory=dict)  # provider-specific extras

    def to_dict(self) -> dict:
        return {
            "match_id": self.match_id,
            "home_team": self.home_team,
            "away_team": self.away_team,
            "home_team_id": self.home_team_id,
            "away_team_id": self.away_team_id,
            "home_score": self.home_score,
            "away_score": self.away_score,
            "status": self.status,
            "minute": self.minute,
            "competition": self.competition,
            "competition_id": self.competition_id,
            "kickoff_utc": self.kickoff_utc,
            "venue": self.venue,
            "round": self.round,
            "home_logo": self.home_logo,
            "away_logo": self.away_logo,
            "competition_logo": self.competition_logo,
            "extra": self.extra,
        }


class SportsDataProvider(ABC):
    """
    Abstract interface for all sports data providers.
    Implement this class to add a new provider.
    """

    @abstractmethod
    def get_live_scores(self, sport: str = "football") -> list[MatchScore]:
        """Return all currently live matches for the given sport."""
        ...

    @abstractmethod
    def get_fixtures(self, date_from: str, date_to: str, sport: str = "football") -> list[dict]:
        """Return fixtures between two ISO date strings (YYYY-MM-DD)."""
        ...

    @abstractmethod
    def get_fixture_detail(self, fixture_id: str) -> dict:
        """Return full detail for a single fixture including events and stats."""
        ...

    @abstractmethod
    def get_lineups(self, fixture_id: str) -> dict:
        """Return starting XIs and substitutes for a fixture."""
        ...

    @abstractmethod
    def get_standings(self, competition_id: str, season: str) -> dict:
        """Return league table / group standings for a competition + season."""
        ...

    @abstractmethod
    def get_team(self, team_id: str) -> dict:
        """Return team profile data."""
        ...

    @abstractmethod
    def get_team_fixtures(self, team_id: str, last: int = 5, next: int = 5) -> dict:
        """Return recent results and upcoming fixtures for a team."""
        ...
