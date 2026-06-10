"""
Sports Data Provider Factory.

Set FOOTBALL_PROVIDER in .env to switch providers:
  FOOTBALL_PROVIDER=sportmonks   (default — works from any IP)
  FOOTBALL_PROVIDER=apifootball  (RapidAPI key required)

Adding a new sport:
  1. Create your_sport_provider.py implementing SportsDataProvider
  2. Add it to PROVIDER_REGISTRY below
  3. Set YOURSPORT_PROVIDER=yourprovider in .env
"""
import os
import logging
import importlib

logger = logging.getLogger(__name__)

# (sport, provider_name) → dotted import path
PROVIDER_REGISTRY: dict[tuple, str] = {
    ("football", "sportmonks"):  "app.sports_data.sportmonks.SportMonksProvider",
    ("football", "apifootball"): "app.sports_data.apifootball.ApiFootballProvider",
}

SPORT_PROVIDER_ENV = {
    "football":   "FOOTBALL_PROVIDER",
    "basketball": "BASKETBALL_PROVIDER",
    "tennis":     "TENNIS_PROVIDER",
    "cricket":    "CRICKET_PROVIDER",
}


def _load_class(dotted_path: str):
    module_path, class_name = dotted_path.rsplit(".", 1)
    module = importlib.import_module(module_path)
    return getattr(module, class_name)


def get_provider(sport: str = "football"):
    env_var       = SPORT_PROVIDER_ENV.get(sport, f"{sport.upper()}_PROVIDER")
    provider_name = os.environ.get(env_var, "sportmonks").lower()
    key           = (sport, provider_name)

    if key not in PROVIDER_REGISTRY:
        logger.warning(f"No provider for ({sport}, {provider_name}). Falling back to sportmonks.")
        key = (sport, "sportmonks")

    cls = _load_class(PROVIDER_REGISTRY[key])
    return cls()
