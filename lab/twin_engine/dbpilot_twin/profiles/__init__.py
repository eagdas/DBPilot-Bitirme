from ..safety import SafetyError
from .adventureworks import ADVENTUREWORKS
from .lab import LAB


PROFILES = {profile.name: profile for profile in (LAB, ADVENTUREWORKS)}


def require_profile(profile):
    if all(profile is not allowed for allowed in PROFILES.values()):
        raise SafetyError("Deney profili izin listesinde değil.")
