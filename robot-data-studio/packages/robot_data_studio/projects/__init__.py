"""Project artifacts and services.

Keep the package import light: importing the stdlib-only provenance boundary
must not pull in pydantic through the service module.
"""

__all__ = ["ProjectService"]


def __getattr__(name: str):
    if name == "ProjectService":
        from .service import ProjectService

        return ProjectService
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
