from enum import StrEnum


class StorageKind(StrEnum):
    """A kind of storage that an app can have."""

    DISK = "disk"
    DATABASE = "database"
    OBJECTS = "objects"

    @property
    def limit_field(self) -> str:
        """The deployment's column for its limit, and the end of each setting's name."""
        return "object_limit_bytes" if self is StorageKind.OBJECTS else f"{self.value}_limit_bytes"
