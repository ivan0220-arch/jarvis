from enum import StrEnum


class DeviceTrustState(StrEnum):
    PENDING = "pending"
    TRUSTED = "trusted"
    REVOKED = "revoked"


class DevicePermission(StrEnum):
    STATUS_READ = "status_read"
    TASK_SUBMIT = "task_submit"
    TASK_EXECUTE = "task_execute"
    VOICE_ACCESS = "voice_access"
    CAMERA_VIEW = "camera_view"
    NOTIFICATION_READ = "notification_read"
    APPROVAL_RESPOND = "approval_respond"


class DeviceTrustError(RuntimeError):
    pass
