"""Modèles SQLAlchemy. Importer ce package enregistre toutes les tables sur Base.metadata."""
from app.models.absorbed_course import AbsorbedCourse
from app.models.admin_action_log import AdminActionLog
from app.models.allowed_email import AllowedEmail
from app.models.athlete import Athlete
from app.models.athlete_alias import AthleteAlias
from app.models.athlete_claim import AthleteClaim
from app.models.athlete_known_club import AthleteKnownClub
from app.models.athlete_opposition import AthleteOpposition
from app.models.athlete_opposition_variant import AthleteOppositionVariant
from app.models.challenge import Challenge, ChallengeCourse, ChallengeResult
from app.models.club_alias import ClubAlias
from app.models.club_member import ClubMember
from app.models.counter_scope_entry import CounterScopeEntry
from app.models.course import Course
from app.models.course_published_identity import CoursePublishedIdentity
from app.models.course_source import CourseSource
from app.models.group import Group
from app.models.identity import Identity
from app.models.ignored_athlete_pair import IgnoredAthletePair
from app.models.ignored_course_duplicate import IgnoredCourseDuplicate
from app.models.ignored_identity_case import IgnoredIdentityCase
from app.models.member_email import MemberEmail
from app.models.member_request import MemberRequest
from app.models.organisation import Organisation
from app.models.participation import Participation, ParticipationTeammate
from app.models.pending_provider import PendingProvider
from app.models.personal_profile import PersonalProfile
from app.models.profile_log_entry import ProfileLogEntry
from app.models.profile_measurement import ProfileMeasurement
from app.models.public_page_settings import PublicPageSettings
from app.models.result_claim import ResultClaim
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.season_goal import SeasonGoal
from app.models.season_validation import SeasonValidation
from app.models.site_access_config import SiteAccessConfig
from app.models.training_group import TrainingGroup, TrainingGroupMember
from app.models.training_participant import TrainingParticipant
from app.models.training_recurrence import TrainingRecurrence
from app.models.training_session import TrainingSession
from app.models.user import User
from app.models.user_feedback import UserFeedback
from app.models.user_group import UserGroup
from app.models.user_role import UserRole
from app.models.user_session import UserSession
from app.models.volunteer_access_config import VolunteerAccessConfig
from app.models.volunteer_action import VolunteerAction

__all__ = [
    "AbsorbedCourse",
    "CoursePublishedIdentity",
    "AdminActionLog",
    "AllowedEmail",
    "AthleteOpposition",
    "AthleteOppositionVariant",
    "Athlete",
    "AthleteAlias",
    "AthleteClaim",
    "AthleteKnownClub",
    "VolunteerAccessConfig",
    "Challenge",
    "ChallengeCourse",
    "ChallengeResult",
    "ClubAlias",
    "ClubMember",
    "CounterScopeEntry",
    "Course",
    "CourseSource",
    "Group",
    "Identity",
    "IgnoredAthletePair",
    "IgnoredIdentityCase",
    "IgnoredCourseDuplicate",
    "MemberEmail",
    "MemberRequest",
    "Organisation",
    "Participation",
    "ParticipationTeammate",
    "PendingProvider",
    "PersonalProfile",
    "ProfileLogEntry",
    "ProfileMeasurement",
    "PublicPageSettings",
    "ResultClaim",
    "SeasonGoal",
    "Role",
    "RolePermission",
    "SeasonValidation",
    "SiteAccessConfig",
    "TrainingGroup",
    "TrainingGroupMember",
    "TrainingParticipant",
    "TrainingRecurrence",
    "TrainingSession",
    "User",
    "UserFeedback",
    "UserGroup",
    "UserRole",
    "UserSession",
    "VolunteerAction",
]
